from __future__ import annotations
import re
import json
import threading, time, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import source_store as store
import automation

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
app = FastAPI(title="The Daily Briefing API", version="1.0.0")

_rss_job = {"running": False, "total": 0, "completed": 0, "results": [], "started_at": None, "finished_at": None, "error": None}
_rss_job_lock = threading.Lock()

@app.middleware("http")
async def revalidate_frontend(request, call_next):
    # Evite qu'un navigateur serve une ancienne version de index.html / styles.css / app.js.
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


class EnvPayload(BaseModel):
    values: dict[str, str | bool]

ENV_FIELDS = {
    "LLM_PROVIDER": ("Fournisseur IA", "text"), "GEMINI_API_KEY": ("Clé API Gemini", "secret"),
    "GEMINI_MODEL": ("Modèle Gemini", "text"), "ANTHROPIC_API_KEY": ("Clé API Anthropic", "secret"),
    "EMAIL_SENDER": ("Adresse expéditeur", "text"), "EMAIL_PASSWORD": ("Mot de passe e-mail", "secret"),
    "SMTP_HOST": ("Serveur SMTP", "text"), "SMTP_PORT": ("Port SMTP", "number"),
    "SMTP_USE_SSL": ("Utiliser SSL", "boolean"), "SMTP_USE_TLS": ("Utiliser STARTTLS", "boolean"),
    "TEST_EMAIL_TO": ("Destinataire des e-mails de test", "text"), "REQUEST_TIMEOUT": ("Délai réseau (secondes)", "number")
}

def _env_path(): return ROOT / ".env"
def _read_env():
    data = {}
    if _env_path().exists():
        for line in _env_path().read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k,v=line.split("=",1); data[k.strip()]=v.strip().strip('"').strip("'")
    return data

@app.get("/api/env")
def get_env():
    values=_read_env(); out={}
    for key,(label,kind) in ENV_FIELDS.items():
        value=values.get(key, "")
        out[key]={"label":label,"type":kind,"configured":bool(value) if kind=="secret" else None,"value":"" if kind=="secret" else value}
    return {"fields":out}

@app.put("/api/env")
def put_env(payload: EnvPayload):
    values=_read_env()
    for key,value in payload.values.items():
        if key not in ENV_FIELDS: continue
        if ENV_FIELDS[key][1]=="secret" and not str(value).strip(): continue
        values[key]=str(value).lower() if isinstance(value,bool) else str(value).strip()
    _env_path().write_text("# Variables The Daily Briefing — géré depuis Paramètres\n"+"\n".join(f"{k}={v}" for k,v in values.items())+"\n",encoding="utf-8")
    return {"ok":True,"message":"Variables enregistrées. Redémarre le serveur pour appliquer les changements de processus."}

class SettingsPayload(BaseModel):
    schedule_enabled: bool = False
    schedule_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

class CampaignPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    template_id: str = Field(default="classic", min_length=1, max_length=80)
    frequency: str = Field(default="daily", pattern="^(daily|weekly|weekdays|custom)$")
    send_time: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekdays: list[int] = []
    recipients: str = ""
    media_ids: list[int] = []
    link_ids: list[int] = []
    enabled: bool = False

class TemplatePayload(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    html: str = Field(min_length=1, max_length=100000)

class AddLink(BaseModel):
    url: str = Field(min_length=8, max_length=3000)
    source_type: str = Field(pattern="^(France|International)$")
    media: str | None = None
    topic: str = ""

class UpdateLink(BaseModel):
    url: str | None = Field(default=None, max_length=3000)
    topic: str | None = Field(default=None, max_length=300)
    status: str | None = Field(default=None, pattern="^(Validée|À vérifier)$")

class AddMediaLink(BaseModel):
    url: str = Field(min_length=8, max_length=3000)
    topic: str = ""

def infer_media_from_url(raw_url: str) -> str:
    parsed = urlparse(raw_url.strip())
    host = (parsed.hostname or "").lower()
    known = {
        "www.francetvinfo.fr": "Franceinfo", "francetvinfo.fr": "Franceinfo",
        "www.lemonde.fr": "Le Monde", "lemonde.fr": "Le Monde",
        "www.lesechos.fr": "Les Échos", "lesechos.fr": "Les Échos",
        "www.reuters.com": "Reuters", "reuters.com": "Reuters",
        "www.bbc.co.uk": "BBC News", "feeds.bbci.co.uk": "BBC News", "bbc.com": "BBC News",
        "www.ft.com": "Financial Times", "ft.com": "Financial Times",
        "www.economist.com": "The Economist", "economist.com": "The Economist",
        "www.theguardian.com": "The Guardian", "theguardian.com": "The Guardian",
        "www.bfmtv.com": "BFM", "bfmtv.com": "BFM",
        "www.lefigaro.fr": "Le Figaro", "lefigaro.fr": "Le Figaro",
        "www.latribune.fr": "La Tribune", "latribune.fr": "La Tribune",
        "www.boursorama.com": "Boursorama", "boursorama.com": "Boursorama",
        "www.contrepoints.org": "Contrepoints", "contrepoints.org": "Contrepoints",
    }
    if host in {"news.google.com", "news.google.fr"}:
        query = parse_qs(parsed.query).get("q", [""])[0]
        decoded = unquote(query).lower()
        match = re.search(r"site:([^ +&]+)", decoded)
        if match:
            site = match.group(1).split("/")[0].removeprefix("www.")
            aliases = {"reuters.com":"Reuters", "francetvinfo.fr":"Franceinfo", "lesechos.fr":"Les Échos", "lemonde.fr":"Le Monde", "boursorama.com":"Boursorama", "latribune.fr":"La Tribune", "independent.co.uk":"The Independent", "economist.com":"The Economist", "contrepoints.org":"Contrepoints", "lalettreliberale.fr":"La Lettre Libérale", "lepoint.fr":"Le Point"}
            if site in aliases: return aliases[site]
            return site.split(".")[0].replace("-", " ").title()
    if host in known: return known[host]
    domain = host.removeprefix("www.").split(":")[0]
    label = domain.split(".")[0].replace("-", " ").title()
    return label or "Nouveau média"

def infer_topic(url: str) -> str:
    parsed = urlparse(url.strip())
    path_topic = parsed.path.rstrip("/").split("/")[-1].replace("_", " ").replace("-", " ").strip()
    return path_topic.title() if path_topic and "." not in path_topic else "Flux RSS"

def safe_error(exc: Exception) -> HTTPException:
    message = str(exc)
    if "UNIQUE constraint failed" in message:
        message = "Ce lien existe déjà pour ce média."
    return HTTPException(status_code=400, detail=message or "Opération impossible.")

@app.get("/api/health")
def health():
    store.initialize_db()
    media = store.get_media()
    return {"ok": True, "database": str(store.DB_PATH), "media": len(media), "links": sum(len(m["links"]) for m in media)}

@app.get("/api/sources")
def get_sources():
    media = store.get_media()
    checks = automation.check_history()
    for m in media:
        for link in m["links"]:
            link["check"] = checks.get(link["id"])
    links = [l for m in media for l in m["links"]]
    return {"media": media, "stats": {
        "media": len(media), "links": len(links),
        "verified": sum(l.get("status") == "Validée" for l in links),
        "pending": sum(l.get("status") != "Validée" for l in links),
        "media_pending": sum(m["status"] != "Validée" for m in media),
        "france": sum(m["type"] == "France" for m in media),
        "international": sum(m["type"] == "International" for m in media),
    }}

@app.get("/api/rss/checks")
def rss_checks():
    return {"checks": automation.check_history()}

def _run_rss_job():
    global _rss_job
    try:
        links = [l for m in store.get_media() for l in m["links"]]
        started = datetime.now(timezone.utc).isoformat()
        with _rss_job_lock:
            _rss_job.update({"running": True, "total": len(links), "completed": 0, "results": [], "started_at": started, "finished_at": None, "error": None})
        summary = {}
        for link in links:
            result = automation.check_feed(link)
            with store._db_session() as c:
                c.execute('INSERT INTO rss_checks VALUES(?,?,?,?,?,?) ON CONFLICT(link_id) DO UPDATE SET checked_at=excluded.checked_at,result=excluded.result,http_status=excluded.http_status,message=excluded.message,valid=excluded.valid', (result['link_id'], result['checked_at'], result['result'], result['http_status'], result['message'], int(result['valid'])))
            with store._db_session() as c:
                c.execute("UPDATE links SET status=? WHERE id=?", ("Validée" if result['valid'] else "À vérifier", result['link_id']))
            summary[result['result']] = summary.get(result['result'], 0) + 1
            with _rss_job_lock:
                _rss_job['completed'] += 1
                _rss_job['results'].append(result)
        finished = datetime.now(timezone.utc).isoformat()
        with store._db_session() as c:
            c.execute('INSERT INTO rss_check_runs(started_at,finished_at,checked,summary_json) VALUES(?,?,?,?)', (started, finished, len(links), json.dumps(summary)))
        with _rss_job_lock:
            _rss_job.update({"running": False, "summary": summary, "finished_at": finished})
    except Exception as exc:
        with _rss_job_lock: _rss_job.update({"running": False, "error": str(exc)})

@app.post("/api/rss/check")
def rss_check():
    with _rss_job_lock:
        if _rss_job.get("running"):
            return {"started": True, "job": dict(_rss_job)}
        _rss_job.update({"running": True, "total": 0, "completed": 0, "results": [], "error": None})
    threading.Thread(target=_run_rss_job, daemon=True).start()
    return {"started": True}

@app.get("/api/rss/check-progress")
def rss_check_progress():
    with _rss_job_lock:
        return dict(_rss_job)

@app.get("/api/settings")
def get_settings(): return automation.settings()

@app.put("/api/settings")
def put_settings(payload: SettingsPayload):
    automation.save_settings({"schedule_enabled": str(payload.schedule_enabled).lower(), "schedule_time": payload.schedule_time})
    return {"ok": True, "settings": automation.settings(), "note": "Horaire enregistré. Le lancement planifié nécessite que le service d’ordonnancement soit actif."}

@app.get("/api/campaigns")
def get_campaigns():
    return {"campaigns": automation.campaigns()}

@app.post("/api/campaigns")
def create_campaign(payload: CampaignPayload):
    try:
        return {"ok": True, "campaign": automation.save_campaign(payload.model_dump())}
    except Exception as exc:
        raise safe_error(exc)

@app.put("/api/campaigns/{campaign_id}")
def update_campaign(campaign_id: int, payload: CampaignPayload):
    try:
        return {"ok": True, "campaign": automation.save_campaign(payload.model_dump(), campaign_id)}
    except Exception as exc:
        raise safe_error(exc)

@app.delete("/api/campaigns/{campaign_id}")
def remove_campaign(campaign_id: int):
    try:
        automation.delete_campaign(campaign_id)
        return {"ok": True}
    except Exception as exc:
        raise safe_error(exc)

@app.post("/api/campaigns/{campaign_id}/test")
def test_campaign(campaign_id: int):
    campaign = next((x for x in automation.campaigns() if x["id"] == campaign_id), None)
    if not campaign: raise HTTPException(404, "Automatisation introuvable.")
    media = store.get_media()
    links = [l for m in media for l in m["links"]]
    selected = set(campaign["link_ids"])
    media_ids = set(campaign["media_ids"])
    chosen = [l for m in media for l in m["links"] if l["id"] in selected or m["id"] in media_ids]
    template = next((t for t in automation.templates() if t["id"] == campaign["template_id"]), None)
    if not template: raise HTTPException(400, "Le template sélectionné n’existe plus.")
    if not chosen:
        automation.mark_campaign_test(campaign_id, "Échec : aucune source sélectionnée")
        raise HTTPException(400, "Sélectionne au moins un média ou un lien RSS avant le test.")
    results = [automation.check_feed(l) for l in chosen]
    valid = sum(bool(r["valid"]) for r in results)
    status = f"Test des sources terminé : {valid}/{len(results)} flux valides. Aucun e-mail envoyé."
    automation.mark_campaign_test(campaign_id, status)
    return {"ok": True, "message": status, "checked": len(results), "valid": valid, "results": results, "template": template["name"]}

@app.get("/api/templates")
def get_templates(): return {"templates": automation.templates(), "tags": ["{{ briefing_title }}", "{{ briefing_date }}", "{{ briefing_content }}"]}

@app.put("/api/templates/{template_id}")
def put_template(template_id: str, payload: TemplatePayload):
    if template_id != payload.id: raise HTTPException(400, "Identifiant du modèle incohérent.")
    automation.save_template(payload.id, payload.name, payload.description, payload.html)
    return {"ok": True}

@app.post("/api/links")
def add_link(payload: AddLink):
    url = payload.url.strip()
    if urlparse(url).scheme not in {"http", "https"} or not urlparse(url).hostname:
        raise HTTPException(400, "L’URL doit être une adresse HTTP ou HTTPS valide.")
    media = (payload.media or "").strip() or infer_media_from_url(url)
    topic = payload.topic.strip() or infer_topic(url)
    try:
        store.add_link(media, payload.source_type, url, topic, "À vérifier")
        return {"ok": True, "media": media, "topic": topic}
    except Exception as exc:
        raise safe_error(exc)

@app.post("/api/media/{media_id}/links")
def add_link_to_media(media_id: int, payload: AddMediaLink):
    media = next((m for m in store.get_media() if m["id"] == media_id), None)
    if not media: raise HTTPException(404, "Média introuvable.")
    url = payload.url.strip()
    if urlparse(url).scheme not in {"http", "https"} or not urlparse(url).hostname:
        raise HTTPException(400, "L’URL doit être une adresse HTTP ou HTTPS valide.")
    try:
        store.add_link(media["media"], media["type"], url, payload.topic.strip() or infer_topic(url), "À vérifier")
        return {"ok": True}
    except Exception as exc:
        raise safe_error(exc)

@app.patch("/api/links/{link_id}")
def update_link(link_id: int, payload: UpdateLink):
    try:
        store.update_link(link_id, url=payload.url, topic=payload.topic, status=payload.status)
        return {"ok": True}
    except Exception as exc:
        raise safe_error(exc)

@app.delete("/api/links/{link_id}")
def delete_link(link_id: int):
    store.delete_link(link_id)
    return {"ok": True}

@app.delete("/api/media/{media_id}")
def delete_media(media_id: int):
    store.delete_media(media_id)
    return {"ok": True}

@app.get("/api/backup")
def backup():
    data = store.get_database_bytes()
    path = ROOT / "daily_briefing_sources_backup.db"
    path.write_bytes(data)
    return FileResponse(path, filename="daily_briefing_sources_backup.db", media_type="application/x-sqlite3", background=None)

@app.post("/api/restore")
async def restore(file: UploadFile = File(...)):
    data = await file.read()
    try:
        store.restore_database(data)
        threading.Thread(target=automation.run_rss_check, daemon=True).start()
        return {"ok": True, "message": "Sauvegarde restaurée. Une copie de sécurité a été conservée."}
    except Exception as exc:
        raise safe_error(exc)

_worker_started = False

def _background_worker():
    last_run_day = None
    last_rss_day = None
    # Processus local : doit rester actif pour déclencher les tâches programmées.
    while True:
        try:
            now = datetime.now()
            if last_rss_day != now.date():
                try: automation.run_rss_check()
                except Exception: pass
                last_rss_day = now.date()
            config = automation.settings()
            if config.get("schedule_enabled") == "true" and config.get("schedule_time") == now.strftime("%H:%M") and last_run_day != now.date():
                script = ROOT / "daily_briefing_script.py"
                if script.exists():
                    subprocess.Popen([sys.executable, str(script)], cwd=str(ROOT))
                    last_run_day = now.date()
        except Exception:
            pass
        time.sleep(30)

@app.on_event("startup")
def startup_tasks():
    # Initialisation et contrôle réseau en arrière-plan : ne bloque pas le démarrage HTTP.
    automation.init()
    threading.Thread(target=_background_worker, daemon=True, name="daily-briefing-automation").start()

app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
