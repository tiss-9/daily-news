from __future__ import annotations
import json, urllib.request, urllib.error, xml.etree.ElementTree as ET
from datetime import datetime, timezone
import source_store as store
DEFAULT_TEMPLATES=[
{'id':'brief-clean','name':'Briefing essentiel','description':'Sobre et compatible avec la plupart des clients mail.','html':'<div style="font-family:Arial,sans-serif;max-width:680px;margin:auto;color:#172033"><h1>{{ briefing_title }}</h1><p>{{ briefing_date }}</p><hr><div>{{ briefing_content }}</div><p style="color:#687386;font-size:12px">The Daily Briefing</p></div>'},
{'id':'brief-dark','name':'Éditorial sombre','description':'Un rendu éditorial contrasté.','html':'<div style="font-family:Arial,sans-serif;max-width:680px;margin:auto;background:#101827;color:#eef4ff;padding:28px"><p style="color:#65d8ff;letter-spacing:2px">THE DAILY BRIEFING</p><h1>{{ briefing_title }}</h1><p>{{ briefing_date }}</p><div>{{ briefing_content }}</div></div>'},
{'id':'brief-minimal','name':'Minimal','description':'Texte compact, priorité au contenu.','html':'<main style="font:16px/1.6 Arial,sans-serif;max-width:640px;margin:auto"><h2>{{ briefing_title }}</h2><small>{{ briefing_date }}</small><section>{{ briefing_content }}</section></main>'}]
def init():
 store.initialize_db()
 with store._db_session() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS email_templates(id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',html TEXT NOT NULL,updated_at TEXT NOT NULL); CREATE TABLE IF NOT EXISTS rss_checks(link_id INTEGER PRIMARY KEY,checked_at TEXT NOT NULL,result TEXT,http_status INTEGER,message TEXT NOT NULL,valid INTEGER NOT NULL DEFAULT 0); CREATE TABLE IF NOT EXISTS rss_check_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,started_at TEXT NOT NULL,finished_at TEXT,checked INTEGER NOT NULL DEFAULT 0,summary_json TEXT NOT NULL DEFAULT '{}');''')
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
  with store._db_session() as c:c.execute('INSERT INTO rss_checks VALUES(?,?,?,?,?,?) ON CONFLICT(link_id) DO UPDATE SET checked_at=excluded.checked_at,result=excluded.result,http_status=excluded.http_status,message=excluded.message,valid=excluded.valid',(x['link_id'],x['checked_at'],x['result'],x['http_status'],x['message'],int(x['valid'])))
 summary={}
 for x in results:summary[x['result']]=summary.get(x['result'],0)+1
 with store._db_session() as c:c.execute('INSERT INTO rss_check_runs(started_at,finished_at,checked,summary_json) VALUES(?,?,?,?)',(started,datetime.now(timezone.utc).isoformat(),len(results),json.dumps(summary)))
 return {'checked':len(results),'summary':summary,'results':results,'finished_at':datetime.now(timezone.utc).isoformat()}
def check_history():
 init()
 with store._db_session() as c:return {r['link_id']:dict(r) for r in c.execute('SELECT * FROM rss_checks')}
