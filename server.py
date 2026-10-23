from __future__ import annotations
import re
import threading, time, subprocess, sys
from datetime import datetime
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

@app.middleware("http")
async def revalidate_frontend(request, call_next):
    # Evite qu'un navigateur serve une ancienne version de index.html / styles.css / app.js.
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response

class SettingsPayload(BaseModel):
    schedule_enabled: bool = False
    schedule_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

class EnvPayload(BaseModel):
    values: dict[str, str | int | bool]

class TestEmailPayload(BaseModel):
    template_id: str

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

@app.post("/api/rss/check")
def rss_check():
    try: return automation.run_rss_check()
    except Exception as exc: raise HTTPException(500, f"Contrôle RSS interrompu : {exc}")

@app.get("/api/settings")
def get_settings(): return automation.settings()

@app.put("/api/settings")
def put_settings(payload: SettingsPayload):
    automation.save_settings({"schedule_enabled": str(payload.schedule_enabled).lower(), "schedule_time": payload.schedule_time})
    return {"ok": True, "settings": automation.settings(), "note": "Horaire enregistré. Le lancement planifié nécessite que le service d’ordonnancement soit actif."}

@app.get("/api/env")
def get_env(): return {"fields": automation.public_env()}

@app.put("/api/env")
def put_env(payload: EnvPayload):
    try:
        automation.save_env(payload.values)
        return {"ok": True, "fields": automation.public_env()}
    except Exception as exc: raise HTTPException(400, str(exc))

@app.post("/api/templates/test-email")
def test_template_email(payload: TestEmailPayload):
    try: return automation.send_test_email(payload.template_id)
    except Exception as exc: raise HTTPException(400, f"Envoi de test impossible : {exc}")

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
