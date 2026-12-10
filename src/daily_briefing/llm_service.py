"""Service LLM de The Daily Briefing : une chaîne de modèles avec repli automatique.

Réglage (Paramètres > Environnement, variable LLM_CHAIN) : une entrée par ligne, ou séparées par des
virgules, au format `fournisseur:modèle`, éventuellement suivi d'un budget d'entrée `@400k` (nombre de
caractères de données envoyés au modèle). Exemple :

    gemini:gemini-3.8-flash
    openrouter:google/gemma-4-31b-it:free@200k
    groq:openai/gpt-oss-120b@9k

La première entrée qui répond avec un JSON valide l'emporte. Les entrées dont la clé API est absente sont
ignorées. Si une entrée échoue (modèle retiré, quota épuisé, service saturé, JSON invalide...), la
suivante prend le relais. Les SDK (google-genai, anthropic) ne sont importés qu'au moment de l'appel.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass

logger = logging.getLogger("daily_briefing")

RETRY_DELAY = 10          # secondes avant le 2e essai d'une entrée en panne passagère
PASSES = 6                # séries complètes de la chaîne si les modèles sont saturés (503, quota)
PASS_DELAYS = (45, 90, 180, 600, 1200)   # secondes d'attente avant les séries 2 à 6 (une surcharge dure souvent 10 à 30 min)
PASS_DELAY = PASS_DELAYS[0]
PROVIDER_DOWN_AFTER = 2   # échecs passagers d'un même fournisseur dans une série avant d'ignorer ses autres modèles
TEST_TIMEOUT = 45         # secondes pour un test depuis Paramètres
MIN_ARTICLES = 25         # en dessous, on ne réduit plus la liste d'articles

# kind : gemini (SDK google-genai), openai (API /chat/completions), anthropic (SDK anthropic)
PROVIDERS = {
    "gemini": {
        "label": "Google Gemini", "kind": "gemini", "key_env": "GEMINI_API_KEY",
        "budget": 500_000, "max_out": 16384, "timeout": 180,
        "key_url": "https://aistudio.google.com/apikey",
    },
    "openrouter": {
        "label": "OpenRouter (modèles :free)", "kind": "openai", "key_env": "OPENROUTER_API_KEY",
        "base_url": "https://openrouter.ai/api/v1",
        "budget": 200_000, "max_out": 8192, "timeout": 150,
        "key_url": "https://openrouter.ai/keys",
    },
    "groq": {
        "label": "Groq", "kind": "openai", "key_env": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1",
        "budget": 9_000, "max_out": 4000, "timeout": 90,
        "key_url": "https://console.groq.com/keys",
    },
    "nvidia": {
        "label": "NVIDIA NIM (gratuit, 40 requêtes/min)", "kind": "openai", "key_env": "NVIDIA_API_KEY",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "budget": 150_000, "max_out": 8192, "timeout": 150,
        "key_url": "https://build.nvidia.com/settings/api-keys",
    },
    "cohere": {
        "label": "Cohere (essai gratuit, 1000 appels/mois)", "kind": "openai", "key_env": "COHERE_API_KEY",
        "base_url": "https://api.cohere.ai/compatibility/v1",
        "budget": 250_000, "max_out": 8192, "timeout": 150,
        "key_url": "https://dashboard.cohere.com/api-keys",
    },
    "cloudflare": {
        "label": "Cloudflare Workers AI (gratuit, 10 000 neurones/jour)", "kind": "openai",
        "key_env": "CLOUDFLARE_API_TOKEN",
        "base_url_tpl": "https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1",
        "extra_env": ["CLOUDFLARE_ACCOUNT_ID"],
        "budget": 40_000, "max_out": 4096, "timeout": 120,
        "key_url": "https://dash.cloudflare.com/profile/api-tokens",
    },
    "anthropic": {
        "label": "Anthropic Claude (payant)", "kind": "anthropic", "key_env": "ANTHROPIC_API_KEY",
        "budget": 600_000, "max_out": 8192, "timeout": 150,
        "key_url": "https://console.anthropic.com/settings/keys",
    },
    "custom": {
        "label": "Autre service compatible OpenAI", "kind": "openai", "key_env": "CUSTOM_LLM_API_KEY",
        "base_url_env": "CUSTOM_LLM_BASE_URL",
        "budget": 100_000, "max_out": 8192, "timeout": 120,
        "key_url": "",
    },
}

GEMINI_CHAIN = [
    "gemini:gemini-3.8-flash",
    "gemini:gemini-3.6-flash",
    "gemini:gemini-3.5-flash-lite",
    "gemini:gemini-3.1-flash-lite",
    "gemini:gemini-flash-latest",
]
OPENROUTER_CHAIN = [
    "openrouter:google/gemma-4-31b-it:free",
    "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free",
    "openrouter:google/gemma-4-26b-a4b-it:free",
]
GROQ_CHAIN = [
    "groq:openai/gpt-oss-120b",
    "groq:qwen/qwen3.8-27b",
]
NVIDIA_CHAIN = [
    "nvidia:meta/llama-3.3-70b-instruct",
    "nvidia:openai/gpt-oss-120b",
]
COHERE_CHAIN = [
    "cohere:command-a-03-2025",
    "cohere:command-r-plus-08-2024",
]
CLOUDFLARE_CHAIN = [
    "cloudflare:@cf/openai/gpt-oss-120b",
    "cloudflare:@cf/meta/llama-3.3-70b-instruct-fp8-fast",
]
CLAUDE_CHAIN = [
    "anthropic:claude-sonnet-5-5",
    "anthropic:claude-haiku-5-5",
]

PRESETS = [
    {
        "id": "gratuit-max",
        "label": "Gratuit maximal (recommandé)",
        "chain": GEMINI_CHAIN + OPENROUTER_CHAIN + NVIDIA_CHAIN + COHERE_CHAIN + CLOUDFLARE_CHAIN + GROQ_CHAIN,
        "note": "Gemini en premier, puis OpenRouter, NVIDIA, Cohere, Cloudflare et Groq. Seules les entrées dont la clé "
                "est renseignée sont utilisées : plus tu ajoutes de fournisseurs, moins une panne de Gemini te touche. "
                "Cloudflare et Groq reçoivent une version réduite des articles.",
    },
    {
        "id": "gemini",
        "label": "Gemini seul",
        "chain": GEMINI_CHAIN,
        "note": "Uniquement la clé Gemini. Chaque modèle a son propre quota gratuit, donc ils se relaient.",
    },
    {
        "id": "sans-gemini",
        "label": "Sans Gemini (tous les autres)",
        "chain": OPENROUTER_CHAIN + NVIDIA_CHAIN + COHERE_CHAIN + CLOUDFLARE_CHAIN + GROQ_CHAIN,
        "note": "Tout sauf Gemini, si sa clé ou son quota posent problème. OpenRouter gratuit : 50 requêtes par jour au total.",
    },
    {
        "id": "claude-puis-gratuit",
        "label": "Claude (payant) puis gratuit",
        "chain": CLAUDE_CHAIN + GEMINI_CHAIN + OPENROUTER_CHAIN,
        "note": "Nécessite des crédits Anthropic. Sans crédits, l'entrée échoue et la chaîne passe au gratuit.",
    },
]
DEFAULT_CHAIN_TEXT = ",".join(PRESETS[0]["chain"])
DEFAULT_ENV = {"GEMINI_API_VERSION": "v1beta", "ANTHROPIC_MODEL": "claude-sonnet-5-5"}

KIND_LABELS = {
    "missing_model": "modèle introuvable",
    "quota": "quota ou limite de débit atteint",
    "auth": "clé refusée ou accès interdit",
    "transient": "service indisponible ou trop lent",
    "too_large": "requête trop volumineuse",
    "bad_request": "requête refusée",
    "empty": "réponse vide",
    "invalid": "réponse inexploitable",
    "other": "erreur",
}


class LLMError(Exception):
    """Échec d'une entrée de la chaîne, avec une catégorie lisible."""

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail

    def describe(self) -> str:
        label = KIND_LABELS.get(self.kind, "erreur")
        return f"{label} ({self.detail})" if self.detail else label


class LLMChainError(RuntimeError):
    """Aucune entrée de la chaîne n'a produit de résultat valide."""


class Cancelled(RuntimeError):
    """Envoi annulé par l'utilisateur."""


@dataclass(frozen=True)
class Entry:
    provider: str
    model: str
    budget: int | None = None

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"

    @property
    def raw(self) -> str:
        if not self.budget:
            return self.label
        return f"{self.label}@{self.budget // 1000}k" if self.budget % 1000 == 0 else f"{self.label}@{self.budget}"


# --------------------------------------------------------------------------- configuration

_ENTRY_SPLIT = re.compile(r"[\n,;]+")
_BUDGET_RE = re.compile(r"^(?P<head>.+?)@(?P<n>\d+)(?P<u>[kKmM]?)$")


def parse_chain(text: str) -> tuple[list[Entry], list[str]]:
    """Lit une chaîne `fournisseur:modèle[@budget]`. Renvoie les entrées valides et les erreurs de saisie."""
    entries: list[Entry] = []
    errors: list[str] = []
    for part in _ENTRY_SPLIT.split(text or ""):
        part = part.strip()
        if not part or part.startswith("#"):
            continue
        budget = None
        match = _BUDGET_RE.match(part)
        if match:
            part = match.group("head").strip()
            budget = int(match.group("n")) * {"": 1, "k": 1000, "m": 1_000_000}[match.group("u").lower()]
        provider, sep, model = part.partition(":")
        provider, model = provider.strip().lower(), model.strip()
        if not sep or not model:
            errors.append(f"« {part} » : format attendu fournisseur:modèle")
            continue
        if provider not in PROVIDERS:
            errors.append(f"« {part} » : fournisseur inconnu (valides : {', '.join(PROVIDERS)})")
            continue
        entries.append(Entry(provider, model, budget))
    return entries, errors


def effective_chain(getenv=os.getenv) -> tuple[list[Entry], list[str], str]:
    """Chaîne réellement utilisée, avec les fournisseurs « en dernier recours » reculés en fin de liste."""
    entries, errors, source = _base_chain(getenv)
    last = set(getattr(getenv, "shared_last", None) or ())
    if last:
        entries = [e for e in entries if e.provider not in last] + [e for e in entries if e.provider in last]
    return entries, errors, source


def _base_chain(getenv=os.getenv) -> tuple[list[Entry], list[str], str]:
    """Chaîne de base : LLM_CHAIN si renseignée, sinon l'ancien réglage suivi du repli par défaut."""
    raw = (getenv("LLM_CHAIN") or "").strip()
    if raw:
        entries, errors = parse_chain(raw)
        return entries, errors, "chain"
    first: list[Entry] = []
    provider = (getenv("LLM_PROVIDER") or "gemini").strip().lower()
    if provider == "anthropic":
        first.append(Entry("anthropic", (getenv("ANTHROPIC_MODEL") or DEFAULT_ENV["ANTHROPIC_MODEL"]).strip()))
    else:
        model = (getenv("GEMINI_MODEL") or "").strip()
        if model:
            first.append(Entry("gemini", model))
    seen = {e.label for e in first}
    for entry in parse_chain(DEFAULT_CHAIN_TEXT)[0]:
        if entry.label not in seen:
            first.append(entry)
            seen.add(entry.label)
    return first, [], "legacy"


def api_key(provider: str, getenv=os.getenv) -> str:
    return (getenv(PROVIDERS[provider]["key_env"]) or "").strip()


def base_url(provider: str, getenv=os.getenv) -> str:
    cfg = PROVIDERS[provider]
    url = cfg.get("base_url") or ""
    if not url and cfg.get("base_url_tpl"):
        values = {name: (getenv(name) or "").strip() for name in cfg.get("extra_env", [])}
        url = cfg["base_url_tpl"].format(**values) if all(values.values()) else ""
    if not url:
        url = getenv(cfg.get("base_url_env", "")) or "" if cfg.get("base_url_env") else ""
    return url.strip().rstrip("/")


def missing_reason(entry: Entry, getenv=os.getenv) -> str:
    """Texte expliquant pourquoi l'entrée est ignorée, ou chaîne vide si elle est utilisable."""
    cfg = PROVIDERS[entry.provider]
    if not api_key(entry.provider, getenv):
        return f"{cfg['key_env']} absente"
    if cfg["kind"] == "openai" and not base_url(entry.provider, getenv):
        missing = (cfg.get("extra_env") or [cfg.get("base_url_env", "adresse du service")])[0]
        return f"{missing} absente"
    return ""


def has_usable_entry(getenv=os.getenv) -> bool:
    entries, _, _ = effective_chain(getenv)
    return any(not missing_reason(e, getenv) for e in entries)


def mask_secrets(text: str, getenv=os.getenv) -> str:
    text = str(text)
    for cfg in PROVIDERS.values():
        secret = (getenv(cfg["key_env"]) or "").strip()
        if len(secret) >= 8:
            text = text.replace(secret, "***")
    return re.sub(r"(key=)[A-Za-z0-9_\-]{16,}", r"\1***", text)


def _short(text: str, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------- erreurs

def kind_from_status(code: int, text: str = "") -> str:
    low = text.lower()
    if code == 404:
        return "missing_model"
    if code in (429, 402):
        return "quota"
    if code in (401, 403) or (code == 400 and ("api key" in low or "api_key" in low)):
        return "auth"
    if code == 413:
        return "too_large"
    if code in (408, 500, 502, 503, 504, 529):
        return "transient"
    if code == 400:
        return "bad_request"
    return "other"


def classify_exception(exc: Exception, getenv=os.getenv) -> LLMError:
    if isinstance(exc, LLMError):
        return exc
    text = _short(mask_secrets(f"{type(exc).__name__}: {exc}", getenv))
    code = getattr(exc, "code", None)
    if not isinstance(code, int):
        code = getattr(exc, "status_code", None)
    if isinstance(code, int):
        return LLMError(kind_from_status(code, str(exc)), text)
    name = type(exc).__name__.lower()
    low = str(exc).lower()
    if "timeout" in name or "timed out" in low or "connect" in name or "connection" in name:
        return LLMError("transient", text)
    if isinstance(exc, ValueError):
        return LLMError("invalid", text)
    return LLMError("other", text)


# --------------------------------------------------------------------------- JSON

def parse_json_loose(text: str):
    """Extrait un objet JSON d'une réponse de modèle (balises ```json, texte autour, bloc <think>)."""
    t = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    t = re.sub(r"^```(?:json)?\s*", "", t, flags=re.I)
    t = re.sub(r"\s*```$", "", t).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    start, end = t.find("{"), t.rfind("}")
    if start != -1 and end > start:
        return json.loads(t[start:end + 1])
    raise ValueError("aucun JSON dans la réponse")


def shrink_articles(articles: list[dict], budget: int) -> list[dict]:
    """Réduit la liste pour que son JSON tienne dans `budget` caractères.

    1) raccourcit les résumés (300, 160, 80 puis 0 caractère) ; 2) sinon garde les premiers articles de
    chaque média tour à tour, avec un minimum de MIN_ARTICLES articles. Les liens restent intacts.
    """
    def size(items):
        return len(json.dumps(items, ensure_ascii=False))

    if size(articles) <= budget:
        return articles
    reduced = articles
    for cap in (300, 160, 80, 0):
        reduced = [{**a, "summary": (a.get("summary") or "")[:cap]} for a in articles]
        if size(reduced) <= budget:
            return reduced
    queues: dict[str, list[dict]] = {}
    for article in reduced:
        queues.setdefault(article.get("media", ""), []).append(article)
    picked: list[dict] = []
    used = 2
    rank = 0
    while True:
        progressed = False
        for queue in queues.values():
            if rank < len(queue):
                cost = len(json.dumps(queue[rank], ensure_ascii=False)) + 2
                if used + cost > budget and len(picked) >= MIN_ARTICLES:
                    return picked
                picked.append(queue[rank])
                used += cost
                progressed = True
        if not progressed:
            return picked
        rank += 1


# --------------------------------------------------------------------------- appels fournisseurs

def _gemini_client(key: str, getenv, timeout: float):
    from google import genai
    from google.genai import types
    version = (getenv("GEMINI_API_VERSION") or DEFAULT_ENV["GEMINI_API_VERSION"]).strip()
    return genai.Client(api_key=key, http_options=types.HttpOptions(
        api_version=version, timeout=int(timeout * 1000), retry_options=types.HttpRetryOptions(attempts=1)))


def _extract_openai_text(data: dict) -> str:
    error = data.get("error")
    if error:
        code = error.get("code") if isinstance(error, dict) else None
        message = error.get("message") if isinstance(error, dict) else str(error)
        kind = kind_from_status(int(code), str(message)) if str(code).isdigit() else "other"
        raise LLMError(kind, _short(message))
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("empty", "réponse sans contenu")
    content = (choices[0].get("message") or {}).get("content")
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    if not content or not str(content).strip():
        raise LLMError("empty", "réponse vide")
    return str(content)


def _call_entry(entry: Entry, prompt: str, getenv=os.getenv, timeout: float | None = None,
                max_out: int | None = None) -> str:
    """Appelle une entrée et renvoie le texte brut de la réponse. Lève une exception en cas d'échec."""
    cfg = PROVIDERS[entry.provider]
    key = api_key(entry.provider, getenv)
    timeout = timeout or cfg["timeout"]
    max_out = max_out or cfg["max_out"]

    if cfg["kind"] == "gemini":
        from google.genai import types
        client = _gemini_client(key, getenv, timeout)
        response = client.models.generate_content(
            model=entry.model, contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", max_output_tokens=max_out))
        text = response.text or ""
        if not text.strip():
            raise LLMError("empty", "réponse vide")
        return text

    if cfg["kind"] == "anthropic":
        import anthropic
        model = entry.model or getenv("ANTHROPIC_MODEL") or DEFAULT_ENV["ANTHROPIC_MODEL"]
        client = anthropic.Anthropic(api_key=key, timeout=timeout)
        response = client.messages.create(model=model, max_tokens=max_out,
                                          messages=[{"role": "user", "content": prompt}])
        text = "".join(block.text for block in response.content if hasattr(block, "text"))
        if not text.strip():
            raise LLMError("empty", "réponse vide")
        return text

    import requests
    url = base_url(entry.provider, getenv) + "/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               "X-Title": "The Daily Briefing"}
    body = {"model": entry.model, "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3, "max_tokens": max_out, "response_format": {"type": "json_object"}}
    response = requests.post(url, headers=headers, json=body, timeout=timeout)
    if response.status_code == 400 and "response_format" in response.text:
        body.pop("response_format")       # certains modèles n'acceptent pas le mode JSON : on réessaie sans
        response = requests.post(url, headers=headers, json=body, timeout=timeout)
    if response.status_code != 200:
        raise LLMError(kind_from_status(response.status_code, response.text),
                       f"HTTP {response.status_code} {_short(response.text, 160)}")
    try:
        data = response.json()
    except ValueError:
        raise LLMError("invalid", "réponse non JSON du service")
    return _extract_openai_text(data)


# --------------------------------------------------------------------------- chaîne

def _wait(seconds: float, cancel_event=None) -> None:
    if cancel_event is not None:
        if cancel_event.wait(seconds):
            raise Cancelled("Envoi annulé")
    else:
        time.sleep(seconds)


def run_chain(make_prompt, *, validate=None, progress=None, cancel_event=None, getenv=os.getenv,
              entries=None, info=None, total_timeout=None, wait=_wait):
    """Essaie les entrées dans l'ordre et renvoie le premier JSON valide.

    make_prompt(budget_caracteres) -> str : construit le prompt avec des données réduites à ce budget.
    validate(data) : lève ValueError si le JSON ne convient pas (l'entrée suivante est alors essayée).
    info : dict rempli avec 'entry', 'budget', 'tried', 'skipped', 'failures' (pour le suivi et les journaux).
    """
    if entries is None:
        entries, _, _ = effective_chain(getenv)
    info = info if info is not None else {}
    info.update(entry=None, budget=None, tried=[], skipped=[], failures=[])
    usable = []
    for entry in entries:
        reason = missing_reason(entry, getenv)
        if reason:
            info["skipped"].append(f"{entry.label} : ignoré ({reason})")
        else:
            usable.append(entry)
    if not usable:
        raise ValueError("Aucune clé API IA configurée : renseigne GEMINI_API_KEY (ou une autre clé de la "
                         "chaîne) dans Paramètres > Environnement.")
    total_timeout = total_timeout or float(getenv("LLM_TOTAL_TIMEOUT") or 3000)
    started = time.monotonic()

    def report(message):
        if progress:
            progress(message, 39)

    passes = max(1, int(getenv("LLM_PASSES") or PASSES))
    dead = set()            # fournisseurs dont la clé est refusée : inutile d'insister, même aux séries suivantes
    for pass_no in range(1, passes + 1):
        info["failures"] = []
        saturated = False       # au moins un échec passager (surcharge, quota) : une nouvelle série peut réussir
        down = {}               # fournisseur -> nombre d'échecs passagers dans cette série
        for number, entry in enumerate(usable, 1):
            if cancel_event is not None and cancel_event.is_set():
                raise Cancelled("Envoi annulé")
            if time.monotonic() - started > total_timeout:
                info["failures"].append("délai total dépassé, chaîne interrompue")
                saturated = False
                break
            if entry.provider in dead:
                info["failures"].append(f"{entry.label} : ignoré (clé refusée)")
                continue
            if down.get(entry.provider, 0) >= PROVIDER_DOWN_AFTER:
                # Le fournisseur est en panne ou saturé : on passe tout de suite aux autres.
                info["failures"].append(f"{entry.label} : ignoré (fournisseur saturé)")
                saturated = True
                continue
            budget = entry.budget or PROVIDERS[entry.provider]["budget"]
            if entry.label not in info["tried"]:
                info["tried"].append(entry.label)
            feedback = ""
            for attempt in (1, 2):
                report(f"IA : {entry.label} ({number}/{len(usable)})" + (" · nouvel essai" if attempt == 2 else ""))
                try:
                    data = parse_json_loose(_call_entry(entry, make_prompt(budget) + feedback, getenv))
                    if validate:
                        validate(data)
                except Cancelled:
                    raise
                except Exception as exc:
                    error = classify_exception(exc, getenv)
                    logger.warning("LLM %s : %s", entry.label, error.describe())
                    if attempt == 1 and error.kind == "transient" and down.get(entry.provider, 0) == 0:
                        report(f"IA : {entry.label} indisponible ({error.detail}), nouvel essai dans {RETRY_DELAY} s")
                        wait(RETRY_DELAY, cancel_event)
                        continue
                    if attempt == 1 and error.kind in ("invalid", "empty"):
                        # Réponse hors format ou rejetée par le contrôle : on la renvoie au modèle avec la raison.
                        feedback = ("\n\nCORRECTION : ta réponse précédente a été rejetée (" + _short(error.detail, 200) +
                                    "). Renvoie le JSON complet et corrigé, en respectant le format demandé et en "
                                    "n'utilisant que des liens présents dans les données brutes.")
                        report(f"IA : {entry.label} réponse rejetée, demande de correction")
                        continue
                    info["failures"].append(f"{entry.label} : {error.describe()}")
                    report(f"IA : échec de {entry.label} : {error.describe()}")
                    if error.kind == "transient":
                        down[entry.provider] = down.get(entry.provider, 0) + 1
                        saturated = True
                    elif error.kind == "quota":
                        saturated = True
                    elif error.kind == "auth":
                        dead.add(entry.provider)
                    break
                info.update(entry=entry.label, budget=budget)
                return data
        if saturated and pass_no < passes:
            delay = PASS_DELAYS[min(pass_no - 1, len(PASS_DELAYS) - 1)]
            report(f"IA : modèles saturés, nouvelle série dans {delay} s ({pass_no}/{passes})")
            wait(delay, cancel_event)
            continue
        break
    detail = " ; ".join(info["failures"] + info["skipped"])
    raise LLMChainError(f"Aucun modèle n'a fourni de résultat valide. {detail}")


# --------------------------------------------------------------------------- diagnostics pour Paramètres

def chain_overview(getenv=os.getenv) -> dict:
    entries, errors, source = effective_chain(getenv)
    rows = []
    for index, entry in enumerate(entries):
        cfg = PROVIDERS[entry.provider]
        reason = missing_reason(entry, getenv)
        rows.append({"index": index, "label": entry.label, "raw": entry.raw, "provider": entry.provider,
                     "provider_label": cfg["label"], "key_env": cfg["key_env"], "configured": not reason,
                     "reason": reason, "budget": entry.budget or cfg["budget"]})
    return {"entries": rows, "errors": errors, "source": source}


def test_entry(entry: Entry, getenv=os.getenv) -> dict:
    """Petit appel réel pour vérifier clé, modèle et accès. Ne renvoie jamais de secret."""
    reason = missing_reason(entry, getenv)
    if reason:
        return {"label": entry.label, "status": "skipped", "detail": f"ignoré ({reason})", "ms": 0}
    started = time.monotonic()
    try:
        text = _call_entry(entry, 'Réponds uniquement avec ce JSON : {"ok": true}', getenv,
                           timeout=TEST_TIMEOUT, max_out=1024)
        parse_json_loose(text)
        status, detail = "ok", "répond correctement"
    except Exception as exc:
        error = classify_exception(exc, getenv)
        status, detail = "error", error.describe()
    return {"label": entry.label, "status": status, "detail": detail,
            "ms": int((time.monotonic() - started) * 1000)}


def list_models(provider: str, getenv=os.getenv, timeout: float = 20) -> list[str]:
    """Modèles réellement proposés par le service avec la clé enregistrée (pour corriger un nom périmé)."""
    cfg = PROVIDERS[provider]
    key = api_key(provider, getenv)
    if not key:
        raise ValueError(f"{cfg['key_env']} absente")
    if cfg["kind"] == "gemini":
        names = []
        for model in _gemini_client(key, getenv, timeout).models.list():
            actions = getattr(model, "supported_actions", None)
            if actions is not None and "generateContent" not in actions:
                continue
            name = (getattr(model, "name", "") or "").replace("models/", "", 1)
            if name:
                names.append(name)
        return sorted(set(names), reverse=True)
    if cfg["kind"] == "anthropic":
        import anthropic
        return sorted(m.id for m in anthropic.Anthropic(api_key=key, timeout=timeout).models.list())
    import requests
    url = base_url(provider, getenv)
    if not url:
        raise ValueError(f"{cfg.get('base_url_env', 'adresse du service')} absente")
    response = requests.get(url + "/models", headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    if response.status_code != 200:
        raise LLMError(kind_from_status(response.status_code, response.text),
                       f"HTTP {response.status_code} {_short(response.text, 160)}")
    ids = [m.get("id") for m in response.json().get("data", []) if m.get("id")]
    if provider == "openrouter":
        ids = [i for i in ids if i.endswith(":free")]
    else:
        ids = [i for i in ids if not re.search(r"whisper|guard|tts|embed|orpheus|moderation", i, re.I)]
    return sorted(set(ids))
