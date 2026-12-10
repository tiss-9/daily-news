"""Sauvegardes automatiques de The Daily Briefing.

Chaque nuit (BACKUP_TIME, 03:30 par défaut) le serveur :
1. fabrique une archive .tar.gz : base de données (copie cohérente), comptes, clés de chiffrement, historiques
   des campagnes et fichier .env ;
2. la garde sur la VM dans data/backups/auto (BACKUP_KEEP copies, 14 par défaut) ;
3. si BACKUP_EMAIL_TO et BACKUP_PASSPHRASE sont renseignés, l'envoie CHIFFRÉE par mail pour qu'une copie existe
   hors de la VM (si la VM disparaît, les copies locales disparaissent avec elle).

L'archive contient des secrets (.env, clés) : elle n'est jamais envoyée sans chiffrement.

Pour déchiffrer une pièce jointe reçue :
    python -m src.daily_briefing.backup_service decrypt fichier.tar.gz.enc fichier.tar.gz
(la phrase secrète est demandée, ou lue dans la variable d'environnement BACKUP_PASSPHRASE).
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import sys
import tarfile
from datetime import datetime
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from . import auth, source_store as store, storage, user_mail

logger = logging.getLogger("daily_briefing.backup")

BACKUP_DIR = storage.DATA_DIR / "backups" / "auto"
STATUS_FILE = BACKUP_DIR / "status.json"
MAGIC = b"DBBK1"
KDF_ROUNDS = 390_000
MAX_EMAIL_BYTES = 20 * 1024 * 1024          # Gmail refuse au-delà de 25 Mo une fois encodé
DEFAULT_TIME = "03:30"
DEFAULT_KEEP = 14
SKIP_DIRS = {"backups", "logs", "__pycache__"}
SKIP_SUFFIXES = (".db", ".db-wal", ".db-shm", ".db-journal", ".tmp")


def settings(getenv) -> dict:
    time_ = (getenv("BACKUP_TIME", DEFAULT_TIME) or DEFAULT_TIME).strip()
    if len(time_) != 5 or time_[2] != ":" or not (time_[:2] + time_[3:]).isdigit() or not (0 <= int(time_[:2]) < 24 and 0 <= int(time_[3:]) < 60):
        time_ = DEFAULT_TIME
    try:
        keep = max(1, min(120, int(getenv("BACKUP_KEEP", DEFAULT_KEEP) or DEFAULT_KEEP)))
    except ValueError:
        keep = DEFAULT_KEEP
    return {"time": time_, "keep": keep, "email_to": (getenv("BACKUP_EMAIL_TO", "") or "").strip(),
            "passphrase": (getenv("BACKUP_PASSPHRASE", "") or "").strip()}


# ----------------------------------------------------------------------------- archive

def _files_to_save() -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    root = storage.DATA_DIR
    if root.exists():
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root)
            if not path.is_file() or any(part in SKIP_DIRS for part in rel.parts):
                continue
            if path.name.endswith(SKIP_SUFFIXES) or path.name.startswith("sources_before_restore_"):
                continue
            out.append((f"data/{rel.as_posix()}", path))
    env = storage.PROJECT_ROOT / ".env"
    if env.is_file():
        out.append(("dotenv", env))
    return out


def build_archive(now: datetime | None = None) -> bytes:
    """Archive .tar.gz en mémoire. La base passe par l'API de sauvegarde SQLite (copie cohérente)."""
    now = now or datetime.now()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        db = store.get_database_bytes()
        info = tarfile.TarInfo("sources.db")
        info.size, info.mtime, info.mode = len(db), int(now.timestamp()), 0o600
        tar.addfile(info, io.BytesIO(db))
        for name, path in _files_to_save():
            try:
                data = path.read_bytes()
            except OSError:
                continue
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), int(path.stat().st_mtime), 0o600
            tar.addfile(info, io.BytesIO(data))
        manifest = json.dumps({"created": now.isoformat(timespec="seconds"), "version": 1}).encode()
        info = tarfile.TarInfo("MANIFEST.json")
        info.size, info.mtime = len(manifest), int(now.timestamp())
        tar.addfile(info, io.BytesIO(manifest))
    return buf.getvalue()


# ----------------------------------------------------------------------------- chiffrement

def _key(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=KDF_ROUNDS)
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def encrypt(data: bytes, passphrase: str) -> bytes:
    from cryptography.fernet import Fernet
    if not passphrase:
        raise ValueError("Phrase secrète vide.")
    salt = os.urandom(16)
    return MAGIC + salt + Fernet(_key(passphrase, salt)).encrypt(data)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.fernet import Fernet, InvalidToken
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 17:
        raise ValueError("Ce fichier n'est pas une sauvegarde chiffrée de The Daily Briefing.")
    salt = blob[len(MAGIC):len(MAGIC) + 16]
    try:
        return Fernet(_key(passphrase, salt)).decrypt(blob[len(MAGIC) + 16:])
    except InvalidToken:
        raise ValueError("Phrase secrète incorrecte ou fichier abîmé.") from None


# ----------------------------------------------------------------------------- stockage local

def write_local(archive: bytes, keep: int, now: datetime | None = None) -> Path:
    now = now or datetime.now()
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    path = BACKUP_DIR / f"daily_briefing_{now:%Y%m%d_%H%M%S}.tar.gz"
    auth._write_private(path, archive)
    copies = sorted(BACKUP_DIR.glob("daily_briefing_*.tar.gz"))
    for old in copies[:-keep]:
        try:
            old.unlink()
        except OSError:
            logger.warning("Ancienne sauvegarde non supprimée : %s", old)
    return path


def _mail_creds() -> dict:
    try:
        return user_mail.credentials_for_campaign(None)
    except ValueError:
        return user_mail.credentials_for_user(auth.first_admin())


def email_backup(blob: bytes, to: str, name: str, size_clear: int) -> None:
    if len(blob) > MAX_EMAIL_BYTES:
        raise ValueError(f"Sauvegarde trop grosse pour un mail ({len(blob) // 1024 // 1024} Mo, limite 20 Mo).")
    creds = _mail_creds()
    msg = MIMEMultipart()
    msg["Subject"], msg["From"], msg["To"] = f"The Daily Briefing : sauvegarde du {datetime.now():%d/%m/%Y}", creds["sender"], to
    msg.attach(MIMEText("Sauvegarde automatique chiffrée de The Daily Briefing (base, comptes, clés, historiques).\n\n"
                        "Pour la lire : python -m src.daily_briefing.backup_service decrypt fichier.enc sortie.tar.gz\n"
                        "La phrase secrète est celle du réglage BACKUP_PASSPHRASE. Sans elle, le fichier est illisible.\n", "plain", "utf-8"))
    part = MIMEApplication(blob, Name=name)
    part["Content-Disposition"] = f'attachment; filename="{name}"'
    msg.attach(part)
    with user_mail.open_smtp(creds, timeout=90) as server:
        server.sendmail(creds["sender"], [to], msg.as_string())


# ----------------------------------------------------------------------------- statut

def read_status() -> dict:
    try:
        return json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_status(status: dict) -> None:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_FILE.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")


def done_today(now: datetime | None = None) -> bool:
    now = now or datetime.now()
    status = read_status()
    return bool(status.get("local_ok")) and str(status.get("at", ""))[:10] == now.date().isoformat()


def run_backup(getenv) -> dict:
    """Sauvegarde complète. Ne lève pas d'exception : le résultat dit ce qui a marché."""
    cfg = settings(getenv)
    now = datetime.now()
    status = {"at": now.isoformat(timespec="seconds"), "local_ok": False, "emailed": False, "message": ""}
    try:
        archive = build_archive(now)
        path = write_local(archive, cfg["keep"], now)
        status.update(local_ok=True, file=path.name, size=len(archive))
        parts = [f"Copie locale : {path.name} ({len(archive) // 1024} Ko)."]
    except Exception as exc:
        logger.exception("Sauvegarde locale impossible")
        status["message"] = f"Échec de la sauvegarde locale : {exc}"
        _write_status(status)
        return status
    if cfg["email_to"] and cfg["passphrase"]:
        try:
            blob = encrypt(archive, cfg["passphrase"])
            email_backup(blob, cfg["email_to"], f"daily_briefing_{now:%Y%m%d}.tar.gz.enc", len(archive))
            status["emailed"] = True
            parts.append(f"Copie chiffrée envoyée à {cfg['email_to']}.")
        except Exception as exc:
            logger.exception("Envoi de la sauvegarde par mail impossible")
            parts.append(f"Envoi par mail échoué : {exc}")
    elif cfg["email_to"] or cfg["passphrase"]:
        parts.append("Envoi par mail désactivé : renseigne BACKUP_EMAIL_TO ET BACKUP_PASSPHRASE.")
    else:
        parts.append("Pas d'envoi hors VM : renseigne BACKUP_EMAIL_TO et BACKUP_PASSPHRASE dans Paramètres.")
    status["message"] = " ".join(parts)
    _write_status(status)
    return status


def _cli(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "decrypt":
        import getpass
        phrase = os.getenv("BACKUP_PASSPHRASE") or getpass.getpass("Phrase secrète : ")
        try:
            data = decrypt(Path(argv[2]).read_bytes(), phrase)
        except ValueError as exc:
            print(exc)
            return 1
        Path(argv[3]).write_bytes(data)
        print(f"Archive déchiffrée : {argv[3]}")
        return 0
    print("Usage : python -m src.daily_briefing.backup_service decrypt <fichier.enc> <sortie.tar.gz>")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
