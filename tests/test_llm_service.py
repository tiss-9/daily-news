import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from daily_briefing import llm_service as ls  # noqa: E402

ENV = {"GEMINI_API_KEY": "gem-key-123456", "OPENROUTER_API_KEY": "or-key-123456", "GROQ_API_KEY": "gq-key-123456"}
GOOD = {"metrics": [1, 2, 3]}


def env(**extra):
    data = {**ENV, **extra}
    return lambda key, default=None: data.get(key, default)


def fast(seconds, cancel_event=None):
    return None


class ParseChainTests(unittest.TestCase):
    def test_model_ids_keep_their_colons(self):
        entries, errors = ls.parse_chain("openrouter:google/gemma-4-31b-it:free@200k\ngroq:openai/gpt-oss-120b@9000, gemini:x")
        self.assertEqual(errors, [])
        self.assertEqual([e.model for e in entries], ["google/gemma-4-31b-it:free", "openai/gpt-oss-120b", "x"])
        self.assertEqual([e.budget for e in entries], [200000, 9000, None])

    def test_errors_reported(self):
        entries, errors = ls.parse_chain("nope:model\nsanscolonne\ngemini:")
        self.assertEqual(entries, [])
        self.assertEqual(len(errors), 3)

    def test_legacy_mode_puts_old_model_first_then_defaults(self):
        entries, _, source = ls.effective_chain(env(GEMINI_MODEL="gemini-flash-latest"))
        self.assertEqual(source, "legacy")
        self.assertEqual(entries[0].label, "gemini:gemini-flash-latest")
        self.assertEqual(len([e for e in entries if e.label == "gemini:gemini-flash-latest"]), 1)

    def test_chain_overrides_legacy(self):
        entries, _, source = ls.effective_chain(env(LLM_CHAIN="groq:a", GEMINI_MODEL="old"))
        self.assertEqual((source, [e.label for e in entries]), ("chain", ["groq:a"]))

    def test_presets_parse(self):
        for preset in ls.PRESETS:
            entries, errors = ls.parse_chain(",".join(preset["chain"]))
            self.assertEqual(errors, [])
            self.assertEqual(len(entries), len(preset["chain"]))


class JsonTests(unittest.TestCase):
    def test_loose_parsing(self):
        self.assertEqual(ls.parse_json_loose('```json\n{"a":1}\n```'), {"a": 1})
        self.assertEqual(ls.parse_json_loose('<think>x {y}</think>Voici: {"a": 2} fin'), {"a": 2})
        with self.assertRaises(ValueError):
            ls.parse_json_loose("rien")


class ShrinkTests(unittest.TestCase):
    def make(self, n, media=5, summary=500):
        return [{"media": f"m{i % media}", "title": f"t{i}", "link": f"http://x/{i}", "summary": "s" * summary} for i in range(n)]

    def test_small_untouched(self):
        a = self.make(5)
        self.assertIs(ls.shrink_articles(a, 10**6), a)

    def test_fits_budget_and_keeps_links(self):
        a = self.make(300)
        out = ls.shrink_articles(a, 9000)
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False)), 9000 + 400)
        self.assertTrue({x["link"] for x in out} <= {x["link"] for x in a})
        self.assertGreaterEqual(len(out), ls.MIN_ARTICLES)
        self.assertGreater(len({x["media"] for x in out}), 1)

    def test_summary_cut_first(self):
        a = self.make(40, summary=500)
        out = ls.shrink_articles(a, 12000)
        self.assertEqual(len(out), 40)
        self.assertTrue(all(len(x["summary"]) < 500 for x in out))


class RunChainTests(unittest.TestCase):
    def run_chain(self, chain, call, **kw):
        info = {}
        with mock.patch.object(ls, "_call_entry", side_effect=call):
            data = ls.run_chain(lambda b: f"prompt{b}", entries=ls.parse_chain(chain)[0], getenv=kw.pop("getenv", env()),
                                info=info, wait=fast, **kw)
        return data, info

    def test_first_success(self):
        data, info = self.run_chain("gemini:a,groq:b", lambda e, p, g=None, **k: json.dumps(GOOD))
        self.assertEqual(data, GOOD)
        self.assertEqual(info["entry"], "gemini:a")

    def test_fallback_on_404_and_quota(self):
        def call(entry, prompt, getenv=None, **k):
            if entry.model == "a":
                raise ls.LLMError("missing_model", "404")
            if entry.model == "b":
                raise ls.LLMError("quota", "429")
            return json.dumps(GOOD)
        data, info = self.run_chain("gemini:a,openrouter:b,groq:c", call)
        self.assertEqual(info["entry"], "groq:c")
        self.assertEqual(len(info["failures"]), 2)

    def test_transient_retried_once(self):
        calls = []
        def call(entry, prompt, getenv=None, **k):
            calls.append(entry.model)
            if len(calls) == 1:
                raise ls.LLMError("transient", "503")
            return json.dumps(GOOD)
        data, info = self.run_chain("gemini:a,groq:b", call)
        self.assertEqual(calls, ["a", "a"])

    def test_invalid_json_and_validation_fall_through(self):
        def call(entry, prompt, getenv=None, **k):
            return "pas du json" if entry.model == "a" else json.dumps(GOOD if entry.model == "c" else {"bad": 1})
        def validate(d):
            if "metrics" not in d:
                raise ValueError("manque metrics")
        data, info = self.run_chain("gemini:a,gemini:b,gemini:c", call, validate=validate)
        self.assertEqual(info["entry"], "gemini:c")

    def test_missing_keys_skipped_and_none_usable(self):
        data, info = self.run_chain("anthropic:x,gemini:a", lambda e, p, g=None, **k: json.dumps(GOOD))
        self.assertEqual(info["entry"], "gemini:a")
        self.assertTrue(info["skipped"])
        with self.assertRaises(ValueError):
            self.run_chain("anthropic:x", lambda *a, **k: "", getenv=env())

    def test_all_fail_message_lists_reasons_without_secrets(self):
        def call(entry, prompt, getenv=None, **k):
            raise RuntimeError("boom key=gem-key-123456")
        with self.assertRaises(ls.LLMChainError) as ctx:
            self.run_chain("gemini:a,groq:b", call)
        text = str(ctx.exception)
        self.assertIn("gemini:a", text)
        self.assertIn("groq:b", text)
        self.assertNotIn("gem-key-123456", text)

    def test_budget_passed_to_prompt_builder(self):
        seen = []
        def call(entry, prompt, getenv=None, **k):
            seen.append(prompt)
            return json.dumps(GOOD)
        self.run_chain("groq:b@9k,gemini:a", call)
        self.assertEqual(seen, ["prompt9000"])

    def test_cancel(self):
        ev = threading.Event()
        ev.set()
        with self.assertRaises(ls.Cancelled):
            self.run_chain("gemini:a", lambda *a, **k: json.dumps(GOOD), cancel_event=ev)

    def test_classify(self):
        class E(Exception):
            code = 404
        self.assertEqual(ls.classify_exception(E("not found")).kind, "missing_model")
        class T(Exception):
            status_code = 429
        self.assertEqual(ls.classify_exception(T("x")).kind, "quota")
        self.assertEqual(ls.classify_exception(TimeoutError("timed out")).kind, "transient")


class OpenAICallTests(unittest.TestCase):
    def resp(self, status, body):
        r = mock.Mock()
        r.status_code = status
        r.text = json.dumps(body)
        r.json.return_value = body
        return r

    def test_openai_compatible_success_and_response_format_retry(self):
        ok = self.resp(200, {"choices": [{"message": {"content": '{"a":1}'}}]})
        bad = self.resp(400, {"error": "response_format unsupported"})
        seen = []
        replies = [bad, ok]

        def fake_post(url, headers=None, json=None, timeout=None):
            seen.append((url, "response_format" in json))
            return replies.pop(0)

        with mock.patch("requests.post", side_effect=fake_post):
            text = ls._call_entry(ls.Entry("openrouter", "m:free"), "p", env())
        self.assertEqual(text, '{"a":1}')
        self.assertEqual([flag for _, flag in seen], [True, False])
        self.assertTrue(seen[0][0].endswith("openrouter.ai/api/v1/chat/completions"))

    def test_http_errors_map_to_kinds(self):
        with mock.patch("requests.post", return_value=self.resp(429, {"error": "slow"})):
            with self.assertRaises(ls.LLMError) as ctx:
                ls._call_entry(ls.Entry("groq", "m"), "p", env())
        self.assertEqual(ctx.exception.kind, "quota")

    def test_error_in_200_body(self):
        with mock.patch("requests.post", return_value=self.resp(200, {"error": {"code": 404, "message": "no such model"}})):
            with self.assertRaises(ls.LLMError) as ctx:
                ls._call_entry(ls.Entry("openrouter", "m"), "p", env())
        self.assertEqual(ctx.exception.kind, "missing_model")

    def test_custom_provider_needs_base_url(self):
        e = ls.Entry("custom", "m")
        self.assertIn("CUSTOM_LLM_BASE_URL", ls.missing_reason(e, env(CUSTOM_LLM_API_KEY="k" * 10)))
        self.assertEqual(ls.missing_reason(e, env(CUSTOM_LLM_API_KEY="k" * 10, CUSTOM_LLM_BASE_URL="http://h/v1")), "")


class RoutesTests(unittest.TestCase):
    def test_env_routes(self):
        from fastapi.testclient import TestClient
        from daily_briefing import server
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text("GEMINI_API_KEY=abcdefghij\n", encoding="utf-8")
            with mock.patch.object(server, "_env_path", lambda: path):
                client = TestClient(server.app)
                r = client.put("/api/env", json={"values": {"LLM_CHAIN": "gemini:a\ngroq:b", "GROQ_API_KEY": ""}})
                self.assertEqual(r.status_code, 200)
                self.assertIn("LLM_CHAIN=gemini:a,groq:b", path.read_text(encoding="utf-8"))
                fields = client.get("/api/env").json()["fields"]
                self.assertEqual(fields["LLM_CHAIN"]["value"], "gemini:a,groq:b")
                self.assertTrue(fields["GEMINI_API_KEY"]["configured"])
                self.assertEqual(fields["GEMINI_API_KEY"]["value"], "")
                self.assertGreaterEqual(len(client.get("/api/env/llm/presets").json()["presets"]), 3)
                chain = client.get("/api/env/llm/chain").json()
                self.assertEqual([x["configured"] for x in chain["entries"]], [True, False])
                with mock.patch.object(ls, "_call_entry", return_value='{"ok":true}'):
                    t = client.post("/api/env/llm/test", json={"index": 0}).json()
                self.assertEqual(t["status"], "ok")
                self.assertEqual(client.post("/api/env/llm/test", json={"index": 1}).json()["status"], "skipped")
                self.assertEqual(client.post("/api/env/llm/test", json={"index": 9}).status_code, 404)
                self.assertEqual(client.get("/api/env/llm/models?provider=zzz").status_code, 404)


class PassesAndUrlTests(unittest.TestCase):
    def test_second_pass_after_saturation(self):
        calls = []
        waits = []

        def call(entry, prompt, getenv=None, **k):
            calls.append(entry.model)
            if len(calls) <= 4:
                raise ls.LLMError("transient", "503")
            return json.dumps(GOOD)

        info = {}
        with mock.patch.object(ls, "_call_entry", side_effect=call):
            data = ls.run_chain(lambda b: "p", entries=ls.parse_chain("gemini:a,gemini:b")[0], getenv=env(),
                                info=info, wait=lambda s, c=None: waits.append(s))
        self.assertEqual(data, GOOD)
        self.assertIn(ls.PASS_DELAY, waits)
        self.assertEqual(info["entry"], "gemini:a")

    def test_gives_up_after_all_passes(self):
        def call(entry, prompt, getenv=None, **k):
            raise ls.LLMError("quota", "429")
        with mock.patch.object(ls, "_call_entry", side_effect=call):
            with self.assertRaises(ls.LLMChainError):
                ls.run_chain(lambda b: "p", entries=ls.parse_chain("gemini:a")[0], getenv=env(), wait=fast)

    def test_non_transient_failure_does_not_repeat_passes(self):
        n = []
        def call(entry, prompt, getenv=None, **k):
            n.append(1)
            raise ls.LLMError("missing_model", "404")
        with mock.patch.object(ls, "_call_entry", side_effect=call):
            with self.assertRaises(ls.LLMChainError):
                ls.run_chain(lambda b: "p", entries=ls.parse_chain("gemini:a")[0], getenv=env(), wait=fast)
        self.assertEqual(len(n), 1)

    def test_repair_url_exact_variants_only(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
        from daily_briefing.professional_newsletter import _repair_url
        allowed = {"https://a.fr/x/1", "https://b.fr/y?id=7"}
        self.assertEqual(_repair_url("https://a.fr/x/1/", allowed), "https://a.fr/x/1")
        self.assertEqual(_repair_url("http://a.fr/x/1", allowed), "https://a.fr/x/1")
        self.assertEqual(_repair_url("https://b.fr/y?id=7&utm=1".split("&")[0], allowed), "https://b.fr/y?id=7")
        self.assertIsNone(_repair_url("https://a.fr/x/2", allowed))
        self.assertIsNone(_repair_url(None, allowed))


class ResilienceTests(unittest.TestCase):
    def chain(self, text, call, **kw):
        info = {}
        waits = []
        with mock.patch.object(ls, "_call_entry", side_effect=call):
            try:
                data = ls.run_chain(lambda b: "p", entries=ls.parse_chain(text)[0], getenv=kw.pop("getenv", env(NVIDIA_API_KEY="n" * 12)),
                                    info=info, wait=lambda s, c=None: waits.append(s), **kw)
            except ls.LLMChainError as exc:
                return exc, info, waits
        return data, info, waits

    def test_gemini_outage_jumps_to_other_provider_quickly(self):
        calls = []
        def call(entry, prompt, getenv=None, **k):
            calls.append(entry.label)
            if entry.provider == "gemini":
                raise ls.LLMError("transient", "503")
            return json.dumps(GOOD)
        data, info, waits = self.chain("gemini:a,gemini:b,gemini:c,gemini:d,openrouter:x:free", call)
        self.assertEqual(data, GOOD)
        self.assertEqual(info["entry"], "openrouter:x:free")
        self.assertEqual(calls, ["gemini:a", "gemini:a", "gemini:b", "openrouter:x:free"])
        self.assertEqual(waits, [ls.RETRY_DELAY])

    def test_invalid_answer_gets_one_correction_with_reason(self):
        prompts = []
        def call(entry, prompt, getenv=None, **k):
            prompts.append(prompt)
            return json.dumps({"bad": 1} if len(prompts) == 1 else GOOD)
        def validate(d):
            if "metrics" not in d:
                raise ValueError("lien absent des sources RSS")
        data, info, waits = self.chain("gemini:a", call, validate=validate)
        self.assertEqual(data, GOOD)
        self.assertEqual(len(prompts), 2)
        self.assertIn("CORRECTION", prompts[1])
        self.assertIn("lien absent des sources RSS", prompts[1])
        self.assertNotIn("CORRECTION", prompts[0])

    def test_bad_key_provider_is_not_retried_in_later_passes(self):
        calls = []
        def call(entry, prompt, getenv=None, **k):
            calls.append(entry.label)
            if entry.provider == "gemini":
                raise ls.LLMError("auth", "401")
            raise ls.LLMError("quota", "429")
        exc, info, waits = self.chain("gemini:a,openrouter:x", call)
        self.assertIsInstance(exc, ls.LLMChainError)
        self.assertEqual(calls.count("gemini:a"), 1)
        self.assertEqual(calls.count("openrouter:x"), ls.PASSES)
        self.assertEqual(waits, list(ls.PASS_DELAYS))

    def test_new_providers_need_their_keys(self):
        cf = ls.Entry("cloudflare", "@cf/openai/gpt-oss-120b")
        self.assertIn("CLOUDFLARE_API_TOKEN", ls.missing_reason(cf, env()))
        self.assertIn("CLOUDFLARE_ACCOUNT_ID", ls.missing_reason(cf, env(CLOUDFLARE_API_TOKEN="t" * 12)))
        ok = env(CLOUDFLARE_API_TOKEN="t" * 12, CLOUDFLARE_ACCOUNT_ID="abc123")
        self.assertEqual(ls.missing_reason(cf, ok), "")
        self.assertEqual(ls.base_url("cloudflare", ok), "https://api.cloudflare.com/client/v4/accounts/abc123/ai/v1")
        self.assertEqual(ls.base_url("nvidia", env()), "https://integrate.api.nvidia.com/v1")

    def test_model_ids_starting_with_at_sign(self):
        entries, errors = ls.parse_chain("cloudflare:@cf/meta/llama-3.3-70b-instruct-fp8-fast@40k")
        self.assertEqual(errors, [])
        self.assertEqual((entries[0].model, entries[0].budget), ("@cf/meta/llama-3.3-70b-instruct-fp8-fast", 40000))

    def test_default_preset_includes_all_providers(self):
        providers = {e.provider for e in ls.parse_chain(ls.DEFAULT_CHAIN_TEXT)[0]}
        self.assertEqual(providers, {"gemini", "openrouter", "nvidia", "cohere", "cloudflare", "groq"})


if __name__ == "__main__":
    unittest.main()
