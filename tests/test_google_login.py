import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_auth import Base, PW, PW2, call  # noqa: E402
from src.daily_briefing import auth, google_login, llm_service, user_ai, user_mail  # noqa: E402


class GoogleBase(Base):
    def setUp(self):
        super().setUp()
        user_mail.KEY_FILE = Path(self.tmp.name) / ".mail_key"
        self.patches = [mock.patch.object(google_login, "config", lambda: ("cid-123", "secret-456"))]
        for p in self.patches:
            p.start()
        auth.set_password("admin", PW)
        auth.invite_user("alice@gmail.com")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        super().tearDown()

    def start(self, path="/login/google", who=None):
        status, headers, _ = call(self.app, "GET", path, who or {})
        verifier = headers["set-cookie"].split(";")[0].split("=", 1)[1]
        state = parse_qs(urlsplit(headers["location"]).query)["state"][0]
        return status, headers, verifier, state

    def callback(self, verifier, state, email="alice@gmail.com", verified=True, who=None, code="abc",
                 refresh="", can_send=False):
        cookie = f"db_oauth={verifier}" + (f"; {who['cookie']}" if who else "")
        ident = {"email": email, "verified": verified, "refresh_token": refresh, "can_send": can_send}
        with mock.patch.object(google_login, "exchange_full", return_value=ident):
            return call(self.app, "GET", f"/login/google/callback?code={code}&state={state}", {"cookie": cookie})


class LoginPageTests(GoogleBase):
    def test_button_only_when_configured(self):
        self.assertIn(b"Se connecter avec Google", call(self.app, "GET", "/login")[2])
        with mock.patch.object(google_login, "config", lambda: ("", "")):
            self.assertNotIn(b"Se connecter avec Google", call(self.app, "GET", "/login")[2])
            status, headers, _ = call(self.app, "GET", "/login/google")
            self.assertEqual((status, headers["location"]), (303, "/login?e=5"))


class FlowTests(GoogleBase):
    def test_start_redirects_to_google_with_pkce(self):
        status, headers, verifier, state = self.start()
        query = parse_qs(urlsplit(headers["location"]).query)
        self.assertEqual(status, 303)
        self.assertTrue(headers["location"].startswith("https://accounts.google.com/"))
        self.assertEqual(query["scope"], ["openid email https://www.googleapis.com/auth/gmail.send"])
        self.assertEqual(query["access_type"], ["offline"])
        self.assertEqual(query["prompt"], ["select_account"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["redirect_uri"], ["http://example.test/login/google/callback"])
        self.assertIn("HttpOnly", headers["set-cookie"])
        self.assertTrue(verifier and state)

    def test_invited_user_logs_in_and_session_works(self):
        _, _, verifier, state = self.start()
        status, headers, _ = self.callback(verifier, state)
        self.assertEqual((status, headers["location"]), (303, "/"))
        who = {"cookie": headers["set-cookie"].split(";")[0]}
        self.assertTrue(who["cookie"].startswith("db_session="))
        status, me = self.api(who, "GET", "/api/auth/me")
        self.assertEqual((status, me["user"], me["email"]), (200, "alice", "alice@gmail.com"))

    def test_unknown_unverified_and_forged_are_refused(self):
        _, _, verifier, state = self.start()
        self.assertEqual(self.callback(verifier, state, email="inconnu@gmail.com")[1]["location"], "/login?e=4")
        _, _, verifier, state = self.start()
        self.assertEqual(self.callback(verifier, state, verified=False)[1]["location"], "/login?e=3")
        _, _, verifier, state = self.start()
        self.assertEqual(self.callback("autre-verifier", state)[1]["location"], "/login?e=3")      # cookie qui ne correspond pas
        self.assertEqual(self.callback(verifier, state[:-3] + "abc")[1]["location"], "/login?e=3")  # signature falsifiée
        self.assertEqual(self.callback(verifier, "")[1]["location"], "/login?e=3")
        self.assertEqual(call(self.app, "GET", "/login/google/callback?error=access_denied")[1]["location"], "/login?e=3")

    def test_exchange_failure_is_refused(self):
        _, _, verifier, state = self.start()
        with mock.patch.object(google_login, "exchange_full", side_effect=RuntimeError("réseau")):
            status, headers, _ = call(self.app, "GET", f"/login/google/callback?code=x&state={state}", {"cookie": f"db_oauth={verifier}"})
        self.assertEqual(headers["location"], "/login?e=3")

    def test_expired_state_is_refused(self):
        with mock.patch.object(google_login.time, "time", return_value=1000.0):
            _, _, verifier, state = self.start()
        self.assertEqual(self.callback(verifier, state)[1]["location"], "/login?e=3")

    def test_link_mode(self):
        auth.set_password("bob", PW2)
        who = self.cookie("bob", PW2)
        _, _, verifier, state = self.start("/login/google/link", who)
        status, headers, _ = self.callback(verifier, state, email="bob@gmail.com", who=who)
        self.assertEqual(headers["location"], "/account?g=ok")
        self.assertEqual(auth.load_users()["bob"]["email"], "bob@gmail.com")
        # adresse déjà prise par un autre compte
        _, _, verifier, state = self.start("/login/google/link", who)
        self.assertEqual(self.callback(verifier, state, email="alice@gmail.com", who=who)[1]["location"], "/account?g=taken")
        # sans session, on ne peut pas lier
        self.assertEqual(call(self.app, "GET", "/login/google/link")[1]["location"], "/login")

    def test_link_state_cannot_be_used_by_someone_else(self):
        auth.set_password("bob", PW2)
        bob = self.cookie("bob", PW2)
        _, _, verifier, state = self.start("/login/google/link", bob)
        admin = self.cookie("admin", PW)
        self.assertEqual(self.callback(verifier, state, email="x@gmail.com", who=admin)[1]["location"], "/login?e=3")


class InviteTests(GoogleBase):
    def test_invite_creates_passwordless_account(self):
        users = auth.load_users()
        self.assertEqual((users["alice"]["email"], "hash" in users["alice"]), ("alice@gmail.com", False))
        self.assertFalse(auth.verify_password("alice", ""))
        self.assertFalse(auth.verify_password("alice", "n'importe-quel-mot-de-passe"))
        self.assertEqual(login(self.app, "alice", "x")[1]["location"], "/login?e=1")

    def test_api_invite_admin_only_and_unique(self):
        admin = self.cookie("admin", PW)
        self.assertEqual(self.api(admin, "POST", "/api/auth/users/invite", {"email": "carol@gmail.com"})[0], 200)
        self.assertEqual(self.api(admin, "POST", "/api/auth/users/invite", {"email": "CAROL@gmail.com"})[0], 400)
        self.assertEqual(self.api(admin, "POST", "/api/auth/users/invite", {"email": "pas-un-mail"})[0], 400)
        auth.set_password("bob", PW2)
        bob = self.cookie("bob", PW2)
        self.assertEqual(self.api(bob, "POST", "/api/auth/users/invite", {"email": "d@gmail.com"})[0], 403)

    def test_name_collisions_get_a_suffix(self):
        self.assertEqual(auth.invite_user("alice@autre.fr"), "alice2")

    def test_password_change_keeps_email_and_ai(self):
        auth.set_password("bob", PW2)
        user_mail.KEY_FILE = Path(self.tmp.name) / ".mail_key"
        user_ai.set_ai("bob", keys={"GEMINI_API_KEY": "AIzaSyExampleKey1234"})
        users = auth.load_users()
        users["bob"]["email"] = "bob@gmail.com"
        auth._save_users(users)
        auth.set_password("bob", "nouveau-mot-de-passe-789")
        self.assertEqual(auth.load_users()["bob"]["email"], "bob@gmail.com")
        self.assertTrue(user_ai.public_ai("bob")["keys"]["GEMINI_API_KEY"]["configured"])


def login(app, user, password):
    from test_auth import login as _login
    return _login(app, user, password)


class UserAiTests(GoogleBase):
    SHARED = {"GEMINI_API_KEY": "shared-gemini-key", "OPENROUTER_API_KEY": "shared-or-key-123"}

    def setUp(self):
        super().setUp()
        auth.set_password("bob", PW2)
        self.env = mock.patch.dict(os.environ, self.SHARED)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def test_keys_are_encrypted_and_never_returned(self):
        who = self.cookie("bob", PW2)
        status, _ = self.api(who, "PUT", "/api/auth/ai", {"keys": {"GEMINI_API_KEY": "AIza SyOwnKey 12345"}})
        self.assertEqual(status, 200)
        self.assertNotIn("AIzaSyOwnKey12345", auth.USERS_FILE.read_text(encoding="utf-8"))
        status, data = self.api(who, "GET", "/api/auth/ai")
        self.assertTrue(data["keys"]["GEMINI_API_KEY"]["configured"])
        self.assertNotIn("AIzaSy", json.dumps(data))
        self.assertEqual(self.api(who, "PUT", "/api/auth/ai", {"keys": {"AUTRE": "x" * 20}})[0], 400)
        self.assertEqual(self.api(who, "PUT", "/api/auth/ai", {"keys": {"GEMINI_API_KEY": "court"}})[0], 400)

    def test_own_key_beats_shared_and_shared_fills_gaps(self):
        user_ai.set_ai("bob", keys={"GEMINI_API_KEY": "AIzaSyOwnKey12345"})
        getenv = user_ai.getenv_for_user("bob")
        self.assertEqual(getenv("GEMINI_API_KEY"), "AIzaSyOwnKey12345")
        self.assertEqual(getenv("OPENROUTER_API_KEY"), "shared-or-key-123")
        self.assertEqual(getenv("LLM_CHAIN"), os.getenv("LLM_CHAIN"))

    def test_without_sharing_only_own_keys_count(self):
        user_ai.set_ai("bob", keys={"GEMINI_API_KEY": "AIzaSyOwnKey12345"}, use_shared=False)
        getenv = user_ai.getenv_for_user("bob")
        self.assertEqual(getenv("GEMINI_API_KEY"), "AIzaSyOwnKey12345")
        self.assertIsNone(getenv("OPENROUTER_API_KEY"))
        self.assertTrue(llm_service.has_usable_entry(getenv))
        user_ai.set_ai("bob", clear=["GEMINI_API_KEY"])
        self.assertFalse(llm_service.has_usable_entry(user_ai.getenv_for_user("bob")))

    def test_default_shares_server_keys(self):
        getenv = user_ai.getenv_for_user("bob")
        self.assertEqual(getenv("GEMINI_API_KEY"), "shared-gemini-key")

    def test_campaign_uses_owner_keys(self):
        auth.set_owner(7, "bob")
        user_ai.set_ai("bob", keys={"GEMINI_API_KEY": "AIzaSyOwnKey12345"})
        self.assertEqual(user_ai.getenv_for_campaign(7)("GEMINI_API_KEY"), "AIzaSyOwnKey12345")
        self.assertEqual(user_ai.getenv_for_campaign(None)("GEMINI_API_KEY"), "shared-gemini-key")

    def test_test_route_uses_user_key(self):
        who = self.cookie("bob", PW2)
        self.api(who, "PUT", "/api/auth/ai", {"keys": {"GEMINI_API_KEY": "AIzaSyOwnKey12345"}})
        seen = []

        def fake(entry, prompt, getenv=None, **k):
            seen.append(getenv("GEMINI_API_KEY"))
            return '{"ok": true}'

        with mock.patch.object(llm_service, "_call_entry", side_effect=fake):
            status, data = self.api(who, "POST", "/api/auth/ai/test", {"provider": "gemini"})
        self.assertEqual((status, data["status"]), (200, "ok"))
        self.assertEqual(seen, ["AIzaSyOwnKey12345"])
        self.assertEqual(self.api(who, "POST", "/api/auth/ai/test", {"provider": "zzz"})[0], 400)


if __name__ == "__main__":
    unittest.main()


class GoogleAdminConfig(Base):
    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name)
        self.env = self.root / ".env"
        self.env.write_text("# garde\nEMAIL_SENDER=a@b.c\nGOOGLE_CLIENT_ID=ancien\n", encoding="utf-8")
        self.patch = mock.patch.object(google_login.storage, "PROJECT_ROOT", self.root)
        self.patch.start()
        for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
            os.environ.pop(name, None)
        auth.set_password("admin", PW)
        auth.set_password("bob", PW2)

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def test_admin_saves_and_other_lines_are_kept(self):
        admin = self.cookie("admin", PW)
        self.assertFalse(google_login.enabled())
        body = {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "GOCSPX-abcdefgh"}
        status, data = self.api(admin, "PUT", "/api/auth/google-config", body)
        self.assertEqual(status, 200)
        self.assertTrue(google_login.enabled())
        self.assertNotIn("GOCSPX", json.dumps(data))
        text = self.env.read_text(encoding="utf-8")
        self.assertIn("# garde", text)
        self.assertIn("EMAIL_SENDER=a@b.c", text)
        self.assertEqual(text.count("GOOGLE_CLIENT_ID="), 1)
        self.assertIn("GOOGLE_CLIENT_ID=123-abc.apps.googleusercontent.com", text)
        status, data = self.api(admin, "GET", "/api/auth/google-config")
        self.assertEqual((data["client_id"], data["secret_configured"], data["enabled"]),
                         ("123-abc.apps.googleusercontent.com", True, True))
        self.assertNotIn("GOCSPX", json.dumps(data))

    def test_empty_secret_keeps_the_old_one(self):
        admin = self.cookie("admin", PW)
        self.api(admin, "PUT", "/api/auth/google-config",
                 {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "GOCSPX-abcdefgh"})
        status, _ = self.api(admin, "PUT", "/api/auth/google-config",
                             {"client_id": "2-b.apps.googleusercontent.com", "client_secret": ""})
        self.assertEqual(status, 200)
        self.assertEqual(google_login.config(), ("2-b.apps.googleusercontent.com", "GOCSPX-abcdefgh"))

    def test_validation_and_admin_only(self):
        admin = self.cookie("admin", PW)
        for body in ({"client_id": "nimporte", "client_secret": "GOCSPX-abcdefgh"},
                     {"client_id": "1-a.apps.googleusercontent.com", "client_secret": ""},
                     {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "avec espace x"}):
            self.assertEqual(self.api(admin, "PUT", "/api/auth/google-config", body)[0], 400)
        bob = self.cookie("bob", PW2)
        self.assertEqual(self.api(bob, "GET", "/api/auth/google-config")[0], 403)
        self.assertEqual(self.api(bob, "PUT", "/api/auth/google-config",
                                  {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "GOCSPX-abcdefgh"})[0], 403)


class PrivacyPage(Base):
    def test_privacy_is_public(self):
        auth.set_password("admin", PW)
        status, headers, body = call(self.app, "GET", "/privacy", {})
        self.assertEqual(status, 200)
        self.assertIn(b"openid", body)
        self.assertNotIn("set-cookie", headers)


class GmailSendTests(GoogleBase):
    def setUp(self):
        super().setUp()
        self.grant = dict(refresh="1//refresh-secret", can_send=True)

    def test_login_with_grant_stores_encrypted_token(self):
        _, _, verifier, state = self.start()
        status, headers, _ = self.callback(verifier, state, **self.grant)
        self.assertEqual((status, headers["location"]), (303, "/"))
        rec = auth.load_users()["alice"]["mail"]
        self.assertEqual((rec["mode"], rec["address"]), ("gmail", "alice@gmail.com"))
        self.assertNotIn("refresh-secret", json.dumps(auth.load_users()))
        self.assertEqual(user_mail.public_mail("alice"), {"configured": True, "mode": "gmail", "address": "alice@gmail.com",
                                                          "host": "smtp.gmail.com", "port": 587})

    def test_login_without_send_permission_stores_nothing(self):
        _, _, verifier, state = self.start()
        status, headers, _ = self.callback(verifier, state, refresh="x", can_send=False)
        self.assertEqual(headers["location"], "/")
        self.assertNotIn("mail", auth.load_users()["alice"])

    def test_missing_refresh_token_asks_consent_once(self):
        _, _, verifier, state = self.start()
        status, headers, _ = self.callback(verifier, state, can_send=True)
        self.assertEqual(headers["location"], "/login/google?consent=1")
        status, headers, verifier, state = self.start("/login/google?consent=1")
        self.assertEqual(parse_qs(urlsplit(headers["location"]).query)["prompt"], ["select_account consent"])
        # toujours sans jeton : on ne boucle pas, la connexion aboutit
        status, headers, _ = self.callback(verifier, state, can_send=True)
        self.assertEqual(headers["location"], "/")

    def test_known_token_is_not_requested_again(self):
        user_mail.set_gmail("alice", "alice@gmail.com", "1//old")
        _, _, verifier, state = self.start()
        self.assertEqual(self.callback(verifier, state, can_send=True)[1]["location"], "/")

    def test_link_mode_stores_token(self):
        auth.set_password("bob", PW2)
        who = self.cookie("bob", PW2)
        _, _, verifier, state = self.start("/login/google/link?consent=1", who)
        self.assertEqual(self.callback(verifier, state, email="bob@gmail.com", who=who, **self.grant)[1]["location"], "/account?g=ok")
        self.assertTrue(user_mail.has_gmail("bob"))

    def test_gmail_creds_and_sender(self):
        user_mail.set_gmail("alice", "alice@gmail.com", "1//refresh-secret")
        auth.set_owner(20, "alice")
        creds = user_mail.credentials_for_campaign(20)
        self.assertEqual((creds["mode"], creds["sender"], creds["refresh_token"]), ("gmail", "alice@gmail.com", "1//refresh-secret"))
        calls = {}

        def fake_post(url, **kw):
            calls.setdefault("urls", []).append(url)
            if url == google_login.TOKEN_URL:
                self.assertEqual(kw["data"]["grant_type"], "refresh_token")
                return mock.Mock(status_code=200, json=lambda: {"access_token": "acc"})
            calls["auth"] = kw["headers"]["Authorization"]
            calls["raw"] = kw["json"]["raw"]
            return mock.Mock(status_code=200, json=lambda: {"id": "m1"})

        with mock.patch("requests.post", fake_post):
            with user_mail.open_smtp(creds) as server:
                server.sendmail("alice@gmail.com", ["x@y.fr"], "Subject: salut\r\n\r\ncorps")
        self.assertEqual(calls["auth"], "Bearer acc")
        import base64
        self.assertIn(b"corps", base64.urlsafe_b64decode(calls["raw"]))
        self.assertEqual(calls["urls"][-1], user_mail.GMAIL_SEND_URL)

    def test_revoked_authorization_gives_clear_error(self):
        user_mail.set_gmail("alice", "alice@gmail.com", "1//refresh-secret")
        creds = user_mail.credentials_for_user("alice")
        resp = mock.Mock(status_code=400, json=lambda: {"error": "invalid_grant"})
        with mock.patch("requests.post", return_value=resp):
            with self.assertRaises(google_login.GoogleAuthRevoked) as ctx:
                with user_mail.open_smtp(creds):
                    pass
        self.assertIn("reconnecte-toi", str(ctx.exception))

    def test_gmail_refusal_is_reported(self):
        creds = {"mode": "gmail", "sender": "a@b.fr", "refresh_token": "t"}
        answers = [mock.Mock(status_code=200, json=lambda: {"access_token": "acc"}),
                   mock.Mock(status_code=403, json=lambda: {"error": {"message": "Gmail API has not been used"}}, text="")]
        with mock.patch("requests.post", side_effect=answers):
            with self.assertRaises(RuntimeError) as ctx:
                with user_mail.open_smtp(creds) as server:
                    server.sendmail("a@b.fr", ["x@y.fr"], "m")
        self.assertIn("403", str(ctx.exception))

    def test_smtp_form_needs_a_password_after_gmail(self):
        user_mail.set_gmail("alice", "alice@gmail.com", "1//refresh-secret")
        with self.assertRaises(ValueError):
            user_mail.set_mail("alice", "alice@gmail.com", "")
        user_mail.set_mail("alice", "alice@gmail.com", "abcd efgh ijkl mnop")
        self.assertEqual(user_mail.public_mail("alice")["mode"], "smtp")


class GeminiMultiModelTest(unittest.TestCase):
    """Le test de clé essaie plusieurs modèles : un modèle sans quota gratuit ne doit pas faire échouer le test."""

    def _run(self, results):
        from unittest import mock
        from src.daily_briefing import user_ai, llm_service
        env = {"GEMINI_API_KEY": "AIza" + "x" * 30}
        calls = []

        def fake(entry, getenv):
            calls.append(entry.model)
            return results.get(entry.model, {"label": entry.label, "status": "error", "detail": "429 RESOURCE_EXHAUSTED", "ms": 1})

        entries = [llm_service.Entry("gemini", m) for m in ("m1", "m2", "m3")]
        with mock.patch.object(user_ai, "getenv_for_user", return_value=env.get), \
                mock.patch.object(llm_service, "effective_chain", return_value=(entries, [], "chain")), \
                mock.patch.object(llm_service, "test_entry", side_effect=fake):
            return user_ai.test_provider("u", "gemini"), calls

    def test_second_model_ok(self):
        res, calls = self._run({"m2": {"label": "gemini:m2", "status": "ok", "detail": "ok", "ms": 5}})
        self.assertEqual(res["status"], "ok")
        self.assertEqual(calls, ["m1", "m2"])
        self.assertIn("m1", res["detail"])

    def test_all_fail(self):
        res, calls = self._run({})
        self.assertEqual(res["status"], "error")
        self.assertEqual(calls, ["m1", "m2", "m3"])


class SharedGeminiLastTest(unittest.TestCase):
    def test_order(self):
        from unittest import mock
        from src.daily_briefing import user_ai, llm_service, auth
        chain = "gemini:a,openrouter:b,gemini:c,groq:d"

        def build(users, rec_keys=None):
            env = {"LLM_CHAIN": chain, "GEMINI_API_KEY": "AIza" + "x" * 30}
            with mock.patch.object(auth, "load_users", return_value=users), \
                    mock.patch.object(user_ai, "_record", return_value={"keys": rec_keys or {}, "use_shared": True}), \
                    mock.patch.dict(os.environ, env):
                g = user_ai.getenv_for_user("bob")
                return [e.label for e in llm_service.effective_chain(g)[0]]

        self.assertEqual(build({"bob": {"admin": False}}),
                         ["openrouter:b", "groq:d", "gemini:a", "gemini:c"])
        self.assertEqual(build({"bob": {"admin": True}}),
                         ["gemini:a", "openrouter:b", "gemini:c", "groq:d"])
        self.assertEqual(build({"bob": {"admin": False}}, {"GEMINI_API_KEY": "tok"}),
                         ["gemini:a", "openrouter:b", "gemini:c", "groq:d"])


class AdminKeyAsSharedTest(unittest.TestCase):
    def test_admin_personal_key_is_shared_fallback(self):
        from unittest import mock
        from src.daily_briefing import user_ai, auth, user_mail
        users = {"root": {"admin": True}, "bob": {"admin": False}}
        recs = {"root": {"keys": {"GEMINI_API_KEY": "tok"}}, "bob": {"keys": {}, "use_shared": True}}
        with mock.patch.object(auth, "load_users", return_value=users), \
                mock.patch.object(user_ai, "_record", side_effect=lambda u: recs.get(u, {})), \
                mock.patch.object(user_mail, "_decrypt", return_value="ADMINKEY"), \
                mock.patch.dict(os.environ, {"GEMINI_API_KEY": "OLDENV"}):
            self.assertEqual(user_ai.getenv_for_user("bob")("GEMINI_API_KEY"), "ADMINKEY")
            recs["root"] = {"keys": {}}
            self.assertEqual(user_ai.getenv_for_user("bob")("GEMINI_API_KEY"), "OLDENV")
