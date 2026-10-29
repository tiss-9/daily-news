"""The Daily Briefing — import non destructif du catalogue de flux France.

Exemples Windows :
  .\\.venv\\Scripts\\python.exe import_france_catalog.py
  .\\.venv\\Scripts\\python.exe import_france_catalog.py --search "intelligence artificielle"
  .\\.venv\\Scripts\\python.exe import_france_catalog.py --group "Technologie et IA" --export resultat.csv

Par défaut, applique les nouveaux liens au sources.db local, en gardant campagnes,
RSS checks, statuts existants et historiques d'envoi. Une sauvegarde est créée avant.
"""
from __future__ import annotations
import argparse
import csv
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from . import source_store as store, update_preset_groups, storage

ROOT = storage.PROJECT_ROOT

CATALOG_PATH=Path(__file__).resolve().parent/'resources'/'france_rss_catalog.json'


def backup_database(db_path: Path) -> Path:
    """Sauvegarde SQLite cohérente (y compris en mode WAL)."""
    target=db_path.with_name(f'sources_before_france_catalog_{datetime.now():%Y%m%d_%H%M%S_%f}.db')
    with sqlite3.connect(db_path) as source, sqlite3.connect(target) as backup:
        source.backup(backup)
    return target


def enrich_existing_links(catalog: dict) -> dict:
    """Assign existing French media to preset groups where known."""
    groups_by_media={}
    for row in catalog['feeds']:
        groups_by_media.setdefault(row['media'].casefold(),set()).update(row.get('groups',[]))
    rows=[]
    for media in store.get_media():
        if media['type']!='France':continue
        groups=sorted(groups_by_media.get(media['media'].casefold(),{'Généralistes France'}))
        for link in media['links']:
            rows.append({'media':media['media'],'url':link['url'],'topic':link['topic'],
                         'type':'France','groups':groups})
    return store.bulk_add_links(rows)


def run_import(db_path: Path, *, dry_run: bool=False) -> dict:
    catalog=json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
    store.DB_PATH=db_path.resolve()
    if dry_run:
        return {'media_in_catalog':len(catalog['media']),
                'feeds_in_catalog':len(catalog['feeds']),
                'notice':'simulation uniquement ; aucune modification du fichier SQLite'}
    if store.DB_PATH==storage.DATABASE_PATH:storage.prepare_database()
    # Sauvegarder AVANT toute migration ou création de table.
    backup=backup_database(db_path) if db_path.exists() else None
    store.initialize_db()
    # Les groupes prédéfinis restent visibles même quand ils sont vides.
    with store._db_session() as conn:
        for group in catalog['groups']:
            slug=store._slug(group['name'])
            conn.execute('INSERT OR IGNORE INTO source_groups(slug,name,description,curated) VALUES(?,?,?,1)',
                         (slug,group['name'],group.get('description','')))
    saved=enrich_existing_links(catalog)
    stats=store.bulk_add_links(catalog['feeds'],catalog_date=catalog['catalog_date'])
    # Anciennes installations : convertir aussi les presets déjà présents.
    preset_report=update_preset_groups.migrate(db_path,make_backup=False)
    with sqlite3.connect(db_path) as conn:
        integrity=conn.execute('PRAGMA integrity_check').fetchone()[0]
        if integrity!='ok':raise RuntimeError(f'Intégrité SQLite invalide : {integrity}')
        existing_tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        figures={name:(conn.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0] if name in existing_tables else 0)
                 for name in ('media','links','campaigns','campaign_run_state','source_groups','source_group_media','source_group_links')}
        france_media=conn.execute("SELECT COUNT(*) FROM media WHERE type='France'").fetchone()[0]
        france_links=conn.execute("SELECT COUNT(*) FROM links l JOIN media m ON m.id=l.media_id WHERE m.type='France'").fetchone()[0]
        status=conn.execute("SELECT status,COUNT(*) FROM links GROUP BY status").fetchall()
    return {'backup':str(backup) if backup else None, 'catalog_candidates':len(catalog['feeds']),
            'new':stats,'existing_grouped':saved['existing_links'],
            'total':figures,'france_media':france_media,'france_links':france_links,
            'statuses':dict(status),'updated_thematic_presets':preset_report['updated_presets'],
            'preset_notice':preset_report['note'],'sqlite_integrity':integrity}


def run_search(args) -> None:
    store.DB_PATH=Path(args.db).resolve()
    data=store.search_sources(args.search or '',group=args.group,
                              media_type=args.media_type,source_kind=args.kind,limit=args.limit)
    if args.export:
        dest=Path(args.export)
        with dest.open('w',encoding='utf-8-sig',newline='') as out:
            writer=csv.writer(out,delimiter=';')
            writer.writerow(('media','type','topic','url','status','source_kind'))
            for item in data:
                writer.writerow((item['media'],item['media_type'],item['topic'],item['url'],item['status'],
                                 item['source_kind']))
        print(f'{len(data)} flux exportés dans {dest}')
    else:
        for item in data:
            print(f"[{item['media']}] {item['topic']} — {item['url']} ({item['status']})")
        print(f'{len(data)} résultat(s)')


def main():
    ap=argparse.ArgumentParser(description='Import et recherche de sources RSS France')
    ap.add_argument('--db',default=str(store.DB_PATH))
    ap.add_argument('--dry-run',action='store_true',help='afficher les volumes sans modifier les tables')
    ap.add_argument('--search',default=None,help='chercher des mots clés dans toutes les sources')
    ap.add_argument('--group',default=None,help='filtrer par groupe indépendant des campagnes')
    ap.add_argument('--kind',default=None,choices=('direct_rss','google_news_query','existing'))
    ap.add_argument('--media-type',default='France',choices=('France','International'))
    ap.add_argument('--limit',type=int,default=1000)
    ap.add_argument('--export',default=None,help='exporter les résultats de recherche en CSV')
    args=ap.parse_args()
    if any([args.search is not None,args.group,args.kind,args.export]):
        run_search(args)
        return
    result=run_import(Path(args.db),dry_run=args.dry_run)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
