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
  # Le statut métier du lien reflète le dernier diagnostic : seul un flux XML valide est validé.
  with store._db_session() as c:
   c.execute('INSERT INTO rss_checks VALUES(?,?,?,?,?,?) ON CONFLICT(link_id) DO UPDATE SET checked_at=excluded.checked_at,result=excluded.result,http_status=excluded.http_status,message=excluded.message,valid=excluded.valid',(x['link_id'],x['checked_at'],x['result'],x['http_status'],x['message'],int(x['valid'])))
   c.execute('UPDATE links SET status=? WHERE id=?',('Validée' if x['valid'] else 'À vérifier',x['link_id']))
   c.execute("UPDATE media SET status=CASE WHEN EXISTS(SELECT 1 FROM links WHERE media_id=media.id) AND NOT EXISTS(SELECT 1 FROM links WHERE media_id=media.id AND status != 'Validée') THEN 'Validée' ELSE 'À vérifier' END WHERE id=(SELECT media_id FROM links WHERE id=?)",(x['link_id'],))
 summary={}
 for x in results:summary[x['result']]=summary.get(x['result'],0)+1
 with store._db_session() as c:c.execute('INSERT INTO rss_check_runs(started_at,finished_at,checked,summary_json) VALUES(?,?,?,?)',(started,datetime.now(timezone.utc).isoformat(),len(results),json.dumps(summary)))
 return {'checked':len(results),'summary':summary,'results':results,'finished_at':datetime.now(timezone.utc).isoformat()}
def check_history():
 init()
 with store._db_session() as c:return {r['link_id']:dict(r) for r in c.execute('SELECT * FROM rss_checks')}

import os, smtplib, ssl, re
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
ENV_PATH = Path(__file__).resolve().parent / ".env"
ENV_FIELDS = {
 "LLM_PROVIDER": ("Fournisseur IA", "text", "gemini"),
 "GEMINI_API_KEY": ("Clé API Gemini", "secret", ""),
 "GEMINI_MODEL": ("Modèle Gemini", "text", "gemini-flash-latest"),
 "ANTHROPIC_API_KEY": ("Clé API Anthropic", "secret", ""),
 "EMAIL_SENDER": ("Adresse expéditeur", "email", ""),
 "EMAIL_PASSWORD": ("Mot de passe / clé SMTP", "secret", ""),
 "SMTP_HOST": ("Serveur SMTP", "text", "smtp.gmail.com"),
 "SMTP_PORT": ("Port SMTP", "number", "587"),
 "SMTP_USE_SSL": ("SSL SMTP direct", "boolean", "false"),
 "SMTP_USE_TLS": ("STARTTLS SMTP", "boolean", "true"),
 "TEST_EMAIL_TO": ("Adresse de réception des tests", "email", ""),
 "REQUEST_TIMEOUT": ("Délai réseau (secondes)", "number", "20"),
}
def read_env_file():
    values={}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line=line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            k,v=line.split("=",1); values[k.strip()]=v.strip().strip('"').strip("'")
    return values
def public_env():
    vals=read_env_file()
    result=[]
    for key,(label,kind,default) in ENV_FIELDS.items():
        val=vals.get(key, os.getenv(key, default))
        result.append({"key":key,"label":label,"type":kind,"configured":bool(val),"value":("" if kind=="secret" else val)})
    return result
def save_env(values):
    current=read_env_file()
    for key,value in values.items():
        if key not in ENV_FIELDS: raise ValueError("Variable non autorisée : "+key)
        if ENV_FIELDS[key][1]=="secret" and value=="": continue
        current[key]=str(value).strip()
    # Preserve unrelated variables, rewrite known keys in place and append missing ones.
    lines=[]; seen=set()
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k=line.split("=",1)[0].strip()
                if k in current:
                    lines.append(f'{k}="{current[k].replace(chr(34), chr(92)+chr(34))}"'); seen.add(k)
                else: lines.append(line)
            else: lines.append(line)
    for k,v in current.items():
        if k not in seen: lines.append(f'{k}="{v.replace(chr(34), chr(92)+chr(34))}"')
    ENV_PATH.write_text("\n".join(lines)+"\n",encoding="utf-8")
    # Update this process too; script subprocesses load .env independently.
    for k,v in values.items():
        if k in ENV_FIELDS and not (ENV_FIELDS[k][1]=="secret" and v==""):
            os.environ[k]=str(v).strip()
def render_template(html, title, date, content):
    replacements={"briefing_title":title,"briefing_date":date,"briefing_content":content}
    for key,val in replacements.items(): html=html.replace("{{ "+key+" }}",val).replace("{{"+key+"}}",val)
    return html
def send_test_email(template_id):
    from email.utils import formataddr
    import html as htmlmod
    cfg=read_env_file()
    sender=cfg.get("EMAIL_SENDER",""); password=cfg.get("EMAIL_PASSWORD","")
    recipient=cfg.get("TEST_EMAIL_TO","")
    if not sender or not password: raise ValueError("Configure EMAIL_SENDER et EMAIL_PASSWORD dans Paramètres.")
    if not recipient: raise ValueError("Renseigne TEST_EMAIL_TO dans Paramètres.")
    all_templates=templates()
    t=next((x for x in all_templates if x["id"]==template_id),None)
    if not t: raise ValueError("Template introuvable.")
    lorem="""<h2>À la une</h2><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed non risus. Suspendisse lectus tortor, dignissim sit amet, adipiscing nec, ultricies sed, dolor.</p><p><img src="https://placehold.co/640x240/png?text=The+Daily+Briefing" alt="Image de démonstration" width="640" style="max-width:100%;height:auto;border-radius:12px"></p><h2>Économie</h2><p>Curabitur ligula sapien, tincidunt non, euismod vitae, posuere imperdiet, leo. Maecenas malesuada. Praesent congue erat at massa.</p><p><img src="https://placehold.co/640x180/jpg?text=Placeholder+image" alt="Illustration de démonstration" width="640" style="max-width:100%;height:auto;border-radius:12px"></p><p>Integer tincidunt. Cras dapibus. Vivamus elementum semper nisi.</p>"""
    html=render_template(t["html"],"Votre briefing de test",datetime.now().strftime("%d/%m/%Y"),lorem)
    msg=MIMEMultipart("alternative"); msg["Subject"]="[TEST] The Daily Briefing — aperçu template"; msg["From"]=sender; msg["To"]=recipient
    msg.attach(MIMEText("Ceci est un e-mail de test de The Daily Briefing.", "plain","utf-8"))
    msg.attach(MIMEText(html,"html","utf-8"))
    host=cfg.get("SMTP_HOST","smtp.gmail.com"); port=int(cfg.get("SMTP_PORT","587"))
    if cfg.get("SMTP_USE_SSL","false").lower()=="true":
        with smtplib.SMTP_SSL(host,port,timeout=20,context=ssl.create_default_context()) as server:
            server.login(sender,password); server.send_message(msg)
    else:
        with smtplib.SMTP(host,port,timeout=20) as server:
            server.ehlo()
            if cfg.get("SMTP_USE_TLS","true").lower()=="true": server.starttls(context=ssl.create_default_context()); server.ehlo()
            server.login(sender,password); server.send_message(msg)
    return {"ok":True,"recipient":recipient,"template":t["name"]}
