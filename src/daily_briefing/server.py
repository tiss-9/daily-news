from __future__ import annotations
import re
import sqlite3
import json
import traceback
import logging
import threading, time, subprocess, sys, smtplib, ssl, os, html
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import source_store as store, automation, update_preset_groups, classic_design, storage, llm_service, user_mail, backup_service

ROOT = storage.PROJECT_ROOT
WEB = ROOT / "web"
app = FastAPI(title="The Daily Briefing API", version="1.0.0")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("daily_briefing")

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
    "LLM_CHAIN": ("Chaîne de modèles IA (ordre de repli)", "chain"),
    "GEMINI_API_KEY": ("Clé API Gemini (gratuite)", "secret"),
    "GOOGLE_CLIENT_ID": ("Connexion Google : identifiant client OAuth", "text"),
    "GOOGLE_CLIENT_SECRET": ("Connexion Google : secret client OAuth", "secret"),
    "OPENROUTER_API_KEY": ("Clé API OpenRouter (gratuite)", "secret"),
    "NVIDIA_API_KEY": ("Clé API NVIDIA NIM (gratuite)", "secret"),
    "COHERE_API_KEY": ("Clé API Cohere (essai gratuit)", "secret"),
    "CLOUDFLARE_API_TOKEN": ("Jeton API Cloudflare Workers AI (gratuit)", "secret"),
    "CLOUDFLARE_ACCOUNT_ID": ("Identifiant de compte Cloudflare", "text"),
    "GROQ_API_KEY": ("Clé API Groq (gratuite)", "secret"),
    "ANTHROPIC_API_KEY": ("Clé API Anthropic (payante, optionnelle)", "secret"),
    "CUSTOM_LLM_BASE_URL": ("Autre service IA : adresse de l'API (compatible OpenAI)", "text"),
    "CUSTOM_LLM_API_KEY": ("Autre service IA : clé API", "secret"),
    "GEMINI_API_VERSION": ("Version de l'API Gemini (v1beta par défaut)", "text"),
    "LLM_PROVIDER": ("Ancien réglage : fournisseur (ignoré si la chaîne est remplie)", "text"),
    "GEMINI_MODEL": ("Ancien réglage : modèle Gemini (ignoré si la chaîne est remplie)", "text"),
    "EMAIL_SENDER": ("Adresse expéditeur", "text"), "EMAIL_PASSWORD": ("Mot de passe e-mail", "secret"),
    "SMTP_HOST": ("Serveur SMTP", "text"), "SMTP_PORT": ("Port SMTP", "number"),
    "SMTP_USE_SSL": ("Utiliser SSL", "boolean"), "SMTP_USE_TLS": ("Utiliser STARTTLS", "boolean"),
    "TEST_EMAIL_TO": ("Destinataire des e-mails de test", "text"), "REQUEST_TIMEOUT": ("Délai réseau (secondes)", "number"),
    "BACKUP_EMAIL_TO": ("Sauvegarde nocturne : envoyer une copie chiffrée à cette adresse", "text"),
    "BACKUP_PASSPHRASE": ("Sauvegarde nocturne : phrase secrète de chiffrement (à noter ailleurs !)", "secret"),
    "BACKUP_TIME": ("Sauvegarde nocturne : heure (HH:MM, 03:30 par défaut)", "text"),
    "BACKUP_KEEP": ("Sauvegarde nocturne : nombre de copies gardées sur la VM (14 par défaut)", "number"),
    "CATCHUP_MINUTES": ("Rattrapage d'un envoi manqué : délai maximal en minutes (360 par défaut)", "number")
}

_activity_log_lock = threading.Lock()
_failure_count_cache = {'stamp': None, 'counts': {}}

def _log_event(kind, message, details=None):
    entry={"time":datetime.now().astimezone().isoformat(timespec="seconds"),"kind":kind,"message":str(message),"details":details or {}}
    level = logging.ERROR if str(kind).startswith("error") else logging.INFO
    logger.log(level, "[%s] %s | details=%s", kind, message, json.dumps(details or {}, ensure_ascii=False, default=str))
    try:
        path=storage.activity_log_path()
        with _activity_log_lock, path.open("a",encoding="utf-8") as f:
            f.write(json.dumps(entry,ensure_ascii=False)+"\n")
    except OSError:
        logger.exception('Impossible de conserver le journal d’activité')
    return entry


def _activity_entries_reverse(before: int | None = None):
    """Read the append-only log newest first without loading the whole file."""
    path = storage.activity_log_path()
    if not path.exists(): return
    with path.open('rb') as stream:
        stream.seek(0, 2)
        position, tail = stream.tell(), b''
        if before is not None: position = max(0, min(position, before))
        while position:
            size = min(65536, position)
            position -= size
            stream.seek(position)
            data = stream.read(size) + tail
            chunks = data.split(b'\n')
            tail = chunks.pop(0)
            cursor = position + len(data)
            for line in reversed(chunks):
                cursor -= len(line)
                start = cursor
                cursor -= 1
                if not line: continue
                try: row = json.loads(line.decode('utf-8'))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    row = {'time':'', 'kind':'RAW', 'message':line.decode('utf-8', errors='replace'), 'details':{}}
                if isinstance(row, dict): yield start, row
        if tail:
            try: row = json.loads(tail.decode('utf-8'))
            except (UnicodeDecodeError, json.JSONDecodeError):
                row = {'time':'', 'kind':'RAW', 'message':tail.decode('utf-8', errors='replace'), 'details':{}}
            if isinstance(row, dict): yield 0, row


@app.get("/api/activity-logs")
def get_activity_logs(campaign_id: int | None = None, before: int | None = None, limit: int = 50):
    limit = max(1, min(limit, 200))
    rows = []
    for position, row in _activity_entries_reverse(before):
        if campaign_id is not None and str((row.get('details') or {}).get('campaign_id', '')) != str(campaign_id):
            continue
        rows.append((position, row))
        if len(rows) > limit: break
    more = len(rows) > limit
    page = rows[:limit]
    return {'logs': [row for _, row in page], 'has_more': more,
            'next_before': page[-1][0] if page else None}


def _campaign_failure_counts():
    path = storage.activity_log_path()
    try:
        stat = path.stat()
        stamp = (str(path), stat.st_size, stat.st_mtime_ns)
    except FileNotFoundError:
        return {}
    if _failure_count_cache['stamp'] == stamp:
        return dict(_failure_count_cache['counts'])
    counts = {}
    for _, row in _activity_entries_reverse():
        if row.get('kind') not in ('error-manual-send', 'error-scheduled-send'): continue
        campaign_id = (row.get('details') or {}).get('campaign_id')
        if campaign_id is None: continue
        key = str(campaign_id)
        counts[key] = counts.get(key, 0) + 1
    _failure_count_cache.update(stamp=stamp, counts=counts)
    return counts

@app.post("/api/env/test-email")
def send_env_test_email():
    # Toutes les erreurs, y compris les paramètres manquants, doivent apparaître
    # dans le journal pour éviter les messages génériques côté interface.
    recipient = sender = host = ""
    port = None
    stage = "lecture de la configuration"
    try:
        cfg = _read_env()
        recipient = cfg.get("TEST_EMAIL_TO", "").strip()
        sender = cfg.get("EMAIL_SENDER", "").strip()
        password = cfg.get("EMAIL_PASSWORD", "").strip()
        host = (cfg.get("SMTP_HOST") or "smtp.gmail.com").strip()
        stage = "validation de la configuration"
        if not recipient:
            raise ValueError("TEST_EMAIL_TO est vide : renseigne le destinataire dans Paramètres.")
        if not sender:
            raise ValueError("EMAIL_SENDER est vide : renseigne l'adresse expéditeur dans Paramètres.")
        if not password:
            raise ValueError("EMAIL_PASSWORD est vide : renseigne le mot de passe d'application dans Paramètres.")
        use_ssl = cfg.get("SMTP_USE_SSL", "false").lower() == "true"
        use_tls = cfg.get("SMTP_USE_TLS", "true").lower() == "true"
        raw_port = (cfg.get("SMTP_PORT") or "").strip()
        if not raw_port:
            raw_port = "465" if use_ssl else "587"
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            raise ValueError("SMTP_PORT doit être un nombre (465 pour SSL ou 587 pour STARTTLS).")
        if not 1 <= port <= 65535:
            raise ValueError("SMTP_PORT doit être compris entre 1 et 65535.")
        # Comme l'envoi manuel : Gmail sur le port 587 impose STARTTLS,
        # même si une ancienne configuration contient SMTP_USE_TLS=false.
        use_tls = use_tls or (port == 587 and not use_ssl)
        if use_ssl and use_tls:
            raise ValueError("Configuration SMTP incohérente : active SSL ou STARTTLS, pas les deux.")
        if not use_ssl and not use_tls:
            raise ValueError("SMTP non sécurisé : active STARTTLS (port 587) ou SSL (port 465).")
        stage = "construction du message"
        today = datetime.now().astimezone().strftime("%d/%m/%Y")
        content = '<h2>Test d’envoi — The Daily Briefing</h2><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do eiusmod tempor incididunt ut labore et dolore magna aliqua.</p><img src="https://placehold.co/600x180/10213c/65d8ff?text=The+Daily+Briefing" alt="Image de test" style="max-width:100%;height:auto"><p>Second bloc de contenu pour vérifier le rendu HTML du message.</p><img src="https://placehold.co/600x120/183a64/ffffff?text=Placeholder+image" alt="Image placeholder" style="max-width:100%;height:auto">'
        templates = automation.templates()
        template = next((t for t in templates if t["id"] == "classic"), templates[0] if templates else None)
        if not template:
            raise ValueError("Aucun template e-mail disponible.")
        body = template["html"].replace("{{ briefing_title }}", "Test d’envoi The Daily Briefing").replace("{{ briefing_date }}", today).replace("{{ briefing_content }}", content)
        msg = MIMEMultipart("alternative")
        msg["Subject"] = f"[TEST] The Daily Briefing — {today}"
        msg["From"] = sender
        msg["To"] = recipient
        msg.attach(MIMEText(body, "html", "utf-8"))
        stage = "connexion SMTP"
        cls = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
        with cls(host, port, timeout=25) as smtp:
            stage = "négociation TLS"
            if use_tls and not use_ssl:
                smtp.ehlo()
                smtp.starttls(context=ssl.create_default_context())
                smtp.ehlo()
            stage = "authentification SMTP"
            smtp.login(sender, password)
            stage = "transmission du message"
            refused = smtp.sendmail(sender, [recipient], msg.as_string())
            if refused:
                raise RuntimeError(f"Le serveur SMTP a refusé le destinataire : {refused}")
        message = f"E-mail de test envoyé à {recipient}."
        _log_event("test-email", message, {"recipient": recipient, "smtp_host": host, "smtp_port": port, "stage": "terminé"})
        return {"ok": True, "message": message}
    except Exception as exc:
        trace = traceback.format_exc()
        # Ne jamais journaliser le mot de passe ni le contenu complet de la config.
        details = {"stage": stage, "smtp_host": host, "smtp_port": port, "exception_type": type(exc).__name__, "traceback": trace}
        if recipient:
            details["recipient"] = recipient
        _log_event("error-test-email", f"Échec pendant {stage} : {type(exc).__name__}: {exc}", details)
        logger.exception("Échec du test e-mail pendant %s", stage)
        status = 400 if isinstance(exc, ValueError) else 502
        raise HTTPException(status_code=status, detail=f"Échec pendant {stage} — {type(exc).__name__}: {exc}") from exc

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

def _llm_getenv():
    values=_read_env()
    return lambda key, default=None: values.get(key, default) or default

@app.get("/api/env/llm/presets")
def llm_presets():
    return {"presets":[{**p,"chain":list(p["chain"])} for p in llm_service.PRESETS],
            "providers":{k:{"label":v["label"],"key_env":v["key_env"],"key_url":v["key_url"]} for k,v in llm_service.PROVIDERS.items()}}

@app.get("/api/env/llm/chain")
def llm_chain():
    return llm_service.chain_overview(_llm_getenv())

class LlmTestPayload(BaseModel):
    index: int

@app.post("/api/env/llm/test")
def llm_test(payload: LlmTestPayload):
    getenv=_llm_getenv()
    entries,_,_=llm_service.effective_chain(getenv)
    if not 0<=payload.index<len(entries): raise HTTPException(status_code=404,detail="Entrée introuvable dans la chaîne.")
    return llm_service.test_entry(entries[payload.index],getenv)

@app.get("/api/env/llm/models")
def llm_models(provider: str):
    if provider not in llm_service.PROVIDERS: raise HTTPException(status_code=404,detail="Fournisseur inconnu.")
    getenv=_llm_getenv()
    try: return {"provider":provider,"models":llm_service.list_models(provider,getenv)}
    except Exception as exc:
        raise HTTPException(status_code=502,detail=llm_service.classify_exception(exc,getenv).describe()) from exc

@app.put("/api/env")
def put_env(payload: EnvPayload):
    values=_read_env()
    for key,value in payload.values.items():
        if key not in ENV_FIELDS: continue
        if ENV_FIELDS[key][1]=="secret" and not str(value).strip(): continue
        values[key]=str(value).lower() if isinstance(value,bool) else str(value).strip()
        if key=="LLM_CHAIN": values[key]=",".join(p.strip() for p in re.split(r"[\n,;]+",values[key]) if p.strip())
        else: values[key]=values[key].replace("\n"," ").replace("\r"," ")
    _env_path().write_text("# Variables The Daily Briefing — géré depuis Paramètres\n"+"\n".join(f"{k}={v}" for k,v in values.items())+"\n",encoding="utf-8")
    return {"ok":True,"message":"Variables enregistrées. Redémarre le serveur pour appliquer les changements de processus."}

class SettingsPayload(BaseModel):
    schedule_enabled: bool = False
    schedule_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

class CampaignGroupSnapshot(BaseModel):
    id: int
    name: str = Field(max_length=100)
    link_ids: list[int] = Field(default_factory=list, max_length=10000)

class CampaignGroupSelection(BaseModel):
    groups: list[CampaignGroupSnapshot] = Field(default_factory=list, max_length=1000)
    manual_link_ids: list[int] = Field(default_factory=list, max_length=10000)
    excluded_link_ids: list[int] = Field(default_factory=list, max_length=10000)

class CampaignPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    subtitle: str = Field(default="", max_length=240)
    template_id: str = Field(default="classic", min_length=1, max_length=80)
    frequency: str = Field(default="daily", pattern="^(daily|weekly|weekdays|custom)$")
    send_time: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekdays: list[int] = []
    recipients: str = ""
    media_ids: list[int] = []
    link_ids: list[int] = []
    group_selection: CampaignGroupSelection | None = None
    enabled: bool = False

class TemplatePayload(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    html: str = Field(min_length=1, max_length=100000)

class TemplatePreviewPayload(BaseModel):
    id: str = Field(min_length=1, max_length=80)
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

class SourceGroupPayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    media_ids: list[int] = []
    link_ids: list[int] = []


@app.get("/api/source-groups")
def source_groups():
    return {"groups": store.list_source_groups()}


@app.post("/api/source-groups")
def create_group(payload: SourceGroupPayload):
    group_id = None
    try:
        group_id = store.create_source_group(payload.name, payload.description)
        store.save_custom_group(group_id, name=payload.name, description=payload.description,
                                media_ids=payload.media_ids, link_ids=payload.link_ids)
        return {"ok": True, "id": group_id, "groups": store.list_source_groups()}
    except (ValueError, sqlite3.IntegrityError) as exc:
        if group_id is not None: store.delete_custom_group(group_id)
        raise safe_error(exc)


@app.put("/api/source-groups/{group_id}")
def edit_group(group_id: int, payload: SourceGroupPayload):
    try:
        store.save_custom_group(group_id, name=payload.name, description=payload.description,
                                media_ids=payload.media_ids, link_ids=payload.link_ids)
        return {"ok": True, "groups": store.list_source_groups()}
    except (ValueError, sqlite3.IntegrityError) as exc:
        raise safe_error(exc)


@app.delete("/api/source-groups/{group_id}")
def delete_group(group_id: int):
    try:
        store.delete_custom_group(group_id)
        return {"ok": True}
    except ValueError as exc:
        raise safe_error(exc)


@app.get("/api/sources/bulk-search")
def bulk_search_sources(q: str = "", group: str | None = None,
                        media_type: str | None = None, status: str | None = None,
                        limit: int = 500):
    try:
        return {"links": store.search_sources(q, group=group, media_type=media_type,
                                               status=status, limit=limit)}
    except ValueError as exc:
        raise safe_error(exc)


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
            store.record_rss_check(result)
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
    counts = _campaign_failure_counts()
    campaigns = automation.campaigns()
    for campaign in campaigns:
        campaign['failure_count'] = counts.get(str(campaign['id']), 0)
    return {"campaigns": campaigns}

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
    _log_event("rss-test",f"{campaign['name']} — {valid}/{len(results)} flux valides",{"campaign_id":campaign_id,"checked":len(results),"valid":valid})
    return {"ok": True, "message": status, "checked": len(results), "valid": valid, "results": results, "template": template["name"]}

def _ensure_run_table():
    with store._db_session() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS campaign_run_state (
            campaign_id INTEGER PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")

def _save_run_state(campaign_id):
    with _send_jobs_lock:
        job = dict(_send_jobs.get(campaign_id, {}))
    if not job: return
    _ensure_run_table()
    with store._db_session() as db:
        db.execute("INSERT INTO campaign_run_state(campaign_id,payload,updated_at) VALUES(?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET payload=excluded.payload,updated_at=excluded.updated_at", (campaign_id,json.dumps(job,ensure_ascii=False,default=str),datetime.now().astimezone().isoformat()))

def _stored_runs():
    _ensure_run_table()
    with store._db_session() as db:
        return {str(row['campaign_id']):json.loads(row['payload']) for row in db.execute('SELECT campaign_id,payload FROM campaign_run_state')}

def _start_campaign_job(campaign_id, origin='manual'):
    campaign = next((x for x in automation.campaigns() if x['id'] == campaign_id), None)
    if not campaign: raise HTTPException(404, 'Automatisation introuvable.')
    media = store.get_media()
    selected_links,selected_media = set(campaign['link_ids']),set(campaign['media_ids'])
    chosen = [link for item in media for link in item['links'] if link['id'] in selected_links or item['id'] in selected_media]
    if not chosen: raise HTTPException(400, 'Sélectionne au moins un média ou un lien RSS.')
    template = next((t for t in automation.templates() if t['id'] == campaign['template_id']), None)
    if not template: raise HTTPException(400, 'Le template sélectionné n’existe plus.')
    with _send_jobs_lock:
        if _send_jobs.get(campaign_id,{}).get('running'):
            return {'ok':True,'started':False,'message':'Envoi déjà en cours.'}
        _send_cancel_events[campaign_id] = threading.Event()
        _send_jobs[campaign_id] = {'cancel_requested':False,'cancelled':False,'campaign_id':campaign_id,'name':campaign['name'],'running':True,'done':False,'stage':'Initialisation','progress':3,'error':None,'result':None,'origin':origin,'started_at':datetime.now().astimezone().isoformat(),'finished_at':None}
    _save_run_state(campaign_id)
    threading.Thread(target=_run_campaign_send,args=(campaign_id,campaign,chosen,template),daemon=True,name=f'send-campaign-{campaign_id}').start()
    return {'ok':True,'started':True,'message':'Envoi démarré en arrière-plan.'}

_send_jobs = {}
_send_jobs_lock = threading.Lock()
_send_cancel_events = {}

class CampaignSendCancelled(Exception):
    """Annulation coopérative demandée par l’utilisateur."""

_FRIENDLY_STAGES = (
    ("Collecte", "Lecture des sources d’actualité"),
    ("Génération éditoriale", "Rédaction de la newsletter par l’IA"),
    ("Gemini", "Rédaction de la newsletter par l’IA"),
    ("IA :", "Rédaction de la newsletter par l’IA"),
    ("Vérification de la génération", "Contrôle de la newsletter"),
    ("Recherche des images", "Recherche des illustrations"),
    ("Sélection de l", "Choix de l’œuvre du jour"),
    ("Envoi SMTP", "Envoi des e-mails"),
    ("Vérification avant transmission", "Envoi des e-mails"),
)

def _friendly_stage(name):
    """Texte lisible pour la barre de progression. Le détail technique reste dans les logs de la campagne."""
    for prefix, label in _FRIENDLY_STAGES:
        if str(name).startswith(prefix): return label
    return name

# Envoi planifié : si toute la chaîne IA échoue (pannes passagères), on retente plus tard plutôt que de rater la journée.
AUTO_RETRY_DELAYS = (20 * 60, 40 * 60, 60 * 60)
_auto_retries = {}

def _schedule_auto_retry(campaign_id, exc):
    if not isinstance(exc, llm_service.LLMChainError): return False
    if _send_jobs.get(campaign_id, {}).get('origin') != 'scheduled': return False
    today = datetime.now().astimezone().date().isoformat()
    day, attempt = _auto_retries.get(campaign_id, (today, 0))
    if day != today: attempt = 0
    if attempt >= len(AUTO_RETRY_DELAYS): return False
    _auto_retries[campaign_id] = (today, attempt + 1)
    delay = AUTO_RETRY_DELAYS[attempt]
    _log_event('auto-retry', f"IA indisponible : nouvelle tentative automatique dans {delay // 60} min ({attempt + 1}/{len(AUTO_RETRY_DELAYS)})", {'campaign_id': campaign_id})
    def go():
        try: _start_campaign_job(campaign_id, 'scheduled')
        except Exception as err: _log_event('error-scheduled-send', f"Nouvelle tentative impossible : {err}", {'campaign_id': campaign_id})
    timer = threading.Timer(delay, go); timer.daemon = True; timer.start()
    return True

_preview_jobs = {}
_preview_lock = threading.Lock()

def _run_preview(campaign_id, campaign, chosen, template):
    def step(name, progress):
        with _preview_lock:
            _preview_jobs[campaign_id].update(stage=_friendly_stage(name), progress=progress)
    try:
        step("Préparation de l’aperçu", 12)
        result = automation.preview_campaign(campaign, chosen, template, progress_callback=step)
        _log_event("preview", f"Aperçu généré. {result.get('message','')}", {"campaign_id": campaign_id})
        with _preview_lock:
            _preview_jobs[campaign_id].update(running=False, done=True, progress=100, stage="Aperçu prêt", html=result["preview_html"], ia=result.get("ia"))
    except Exception as exc:
        _log_event("error-preview", f"Échec de l’aperçu : {type(exc).__name__}: {exc}", {"campaign_id": campaign_id, "exception_type": type(exc).__name__, "traceback": traceback.format_exc()})
        with _preview_lock:
            _preview_jobs[campaign_id].update(running=False, done=True, stage="Échec de l’aperçu", error="L’aperçu a échoué. Détails dans Configurer, section logs.")

@app.post("/api/campaigns/{campaign_id}/preview")
def start_preview(campaign_id: int):
    campaign = next((x for x in automation.campaigns() if x['id'] == campaign_id), None)
    if not campaign: raise HTTPException(404, 'Automatisation introuvable.')
    selected_links, selected_media = set(campaign['link_ids']), set(campaign['media_ids'])
    chosen = [link for item in store.get_media() for link in item['links'] if link['id'] in selected_links or item['id'] in selected_media]
    if not chosen: raise HTTPException(400, 'Sélectionne au moins un média ou un lien RSS.')
    template = next((t for t in automation.templates() if t['id'] == campaign['template_id']), None)
    if not template: raise HTTPException(400, 'Le template sélectionné n’existe plus.')
    with _preview_lock:
        if _preview_jobs.get(campaign_id, {}).get('running'):
            return {'ok': True, 'started': False}
        _preview_jobs[campaign_id] = {'running': True, 'done': False, 'stage': 'Initialisation', 'progress': 3, 'error': None, 'html': None, 'ia': None}
    threading.Thread(target=_run_preview, args=(campaign_id, campaign, chosen, template), daemon=True, name=f'preview-{campaign_id}').start()
    return {'ok': True, 'started': True}

@app.get("/api/campaigns/{campaign_id}/preview")
def get_preview(campaign_id: int):
    with _preview_lock:
        job = _preview_jobs.get(campaign_id)
        return dict(job) if job else {'running': False, 'done': False, 'stage': '', 'progress': 0, 'error': None, 'html': None}

def _run_campaign_send(campaign_id, campaign, chosen, template):
    def step(name, progress):
        if _send_cancel_events[campaign_id].is_set():
            raise CampaignSendCancelled("Envoi arrêté à la demande de l’utilisateur.")
        if name.startswith(('Gemini :','IA :')):
            _log_event('gemini', name, {'campaign_id': campaign_id})
        with _send_jobs_lock:
            _send_jobs[campaign_id].update(stage=_friendly_stage(name), progress=progress)
        _save_run_state(campaign_id)
    try:
        step("Collecte RSS et préparation de la newsletter", 12)
        result = automation.send_campaign_now(campaign, chosen, template, progress_callback=step,
                                              cancel_event=_send_cancel_events[campaign_id])
        _auto_retries.pop(campaign_id, None)
        _log_event("manual-send", result.get("message", "Envoi manuel terminé"), {"campaign_id": campaign_id, "recipients": result.get("recipients"), "articles": result.get("articles")})
        with _send_jobs_lock:
            _send_jobs[campaign_id].update(running=False, done=True, progress=100, stage="Envoi terminé", result=result)
    except CampaignSendCancelled:
        automation.mark_campaign_test(campaign_id, "Envoi annulé par l’utilisateur")
        _log_event("manual-send-cancelled", "Envoi annulé par l’utilisateur", {"campaign_id": campaign_id})
        with _send_jobs_lock:
            _send_jobs[campaign_id].update(running=False, done=True, cancelled=True, stage="Envoi annulé", error=None)
    except Exception as exc:
        trace = traceback.format_exc()
        automation.mark_campaign_test(campaign_id, f"Échec de l’envoi manuel : {exc}")
        _log_event("error-manual-send", f"Échec de l’envoi manuel : {type(exc).__name__}: {exc}", {"campaign_id": campaign_id, "exception_type": type(exc).__name__, "traceback": trace})
        logger.error("Échec d’envoi manuel campagne %s — traceback complet :\n%s", campaign_id, trace)
        # Alerte sur l'adresse du propriétaire de la campagne (sans bloquer ni faire échouer le suivi).
        # Pour un envoi planifié dont toute la chaîne IA est tombée, on retente d'abord plusieurs fois avant d'alerter.
        if not _schedule_auto_retry(campaign_id, exc):
            threading.Thread(target=user_mail.send_alert,args=(campaign_id,campaign.get('name',''),f"{type(exc).__name__}: {exc}"),daemon=True,name=f'alert-{campaign_id}').start()
        with _send_jobs_lock:
            _send_jobs[campaign_id].update(running=False, done=True, stage="Échec de l’envoi", error=f"{type(exc).__name__}: {exc}")

    finally:
        with _send_jobs_lock:
            if campaign_id in _send_jobs:
                _send_jobs[campaign_id]['finished_at'] = datetime.now().astimezone().isoformat()
        _save_run_state(campaign_id)

@app.get("/api/campaigns/send-jobs")
def campaign_send_jobs():
    saved = _stored_runs()
    with _send_jobs_lock:
        saved.update({str(k):dict(v) for k,v in _send_jobs.items()})
    # Ne jamais présenter une programmation manquée comme un envoi réussi.
    now = datetime.now()
    for camp in automation.campaigns():
        if not camp.get('enabled') or camp.get('send_time','99:99') >= now.strftime('%H:%M'): continue
        frequency=camp.get('frequency','daily'); days=camp.get('weekdays') or []
        if frequency=='weekdays' and now.weekday()>=5: continue
        if frequency in ('weekly','custom') and now.weekday() not in days: continue
        job=saved.get(str(camp['id']))
        if job and job.get('started_at','')[:10]==now.date().isoformat(): continue
        saved[str(camp['id'])]={'campaign_id':camp['id'],'name':camp['name'],'running':False,'done':True,'stage':'Programmation non exécutée aujourd’hui (serveur potentiellement arrêté)','progress':0,'error':'Aucun lancement enregistré à l’heure prévue','origin':'scheduled','started_at':now.date().isoformat()+'T'+camp['send_time'],'missed':True}
    return {'jobs':saved}

@app.post("/api/campaigns/{campaign_id}/cancel")
def cancel_campaign_send(campaign_id: int):
    with _send_jobs_lock:
        job = _send_jobs.get(campaign_id)
        if not job or not job.get("running"):
            raise HTTPException(409, "Aucun envoi actif pour cette campagne.")
        _send_cancel_events[campaign_id].set()
        job.update(cancel_requested=True, stage="Annulation demandée — attente du prochain point de contrôle")
    _save_run_state(campaign_id)
    return {"ok": True, "message": "Annulation demandée. Le traitement s’arrêtera au prochain point de contrôle."}

@app.post("/api/campaigns/{campaign_id}/send")
def send_campaign_manually(campaign_id: int):
    return _start_campaign_job(campaign_id, 'manual')

@app.get("/api/templates")
def get_templates(): return {"templates": automation.templates(), "tags": ["{{ briefing_title }}", "{{ briefing_date }}", "{{ briefing_content }}"], "classic_design_tags": ["{{ "+name+" }}" for name in sorted(classic_design.supported_tags())]}

@app.post("/api/templates/preview")
def preview_template(payload: TemplatePreviewPayload):
    if payload.id != classic_design.TEMPLATE_ID: raise HTTPException(400, 'Aperçu détaillé indisponible pour ce modèle.')
    try:
        data,campaign=classic_design.sample_data('preview-web')
        return {'html':classic_design.render(payload.html,data,campaign,mode='preview-web')}
    except ValueError as exc:
        raise safe_error(exc)

@app.put("/api/templates/{template_id}")
def put_template(template_id: str, payload: TemplatePayload):
    if template_id != payload.id: raise HTTPException(400, "Identifiant du modèle incohérent.")
    if template_id == classic_design.TEMPLATE_ID:
        try:classic_design.validate_template(payload.html)
        except ValueError as exc:raise safe_error(exc)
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

@app.delete("/api/links/{link_id}/manual-status")
def reset_link_manual_status(link_id: int):
    try:
        store.reset_link_status_override(link_id)
        return {"ok": True}
    except ValueError as exc:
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
    path = storage.DATA_DIR / "backups" / "daily_briefing_sources_backup.db"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(data)
    return FileResponse(path, filename="daily_briefing_sources_backup.db", media_type="application/x-sqlite3", background=None)

@app.get("/api/backup/auto/status")
def backup_auto_status():
    cfg = backup_service.settings(_llm_getenv())
    return {"status": backup_service.read_status(), "time": cfg["time"], "keep": cfg["keep"],
            "email_to": cfg["email_to"], "email_ready": bool(cfg["email_to"] and cfg["passphrase"])}

@app.post("/api/backup/auto")
def backup_auto_run():
    result = backup_service.run_backup(_llm_getenv())
    _log_event("backup" if result.get("local_ok") else "error-backup", result.get("message", ""), {"manual": True})
    return result

@app.post("/api/restore")
async def restore(file: UploadFile = File(...)):
    data = await file.read()
    try:
        store.restore_database(data)
        update_preset_groups.ensure_migrated(store.DB_PATH)
        automation.sync_campaign_folders()
        threading.Thread(target=automation.run_rss_check, daemon=True).start()
        return {"ok": True, "message": "Sauvegarde restaurée. Une copie de sécurité a été conservée."}
    except Exception as exc:
        raise safe_error(exc)

def _run_due(camp, now, previous, attempted, prev_tick=None, catchup_minutes=360) -> bool:
    """Faut-il lancer cette campagne maintenant ?

    Oui si l'heure d'envoi est tombée depuis le dernier passage de la boucle (heure exacte, ou serveur coupé /
    boucle bloquée à ce moment : rattrapage), dans la limite de catchup_minutes. Une campagne créée ou modifiée
    après son heure du jour ne part pas : la boucle tournait déjà à ce moment-là.
    """
    if not camp.get('enabled'): return False
    day = now.weekday()
    frequency = camp.get('frequency','daily')
    days = camp.get('weekdays') or []
    if frequency == 'weekdays' and day >= 5: return False
    if frequency in ('weekly','custom') and day not in days: return False
    try:
        hour,minute = (int(x) for x in str(camp.get('send_time','')).split(':'))
    except ValueError:
        return False
    sched = now.replace(hour=hour,minute=minute,second=0,microsecond=0)
    late = (now - sched).total_seconds() / 60
    window = max(1, catchup_minutes)
    if late < 0 or late > window: return False
    today = now.date().isoformat()
    if (camp['id'],today) in attempted or previous.get('running'): return False
    if str(previous.get('started_at',''))[:10] == today:
        if str(previous.get('error') or '').startswith('Serveur redémarré'):
            return True      # envoi interrompu par un redémarrage : on le relance une fois
        # Déjà traité aujourd'hui. Seule exception historique : un envoi manuel n'empêche pas l'envoi programmé à l'heure pile.
        if not (late < 1 and previous.get('origin') != 'scheduled'): return False
    if prev_tick is None: return late < 1
    return prev_tick < sched

_worker_started = False

_HEARTBEAT = storage.DATA_DIR / ".heartbeat"

def _read_heartbeat():
    try: return datetime.fromisoformat(_HEARTBEAT.read_text(encoding="utf-8").strip())
    except (OSError, ValueError): return None

def _write_heartbeat(moment):
    if moment is None: return
    try: _HEARTBEAT.write_text(moment.isoformat(),encoding="utf-8")
    except OSError: pass

def _run_backup_job():
    result = backup_service.run_backup(_llm_getenv())
    _log_event("backup" if result.get("local_ok") else "error-backup", result.get("message", ""), {"emailed": result.get("emailed", False)})

def _background_worker():
    last_run_day = None
    last_rss_day = None
    last_backup_day = None
    scheduled_attempts = set()
    prev_tick = _read_heartbeat()
    # Processus local : doit rester actif pour déclencher les tâches programmées.
    while True:
        try:
            now = datetime.now()
            if last_rss_day != now.date():
                try:
                    rss_result=automation.run_rss_check()
                    _log_event("automatic-rss",f"Contrôle RSS automatique : {rss_result.get('checked',0)} flux vérifiés",{"summary":rss_result.get("summary",{})})
                except Exception as exc: _log_event("error-automatic-rss",f"Échec du contrôle RSS automatique : {exc}")
                last_rss_day = now.date()
            # Chaque campagne active suit sa propre programmation.
            try: catchup=int(_llm_getenv()('CATCHUP_MINUTES','360') or 360)
            except ValueError: catchup=360
            runs = _stored_runs()
            for camp in automation.campaigns():
                previous = runs.get(str(camp['id']),{})
                if not _run_due(camp,now,previous,scheduled_attempts,prev_tick,catchup): continue
                scheduled_attempts.add((camp['id'],now.date().isoformat()))
                late = (now - now.replace(hour=int(camp['send_time'][:2]),minute=int(camp['send_time'][3:5]),second=0,microsecond=0)).total_seconds()/60
                if late >= 1: _log_event('catchup-send',f"Rattrapage de {camp['name']} : envoi manqué à {camp['send_time']}, lancé avec {int(late)} min de retard.",{'campaign_id':camp['id']})
                try:
                    _start_campaign_job(camp['id'],'scheduled')
                except Exception as exc:
                    _log_event('error-scheduled-send',f"Programmation {camp['name']} : {exc}",{'campaign_id':camp['id']})
            # Sauvegarde nocturne : à l'heure prévue, ou dès que possible si le serveur était coupé à ce moment.
            try:
                bcfg = backup_service.settings(_llm_getenv())
                if last_backup_day != now.date() and now.strftime('%H:%M') >= bcfg['time'] and not backup_service.done_today(now):
                    last_backup_day = now.date()
                    threading.Thread(target=_run_backup_job,daemon=True,name='nightly-backup').start()
                elif backup_service.done_today(now): last_backup_day = now.date()
            except Exception as exc:
                _log_event('error-backup',f"Planification de la sauvegarde : {exc}")
            config = automation.settings()
            if config.get("schedule_enabled") == "true" and config.get("schedule_time") == now.strftime("%H:%M") and last_run_day != now.date():
                script = ROOT / "daily_briefing_script.py"
                if script.exists():
                    subprocess.Popen([sys.executable, str(script)], cwd=str(ROOT))
                    _log_event("automatic-send", "Script d’envoi programmé lancé.", {"time":now.strftime("%H:%M")})
                    last_run_day = now.date()
        except Exception:
            pass
        prev_tick = now if 'now' in locals() else prev_tick
        _write_heartbeat(prev_tick)
        time.sleep(30)

@app.on_event("startup")
def startup_tasks():
    # Initialisation et contrôle réseau en arrière-plan : ne bloque pas le démarrage HTTP.
    storage.prepare_database()
    migrated=update_preset_groups.ensure_migrated(store.DB_PATH)
    if migrated:
        logger.info('Presets RSS affinés ; sauvegarde : %s', migrated['backup'])
    automation.init()
    storage.activity_log_path()
    automation.sync_campaign_folders()
    for key,job in _stored_runs().items():
        if job.get('running'):
            job.update(running=False,done=True,error='Serveur redémarré pendant le traitement',stage='Traitement interrompu',finished_at=datetime.now().astimezone().isoformat())
            with _send_jobs_lock: _send_jobs[int(key)] = job
            _save_run_state(int(key))
    threading.Thread(target=_background_worker, daemon=True, name="daily-briefing-automation").start()

app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
