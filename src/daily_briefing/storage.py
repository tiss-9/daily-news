"""Local data paths and non-destructive migration of older installations."""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
from contextlib import closing
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.getenv("DAILY_BRIEFING_DATA_DIR") or PROJECT_ROOT / "data").expanduser().resolve()
DATABASE_PATH = Path(os.getenv("DAILY_BRIEFING_DB") or DATA_DIR / "sources.db").expanduser().resolve()
LEGACY_DATABASE = PROJECT_ROOT / "sources.db"
LEGACY_ACTIVITY_LOG = PROJECT_ROOT / "email_activity.log"
LEGACY_ARTWORK_DIR = PROJECT_ROOT / "artwork_history"
logger = logging.getLogger("daily_briefing.storage")


@contextmanager
def _migration_lock(target: Path) -> Iterator[None]:
    """Serialize first-copy migrations between concurrent local server starts."""
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.with_name("." + target.name + ".migration.lock")
    deadline = time.monotonic() + 15
    fd = None
    while fd is None:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, str(os.getpid()).encode("ascii"))
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 600:
                    try:
                        pid = int(lock.read_text(encoding="ascii").strip())
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        lock.unlink(missing_ok=True)
                        continue
                    except (ValueError, OSError):
                        pass
            except FileNotFoundError:
                continue
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Une migration est déjà en cours : {target.name}")
            time.sleep(0.1)
    try:
        yield
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)


def _temporary_file(parent: Path, suffix: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".daily-briefing-", suffix=suffix, dir=parent)
    os.close(fd)
    return Path(name)


def prepare_database() -> Path:
    """Copy the old SQLite database once; never delete or overwrite either copy."""
    target = DATABASE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    # An explicit database override is authoritative: do not copy another DB to it.
    if os.getenv("DAILY_BRIEFING_DB") or target.exists() or not LEGACY_DATABASE.is_file():
        return target
    with _migration_lock(target):
        if target.exists():
            return target
        temp = _temporary_file(target.parent, ".db")
        try:
            # closing() ferme réellement les connexions : `with sqlite3.connect()` ne fait que valider, et sous Windows
            # un fichier SQLite resté ouvert ne peut pas être remplacé par os.replace.
            with closing(sqlite3.connect(LEGACY_DATABASE, timeout=15)) as source, closing(sqlite3.connect(temp)) as destination:
                source.backup(destination)
                result = destination.execute("PRAGMA integrity_check").fetchone()[0]
                tables = {row[0] for row in destination.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if result != "ok" or not {"media", "links"}.issubset(tables):
                    raise RuntimeError("La base existante est invalide ; aucune copie active n’a été créée.")
            os.replace(temp, target)
            logger.info("Base copiée dans %s ; la base d’origine est conservée.", target)
        finally:
            temp.unlink(missing_ok=True)
    return target


def activity_log_path() -> Path:
    """Use the new journal, copying the old journal once if needed."""
    target = DATA_DIR / "logs" / "email_activity.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() or not LEGACY_ACTIVITY_LOG.is_file():
        return target
    with _migration_lock(target):
        if target.exists():
            return target
        temp = _temporary_file(target.parent, ".log")
        try:
            shutil.copyfile(LEGACY_ACTIVITY_LOG, temp)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    return target


def campaign_directory(campaign_id: int) -> Path:
    campaign_id = int(campaign_id)
    if campaign_id <= 0:
        raise ValueError("Identifiant de campagne invalide")
    path = DATA_DIR / "campaigns" / f"campaign_{campaign_id}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _atomic_json(path: Path, data: object) -> None:
    temp = _temporary_file(path.parent, ".json")
    try:
        with temp.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def campaign_artwork_path(campaign_id: int) -> Path:
    """Copy existing per-campaign artwork history without deleting the original."""
    target = campaign_directory(campaign_id) / "artwork_history.json"
    legacy = LEGACY_ARTWORK_DIR / f"campaign_{int(campaign_id)}.json"
    if target.exists():
        return target
    with _migration_lock(target):
        if target.exists():
            return target
        if legacy.is_file():
            temp = _temporary_file(target.parent, ".json")
            try:
                shutil.copyfile(legacy, temp)
                # Reject corrupt JSON rather than silently discarding past artwork.
                parsed = json.loads(temp.read_text(encoding="utf-8"))
                if not isinstance(parsed, list):
                    raise ValueError("Historique des œuvres invalide : une liste JSON est attendue.")
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
        else:
            _atomic_json(target, [])
    return target


def migrate_legacy_campaign_histories() -> None:
    """Preserve histories even if the associated campaign was deleted."""
    if not LEGACY_ARTWORK_DIR.is_dir():
        return
    for legacy in LEGACY_ARTWORK_DIR.glob("campaign_*.json"):
        identifier = legacy.stem.removeprefix("campaign_")
        if not identifier.isdigit() or int(identifier) <= 0:
            logger.warning("Historique non reconnu conservé à son emplacement : %s", legacy)
            continue
        try:
            campaign_artwork_path(int(identifier))
        except (OSError, ValueError):
            logger.exception("Impossible de migrer l’historique de la campagne %s", identifier)


def sync_campaign_folder(campaign: dict, *, deleted: bool = False) -> Path:
    """SQLite remains authoritative; metadata.json is a readable local snapshot."""
    campaign_id = int(campaign["id"])
    directory = campaign_directory(campaign_id)
    campaign_artwork_path(campaign_id)
    recipients = [part for part in str(campaign.get("recipients") or "").split(",") if part.strip()]
    keys = (
        "id", "name", "subtitle", "edition", "template_id", "frequency", "send_time", "weekdays", "enabled",
        "media_ids", "link_ids", "group_selection", "created_at", "updated_at", "last_run", "last_status", "sent_count",
    )
    metadata = {key: campaign.get(key) for key in keys}
    metadata.update(
        schema_version=1,
        recipient_count=len(recipients),
        deleted=deleted,
        snapshot_at=datetime.now(timezone.utc).isoformat(),
    )
    _atomic_json(directory / "metadata.json", metadata)
    return directory
