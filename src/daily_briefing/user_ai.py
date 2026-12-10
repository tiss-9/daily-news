"""Clés IA propres à chaque utilisateur.

Chaque personne peut enregistrer sa propre clé Gemini (gratuite, créée sur aistudio.google.com/apikey) et, si
elle veut, des clés d'autres fournisseurs gratuits. Ses campagnes utilisent alors SON quota, pas celui du serveur.

- Une clé personnelle passe toujours avant la clé partagée du serveur.
- Si `use_shared` est vrai (réglage par défaut), les clés partagées du serveur complètent ce que la personne n'a pas
  renseigné (en secours). Si faux, seules ses propres clés sont utilisées.
- Les clés sont chiffrées dans data/users.json comme le mot de passe d'application (voir user_mail.py).
"""
from __future__ import annotations

import os
import re

from . import auth, llm_service, user_mail

USER_KEYS = ["GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "COHERE_API_KEY"]
KEY_RE = re.compile(r"^[A-Za-z0-9_\-.:~+/=]{8,400}$")
NO_KEY = ("Aucune clé IA disponible : ouvre « Mon compte » et ajoute ta clé Gemini "
          "(gratuite, 30 secondes sur aistudio.google.com/apikey).")


def _provider_of(env_name: str) -> str:
    return next(k for k, v in llm_service.PROVIDERS.items() if v["key_env"] == env_name)


def _record(user: str) -> dict:
    rec = auth.load_users().get((user or "").strip().lower(), {}).get("ai")
    return rec if isinstance(rec, dict) else {}


def _shared_value(name: str, default=None):
    """Clé partagée par l'admin : sa clé personnelle (Mon compte) d'abord, sinon celle des réglages serveur."""
    try:
        admin = auth.first_admin()
        token = ((_record(admin).get("keys") or {}).get(name)) if admin else None
        if token:
            value = user_mail._decrypt(token)
            if value:
                return value
    except Exception:
        pass                              # clé de chiffrement changée : repli sur les réglages serveur
    return os.getenv(name, default)


def public_ai(user: str) -> dict:
    """Ce que l'interface peut afficher : jamais les clés elles-mêmes."""
    rec = _record(user)
    keys = rec.get("keys") or {}
    rows = {}
    for name in USER_KEYS:
        provider = llm_service.PROVIDERS[_provider_of(name)]
        rows[name] = {"label": provider["label"], "configured": bool(keys.get(name)), "key_url": provider["key_url"]}
    return {"use_shared": bool(rec.get("use_shared", True)), "keys": rows,
            "shared_available": {n: bool((_shared_value(n) or "").strip()) for n in USER_KEYS}}


def set_ai(user: str, keys: dict | None = None, clear: list | None = None, use_shared: bool | None = None) -> None:
    users = auth.load_users()
    if user not in users:
        raise ValueError("Compte introuvable.")
    rec = dict(users[user].get("ai") or {})
    stored = dict(rec.get("keys") or {})
    for name, value in (keys or {}).items():
        if name not in USER_KEYS:
            raise ValueError("Fournisseur inconnu.")
        value = re.sub(r"\s+", "", str(value or ""))
        if not value:
            continue                      # champ vide : on conserve la clé déjà enregistrée
        if not KEY_RE.match(value):
            raise ValueError(f"Clé invalide pour {llm_service.PROVIDERS[_provider_of(name)]['label']}.")
        stored[name] = user_mail._encrypt(value)
    for name in clear or []:
        stored.pop(name, None)
    rec["keys"] = stored
    if use_shared is not None:
        rec["use_shared"] = bool(use_shared)
    rec.setdefault("use_shared", True)
    users[user]["ai"] = rec
    auth._save_users(users)


def getenv_for_user(user: str | None):
    """Équivalent de os.getenv où les clés IA de l'utilisateur prennent le pas sur celles du serveur."""
    if not user:
        return os.getenv
    rec = _record(user)
    keys = rec.get("keys") or {}
    use_shared = bool(rec.get("use_shared", True))

    def getenv(name, default=None):
        if name in USER_KEYS:
            token = keys.get(name)
            if token:
                try:
                    return user_mail._decrypt(token)
                except Exception:
                    pass                  # clé de chiffrement changée : on retombe sur le partage
            return _shared_value(name, default) if use_shared else default
        return os.getenv(name, default)

    # Invité sans clé Gemini perso : les fournisseurs de repli passent d'abord, la clé Gemini de l'admin en dernier.
    admin = bool((auth.load_users().get(user.strip().lower()) or {}).get("admin"))
    if use_shared and not keys.get("GEMINI_API_KEY") and not admin:
        getenv.shared_last = {"gemini"}
    return getenv


def getenv_for_campaign(campaign_id):
    owner = auth.owner_of(int(campaign_id)) if campaign_id is not None else None
    return getenv_for_user(owner)


def test_provider(user: str, provider: str) -> dict:
    """Appels réels avec les clés de l'utilisateur (propres ou partagées).

    Chaque modèle d'un fournisseur a son propre quota gratuit (certains sont à 0). On essaie donc les modèles de la
    chaîne un par un et le test est réussi dès que l'un répond : c'est aussi ce que fera l'envoi d'une newsletter.
    """
    getenv = getenv_for_user(user)
    entries, _, _ = llm_service.effective_chain(getenv)
    candidates = [e for e in entries if e.provider == provider and not llm_service.missing_reason(e, getenv)][:6]
    if not candidates:
        defaults = {"gemini": "gemini-3.5-flash-lite", "openrouter": "google/gemma-4-31b-it:free", "groq": "openai/gpt-oss-120b",
                    "nvidia": "meta/llama-3.3-70b-instruct", "cohere": "command-a-03-2025"}
        candidates = [llm_service.Entry(provider, defaults.get(provider, "default"))]
    failed = []
    last = {}
    for entry in candidates:
        last = llm_service.test_entry(entry, getenv)
        if last.get("status") == "ok":
            detail = f"{entry.model} répond : ta clé fonctionne."
            if failed:
                detail += " Modèles indisponibles pour l'instant (quota gratuit ou surcharge) : " + ", ".join(failed) + ". Les newsletters passeront automatiquement par un modèle qui répond."
            return {**last, "detail": detail}
        failed.append(entry.model)
    return {**last, "detail": f"Aucun modèle n'a répondu ({', '.join(failed)}). Dernière erreur : {last.get('detail', '')}"}
