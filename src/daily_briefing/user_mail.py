"""Adresse d'envoi propre à chaque utilisateur.

Chaque compte peut enregistrer son adresse mail et un mot de passe d'application (Gmail, Outlook...).
- Les newsletters de ses campagnes partent de SON adresse, pas de celle de l'administrateur.
- Les alertes d'échec lui arrivent sur cette même adresse.
- Le mot de passe est chiffré (Fernet) dans data/users.json avec une clé stockée à part dans data/.mail_key
  (droits 0600). Cela protège contre une fuite de la sauvegarde ou du fichier users.json seul, pas contre
  quelqu'un qui contrôle déjà la machine.
- Un administrateur sans adresse enregistrée garde l'ancien comportement (EMAIL_SENDER / EMAIL_PASSWORD du .env).
  Un utilisateur normal sans adresse ne peut pas envoyer : il doit d'abord renseigner la sienne.
"""
from __future__ import annotations

import base64
import logging
import os
import re
import smtplib
import ssl
from email.mime.text import MIMEText

from . import auth, google_login, storage

logger = logging.getLogger("daily_briefing.mail")

KEY_FILE = storage.DATA_DIR / ".mail_key"
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]{2,}$")
DEFAULT_HOST = "smtp.gmail.com"
DEFAULT_PORT = 587
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
MISSING_MAIL = ("Aucune adresse d'envoi : ouvre « Mon compte » et clique sur « Envoyer avec mon compte Google » "
                "(ou renseigne une adresse avec son mot de passe d'application).")


def _fernet():
    from cryptography.fernet import Fernet
    try:
        key = KEY_FILE.read_bytes()
    except OSError:
        key = Fernet.generate_key()
        auth._write_private(KEY_FILE, key)
    return Fernet(key)


def _encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode("utf-8")).decode("ascii")


def _decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode("ascii")).decode("utf-8")


def clean_address(address: str) -> str:
    address = (address or "").strip()
    if not EMAIL_RE.match(address):
        raise ValueError("Adresse mail invalide.")
    return address


def _record(user: str) -> dict | None:
    rec = auth.load_users().get((user or "").strip().lower(), {}).get("mail")
    return rec if isinstance(rec, dict) and rec.get("address") and rec.get("token") else None


def public_mail(user: str) -> dict:
    """Ce que l'interface peut afficher : jamais le mot de passe."""
    rec = _record(user)
    if not rec:
        return {"configured": False, "mode": "", "address": "", "host": DEFAULT_HOST, "port": DEFAULT_PORT}
    return {"configured": True, "mode": "gmail" if rec.get("mode") == "gmail" else "smtp", "address": rec["address"],
            "host": rec.get("host") or DEFAULT_HOST, "port": int(rec.get("port") or DEFAULT_PORT)}


def set_gmail(user: str, address: str, refresh_token: str) -> None:
    """Enregistre l'autorisation d'envoi Google (jeton de renouvellement chiffré). Remplace l'ancien réglage."""
    users = auth.load_users()
    if user not in users:
        raise ValueError("Compte introuvable.")
    users[user]["mail"] = {"mode": "gmail", "address": clean_address(address), "token": _encrypt(refresh_token)}
    auth._save_users(users)


def has_gmail(user: str) -> bool:
    rec = _record(user)
    return bool(rec and rec.get("mode") == "gmail")


def set_mail(user: str, address: str, password: str = "", host: str = "", port=None) -> None:
    users = auth.load_users()
    if user not in users:
        raise ValueError("Compte introuvable.")
    address = clean_address(address)
    password = re.sub(r"\s+", "", password or "")      # Gmail affiche le mot de passe d'application par blocs de 4
    previous = _record(user)
    if previous and previous.get("mode") == "gmail":
        previous = None      # un jeton Google ne peut pas servir de mot de passe SMTP
    if not password and not previous:
        raise ValueError("Mot de passe d'application obligatoire.")
    host = (host or "").strip() or DEFAULT_HOST
    try:
        port = int(port or DEFAULT_PORT)
    except (TypeError, ValueError):
        raise ValueError("Port invalide.")
    if not 1 <= port <= 65535 or not re.match(r"^[A-Za-z0-9.-]+$", host):
        raise ValueError("Serveur SMTP invalide.")
    token = _encrypt(password) if password else previous["token"]
    users[user]["mail"] = {"address": address, "host": host, "port": port, "token": token}
    auth._save_users(users)


def clear_mail(user: str) -> None:
    users = auth.load_users()
    if user in users and "mail" in users[user]:
        users[user].pop("mail")
        auth._save_users(users)


def _tls_mode(port: int) -> tuple[bool, bool]:
    """(ssl, starttls) selon le port : 465 = SSL direct, sinon STARTTLS."""
    return (True, False) if port == 465 else (False, True)


def _creds_from_record(rec: dict, source: str) -> dict:
    if rec.get("mode") == "gmail":
        return {"mode": "gmail", "sender": rec["address"], "refresh_token": _decrypt(rec["token"]), "source": source}
    port = int(rec.get("port") or DEFAULT_PORT)
    use_ssl, use_tls = _tls_mode(port)
    return {"sender": rec["address"], "password": _decrypt(rec["token"]), "host": rec.get("host") or DEFAULT_HOST,
            "port": port, "ssl": use_ssl, "tls": use_tls, "source": source}


def credentials_for_campaign(campaign_id) -> dict:
    """Identifiants SMTP à utiliser pour une campagne. Lève ValueError si aucun n'est disponible."""
    users = auth.load_users()
    owner = auth.owner_of(int(campaign_id)) if campaign_id is not None else None
    rec = _record(owner) if owner else None
    if rec:
        return _creds_from_record(rec, f"compte {owner}")
    if owner and not users.get(owner, {}).get("admin"):
        raise ValueError(MISSING_MAIL)
    sender = os.getenv("EMAIL_SENDER", "").strip()
    password = os.getenv("EMAIL_PASSWORD", "").strip()
    if not sender or not password:
        raise ValueError("EMAIL_SENDER ou EMAIL_PASSWORD manquant. Renseigne ton adresse dans « Mon compte » "
                         "ou dans Paramètres.")
    host = os.getenv("SMTP_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    port = int(os.getenv("SMTP_PORT", "587") or "587")
    use_ssl = os.getenv("SMTP_USE_SSL", "false").lower() == "true"
    use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true" or (port == 587 and not use_ssl)
    return {"sender": sender, "password": password, "host": host, "port": port, "ssl": use_ssl, "tls": use_tls,
            "source": "paramètres du serveur"}


def credentials_for_user(user: str) -> dict:
    rec = _record(user)
    if not rec:
        raise ValueError(MISSING_MAIL)
    return _creds_from_record(rec, f"compte {user}")


class GmailSender:
    """Envoi par l'API Gmail avec le jeton de l'utilisateur. Même interface que smtplib pour le code appelant."""

    def __init__(self, creds: dict, timeout: int = 30):
        self.sender = creds["sender"]
        self.timeout = timeout
        self._refresh = creds["refresh_token"]
        self._access = ""

    def __enter__(self):
        self._access = google_login.refresh_access_token(self._refresh)
        return self

    def __exit__(self, *exc):
        return False

    def sendmail(self, from_addr, to_addrs, message):
        import requests
        raw = message if isinstance(message, bytes) else str(message).encode("utf-8")
        payload = {"raw": base64.urlsafe_b64encode(raw).decode("ascii")}
        resp = requests.post(GMAIL_SEND_URL, json=payload, headers={"Authorization": f"Bearer {self._access}"},
                             timeout=self.timeout)
        if resp.status_code == 401:
            raise google_login.GoogleAuthRevoked("Autorisation Google retirée ou expirée : reconnecte-toi avec Google dans « Mon compte ».")
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("error", {}).get("message", "")
            except ValueError:
                detail = ""
            raise RuntimeError(f"Gmail a refusé l'envoi (HTTP {resp.status_code}) : {detail or resp.text[:200]}")
        return {}


def open_smtp(creds: dict, timeout: int = 30):
    """Connexion d'envoi authentifiée (à utiliser avec `with`) : API Gmail ou SMTP selon le compte."""
    if creds.get("mode") == "gmail":
        return GmailSender(creds, timeout)
    if creds["ssl"] and creds["tls"]:
        raise ValueError("SSL et STARTTLS activés simultanément.")
    if not creds["ssl"] and not creds["tls"]:
        raise ValueError("SMTP non chiffré refusé.")
    cls = smtplib.SMTP_SSL if creds["ssl"] else smtplib.SMTP
    server = cls(creds["host"], creds["port"], timeout=timeout)
    try:
        if creds["tls"] and not creds["ssl"]:
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
        server.login(creds["sender"], creds["password"])
    except Exception:
        server.close()
        raise
    return server


def _send_self(creds: dict, subject: str, body: str) -> None:
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"], msg["From"], msg["To"] = subject, creds["sender"], creds["sender"]
    with open_smtp(creds) as server:
        server.sendmail(creds["sender"], [creds["sender"]], msg.as_string())


def send_test(user: str) -> str:
    """Envoie un mail de test à l'utilisateur lui-même. Renvoie un message lisible, ou lève une exception."""
    creds = credentials_for_user(user)
    _send_self(creds, "The Daily Briefing : test d'envoi",
               "Ton adresse d'envoi fonctionne. Les newsletters de tes campagnes partiront de cette adresse, "
               "et les alertes d'échec arriveront ici.")
    return f"Mail de test envoyé à {creds['sender']}."


def send_alert(campaign_id, campaign_name: str, error: str) -> bool:
    """Prévient le propriétaire de la campagne qu'un envoi a échoué. Ne lève jamais d'exception."""
    try:
        owner = auth.owner_of(int(campaign_id))
        rec = _record(owner) if owner else None
        if not rec:
            return False
        creds = credentials_for_user(owner)
        text = (error or "").strip()
        if len(text) > 1500:
            text = text[:1500] + "…"
        body = (f"L'envoi de « {campaign_name} » a échoué.\n\n"
                "Rien n'a été envoyé aux destinataires. Détails complets : tableau de bord, bouton Configurer de la "
                f"campagne, section logs.\n\nErreur :\n{text}\n")
        _send_self(creds, f"The Daily Briefing : échec de « {campaign_name} »", body)
        return True
    except Exception:
        logger.exception("Alerte d'échec impossible à envoyer")
        return False
