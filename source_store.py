"""SQLite source store shared by the dashboard and Daily Briefing pipeline."""
from __future__ import annotations
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DAILY_BRIEFING_DB", str(BASE_DIR / "sources.db"))).resolve()
VALID_STATUSES = {"Validée", "À vérifier"}


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _db_session():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS media (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        type TEXT NOT NULL CHECK(type IN ('France','International')),
        status TEXT NOT NULL DEFAULT 'À vérifier' CHECK(status IN ('Validée','À vérifier')),
        UNIQUE(name, type)
    );
    CREATE TABLE IF NOT EXISTS links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
        topic TEXT NOT NULL DEFAULT '',
        url TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'À vérifier' CHECK(status IN ('Validée','À vérifier')),
        fallback_web TEXT,
        metadata_json TEXT NOT NULL DEFAULT '{}',
        UNIQUE(media_id, url)
    );
    CREATE INDEX IF NOT EXISTS idx_media_type ON media(type);
    CREATE INDEX IF NOT EXISTS idx_links_media_id ON links(media_id);
    """)
    conn.commit()


def initialize_db() -> None:
    """Create the schema if needed; source data must come from the shipped SQLite DB."""
    conn = _connect()
    try:
        _schema(conn)
    finally:
        conn.close()


def get_media() -> list[dict[str, Any]]:
    initialize_db()
    with _db_session() as conn:
        media_rows = conn.execute("SELECT * FROM media ORDER BY type, name COLLATE NOCASE").fetchall()
        output = []
        for m in media_rows:
            links = conn.execute("SELECT * FROM links WHERE media_id=? ORDER BY id", (m["id"],)).fetchall()
            link_items = [dict(l) for l in links]
            # Le statut du média est toujours dérivé des liens, jamais de media.status.
            # Toute valeur différente de "Validée" compte comme non vérifiée.
            media_status = (
                "Validée"
                if link_items and all(link.get("status") == "Validée" for link in link_items)
                else "À vérifier"
            )
            output.append({
                "id": m["id"], "media": m["name"], "type": m["type"], "status": media_status,
                "links": link_items,
            })
        return output


def update_media_status(media_id: int, status: str) -> None:
    if status not in VALID_STATUSES: raise ValueError("Statut invalide")
    initialize_db()
    with _db_session() as conn:
        conn.execute("UPDATE media SET status=? WHERE id=?", (status, media_id))


def update_link(link_id: int, *, url: str | None = None, topic: str | None = None, status: str | None = None) -> None:
    initialize_db()
    fields, values = [], []
    if url is not None:
        url = url.strip()
        if not url.startswith(("https://", "http://")): raise ValueError("L’URL doit commencer par http:// ou https://")
        fields.append("url=?"); values.append(url)
    if topic is not None: fields.append("topic=?"); values.append(topic.strip())
    if status is not None:
        if status not in VALID_STATUSES: raise ValueError("Statut invalide")
        fields.append("status=?"); values.append(status)
    if not fields: return
    values.append(link_id)
    with _db_session() as conn:
        conn.execute(f"UPDATE links SET {', '.join(fields)} WHERE id=?", values)


def add_link(media: str, source_type: str, url: str, topic: str = "", status: str = "À vérifier") -> None:
    media, url = media.strip(), url.strip()
    if not media: raise ValueError("Le nom du média est obligatoire")
    if source_type not in {"France", "International"}: raise ValueError("Type invalide")
    if not url.startswith(("https://", "http://")): raise ValueError("L’URL doit commencer par http:// ou https://")
    if status not in VALID_STATUSES: raise ValueError("Statut invalide")
    initialize_db()
    with _db_session() as conn:
        conn.execute("INSERT OR IGNORE INTO media(name,type,status) VALUES(?,?,?)", (media, source_type, "À vérifier"))
        media_id = conn.execute("SELECT id FROM media WHERE name=? AND type=?", (media, source_type)).fetchone()[0]
        conn.execute("INSERT INTO links(media_id,topic,url,status) VALUES(?,?,?,?)", (media_id, topic.strip(), url, status))


def delete_link(link_id: int) -> None:
    initialize_db()
    with _db_session() as conn:
        conn.execute("DELETE FROM links WHERE id=?", (link_id,))
        # A media with no links is removed so the dashboard cannot show empty entries.
        conn.execute("DELETE FROM media WHERE id NOT IN (SELECT DISTINCT media_id FROM links)")


def delete_media(media_id: int) -> None:
    initialize_db()
    with _db_session() as conn:
        conn.execute("DELETE FROM media WHERE id=?", (media_id,))


def export_matrices() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return the current DB as the two dict-matrices expected by the existing pipeline."""
    media_items = get_media()
    if not media_items or not any(m["links"] for m in media_items):
        raise RuntimeError(
            f"La base de sources est vide ({DB_PATH}). Restaure le fichier sources.db fourni avec le projet."
        )
    france, international = [], []
    for m in media_items:
        target = france if m["type"] == "France" else international
        for link in m["links"]:
            item = json.loads(link.get("metadata_json") or "{}")
            item.update({"media": m["media"], "topic": link.get("topic", ""), "url": link["url"]})
            if link.get("fallback_web"): item["fallback_web"] = link["fallback_web"]
            target.append(item)
    return france, international


def get_database_bytes() -> bytes:
    initialize_db()
    # A SQLite backup API snapshot avoids downloading a partially-written database.
    import tempfile
    fd, tmp_name = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        source = _connect()
        dest = sqlite3.connect(tmp)
        try: source.backup(dest)
        finally: dest.close(); source.close()
        return tmp.read_bytes()
    finally:
        tmp.unlink(missing_ok=True)


def validate_backup(data: bytes) -> None:
    import tempfile
    fd, tmp_name = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        tmp.write_bytes(data)
        conn = sqlite3.connect(f"file:{tmp.as_posix()}?mode=ro", uri=True)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if integrity != "ok" or not {"media", "links"}.issubset(tables):
                raise ValueError("Ce fichier n’est pas une sauvegarde valide de la base des sources.")
            conn.execute("SELECT id,name,type,status FROM media LIMIT 1").fetchall()
            conn.execute("SELECT id,media_id,url,status FROM links LIMIT 1").fetchall()
        finally: conn.close()
    except sqlite3.DatabaseError as exc:
        raise ValueError("Fichier SQLite invalide ou illisible.") from exc
    finally:
        tmp.unlink(missing_ok=True)


def restore_database(data: bytes) -> None:
    """Validate first, keep a pre-restore snapshot alongside DB, then atomically replace."""
    import tempfile
    validate_backup(data)
    initialize_db()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    snapshot = DB_PATH.with_name(f"sources_before_restore_{__import__('datetime').datetime.now():%Y%m%d_%H%M%S}.db")
    snapshot.write_bytes(get_database_bytes())
    fd, temp_name = tempfile.mkstemp(suffix=".db", dir=DB_PATH.parent)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        temp_path.write_bytes(data)
        os.replace(temp_path, DB_PATH)
    finally:
        temp_path.unlink(missing_ok=True)
