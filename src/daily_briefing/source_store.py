"""SQLite source store shared by the dashboard and Daily Briefing pipeline."""
from __future__ import annotations
import json
import os
import sqlite3
import unicodedata
from urllib.parse import urlparse
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from . import preset_mapping, storage

BASE_DIR = storage.PROJECT_ROOT
DB_PATH = storage.DATABASE_PATH
VALID_STATUSES = {"Validée", "À vérifier"}


def _connect() -> sqlite3.Connection:
    if DB_PATH == storage.DATABASE_PATH:
        storage.prepare_database()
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
    CREATE TABLE IF NOT EXISTS link_status_overrides (
        link_id INTEGER PRIMARY KEY REFERENCES links(id) ON DELETE CASCADE,
        status TEXT NOT NULL CHECK(status IN ('Validée','À vérifier'))
    );
    CREATE TABLE IF NOT EXISTS source_groups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        slug TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        curated INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS source_group_links (
        group_id INTEGER NOT NULL REFERENCES source_groups(id) ON DELETE CASCADE,
        link_id INTEGER NOT NULL REFERENCES links(id) ON DELETE CASCADE,
        PRIMARY KEY(group_id, link_id)
    );
    CREATE INDEX IF NOT EXISTS idx_source_group_links_link ON source_group_links(link_id);
    CREATE TABLE IF NOT EXISTS source_group_media (
        group_id INTEGER NOT NULL REFERENCES source_groups(id) ON DELETE CASCADE,
        media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
        PRIMARY KEY(group_id, media_id)
    );
    CREATE INDEX IF NOT EXISTS idx_source_group_media_media ON source_group_media(media_id);
    CREATE TABLE IF NOT EXISTS source_group_candidate_media (
        group_id INTEGER NOT NULL REFERENCES source_groups(id) ON DELETE CASCADE,
        media_id INTEGER NOT NULL REFERENCES media(id) ON DELETE CASCADE,
        PRIMARY KEY(group_id, media_id)
    );
    CREATE TABLE IF NOT EXISTS source_schema_migrations (
        name TEXT PRIMARY KEY,
        applied_at TEXT NOT NULL
    );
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
            links = conn.execute("""SELECT l.*, o.status AS manual_status FROM links l
                LEFT JOIN link_status_overrides o ON o.link_id=l.id
                WHERE l.media_id=? ORDER BY l.id""", (m["id"],)).fetchall()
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
        cur = conn.execute(f"UPDATE links SET {', '.join(fields)} WHERE id=?", values)
        if not cur.rowcount: raise ValueError("Lien introuvable")
        if url is not None or topic is not None:
            _sync_link_to_thematic_presets(conn, link_id)
        if status is not None:
            conn.execute("""INSERT INTO link_status_overrides(link_id,status) VALUES(?,?)
                ON CONFLICT(link_id) DO UPDATE SET status=excluded.status""", (link_id,status))


def record_rss_check(result: dict[str, Any]) -> None:
    """Store the diagnostic independently; never overwrite a manual choice."""
    with _db_session() as conn:
        conn.execute('INSERT INTO rss_checks VALUES(?,?,?,?,?,?) ON CONFLICT(link_id) DO UPDATE SET checked_at=excluded.checked_at,result=excluded.result,http_status=excluded.http_status,message=excluded.message,valid=excluded.valid',
                     (result['link_id'], result['checked_at'], result['result'], result['http_status'], result['message'], int(result['valid'])))
        conn.execute("""UPDATE links SET status=? WHERE id=? AND NOT EXISTS
            (SELECT 1 FROM link_status_overrides WHERE link_id=?)""",
            ('Validée' if result['valid'] else 'À vérifier', result['link_id'], result['link_id']))


def reset_link_status_override(link_id: int) -> None:
    """Return to the latest recorded automatic diagnostic, if any."""
    initialize_db()
    with _db_session() as conn:
        if not conn.execute('SELECT 1 FROM links WHERE id=?', (link_id,)).fetchone():
            raise ValueError('Lien introuvable')
        conn.execute('DELETE FROM link_status_overrides WHERE link_id=?', (link_id,))
        has_checks = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rss_checks'").fetchone()
        check = conn.execute('SELECT valid FROM rss_checks WHERE link_id=?', (link_id,)).fetchone() if has_checks else None
        conn.execute('UPDATE links SET status=? WHERE id=?',
                     ('Validée' if check and check['valid'] else 'À vérifier', link_id))


def _sync_link_to_thematic_presets(conn: sqlite3.Connection, link_id: int) -> None:
    row=conn.execute('SELECT l.id,l.media_id,l.topic,l.url,m.name AS media FROM links l JOIN media m ON m.id=l.media_id WHERE l.id=?',(link_id,)).fetchone()
    if not row:return
    groups=list(conn.execute('''SELECT g.id,g.name FROM source_group_candidate_media c
        JOIN source_groups g ON g.id=c.group_id WHERE c.media_id=? AND g.curated=1''',(row['media_id'],)).fetchall()
    )
    agriculture=conn.execute("SELECT id,name FROM source_groups WHERE slug='agriculture' AND curated=1").fetchone()
    if agriculture and all(g['id']!=agriculture['id'] for g in groups):groups.append(agriculture)
    for group in groups:
        if not preset_mapping.is_thematic(group['name']):continue
        match=preset_mapping.link_matches_theme(group['name'],row['media'],row['topic'],row['url'])
        if match:
            conn.execute('INSERT OR IGNORE INTO source_group_candidate_media(group_id,media_id) VALUES(?,?)',(group['id'],row['media_id']))
            conn.execute('INSERT OR IGNORE INTO source_group_links(group_id,link_id) VALUES(?,?)',(group['id'],link_id))
        else:conn.execute('DELETE FROM source_group_links WHERE group_id=? AND link_id=?',(group['id'],link_id))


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
        cur=conn.execute("INSERT INTO links(media_id,topic,url,status) VALUES(?,?,?,?)", (media_id, topic.strip(), url, status))
        _sync_link_to_thematic_presets(conn, int(cur.lastrowid))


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


def _slug(value: str) -> str:
    """Identifiant stable, insensible aux accents (catégories et groupes)."""
    import re
    ascii_name = unicodedata.normalize("NFKD", value.strip()).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.casefold()).strip("-")


def _normalize_search(text: str) -> str:
    return unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii").casefold()


def list_source_groups() -> list[dict[str, Any]]:
    """Presets and personal groups, entirely independent from campaigns.

    Each media membership dynamically contains all its RSS links, including links
    created after the group was assembled. Explicit link memberships are also
    recognized when migrating a previous catalogue.
    """
    initialize_db()
    with _db_session() as conn:
        groups = [dict(r) for r in conn.execute("""
            SELECT id, slug, name, description, curated
            FROM source_groups ORDER BY curated DESC, name COLLATE NOCASE
        """)]
        for group in groups:
            mid = [r[0] for r in conn.execute(
                "SELECT media_id FROM source_group_media WHERE group_id=? ORDER BY media_id", (group['id'],))]
            direct = [r[0] for r in conn.execute(
                "SELECT link_id FROM source_group_links WHERE group_id=? ORDER BY link_id", (group['id'],))]
            extra_media = [r[0] for r in conn.execute("""
                SELECT DISTINCT l.media_id FROM source_group_links gl
                JOIN links l ON l.id=gl.link_id WHERE gl.group_id=?
            """, (group['id'],))]
            # Full-media memberships are dynamic; explicit link selections are not.
            media_ids = sorted(set(mid))
            member_media_ids = sorted(set(mid) | set(extra_media))
            link_ids = set(direct)
            if media_ids:
                placeholders = ','.join('?' for _ in media_ids)
                link_ids.update(r[0] for r in conn.execute(
                    f'SELECT id FROM links WHERE media_id IN ({placeholders})', media_ids))
            group.update(media_ids=media_ids, member_media_ids=member_media_ids,
                         link_ids=sorted(link_ids), media_count=len(member_media_ids), link_count=len(link_ids),
                         selection_scope='links' if group['curated'] and preset_mapping.is_thematic(group['name']) else 'media' if media_ids else 'links')
        return groups


def create_source_group(name: str, description: str = "") -> int:
    name = name.strip()
    if not name or len(name) > 100: raise ValueError('Nom de groupe obligatoire (100 caractères maximum)')
    initialize_db()
    slug = _slug(name)
    if not slug: raise ValueError('Nom de groupe invalide')
    with _db_session() as conn:
        if conn.execute('SELECT 1 FROM source_groups WHERE slug=?', (slug,)).fetchone():
            raise ValueError('Un groupe de ce nom existe déjà')
        cur = conn.execute('INSERT INTO source_groups(slug,name,description,curated) VALUES(?,?,?,0)',
                           (slug,name,description.strip()[:500]))
        return int(cur.lastrowid)


def save_custom_group(group_id: int, *, name: str, description: str = '',
                      media_ids: list[int] | None = None,
                      link_ids: list[int] | None = None) -> None:
    initialize_db()
    name = name.strip()
    if not name or len(name) > 100: raise ValueError('Nom de groupe obligatoire (100 caractères maximum)')
    slug = _slug(name)
    if not slug: raise ValueError('Nom de groupe invalide')
    ids = sorted(set(int(v) for v in (media_ids or [])))
    links = sorted(set(int(v) for v in (link_ids or [])))
    if len(ids) > 10000 or len(links) > 10000: raise ValueError('Trop de sources sélectionnées')
    with _db_session() as conn:
        row = conn.execute('SELECT curated FROM source_groups WHERE id=?',(group_id,)).fetchone()
        if row is None: raise ValueError('Groupe introuvable')
        if row['curated']: raise ValueError('Un groupe prédéfini ne peut pas être modifié. Crée un groupe personnalisé.')
        clash = conn.execute('SELECT 1 FROM source_groups WHERE slug=? AND id<>?',(slug,group_id)).fetchone()
        if clash: raise ValueError('Un groupe de ce nom existe déjà')
        if ids:
            placeholders = ','.join('?' for _ in ids)
            n = conn.execute(f'SELECT COUNT(*) FROM media WHERE id IN ({placeholders})',ids).fetchone()[0]
            if n != len(ids): raise ValueError('Un ou plusieurs médias sont introuvables')
        if links:
            placeholders = ','.join('?' for _ in links)
            n = conn.execute(f'SELECT COUNT(*) FROM links WHERE id IN ({placeholders})',links).fetchone()[0]
            if n != len(links): raise ValueError('Un ou plusieurs liens sont introuvables')
        conn.execute('UPDATE source_groups SET name=?,slug=?,description=? WHERE id=?',
                     (name,slug,description.strip()[:500],group_id))
        conn.execute('DELETE FROM source_group_media WHERE group_id=?',(group_id,))
        conn.execute('DELETE FROM source_group_links WHERE group_id=?',(group_id,))
        conn.executemany('INSERT INTO source_group_media(group_id,media_id) VALUES(?,?)',
                         [(group_id,mid) for mid in ids])
        conn.executemany('INSERT INTO source_group_links(group_id,link_id) VALUES(?,?)',
                         [(group_id,lid) for lid in links])


def delete_custom_group(group_id: int) -> None:
    initialize_db()
    with _db_session() as conn:
        row=conn.execute('SELECT curated FROM source_groups WHERE id=?',(group_id,)).fetchone()
        if row is None: raise ValueError('Groupe introuvable')
        if row['curated']: raise ValueError('Suppression interdite pour un groupe prédéfini')
        conn.execute('DELETE FROM source_groups WHERE id=?',(group_id,))


def search_sources(query: str = '', *, group: str | None = None,
                   media_type: str | None = None, status: str | None = None,
                   source_kind: str | None = None, limit: int = 500, offset: int = 0) -> list[dict[str, Any]]:
    """Bulk search. Newline/semicolon terms are OR, words in a term are AND."""
    if media_type not in (None,'France','International'): raise ValueError('Type de média invalide')
    if status not in (None,'Validée','À vérifier'): raise ValueError('Statut invalide')
    limit = max(1,min(int(limit),5000));offset=max(0,int(offset))
    initialize_db()
    terms = [_normalize_search(s.strip()) for s in __import__('re').split(r'[;\n]+',query) if s.strip()]
    if not terms and query.strip(): terms = [_normalize_search(query.strip())]
    with _db_session() as conn:
        allowed = None
        if group:
            g = conn.execute('SELECT id FROM source_groups WHERE slug=? OR name=?',(_slug(group),group)).fetchone()
            if g is None: return []
            allowed = {r[0] for r in conn.execute('SELECT link_id FROM source_group_links WHERE group_id=?',(g[0],))}
            allowed.update(r[0] for r in conn.execute('SELECT id FROM links WHERE media_id IN (SELECT media_id FROM source_group_media WHERE group_id=?)',(g[0],)))
        sql='SELECT l.*,m.name AS media,m.type AS media_type FROM links l JOIN media m ON m.id=l.media_id WHERE 1=1'
        args=[]
        if media_type:sql+=' AND m.type=?';args.append(media_type)
        if status:sql+=' AND l.status=?';args.append(status)
        sql+=' ORDER BY m.name COLLATE NOCASE,l.topic COLLATE NOCASE,l.id'
        out=[]
        for r in conn.execute(sql,args):
            d=dict(r)
            if allowed is not None and d['id'] not in allowed:continue
            if terms:
                haystack=_normalize_search(' '.join([d['media'],d['topic'],d['url']]))
                if not any(all(word in haystack for word in term.split()) for term in terms):continue
            metadata=json.loads(d.get('metadata_json') or '{}')
            d['source_kind']=metadata.get('source_kind','existing')
            if source_kind and d['source_kind']!=source_kind:continue
            if offset:offset-=1;continue
            out.append(d)
            if len(out)>=limit:break
        return out


def bulk_add_links(items: list[dict[str, Any]], *, catalog_date: str = '') -> dict[str, int]:
    """Idempotent catalogue import; never changes existing RSS statuses."""
    initialize_db()
    result = {'added_media':0,'added_links':0,'existing_links':0,'invalid':0}
    with _db_session() as conn:
        for item in items:
            media=str(item.get('media','')).strip()
            url=str(item.get('url','')).strip()
            media_type=item.get('type','France')
            parsed=urlparse(url)
            if not media or media_type not in {'France','International'} or parsed.scheme not in {'http','https'} or not parsed.netloc:
                result['invalid']+=1;continue
            existing=conn.execute('SELECT id FROM media WHERE name=? COLLATE NOCASE AND type=?',(media,media_type)).fetchone()
            if existing:mid=existing[0]
            else:
                mid=conn.execute('INSERT INTO media(name,type,status) VALUES(?,?,?)',(media,media_type,'À vérifier')).lastrowid
                result['added_media']+=1
            existing_link=conn.execute('SELECT id FROM links WHERE media_id=? AND url=?',(mid,url)).fetchone()
            if existing_link:
                link_id=existing_link[0]
                result['existing_links']+=1
            else:
                meta={'source_kind':item.get('kind','curated_candidate'),'catalog_date':catalog_date,
                      'catalog_evidence':item.get('evidence',''),'catalog_confidence':item.get('confidence','uncertain'),
                      'live_checked':False}
                cur=conn.execute('INSERT INTO links(media_id,topic,url,status,metadata_json) VALUES(?,?,?,?,?)',
                                 (mid,str(item.get('topic','')).strip(),url,'À vérifier',json.dumps(meta,ensure_ascii=False)))
                link_id=cur.lastrowid
                result['added_links']+=1
            for group_name in item.get('groups',[]):
                name=str(group_name).strip()
                if not name:continue
                slug=_slug(name)
                conn.execute('INSERT OR IGNORE INTO source_groups(slug,name,description,curated) VALUES(?,?,?,1)',
                             (slug,name,'Groupe prédéfini de sources'))
                group=conn.execute('SELECT id,curated FROM source_groups WHERE slug=?',(slug,)).fetchone()
                if not group['curated']:continue
                gid=group['id']
                if preset_mapping.is_thematic(name):
                    conn.execute('INSERT OR IGNORE INTO source_group_candidate_media(group_id,media_id) VALUES(?,?)',(gid,mid))
                    actual=conn.execute('SELECT topic,url FROM links WHERE id=?',(link_id,)).fetchone()
                    if preset_mapping.link_matches_theme(name,media,actual['topic'],actual['url']):
                        conn.execute('INSERT OR IGNORE INTO source_group_links(group_id,link_id) VALUES(?,?)',(gid,link_id))
                else:
                    conn.execute('INSERT OR IGNORE INTO source_group_media(group_id,media_id) VALUES(?,?)',(gid,mid))
    return result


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
