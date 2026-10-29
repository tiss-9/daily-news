"""Convertit les presets thématiques de médias entiers en liens ciblés.

Exemples :
  python update_preset_groups.py --dry-run
  python update_preset_groups.py

Ne modifie ni les campagnes ni les groupes personnalisés. Une sauvegarde
SQLite est créée avant toute modification de la base d'origine.
"""
from __future__ import annotations
import argparse
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from . import preset_mapping, source_store as store, storage

ROOT=storage.PROJECT_ROOT


def backup_database(db_path: Path) -> Path:
    target=db_path.with_name(f'sources_before_preset_links_{datetime.now():%Y%m%d_%H%M%S_%f}.db')
    with sqlite3.connect(db_path) as src, sqlite3.connect(target) as dst:src.backup(dst)
    return target


def rebuild_on_connection(conn: sqlite3.Connection) -> dict:
    """Apply a single transaction; campaign and personal group rows are untouched."""
    conn.row_factory=sqlite3.Row
    store._schema(conn)
    conn.execute('BEGIN IMMEDIATE')
    try:
        conflict=None
        agriculture=conn.execute("SELECT id,curated FROM source_groups WHERE slug='agriculture'").fetchone()
        if agriculture is None:
            conn.execute("INSERT INTO source_groups(slug,name,description,curated) VALUES('agriculture','Agriculture','Flux consacrés à l’agriculture et à l’alimentation',1)")
        elif not agriculture['curated']:
            conflict='Un groupe personnalisé Agriculture existe déjà et a été conservé.'
        links=[dict(row) for row in conn.execute('''SELECT l.id,l.media_id,l.topic,l.url,m.name AS media
            FROM links l JOIN media m ON m.id=l.media_id ORDER BY l.id''')]
        groups=conn.execute('SELECT id,name FROM source_groups WHERE curated=1 ORDER BY name').fetchall()
        report=[]
        for group in groups:
            gid,name=group['id'],group['name']
            if not preset_mapping.is_thematic(name):continue
            old_media={row[0] for row in conn.execute('SELECT media_id FROM source_group_media WHERE group_id=?',(gid,))}
            direct={row[0] for row in conn.execute('SELECT link_id FROM source_group_links WHERE group_id=?',(gid,))}
            candidates=set(old_media)
            candidates.update(row[0] for row in conn.execute('SELECT media_id FROM source_group_candidate_media WHERE group_id=?',(gid,)))
            candidates.update(link['media_id'] for link in links if link['id'] in direct)
            if preset_mapping.group_key(name)=='agriculture':
                candidates.update(link['media_id'] for link in links if preset_mapping.link_matches_theme(name,link['media'],link['topic'],link['url']))
            old_ids=direct | {link['id'] for link in links if link['media_id'] in old_media}
            chosen=[link for link in links if link['media_id'] in candidates and preset_mapping.link_matches_theme(name,link['media'],link['topic'],link['url'])]
            conn.executemany('INSERT OR IGNORE INTO source_group_candidate_media(group_id,media_id) VALUES(?,?)',[(gid,mid) for mid in sorted(candidates)])
            conn.execute('DELETE FROM source_group_media WHERE group_id=?',(gid,))
            conn.execute('DELETE FROM source_group_links WHERE group_id=?',(gid,))
            conn.executemany('INSERT INTO source_group_links(group_id,link_id) VALUES(?,?)',[(gid,link['id']) for link in chosen])
            report.append({'group':name,'before_links':len(old_ids),'after_links':len(chosen),'media':len({link['media_id'] for link in chosen})})
        if conn.execute('PRAGMA foreign_key_check').fetchone():raise RuntimeError('Clés étrangères invalides après la mise à jour.')
        conn.execute("INSERT OR REPLACE INTO source_schema_migrations(name,applied_at) VALUES(?,?)",
                     ('preset_link_scope_v1',datetime.now().astimezone().isoformat()))
        conn.commit()
        return {'updated_presets':len(report),'groups':report,'note':conflict}
    except Exception:
        conn.rollback()
        raise


def migrate(db_path: Path, *, dry_run: bool=False, make_backup: bool=True) -> dict:
    db_path=db_path.resolve()
    if db_path==storage.DATABASE_PATH and not db_path.exists():
        if dry_run and not os.getenv('DAILY_BRIEFING_DB') and storage.LEGACY_DATABASE.is_file():
            db_path=storage.LEGACY_DATABASE
        elif not dry_run:storage.prepare_database()
    if not db_path.is_file():raise FileNotFoundError(f'Base introuvable : {db_path}')
    backup=None
    if dry_run:
        with sqlite3.connect(db_path) as src:
            conn=sqlite3.connect(':memory:')
            src.backup(conn)
    else:
        if make_backup:backup=backup_database(db_path)
        conn=sqlite3.connect(db_path,timeout=15)
    try:
        conn.execute('PRAGMA foreign_keys=ON')
        result=rebuild_on_connection(conn)
        integrity=conn.execute('PRAGMA integrity_check').fetchone()[0]
        if integrity!='ok':raise RuntimeError(f'Intégrité SQLite invalide : {integrity}')
        result.update(dry_run=dry_run,backup=str(backup) if backup else None,sqlite_integrity=integrity)
        return result
    finally:conn.close()


def ensure_migrated(db_path: Path) -> dict | None:
    """Once per DB, migrate at startup with a backup before the schema changes."""
    db_path=db_path.resolve()
    if not db_path.is_file():return None
    with sqlite3.connect(db_path) as conn:
        exists=conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_schema_migrations'").fetchone()
        if exists and conn.execute("SELECT 1 FROM source_schema_migrations WHERE name='preset_link_scope_v1'").fetchone():
            return None
    return migrate(db_path)


def main():
    parser=argparse.ArgumentParser(description='Ajuster les presets aux thèmes des liens RSS')
    parser.add_argument('--db',default=str(store.DB_PATH))
    parser.add_argument('--dry-run',action='store_true',help='simuler sans modifier la base')
    args=parser.parse_args()
    print(json.dumps(migrate(Path(args.db),dry_run=args.dry_run),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
