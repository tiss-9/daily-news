from __future__ import annotations
import re, json, urllib.request, urllib.error, xml.etree.ElementTree as ET
from datetime import datetime, timezone
import logging
from . import source_store as store, storage
from pathlib import Path
DEFAULT_TEMPLATES=[
{'id':'classic','name':'Classic — The Daily Briefing','description':'Template éditorial historique : fond ivoire, titre serif, séparateurs fins et largeur 730 px. Le contenu JSON est injecté dans {{ briefing_content }}.','html':'<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml"><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>{{ briefing_title }}</title>\n<style type="text/css">body,table,td,p,a{-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}table{border-collapse:collapse!important}body{margin:0!important;padding:0!important;width:100%!important;background:#fcf5eb;font-family:Arial,sans-serif;color:#291f13}.wrapper{width:730px;max-width:730px}@media only screen and (max-width:599px){.wrapper{width:100%!important;max-width:100%!important}.side{width:15px!important}.pad{padding-left:15px!important;padding-right:15px!important}}</style></head>\n<body style="margin:0;padding:0;background:#fcf5eb;color:#291f13;font-family:Arial,sans-serif"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#fcf5eb"><tr><td align="center"><table role="presentation" class="wrapper" width="730" cellspacing="0" cellpadding="0" bgcolor="#fcf5eb" style="width:730px;max-width:730px">\n<tr><td align="center" style="padding:50px 20px 25px"><div style="font-family:Georgia,\'Times New Roman\',serif;font-size:40px;line-height:1.15;color:#291f13;text-transform:uppercase;letter-spacing:1px">THE DAILY BRIEFING</div><div style="font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#786855;margin-top:12px">{{ briefing_date }}</div></td></tr>\n<tr><td class="pad" style="padding:0 60px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td height="1" bgcolor="#291f13"></td></tr><tr><td align="center" style="padding:15px 10px;font-size:14px;line-height:1.5;letter-spacing:1.2px;text-transform:uppercase;color:#554330">{{ briefing_title }}</td></tr><tr><td height="1" bgcolor="#291f13"></td></tr></table></td></tr>\n<tr><td style="padding:30px 0 10px">{{ briefing_content }}</td></tr>\n<tr><td align="center" style="padding:35px 60px 40px;border-top:1px solid #291f13;font-size:13px;line-height:1.6;color:#786855;text-align:center">Cet e-mail est généré automatiquement, mais tu peux y répondre pour commenter l’actualité et suggérer des améliorations.<br><strong style="display:inline-block;margin-top:8px;color:#554330">— The Daily Briefing</strong></td></tr>\n</table></td></tr></table></body></html>'},
{'id':'brief-clean','name':'Briefing essentiel','description':'Sobre et compatible avec la plupart des clients mail.','html':'<div style="font-family:Arial,sans-serif;max-width:680px;margin:auto;color:#172033"><h1>{{ briefing_title }}</h1><p>{{ briefing_date }}</p><hr><div>{{ briefing_content }}</div><p style="color:#687386;font-size:12px">The Daily Briefing</p></div>'},
{'id':'brief-dark','name':'Éditorial sombre','description':'Un rendu éditorial contrasté.','html':'<div style="font-family:Arial,sans-serif;max-width:680px;margin:auto;background:#101827;color:#eef4ff;padding:28px"><p style="color:#65d8ff;letter-spacing:2px">THE DAILY BRIEFING</p><h1>{{ briefing_title }}</h1><p>{{ briefing_date }}</p><div>{{ briefing_content }}</div></div>'},
{'id':'brief-minimal','name':'Minimal','description':'Texte compact, priorité au contenu.','html':'<main style="font:16px/1.6 Arial,sans-serif;max-width:640px;margin:auto"><h2>{{ briefing_title }}</h2><small>{{ briefing_date }}</small><section>{{ briefing_content }}</section></main>'}]
_classic_design_path=Path(__file__).resolve().parent/'resources'/'templates'/'classic_design.html'
if _classic_design_path.is_file():
 DEFAULT_TEMPLATES.append({'id':'classic-design','name':'Classic Design','description':'Mise en page inspirée de Postcards : image, 3 chiffres, 5 analyses et 15 brèves.','html':_classic_design_path.read_text(encoding='utf-8')})
def init():
 store.initialize_db()
 with store._db_session() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS email_templates(id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',html TEXT NOT NULL,updated_at TEXT NOT NULL); CREATE TABLE IF NOT EXISTS rss_checks(link_id INTEGER PRIMARY KEY,checked_at TEXT NOT NULL,result TEXT,http_status INTEGER,message TEXT NOT NULL,valid INTEGER NOT NULL DEFAULT 0); CREATE TABLE IF NOT EXISTS rss_check_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,started_at TEXT NOT NULL,finished_at TEXT,checked INTEGER NOT NULL DEFAULT 0,summary_json TEXT NOT NULL DEFAULT '{}'); CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL UNIQUE,edition TEXT NOT NULL DEFAULT 'France',template_id TEXT NOT NULL DEFAULT 'classic',frequency TEXT NOT NULL DEFAULT 'daily',send_time TEXT NOT NULL DEFAULT '08:00',weekdays TEXT NOT NULL DEFAULT '[]',recipients TEXT NOT NULL DEFAULT '',media_ids TEXT NOT NULL DEFAULT '[]',link_ids TEXT NOT NULL DEFAULT '[]',enabled INTEGER NOT NULL DEFAULT 0,last_run TEXT,last_status TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);''')
  cols={row['name'] for row in c.execute('PRAGMA table_info(campaigns)')}
  if 'subtitle' not in cols: c.execute("ALTER TABLE campaigns ADD COLUMN subtitle TEXT NOT NULL DEFAULT ''")
  if 'sent_count' not in cols: c.execute('ALTER TABLE campaigns ADD COLUMN sent_count INTEGER NOT NULL DEFAULT 0')
  if 'group_selection' not in cols: c.execute("ALTER TABLE campaigns ADD COLUMN group_selection TEXT NOT NULL DEFAULT '{}'")
  c.execute("INSERT OR IGNORE INTO app_settings VALUES('schedule_enabled','false')"); c.execute("INSERT OR IGNORE INTO app_settings VALUES('schedule_time','08:00')")
  for t in DEFAULT_TEMPLATES: c.execute('INSERT OR IGNORE INTO email_templates VALUES(?,?,?,?,?)',(t['id'],t['name'],t['description'],t['html'],datetime.now(timezone.utc).isoformat()))
def settings():
 init()
 with store._db_session() as c:return {r['key']:r['value'] for r in c.execute('SELECT key,value FROM app_settings')}
def save_settings(v):
 init()
 with store._db_session() as c:
  for k,val in v.items():c.execute('INSERT INTO app_settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,str(val)))
def templates():
 init()
 with store._db_session() as c:return [dict(r) for r in c.execute('SELECT * FROM email_templates ORDER BY name')]
def save_template(tid,name,description,html):
 init()
 with store._db_session() as c:c.execute('INSERT INTO email_templates VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,description=excluded.description,html=excluded.html,updated_at=excluded.updated_at',(tid,name,description,html,datetime.now(timezone.utc).isoformat()))
def check_feed(link):
 now=datetime.now(timezone.utc).isoformat(); status=None
 try:
  req=urllib.request.Request(link['url'],headers={'User-Agent':'TheDailyBriefing/1.0 RSS checker','Accept':'application/rss+xml, application/atom+xml, application/xml, text/xml, */*'})
  with urllib.request.urlopen(req,timeout=8) as r: status=r.status; body=r.read(2000000)
  if not 200<=status<300: result,msg,valid='http_error',f'Erreur HTTP {status}',False
  else:
   try:
    root=ET.fromstring(body); tag=root.tag.lower()
    valid=tag.endswith(('rss','feed','rdf')) or any(x.tag.lower().endswith(('channel','entry')) for x in root)
    result,msg=('ok','Flux RSS accessible') if valid else ('invalid_feed','Flux RSS invalide')
   except ET.ParseError:result,msg,valid='invalid_feed','Flux RSS invalide',False
 except urllib.error.HTTPError as e:status=e.code;result,msg,valid='http_error',f'Erreur HTTP {e.code}',False
 except Exception as e:
  timed='timed out' in str(e).lower() or isinstance(e,TimeoutError)
  result,msg,valid=('timeout','Délai de réponse dépassé',False) if timed else ('network_error','Erreur réseau',False)
 return {'link_id':link['id'],'checked_at':now,'result':result,'http_status':status,'message':msg,'valid':valid}
def run_rss_check():
 init(); links=[l for m in store.get_media() for l in m['links']]; started=datetime.now(timezone.utc).isoformat(); results=[]
 for link in links:
  x=check_feed(link);results.append(x)
  store.record_rss_check(x)
 summary={}
 for x in results:summary[x['result']]=summary.get(x['result'],0)+1
 with store._db_session() as c:c.execute('INSERT INTO rss_check_runs(started_at,finished_at,checked,summary_json) VALUES(?,?,?,?)',(started,datetime.now(timezone.utc).isoformat(),len(results),json.dumps(summary)))
 return {'checked':len(results),'summary':summary,'results':results,'finished_at':datetime.now(timezone.utc).isoformat()}
def check_history():
 init()
 with store._db_session() as c:return {r['link_id']:dict(r) for r in c.execute('SELECT * FROM rss_checks')}


def _sync_campaign_folder(campaign, *, deleted=False):
 try:
  storage.sync_campaign_folder(campaign,deleted=deleted)
  return True
 except (OSError,ValueError):
  logging.getLogger('daily_briefing').exception('Impossible de mettre à jour le dossier de la campagne %s',campaign.get('id'))
  return False

def sync_campaign_folders():
 storage.migrate_legacy_campaign_histories()
 return [_sync_campaign_folder(c) for c in campaigns()]

def campaigns():
 init()
 with store._db_session() as c:
  rows=[dict(r) for r in c.execute('SELECT * FROM campaigns ORDER BY name')]
 for r in rows:
  for k in ('weekdays','media_ids','link_ids'):
   try:r[k]=json.loads(r[k])
   except Exception:r[k]=[]
  try:r['group_selection']=json.loads(r.get('group_selection') or '{}')
  except Exception:r['group_selection']={}
  r['enabled']=bool(r['enabled'])
 return rows

def save_campaign(data, campaign_id=None):
 init()
 now=datetime.now(timezone.utc).isoformat()
 subtitle=str(data.get('subtitle') or '').strip()[:240]
 group_selection=json.dumps(data.get('group_selection') or {},ensure_ascii=False)
 vals=(data['name'].strip(),data.get('edition','France'),data.get('template_id','classic'),data.get('frequency','daily'),data.get('send_time','08:00'),json.dumps(data.get('weekdays',[])),data.get('recipients','').strip(),json.dumps(data.get('media_ids',[])),json.dumps(data.get('link_ids',[])),int(bool(data.get('enabled'))),now)
 with store._db_session() as c:
  if campaign_id:
   cur=c.execute('UPDATE campaigns SET name=?,edition=?,template_id=?,frequency=?,send_time=?,weekdays=?,recipients=?,media_ids=?,link_ids=?,enabled=?,updated_at=?,subtitle=?,group_selection=? WHERE id=?',(*vals,subtitle,group_selection,campaign_id))
   if not cur.rowcount: raise ValueError('Automatisation introuvable.')
  else:
   c.execute('INSERT INTO campaigns(name,edition,template_id,frequency,send_time,weekdays,recipients,media_ids,link_ids,enabled,created_at,updated_at,subtitle,group_selection) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(*vals[:-1],now,now,subtitle,group_selection))
 result=next(x for x in campaigns() if x['name']==data['name'].strip())
 if not _sync_campaign_folder(result):result['storage_warning']='La campagne est enregistrée dans SQLite, mais son dossier n’a pas pu être mis à jour.'
 return result

def delete_campaign(campaign_id):
 init()
 campaign=next((x for x in campaigns() if x['id']==campaign_id),None)
 with store._db_session() as c:
  cur=c.execute('DELETE FROM campaigns WHERE id=?',(campaign_id,))
  if not cur.rowcount: raise ValueError('Automatisation introuvable.')
 if campaign:_sync_campaign_folder(campaign,deleted=True)

def mark_campaign_test(campaign_id, status):
 with store._db_session() as c:c.execute('UPDATE campaigns SET last_run=?,last_status=? WHERE id=?',(datetime.now(timezone.utc).isoformat(),status,campaign_id))
 campaign=next((x for x in campaigns() if x['id']==campaign_id),None)
 if campaign:_sync_campaign_folder(campaign)


def preview_campaign(campaign, chosen_links, template, progress_callback=None, cancel_event=None):
    """Génère la newsletter comme un vrai envoi, sans e-mail, sans historique d'œuvres, sans toucher à la base."""
    from .professional_newsletter import send_professional_campaign
    media_by_link = {link["id"]: media["media"] for media in store.get_media() for link in media["links"]}
    selected = [{**link, "_media": media_by_link.get(link["id"], "Média")} for link in chosen_links]
    return send_professional_campaign(campaign, selected, progress_callback=progress_callback, cancel_event=cancel_event,
                                      template=template, preview=True)


def send_campaign_now(campaign, chosen_links, template, progress_callback=None, cancel_event=None):
    """Envoi éditorial complet, avec historique d’œuvres par campagne."""
    from .professional_newsletter import send_professional_campaign
    media_by_link = {link["id"]: media["media"] for media in store.get_media() for link in media["links"]}
    selected = [{**link, "_media": media_by_link.get(link["id"], "Média")} for link in chosen_links]
    result = send_professional_campaign(campaign, selected, progress_callback=progress_callback, cancel_event=cancel_event, template=template)
    with store._db_session() as c:
        c.execute('UPDATE campaigns SET last_run=?,last_status=?,sent_count=sent_count+? WHERE id=?',
                  (datetime.now(timezone.utc).isoformat(), result['message'], result['recipients'], campaign['id']))
    saved=next((x for x in campaigns() if x['id']==campaign['id']),None)
    if saved:_sync_campaign_folder(saved)
    return result
