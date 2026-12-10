"""Connexion avec Google (OpenID Connect, flux « code » avec PKCE).

Ce module ne fait QUE l'identification (adresse mail vérifiée par Google). Il ne donne accès à aucune donnée
Google de l'utilisateur et ne fournit aucune clé Gemini : permissions demandées = openid + email.

Réglages (Paramètres > Environnement, ou .env) :
    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET   identifiants « client OAuth » créés dans Google Cloud
    GOOGLE_REDIRECT_URI                      optionnel : sinon https://<hôte>/login/google/callback
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from urllib.parse import urlencode

from . import storage

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SCOPE_SEND = "https://www.googleapis.com/auth/gmail.send"
SCOPES = f"openid email {SCOPE_SEND}"
STATE_TTL = 600
OAUTH_COOKIE = "db_oauth"


def _env_file() -> dict:
    try:
        from dotenv import dotenv_values
        return dict(dotenv_values(storage.PROJECT_ROOT / ".env"))
    except Exception:
        return {}


def _setting(name: str) -> str:
    # Le fichier .env passe avant l'environnement du processus : un réglage modifié dans Paramètres s'applique sans redémarrage.
    return str(_env_file().get(name) or os.getenv(name) or "").strip()


def config() -> tuple[str, str]:
    return _setting("GOOGLE_CLIENT_ID"), _setting("GOOGLE_CLIENT_SECRET")


def enabled() -> bool:
    cid, secret = config()
    return bool(cid and secret)


def public_config() -> dict:
    """Etat pour l'admin : l'ID client est affiche, le secret jamais."""
    cid, secret = config()
    return {"client_id": cid, "secret_configured": bool(secret), "enabled": bool(cid and secret)}


def save_config(client_id: str, client_secret: str) -> None:
    """Ecrit GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET dans le .env (secret vide = on garde l'ancien)."""
    client_id = (client_id or "").strip()
    client_secret = (client_secret or "").strip()
    if not client_id or any(c.isspace() for c in client_id) or "=" in client_id:
        raise ValueError("Identifiant client invalide.")
    if client_id.count(".") < 1 or not client_id.endswith(".apps.googleusercontent.com"):
        raise ValueError("L'identifiant client doit se terminer par .apps.googleusercontent.com.")
    if client_secret and (any(c.isspace() for c in client_secret) or "=" in client_secret or len(client_secret) < 8):
        raise ValueError("Secret client invalide (pas d'espace, 8 caracteres minimum).")
    if not client_secret and not _setting("GOOGLE_CLIENT_SECRET"):
        raise ValueError("Saisis aussi le secret client.")
    updates = {"GOOGLE_CLIENT_ID": client_id}
    if client_secret:
        updates["GOOGLE_CLIENT_SECRET"] = client_secret
    path = storage.PROJECT_ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    done = set()
    out = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in updates:
            if key not in done:
                out.append(f"{key}={updates[key]}")
                done.add(key)
            continue
        out.append(line)
    for key, value in updates.items():
        if key not in done:
            out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def redirect_uri(headers: dict, https: bool) -> str:
    fixed = _setting("GOOGLE_REDIRECT_URI")
    if fixed:
        return fixed
    host = headers.get("x-forwarded-host") or headers.get("host") or "localhost"
    return f"{'https' if https else 'http'}://{host.split(',')[0].strip()}/login/google/callback"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _nonce(verifier: str) -> str:
    return hashlib.sha256(verifier.encode()).hexdigest()[:24]


def new_flow(sign, mode: str, user: str, redirect: str, force: bool = False) -> tuple[str, str]:
    """Renvoie (url Google, verifier à placer dans un cookie). force=True redemande le consentement (pour obtenir un jeton d'envoi)."""
    cid, _ = config()
    verifier = secrets.token_urlsafe(48)
    payload = _b64(json.dumps({"n": _nonce(verifier), "m": mode, "u": user or "", "f": 1 if force else 0, "e": int(time.time()) + STATE_TTL}).encode())
    state = f"{payload}.{sign(payload)}"
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    query = urlencode({"client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
                       "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
                       "prompt": "select_account consent" if force else "select_account", "access_type": "offline"})
    return f"{AUTH_URL}?{query}", verifier


def check_state(sign, state: str, verifier: str) -> dict | None:
    """Valide la signature, l'expiration et le lien avec le cookie. Renvoie {'m': mode, 'u': user} ou None."""
    import hmac
    if not state or not verifier or "." not in state:
        return None
    payload, _, signature = state.partition(".")
    if not hmac.compare_digest(signature, sign(payload)):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return None
    if data.get("e", 0) < time.time() or not hmac.compare_digest(str(data.get("n", "")), _nonce(verifier)):
        return None
    return data


def exchange_full(code: str, verifier: str, redirect: str) -> dict:
    """Échange le code. Renvoie {email, verified, refresh_token, can_send}. Lève une exception en cas d'échec."""
    import requests
    cid, secret = config()
    token = requests.post(TOKEN_URL, data={"code": code, "client_id": cid, "client_secret": secret, "redirect_uri": redirect,
                                           "grant_type": "authorization_code", "code_verifier": verifier}, timeout=15)
    token.raise_for_status()
    body = token.json()
    access = body.get("access_token")
    if not access:
        raise ValueError("jeton Google absent")
    info = requests.get(USERINFO_URL, headers={"Authorization": f"Bearer {access}"}, timeout=15)
    info.raise_for_status()
    data = info.json()
    return {"email": str(data.get("email", "")).strip().lower(), "verified": bool(data.get("email_verified")),
            "refresh_token": str(body.get("refresh_token") or ""),
            "can_send": SCOPE_SEND in str(body.get("scope", "")).split()}


def exchange(code: str, verifier: str, redirect: str) -> tuple[str, bool]:
    """Compatibilité : seulement (adresse, vérifiée)."""
    r = exchange_full(code, verifier, redirect)
    return r["email"], r["verified"]


def refresh_access_token(refresh_token: str) -> str:
    """Jeton d'accès court à partir du jeton de renouvellement. Lève GoogleAuthRevoked si l'autorisation a été retirée."""
    import requests
    cid, secret = config()
    resp = requests.post(TOKEN_URL, data={"client_id": cid, "client_secret": secret, "refresh_token": refresh_token,
                                          "grant_type": "refresh_token"}, timeout=20)
    if resp.status_code in (400, 401):
        try:
            err = resp.json().get("error", "")
        except ValueError:
            err = ""
        if err in ("invalid_grant", "invalid_client", "unauthorized_client"):
            raise GoogleAuthRevoked("Autorisation Google retirée ou expirée : reconnecte-toi avec Google dans « Mon compte ».")
    resp.raise_for_status()
    access = resp.json().get("access_token")
    if not access:
        raise GoogleAuthRevoked("Jeton Google absent : reconnecte-toi avec Google dans « Mon compte ».")
    return access


class GoogleAuthRevoked(Exception):
    pass
