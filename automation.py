from __future__ import annotations
import re, json, urllib.request, urllib.error, xml.etree.ElementTree as ET
from datetime import datetime, timezone
import source_store as store
DEFAULT_TEMPLATES=[
{'id':'classic','name':'Classic — The Daily Briefing','description':'Template éditorial historique : fond ivoire, titre serif, séparateurs fins et largeur 730 px. Le contenu JSON est injecté dans {{ briefing_content }}.','html':'<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml"><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>{{ briefing_title }}</title>\n<style type="text/css">body,table,td,p,a{-webkit-text-size-adjust:100%;-ms-text-size-adjust:100%}table{border-collapse:collapse!important}body{margin:0!important;padding:0!important;width:100%!important;background:#fcf5eb;font-family:Arial,sans-serif;color:#291f13}.wrapper{width:730px;max-width:730px}@media only screen and (max-width:599px){.wrapper{width:100%!important;max-width:100%!important}.side{width:15px!important}.pad{padding-left:15px!important;padding-right:15px!important}}</style></head>\n<body style="margin:0;padding:0;background:#fcf5eb;color:#291f13;font-family:Arial,sans-serif"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#fcf5eb"><tr><td align="center"><table role="presentation" class="wrapper" width="730" cellspacing="0" cellpadding="0" bgcolor="#fcf5eb" style="width:730px;max-width:730px">\n<tr><td align="center" style="padding:50px 20px 25px"><div style="font-family:Georgia,\'Times New Roman\',serif;font-size:40px;line-height:1.15;color:#291f13;text-transform:uppercase;letter-spacing:1px">THE DAILY BRIEFING</div><div style="font-size:12px;letter-spacing:2px;text-transform:uppercase;color:#786855;margin-top:12px">{{ briefing_date }}</div></td></tr>\n<tr><td class="pad" style="padding:0 60px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td height="1" bgcolor="#291f13"></td></tr><tr><td align="center" style="padding:15px 10px;font-size:14px;line-height:1.5;letter-spacing:1.2px;text-transform:uppercase;color:#554330">{{ briefing_title }}</td></tr><tr><td height="1" bgcolor="#291f13"></td></tr></table></td></tr>\n<tr><td style="padding:30px 0 10px">{{ briefing_content }}</td></tr>\n<tr><td align="center" style="padding:35px 60px 40px;border-top:1px solid #291f13;font-size:13px;line-height:1.6;color:#786855;text-align:center">Cet e-mail est généré automatiquement, mais tu peux y répondre pour commenter l’actualité et suggérer des améliorations.<br><strong style="display:inline-block;margin-top:8px;color:#554330">— The Daily Briefing</strong></td></tr>\n</table></td></tr></table></body></html>'},
{'id':'brief-clean','name':'Briefing essentiel','description':'Sobre et compatible avec la plupart des clients mail.','html':'<div style="font-family:Arial,sans-serif;max-width:680px;margin:auto;color:#172033"><h1>{{ briefing_title }}</h1><p>{{ briefing_date }}</p><hr><div>{{ briefing_content }}</div><p style="color:#687386;font-size:12px">The Daily Briefing</p></div>'},
{'id':'brief-dark','name':'Éditorial sombre','description':'Un rendu éditorial contrasté.','html':'<div style="font-family:Arial,sans-serif;max-width:680px;margin:auto;background:#101827;color:#eef4ff;padding:28px"><p style="color:#65d8ff;letter-spacing:2px">THE DAILY BRIEFING</p><h1>{{ briefing_title }}</h1><p>{{ briefing_date }}</p><div>{{ briefing_content }}</div></div>'},
{'id':'brief-minimal','name':'Minimal','description':'Texte compact, priorité au contenu.','html':'<main style="font:16px/1.6 Arial,sans-serif;max-width:640px;margin:auto"><h2>{{ briefing_title }}</h2><small>{{ briefing_date }}</small><section>{{ briefing_content }}</section></main>'}]
def init():
 store.initialize_db()
 with store._db_session() as c:
  c.executescript('''CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE IF NOT EXISTS email_templates(id TEXT PRIMARY KEY,name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',html TEXT NOT NULL,updated_at TEXT NOT NULL); CREATE TABLE IF NOT EXISTS rss_checks(link_id INTEGER PRIMARY KEY,checked_at TEXT NOT NULL,result TEXT,http_status INTEGER,message TEXT NOT NULL,valid INTEGER NOT NULL DEFAULT 0); CREATE TABLE IF NOT EXISTS rss_check_runs(id INTEGER PRIMARY KEY AUTOINCREMENT,started_at TEXT NOT NULL,finished_at TEXT,checked INTEGER NOT NULL DEFAULT 0,summary_json TEXT NOT NULL DEFAULT '{}'); CREATE TABLE IF NOT EXISTS campaigns(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL UNIQUE,edition TEXT NOT NULL DEFAULT 'France',template_id TEXT NOT NULL DEFAULT 'classic',frequency TEXT NOT NULL DEFAULT 'daily',send_time TEXT NOT NULL DEFAULT '08:00',weekdays TEXT NOT NULL DEFAULT '[]',recipients TEXT NOT NULL DEFAULT '',media_ids TEXT NOT NULL DEFAULT '[]',link_ids TEXT NOT NULL DEFAULT '[]',enabled INTEGER NOT NULL DEFAULT 0,last_run TEXT,last_status TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);''')
  cols={row['name'] for row in c.execute('PRAGMA table_info(campaigns)')}
  if 'sent_count' not in cols: c.execute('ALTER TABLE campaigns ADD COLUMN sent_count INTEGER NOT NULL DEFAULT 0')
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


def campaigns():
 init()
 with store._db_session() as c:
  rows=[dict(r) for r in c.execute('SELECT * FROM campaigns ORDER BY name')]
 for r in rows:
  for k in ('weekdays','media_ids','link_ids'):
   try:r[k]=json.loads(r[k])
   except Exception:r[k]=[]
  r['enabled']=bool(r['enabled'])
 return rows

def save_campaign(data, campaign_id=None):
 init()
 now=datetime.now(timezone.utc).isoformat()
 vals=(data['name'].strip(),data.get('edition','France'),data.get('template_id','classic'),data.get('frequency','daily'),data.get('send_time','08:00'),json.dumps(data.get('weekdays',[])),data.get('recipients','').strip(),json.dumps(data.get('media_ids',[])),json.dumps(data.get('link_ids',[])),int(bool(data.get('enabled'))),now)
 with store._db_session() as c:
  if campaign_id:
   cur=c.execute('UPDATE campaigns SET name=?,edition=?,template_id=?,frequency=?,send_time=?,weekdays=?,recipients=?,media_ids=?,link_ids=?,enabled=?,updated_at=? WHERE id=?',(*vals,campaign_id))
   if not cur.rowcount: raise ValueError('Automatisation introuvable.')
  else:
   c.execute('INSERT INTO campaigns(name,edition,template_id,frequency,send_time,weekdays,recipients,media_ids,link_ids,enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(*vals[:-1],now,now))
 return next(x for x in campaigns() if x['name']==data['name'].strip())

def delete_campaign(campaign_id):
 init()
 with store._db_session() as c:
  cur=c.execute('DELETE FROM campaigns WHERE id=?',(campaign_id,))
  if not cur.rowcount: raise ValueError('Automatisation introuvable.')

def mark_campaign_test(campaign_id, status):
 with store._db_session() as c:c.execute('UPDATE campaigns SET last_run=?,last_status=? WHERE id=?',(datetime.now(timezone.utc).isoformat(),status,campaign_id))


def send_campaign_now(campaign, chosen_links, template):
    """Build and send the selected campaign immediately, independent of its schedule."""
    import os, smtplib, ssl, html
    from pathlib import Path
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    import urllib.request
    recipients = [x.strip() for x in (campaign.get('recipients') or '').split(',') if x.strip()]
    if not recipients:
        raise ValueError("Aucun destinataire n'est configuré pour cette campagne.")
    # Lire le .env du dossier du projet à chaque envoi : le processus serveur
    # peut avoir été lancé avant la dernière modification de ce fichier.
    env_path = Path(__file__).resolve().parent / '.env'
    file_values = {}
    if env_path.is_file():
        for raw_line in env_path.read_text(encoding='utf-8-sig').splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('\"', "'"):
                value = value[1:-1]
            file_values[key.strip()] = value
    def config_value(key, default=''):
        # .env du projet prioritaire, environnement système en solution de repli.
        return file_values.get(key, os.getenv(key, default)).strip()
    sender = config_value('EMAIL_SENDER')
    password = config_value('EMAIL_PASSWORD')
    host = config_value('SMTP_HOST', 'smtp.gmail.com') or 'smtp.gmail.com'
    port = int(config_value('SMTP_PORT', '587') or '587')
    use_ssl = config_value('SMTP_USE_SSL', 'false').lower() == 'true'
    # SMTP AUTH n'est disponible chez Gmail qu'après STARTTLS sur le port 587.
    # Forcer STARTTLS sur 587 même si un ancien .env contient SMTP_USE_TLS=false.
    use_tls = config_value('SMTP_USE_TLS', 'true').lower() == 'true' or (port == 587 and not use_ssl)
    if use_ssl and use_tls:
        raise ValueError('Configuration SMTP incohérente : active SSL ou STARTTLS, pas les deux.')
    if not sender or not password:
        raise ValueError("Configure EMAIL_SENDER et EMAIL_PASSWORD dans Paramètres avant l'envoi.")
    articles=[]
    for link in chosen_links:
        try:
            req=urllib.request.Request(link['url'],headers={'User-Agent':'TheDailyBriefing/1.0','Accept':'application/rss+xml, application/atom+xml, application/xml, text/xml, */*'})
            with urllib.request.urlopen(req, timeout=int(config_value('REQUEST_TIMEOUT', '12') or '12')) as response: body=response.read(1_500_000)
            root=ET.fromstring(body)
            for node in root.iter():
                if node.tag.lower().endswith(('item','entry')):
                    def child(suffix):
                        for ch in node:
                            if ch.tag.lower().endswith(suffix):
                                return (ch.text or ch.attrib.get('href') or '').strip()
                        return ''
                    title=child('title'); url=child('link'); desc=child('description') or child('summary')
                    if title:
                        articles.append((title,url or link['url'],desc,link.get('topic') or link.get('url')))
                    if len(articles)>=60: break
        except Exception:
            continue
        if len(articles)>=60: break
    if not articles:
        raise ValueError("Aucun article n'a pu être récupéré depuis les flux sélectionnés. Vérifie les URL RSS.")
    content='<div style="font-family:Arial,sans-serif">'+''.join(f'<article style="padding:16px 0;border-bottom:1px solid #ddd"><small>{html.escape(str(source))}</small><h2 style="font-size:19px"><a href="{html.escape(url,quote=True)}">{html.escape(title)}</a></h2><p>{html.escape(re.sub("<[^>]+>", " ", desc)[:500])}</p></article>' for title,url,desc,source in articles)+'</div>'
    date=datetime.now().astimezone().strftime('%d/%m/%Y')
    body=template['html'].replace('{{ briefing_title }}',html.escape(campaign['name'])).replace('{{ briefing_date }}',date).replace('{{ briefing_content }}',content)
    message_subject=f"The Daily Briefing — {campaign['name']} — {date}"
    smtp_cls=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    context=ssl.create_default_context()
    with smtp_cls(host, port, timeout=30) as server:
        if use_tls and not use_ssl:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
        # Refuser explicitement une connexion non chiffrée pour éviter un login SMTP en clair.
        if not use_ssl and not use_tls:
            raise ValueError('SMTP non sécurisé : active STARTTLS (recommandé, port 587) ou SSL (port 465).')
        server.login(sender,password)
        for recipient in recipients:
            msg=MIMEMultipart('alternative'); msg['Subject']=message_subject; msg['From']=sender; msg['To']=recipient
            msg.attach(MIMEText(body,'html','utf-8')); server.sendmail(sender,[recipient],msg.as_string())
    status=f"Envoi manuel réussi : {len(recipients)} destinataire(s), {len(articles)} article(s)."
    with store._db_session() as c:
        c.execute('UPDATE campaigns SET last_run=?,last_status=?,sent_count=sent_count+? WHERE id=?',(datetime.now(timezone.utc).isoformat(),status,len(recipients),campaign['id']))
    return {'message':status,'recipients':len(recipients),'articles':len(articles)}
