"""Comptes, sessions et cloisonnement des campagnes pour la mise en ligne publique.

Modele (volontairement simple) :
- Plusieurs comptes (identifiant + mot de passe hache scrypt) dans data/users.json.
- "admin" : voit et gere tout (sources, reglages mail, sauvegardes, comptes, toutes les campagnes).
- Compte normal : ses propres campagnes uniquement ; sources, templates en lecture seule.
- Les sources sont communes. Tous les mails partent de l'expediteur configure par l'admin.
- Fonctionne comme un middleware ASGI : server.py n'est pas modifie.

Ligne de commande (depuis la racine du projet) :
    .venv/bin/python -m src.daily_briefing.auth set-password     (cree/modifie un compte ; le 1er est admin)
    .venv/bin/python -m src.daily_briefing.auth list-users
    .venv/bin/python -m src.daily_briefing.auth revoke-sessions
"""
from __future__ import annotations

import asyncio
import base64
import contextlib
import getpass
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import sys
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

from . import google_login, storage

logger = logging.getLogger("daily_briefing.auth")

USERS_FILE = storage.DATA_DIR / "users.json"
AUTH_FILE = storage.DATA_DIR / "auth.json"        # ancien format mono-utilisateur (migre automatiquement)
SECRET_FILE = storage.DATA_DIR / ".session_secret"
DB_PATH = storage.DATABASE_PATH
COOKIE_NAME = "db_session"
SESSION_TTL = 30 * 24 * 3600
MAX_FAILS = 5
FAIL_WINDOW = 15 * 60
FAIL_DELAY = 1.0
SCRYPT_N = 2 ** 14
MIN_PASSWORD_LENGTH = 12
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,31}$")
CAMPAIGN_ID_RE = re.compile(r"^/api/campaigns/(\d+)(?:/.*)?$")
USER_PASSWORD_RE = re.compile(r"^/api/auth/users/([^/]+)/password$")
USER_RE = re.compile(r"^/api/auth/users/([^/]+)$")
CAMPAIGN_OWNER_RE = re.compile(r"^/api/auth/campaigns/(\d+)/owner$")
FORBIDDEN = "Réservé à l'administrateur."


# --------------------------------------------------------------------------- fichiers prives

def _write_private(path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _secret() -> bytes:
    try:
        return SECRET_FILE.read_bytes()
    except OSError:
        value = secrets.token_bytes(32)
        _write_private(SECRET_FILE, value)
        return value


def revoke_sessions() -> None:
    _write_private(SECRET_FILE, secrets.token_bytes(32))


# --------------------------------------------------------------------------- comptes

def _scrypt(password: str, salt: bytes, n: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=8, p=1, dklen=32, maxmem=128 * 1024 * 1024)


def clean_name(name: str) -> str:
    name = (name or "").strip().lower()
    if not NAME_RE.match(name):
        raise ValueError("Identifiant invalide : 2 à 32 caractères (lettres, chiffres, . _ -), sans espace.")
    return name


def load_users() -> dict[str, dict]:
    try:
        data = json.loads(USERS_FILE.read_text(encoding="utf-8"))
        if isinstance(data.get("users"), dict):
            return data["users"]
    except (OSError, ValueError):
        pass
    try:   # migration depuis l'ancien auth.json : le compte existant devient administrateur
        old = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
        users = {old["user"]: {"salt": old["salt"], "n": old["n"], "hash": old["hash"], "admin": True,
                               "created": datetime.now(timezone.utc).isoformat()}}
        _save_users(users)
        return users
    except (OSError, ValueError, KeyError):
        return {}


def _save_users(users: dict) -> None:
    _write_private(USERS_FILE, json.dumps({"users": users}, indent=1).encode())


def set_password(user: str, password: str, admin: bool | None = None) -> None:
    user = clean_name(user)
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Mot de passe trop court ({MIN_PASSWORD_LENGTH} caractères minimum).")
    users = load_users()
    previous = users.get(user, {})
    if admin is None:
        admin = previous.get("admin", not users)      # le tout premier compte est administrateur
    salt = secrets.token_bytes(16)
    users[user] = {"salt": salt.hex(), "n": SCRYPT_N, "hash": _scrypt(password, salt, SCRYPT_N).hex(),
                   "admin": bool(admin), "created": previous.get("created") or datetime.now(timezone.utc).isoformat()}
    for extra in ("mail", "ai", "email"):             # un changement de mot de passe ne doit rien effacer d'autre
        if previous.get(extra) is not None:
            users[user][extra] = previous[extra]
    _save_users(users)


def delete_user(user: str) -> None:
    users = load_users()
    users.pop(user, None)
    _save_users(users)


EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]{2,}$")


def invite_user(email: str, admin: bool = False) -> str:
    """Crée un compte sans mot de passe, utilisable uniquement via « Se connecter avec Google » avec cette adresse."""
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ValueError("Adresse mail invalide.")
    users = load_users()
    if any((r.get("email") or "").lower() == email for r in users.values()):
        raise ValueError("Cette adresse est déjà liée à un compte.")
    base = re.sub(r"[^a-z0-9._-]", "", email.split("@")[0])[:28] or "user"
    if not re.match(r"^[a-z0-9]", base):
        base = "u" + base
    name, i = base, 1
    while name in users or not NAME_RE.match(name):
        i += 1
        name = f"{base[:28]}{i}"
    users[name] = {"email": email, "admin": bool(admin), "created": datetime.now(timezone.utc).isoformat()}
    _save_users(users)
    return name


def verify_password(user: str, password: str) -> bool:
    record = load_users().get((user or "").strip().lower())
    if record and not record.get("hash"):
        record = None                  # compte créé par invitation Google : pas de mot de passe
    salt, n, stored = (bytes.fromhex(record["salt"]), int(record["n"]), record["hash"]) if record else (b"\0" * 16, SCRYPT_N, "")
    digest = _scrypt(password, salt, n).hex()    # meme duree que le compte existe ou non
    return bool(record) and hmac.compare_digest(digest, stored)


# --------------------------------------------------------------------------- sessions

def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()


def _session_version(record: dict) -> str:
    """Change quand le mot de passe change : les anciennes sessions sont alors invalidées."""
    return (record.get("hash") or "google")[:16]


def make_token(user: str) -> str:
    record = load_users()[user]
    body = _b64e(json.dumps({"u": user, "e": int(time.time()) + SESSION_TTL, "v": _session_version(record)}).encode())
    return f"{body}.{_sign(body)}"


def session_user(token: str | None) -> str | None:
    """Renvoie l'identifiant si le cookie est valide, sinon None."""
    if not token or "." not in token:
        return None
    body, _, signature = token.partition(".")
    if not hmac.compare_digest(signature, _sign(body)):
        return None
    try:
        data = json.loads(_b64d(body))
        record = load_users().get(data["u"])
        if record and data["e"] > time.time() and data["v"] == _session_version(record):
            return data["u"]
    except (ValueError, KeyError, TypeError):
        pass
    return None


# --------------------------------------------------------------------------- propriete des campagnes (SQLite)

@contextlib.contextmanager
def _db():
    con = sqlite3.connect(DB_PATH, timeout=10)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS campaign_owners(campaign_id INTEGER PRIMARY KEY, owner TEXT NOT NULL)")
        yield con
        con.commit()
    finally:
        con.close()


def owned_ids(user: str) -> set[int]:
    with _db() as con:
        return {r[0] for r in con.execute("SELECT campaign_id FROM campaign_owners WHERE owner=?", (user,))}


def owner_of(campaign_id: int) -> str | None:
    with _db() as con:
        row = con.execute("SELECT owner FROM campaign_owners WHERE campaign_id=?", (campaign_id,)).fetchone()
    return row[0] if row else None


def set_owner(campaign_id: int, owner: str) -> None:
    with _db() as con:
        con.execute("INSERT INTO campaign_owners VALUES(?,?) ON CONFLICT(campaign_id) DO UPDATE SET owner=excluded.owner",
                    (campaign_id, owner))


def first_admin(users: dict | None = None) -> str:
    users = users if users is not None else load_users()
    return next(iter(sorted(u for u, r in users.items() if r.get("admin"))), "")


def all_campaigns() -> list[dict]:
    default = first_admin()
    with _db() as con:
        try:
            rows = con.execute("SELECT c.id, c.name, o.owner FROM campaigns c LEFT JOIN campaign_owners o ON o.campaign_id=c.id ORDER BY c.name").fetchall()
        except sqlite3.OperationalError:
            return []
    return [{"id": r[0], "name": r[1], "owner": r[2] or default} for r in rows]


def reassign_and_pause(from_user: str, to_user: str) -> int:
    """Suppression d'un compte : ses campagnes passent a l'admin et sont mises en pause."""
    with _db() as con:
        ids = [r[0] for r in con.execute("SELECT campaign_id FROM campaign_owners WHERE owner=?", (from_user,))]
        for cid in ids:
            with contextlib.suppress(sqlite3.OperationalError):
                con.execute("UPDATE campaigns SET enabled=0 WHERE id=?", (cid,))
        con.execute("UPDATE campaign_owners SET owner=? WHERE owner=?", (to_user, from_user))
    return len(ids)


# --------------------------------------------------------------------------- pages

AUTH_UI_JS = b"""(function(){
  var f=window.fetch;
  window.fetch=function(){return f.apply(this,arguments).then(function(r){if(r.status===401){location.href='/login';}return r;});};
  function add(me){
    if(document.getElementById('db-userbar'))return;
    var host=document.querySelector('.topbar')||document.body;
    var bar=document.createElement('div');bar.id='db-userbar';bar.style.cssText='margin:0 0 0 auto;display:flex;gap:8px;align-items:center';
    var a=document.createElement('a');a.href='/account';a.className='button button-secondary';a.textContent=me.user+(me.admin?' (admin)':'');a.style.textDecoration='none';
    var form=document.createElement('form');form.method='post';form.action='/logout';form.style.margin='0';
    var b=document.createElement('button');b.type='submit';b.textContent='D\\u00e9connexion';b.className='button button-secondary';
    form.appendChild(b);bar.appendChild(a);bar.appendChild(form);host.appendChild(bar);
    if(!me.admin){var s=document.createElement('style');s.textContent='.nav-item[data-page="settings"],#backup-top{display:none!important}';document.head.appendChild(s);}
  }
  function nudge(me){
    if(me.admin||document.getElementById('db-ainudge'))return;
    try{if(sessionStorage.getItem('dbAiNudge'))return;}catch(e){}
    f('/api/auth/ai').then(function(r){return r.json();}).then(function(a){
      if(!a||!a.keys||a.keys.GEMINI_API_KEY.configured)return;
      var d=document.createElement('div');d.id='db-ainudge';d.style.cssText='position:fixed;left:50%;bottom:18px;transform:translateX(-50%);z-index:9999;max-width:min(560px,94vw);padding:12px 16px;border-radius:14px;background:#12356b;color:#e8f0ff;border:1px solid rgba(255,255,255,.25);box-shadow:0 10px 40px rgba(0,0,0,.5);font:14px/1.4 system-ui,sans-serif;display:flex;gap:12px;align-items:center';
      var t=document.createElement('span');t.textContent='Derni\\u00e8re \\u00e9tape : ajoute ta cl\\u00e9 Gemini gratuite (1 minute) pour que tes newsletters ne d\\u00e9pendent pas des autres.';
      var l=document.createElement('a');l.href='/account#gemini';l.textContent='Je m\\u2019en occupe';l.style.cssText='color:#7ee0c3;font-weight:700;white-space:nowrap';
      var x=document.createElement('button');x.type='button';x.textContent='\\u00d7';x.setAttribute('aria-label','Fermer');x.style.cssText='background:none;border:0;color:#e8f0ff;font-size:20px;cursor:pointer';
      x.onclick=function(){try{sessionStorage.setItem('dbAiNudge','1');}catch(e){}d.remove();};
      d.appendChild(t);d.appendChild(l);d.appendChild(x);document.body.appendChild(d);}).catch(function(){});
  }
  function go(){f('/api/auth/me').then(function(r){return r.json();}).then(function(me){add(me);nudge(me);}).catch(function(){});}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',go);else go();
})();
"""

_STYLE = """*{box-sizing:border-box}body{margin:0;min-height:100vh;font:16px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;color:#e8f0ff;background:radial-gradient(1200px 700px at 20% 10%,#12356b 0,#071225 60%,#050b17 100%)}
.card{padding:28px;border-radius:20px;background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.14);backdrop-filter:blur(18px);box-shadow:0 20px 60px rgba(0,0,0,.45)}
h1{margin:0 0 4px;font-size:22px}h2{margin:0 0 14px;font-size:17px}p{margin:0 0 18px;color:#9db2d6;font-size:14px}
label{display:block;font-size:13px;color:#9db2d6;margin:12px 0 6px}
input,select{width:100%;padding:11px 13px;border-radius:12px;border:1px solid rgba(255,255,255,.18);background:rgba(5,11,23,.6);color:#fff;font-size:15px}
input[type=checkbox]{width:auto;margin-right:8px}input:focus,select:focus{outline:2px solid #4cc2ff;border-color:transparent}
button{padding:10px 16px;border:0;border-radius:12px;font-size:15px;font-weight:600;color:#04101f;background:linear-gradient(135deg,#4cc2ff,#7ee0c3);cursor:pointer}
button.ghost{background:rgba(255,255,255,.12);color:#e8f0ff}button.danger{background:#ff8a8a}
.err{padding:10px 12px;border-radius:10px;background:rgba(255,90,90,.15);color:#ffb4b4;font-size:14px}.ok{padding:10px 12px;border-radius:10px;background:rgba(80,220,160,.15);color:#a8f0d0;font-size:14px}"""

PRIVACY_HTML = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>The Daily Briefing - Confidentialit&eacute;</title><style>__STYLE__ main{max-width:720px;margin:0 auto;padding:40px 20px}h1{font-size:26px}h2{font-size:18px;margin-top:28px}p,li{color:#c8d6ee}</style></head><body><main>
<h1>The Daily Briefing - Politique de confidentialit&eacute;</h1>
<p>The Daily Briefing est un petit outil priv&eacute; qui r&eacute;dige et envoie des newsletters d&rsquo;actualit&eacute;. Il est r&eacute;serv&eacute; aux personnes invit&eacute;es par son administrateur.</p>
<h2>Connexion avec Google</h2>
<p>Le bouton &laquo; Se connecter avec Google &raquo; demande trois permissions : <code>openid</code> et <code>email</code> (conna&icirc;tre ton adresse mail pour te connecter) et <code>gmail.send</code> (envoyer des mails depuis ton adresse, uniquement les newsletters de tes propres campagnes et les alertes d&rsquo;&eacute;chec qui te sont destin&eacute;es). L&rsquo;application ne lit ni ta bo&icirc;te de r&eacute;ception, ni tes contacts, ni ton agenda, ni tes fichiers. Tu peux retirer l&rsquo;autorisation &agrave; tout moment sur myaccount.google.com/permissions.</p>
<h2>Donn&eacute;es conserv&eacute;es</h2>
<ul><li>Ton adresse mail et ton identifiant de compte.</li>
<li>Le jeton d&rsquo;autorisation d&rsquo;envoi fourni par Google, ou, si tu pr&eacute;f&egrave;res cette m&eacute;thode, ton adresse d&rsquo;envoi et ton mot de passe d&rsquo;application, ainsi que tes cl&eacute;s d&rsquo;API d&rsquo;IA. Ils sont chiffr&eacute;s sur le serveur et ne sont jamais r&eacute;affich&eacute;s.</li>
<li>Tes campagnes et leurs destinataires.</li></ul>
<h2>Partage et suppression</h2>
<p>Aucune donn&eacute;e n&rsquo;est vendue ni partag&eacute;e avec des tiers, hors les services n&eacute;cessaires au fonctionnement (envoi des mails par ton propre fournisseur, g&eacute;n&eacute;ration du texte par un service d&rsquo;IA). Pour supprimer ton compte et tes donn&eacute;es, demande-le &agrave; l&rsquo;administrateur.</p>
<h2>English summary</h2>
<p>This is a private tool for invited users. Google sign-in uses the scopes openid and email (to identify your account) and gmail.send (to send newsletters and failure alerts from your own address). The app never reads your inbox, contacts, calendar or Drive data. Stored credentials are encrypted, nothing is sold or shared, and your data is deleted on request to the administrator.</p>
</main></body></html>""".replace("__STYLE__", _STYLE)

LOGIN_HTML = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>Connexion - The Daily Briefing</title>
<style>__STYLE__ body{display:grid;place-items:center}form{width:min(380px,92vw)}button{width:100%;margin-top:22px;padding:12px;font-size:16px}</style></head><body>
<form method="post" action="/login" class="card">
<h1>The Daily Briefing</h1><p>Connectez-vous pour acc&eacute;der au tableau de bord.</p>
__ERROR__
__GOOGLE__
<label for="u">Identifiant</label><input id="u" name="username" autocomplete="username" required autofocus maxlength="128">
<label for="p">Mot de passe</label><input id="p" name="password" type="password" autocomplete="current-password" required maxlength="256">
<button type="submit">Se connecter</button>
</form></body></html>""".replace("__STYLE__", _STYLE)

LOGIN_ERRORS = {
    "1": "Identifiant ou mot de passe incorrect.",
    "2": "Trop de tentatives. R&eacute;essayez dans quelques minutes.",
    "3": "Connexion Google refus&eacute;e ou expir&eacute;e. R&eacute;essayez.",
    "4": "Aucun compte pour cette adresse Google. Demandez une invitation &agrave; l'administrateur.",
    "5": "La connexion Google n'est pas configur&eacute;e sur ce serveur.",
}
GOOGLE_BUTTON = ('<a href="/login/google" style="display:block;text-align:center;padding:12px;margin:14px 0 4px;border-radius:10px;'
                 'border:1px solid rgba(255,255,255,.35);color:inherit;text-decoration:none;font-weight:600">'
                 'Se connecter avec Google</a><p style="text-align:center;margin:10px 0 0;opacity:.7">ou avec un identifiant</p>')

ACCOUNT_HTML = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>Mon compte - The Daily Briefing</title>
<style>__STYLE__ main{max-width:760px;margin:0 auto;padding:28px 16px 60px;display:grid;gap:18px}a{color:#7ee0c3}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:9px 6px;border-bottom:1px solid rgba(255,255,255,.1);text-align:left}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}td button{padding:6px 10px;font-size:13px}#msg{min-height:20px}</style></head><body><main>
<div class="row"><a href="/">&larr; Retour au tableau de bord</a></div>
<div class="card"><h1 id="who">Mon compte</h1><p id="role"></p><div id="msg"></div>
<h2>Changer mon mot de passe</h2>
<label for="cur">Mot de passe actuel</label><input id="cur" type="password" autocomplete="current-password">
<label for="new1">Nouveau mot de passe (12 caract&egrave;res minimum)</label><input id="new1" type="password" autocomplete="new-password">
<div style="margin-top:16px"><button id="chg">Enregistrer</button></div></div>
<div class="card"><h2>Mon adresse d&rsquo;envoi</h2>
<p id="mailstate">Les newsletters de tes campagnes partent de cette adresse, et les alertes d&rsquo;&eacute;chec t&rsquo;y arrivent.</p>
<div id="mgoogle" hidden><div class="row"><a id="mgbtn" href="/login/google/link?consent=1"><button type="button">Envoyer avec mon compte Google</button></a></div>
<p style="margin-top:8px">Un clic : Google te demande l&rsquo;autorisation d&rsquo;envoyer des mails depuis ton adresse. Rien d&rsquo;autre n&rsquo;est lu. Un avertissement &laquo; Google n&rsquo;a pas valid&eacute; cette application &raquo; peut s&rsquo;afficher : clique sur &laquo; Param&egrave;tres avanc&eacute;s &raquo; puis &laquo; Acc&eacute;der &agrave; The Daily Briefing &raquo;.</p></div>
<details id="mapp" style="margin-top:10px"><summary>Autre m&eacute;thode : mot de passe d&rsquo;application</summary>
<label for="ma">Adresse mail</label><input id="ma" type="email" autocomplete="email">
<label for="mp">Mot de passe d&rsquo;application <span id="mpnote"></span></label><input id="mp" type="password" autocomplete="new-password">
<p style="margin-top:8px">Gmail : active la validation en 2 &eacute;tapes, puis cr&eacute;e un &laquo; mot de passe d&rsquo;application &raquo; sur myaccount.google.com/apppasswords. Ne mets jamais ton vrai mot de passe.</p>
<details style="margin-top:10px"><summary>Autre fournisseur que Gmail</summary>
<label for="mh">Serveur SMTP</label><input id="mh" placeholder="smtp.gmail.com">
<label for="mo">Port (587 STARTTLS, 465 SSL)</label><input id="mo" type="number" placeholder="587"></details>
<div class="row" style="margin-top:16px"><button id="msave">Enregistrer</button></div></details>
<div class="row" style="margin-top:16px"><button class="ghost" id="mtest" type="button">Envoyer un mail de test</button><button class="ghost" id="mdel" type="button">Supprimer</button></div></div>
<div class="card" id="googlecard"><h2>Connexion Google</h2>
<p id="gstate">&hellip;</p>
<div class="row"><a id="glink" href="/login/google/link" hidden><button type="button">Lier mon compte Google</button></a></div>
<p style="margin-top:12px">Une fois li&eacute;, tu peux te connecter avec le bouton &laquo; Se connecter avec Google &raquo;. Google nous donne ton adresse mail et, si tu l&rsquo;acceptes, le droit d&rsquo;envoyer des mails depuis ton adresse. Aucune lecture de ta messagerie ni de tes donn&eacute;es.</p></div>
<div class="card" id="gemini"><h2>Ta cl&eacute; Gemini gratuite</h2>
<p id="aistate" style="font-weight:600">&hellip;</p>
<p>La newsletter est r&eacute;dig&eacute;e par l&rsquo;IA de Google (Gemini). Avec <strong>ta propre cl&eacute;</strong>, tu utilises ton quota gratuit &agrave; toi : personne ne p&egrave;se sur les autres, et une saturation chez l&rsquo;un ne bloque pas les autres. C&rsquo;est <strong>gratuit, sans carte bancaire</strong>, et &ccedil;a prend une minute.</p>
<ol style="padding-left:22px;line-height:1.9;margin:0 0 14px">
<li><a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener"><strong>Clique ici pour ouvrir Google AI Studio</strong></a> (une nouvelle fen&ecirc;tre s&rsquo;ouvre) et connecte-toi avec ton compte Google. Accepte les conditions si elles s&rsquo;affichent.</li>
<li>Clique sur le bouton <strong>&laquo; Cr&eacute;er une cl&eacute; API &raquo;</strong> (en anglais : <em>Create API key</em>). Si Google demande un projet, choisis d&rsquo;en cr&eacute;er un nouveau, ou prends celui propos&eacute;.</li>
<li>Ta cl&eacute; s&rsquo;affiche, c&rsquo;est une longue suite de caract&egrave;res (souvent <code>AIza&hellip;</code>, parfois un autre d&eacute;but). Clique sur l&rsquo;ic&ocirc;ne <strong>copier</strong> &agrave; c&ocirc;t&eacute; d&rsquo;elle.</li>
<li>Reviens ici, colle-la dans la case ci-dessous et clique sur <strong>Enregistrer et tester</strong>. Tu dois voir &laquo; &#10003; &raquo; en vert.</li></ol>
<div id="aigemini"></div>
<div class="row" style="margin-top:14px"><button id="aisave">Enregistrer et tester</button></div>
<details style="margin-top:16px"><summary>Questions fr&eacute;quentes</summary>
<p style="margin-top:10px"><strong>C&rsquo;est vraiment gratuit ?</strong> Oui, tant que tu n&rsquo;actives pas la facturation sur ton compte Google Cloud : ne le fais pas, ce n&rsquo;est pas n&eacute;cessaire. Le palier gratuit suffit largement pour une newsletter par jour.</p>
<p><strong>Et si je n&rsquo;ai pas de cl&eacute; ?</strong> Tes campagnes utilisent alors les cl&eacute;s partag&eacute;es du serveur (si la case ci-dessous est coch&eacute;e), mais elles peuvent &ecirc;tre satur&eacute;es aux heures de pointe. Avoir la tienne est plus fiable.</p>
<p><strong>Ma cl&eacute; est-elle en s&eacute;curit&eacute; ?</strong> Elle est chiffr&eacute;e sur le serveur et n&rsquo;est jamais r&eacute;affich&eacute;e. Tu peux la supprimer ou la r&eacute;g&eacute;n&eacute;rer &agrave; tout moment sur aistudio.google.com/apikey.</p>
<p><strong>Que voit Google ?</strong> Seulement les titres et extraits d&rsquo;articles publics envoy&eacute;s &agrave; l&rsquo;IA pour r&eacute;diger la newsletter. D&rsquo;apr&egrave;s les conditions de Google, le palier gratuit peut servir &agrave; am&eacute;liorer leurs produits.</p></details>
<details style="margin-top:10px"><summary>Autres fournisseurs gratuits (facultatif, en secours)</summary><div id="aiothers"></div>
<div class="row" style="margin-top:10px"><button class="ghost" id="aisave2" type="button">Enregistrer</button></div></details>
<label style="margin-top:14px"><input id="ushared" type="checkbox" checked>Utiliser aussi les cl&eacute;s partag&eacute;es du serveur en secours (conseill&eacute; pour d&eacute;marrer)</label></div>
<div class="card" id="gadmin" hidden><h2>R&eacute;glage de la connexion Google (admin)</h2>
<p id="gastate">&hellip;</p>
<p>&Agrave; faire une seule fois. Dans Google Cloud, l&rsquo;URI de redirection autoris&eacute;e doit &ecirc;tre exactement :</p>
<p><code id="gaurl" style="word-break:break-all"></code></p>
<label for="gaid">Identifiant client OAuth</label><input id="gaid" placeholder="123456-abc.apps.googleusercontent.com" autocomplete="off" spellcheck="false">
<label for="gasec">Secret client OAuth <span id="gasnote" style="opacity:.7"></span></label><input id="gasec" type="password" placeholder="GOCSPX-..." autocomplete="new-password">
<div class="row" style="margin-top:16px"><button id="gasave">Enregistrer</button></div></div>
<div class="card" id="admin" hidden><h2>Comptes</h2>
<table><thead><tr><th>Identifiant</th><th>R&ocirc;le</th><th>Campagnes</th><th></th></tr></thead><tbody id="users"></tbody></table>
<h2 style="margin-top:24px">Inviter une adresse Google</h2>
<p>La personne se connecte avec Google, sans mot de passe. Seules les adresses invit&eacute;es peuvent entrer.</p>
<label for="ie">Adresse Google</label><input id="ie" type="email" autocapitalize="none">
<label><input id="ia" type="checkbox">Administrateur</label>
<div style="margin-top:12px"><button id="iadd">Inviter</button></div>
<h2 style="margin-top:24px">Cr&eacute;er un compte avec mot de passe</h2>
<label for="nu">Identifiant</label><input id="nu" autocapitalize="none" autocomplete="off" maxlength="32">
<label for="np">Mot de passe</label><div class="row"><input id="np" style="flex:1" autocomplete="off"><button class="ghost" id="gen" type="button">G&eacute;n&eacute;rer</button></div>
<label><input id="na" type="checkbox">Administrateur (acc&egrave;s &agrave; tout)</label>
<div style="margin-top:16px"><button id="add">Cr&eacute;er le compte</button></div>
<p style="margin-top:12px">Note le mot de passe avant de cr&eacute;er : il n'est plus affich&eacute; ensuite. La personne pourra le changer ici.</p></div>
<div class="card" id="camps" hidden><h2>Propri&eacute;taire des campagnes</h2><table><tbody id="clist"></tbody></table></div>
</main><script>
var $=function(i){return document.getElementById(i)};
var toastTimer=null;
function say(t,bad){var m=$('msg');m.className=bad?'err':'ok';m.textContent=t;
  var d=document.getElementById('toast');if(!d){d=document.createElement('div');d.id='toast';d.setAttribute('role','status');document.body.appendChild(d);}
  d.style.cssText='position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:9999;max-width:min(620px,94vw);padding:13px 18px;border-radius:14px;font:15px/1.4 system-ui,sans-serif;box-shadow:0 12px 40px rgba(0,0,0,.55);color:#fff;border:1px solid rgba(255,255,255,.25);cursor:pointer;background:'+(bad?'#8a1f2b':'#136b4f');
  d.textContent=t;d.hidden=false;d.onclick=function(){d.hidden=true;};
  clearTimeout(toastTimer);toastTimer=setTimeout(function(){d.hidden=true;},bad?15000:8000);}
function api(method,url,body){return fetch(url,{method:method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined}).then(function(r){return r.json().catch(function(){return{}}).then(function(d){if(!r.ok)throw new Error(d.detail||'Erreur');return d;});});}
function cell(tr,text){var td=document.createElement('td');td.textContent=text;tr.appendChild(td);return td;}
function btn(label,cls,fn){var b=document.createElement('button');b.textContent=label;b.className=cls||'ghost';b.onclick=fn;return b;}
var AI_NAMES=['GEMINI_API_KEY','OPENROUTER_API_KEY','GROQ_API_KEY','NVIDIA_API_KEY','COHERE_API_KEY'];
function aiRow(host,n,k){var w=document.createElement('div');var l=document.createElement('label');l.textContent=(n==='GEMINI_API_KEY'?'Colle ta cl\u00e9 Gemini ici':k.label)+(k.configured?' (d\u00e9j\u00e0 enregistr\u00e9e : laisse vide pour la conserver)':'');l.setAttribute('for','k_'+n);
  var i=document.createElement('input');i.id='k_'+n;i.type='password';i.autocomplete='new-password';w.appendChild(l);w.appendChild(i);
  if(n!=='GEMINI_API_KEY'&&k.key_url){var a=document.createElement('a');a.href=k.key_url;a.target='_blank';a.rel='noopener';a.textContent=' obtenir une cl\u00e9';w.appendChild(a);}
  if(k.configured){w.appendChild(btn('Supprimer','danger',function(){api('PUT','/api/auth/ai',{clear:[n]}).then(function(){say('Cl\u00e9 supprim\u00e9e.');loadAi();}).catch(function(e){say(e.message,1)});}));}
  host.appendChild(w);}
function loadAi(){api('GET','/api/auth/ai').then(function(a){var ok=a.keys.GEMINI_API_KEY.configured;$('aistate').textContent=ok?'\u2713 Ta cl\u00e9 Gemini est enregistr\u00e9e.':'\u00c0 faire : ajoute ta cl\u00e9 Gemini gratuite (1 minute).';$('aistate').style.color=ok?'#7ee0c3':'#ffd479';$('ushared').checked=a.use_shared;$('aigemini').textContent='';$('aiothers').textContent='';
  AI_NAMES.forEach(function(n){aiRow(n==='GEMINI_API_KEY'?$('aigemini'):$('aiothers'),n,a.keys[n]);});});}
var GOOGLE_ON=false;
function loadGoogle(me){var q=new URLSearchParams(location.search).get('g');
  var msgs={ok:'Compte Google li\u00e9.',taken:'Cette adresse Google est d\u00e9j\u00e0 li\u00e9e \u00e0 un autre compte.',err:'La liaison Google a \u00e9chou\u00e9.',off:'La connexion Google n\u2019est pas configur\u00e9e sur ce serveur.'};
  if(q&&msgs[q])say(msgs[q],q!=='ok');
  $('gstate').textContent=me.email?'Compte Google li\u00e9 : '+me.email:(me.google_enabled?'Aucun compte Google li\u00e9.':'La connexion Google n\u2019est pas configur\u00e9e sur ce serveur.');
  $('glink').hidden=!me.google_enabled;if(me.email)$('glink').firstChild.textContent='Changer de compte Google';}
function loadGAdmin(){$('gadmin').hidden=false;$('gaurl').textContent=location.origin+'/login/google/callback';
  api('GET','/api/auth/google-config').then(function(g){$('gaid').value=g.client_id||'';$('gasec').value='';$('gasnote').textContent=g.secret_configured?'(d\u00e9j\u00e0 enregistr\u00e9 : laisse vide pour le conserver)':'';
    $('gastate').textContent=g.enabled?'\u2713 Connexion Google active : le bouton appara\u00eet sur la page de connexion.':'Pas encore configur\u00e9e : le bouton Google n\u2019appara\u00eet pas.';});}
function loadMail(){api('GET','/api/auth/mail').then(function(m){var g=m.configured&&m.mode==='gmail';$('ma').value=g?'':(m.address||'');$('mh').value=m.configured&&!g&&m.host!=='smtp.gmail.com'?m.host:'';$('mo').value=m.configured&&!g&&m.port!==587?m.port:'';$('mp').value='';$('mpnote').textContent=m.configured&&!g?'(d\u00e9j\u00e0 enregistr\u00e9 : laisse vide pour le conserver)':'';
  $('mgoogle').hidden=!GOOGLE_ON;$('mgbtn').firstChild.textContent=g?'R\u00e9autoriser l\u2019envoi avec Google':'Envoyer avec mon compte Google';
  $('mapp').open=!GOOGLE_ON&&!g;
  $('mailstate').textContent=g?'Envoi depuis '+m.address+' avec ton compte Google.':(m.configured?'Envoi depuis '+m.address+' avec un mot de passe d\u2019application.':'Aucune adresse enregistr\u00e9e : tes campagnes ne pourront pas envoyer.');});}
function load(){
  loadAi();
  api('GET','/api/auth/me').then(function(me){GOOGLE_ON=!!me.google_enabled;loadMail();loadGoogle(me);
    $('who').textContent='Compte : '+me.user;$('role').textContent=me.admin?'Administrateur':'Utilisateur';
    if(!me.admin)return;$('admin').hidden=false;$('camps').hidden=false;loadGAdmin();
    Promise.all([api('GET','/api/auth/users'),api('GET','/api/auth/campaigns')]).then(function(r){
      var us=r[0].users,tb=$('users');tb.textContent='';
      us.forEach(function(u){var tr=document.createElement('tr');cell(tr,u.user+(u.email?' ('+u.email+')':''));cell(tr,u.admin?'admin':'utilisateur');cell(tr,String(u.campaigns));
        var td=cell(tr,'');
        td.appendChild(btn('Nouveau mot de passe','ghost',function(){var p=prompt('Nouveau mot de passe pour '+u.user+' (12 caract\\u00e8res min.)');if(!p)return;api('POST','/api/auth/users/'+u.user+'/password',{password:p}).then(function(){say('Mot de passe de '+u.user+' modifi\\u00e9.')}).catch(function(e){say(e.message,1)});}));
        if(u.user!==me.user)td.appendChild(btn('Supprimer','danger',function(){if(!confirm('Supprimer '+u.user+' ? Ses campagnes seront mises en pause et rattach\\u00e9es \\u00e0 ton compte.'))return;api('DELETE','/api/auth/users/'+u.user).then(function(){say('Compte supprim\\u00e9.');load();}).catch(function(e){say(e.message,1)});}));
        tb.appendChild(tr);});
      var cl=$('clist');cl.textContent='';
      if(!r[1].campaigns.length){var t=document.createElement('tr');cell(t,'Aucune campagne.');cl.appendChild(t);}
      r[1].campaigns.forEach(function(c){var tr=document.createElement('tr');cell(tr,c.name);var td=document.createElement('td');var s=document.createElement('select');
        us.forEach(function(u){var o=document.createElement('option');o.value=o.textContent=u.user;if(u.user===c.owner)o.selected=true;s.appendChild(o);});
        s.onchange=function(){api('POST','/api/auth/campaigns/'+c.id+'/owner',{owner:s.value}).then(function(){say('Propri\\u00e9taire de \\u00ab '+c.name+' \\u00bb : '+s.value+'.');load();}).catch(function(e){say(e.message,1)});};
        td.appendChild(s);tr.appendChild(td);cl.appendChild(tr);});
    });
  });
}
$('gasave').onclick=function(){api('PUT','/api/auth/google-config',{client_id:$('gaid').value,client_secret:$('gasec').value}).then(function(){say('R\u00e9glage Google enregistr\u00e9.');load();}).catch(function(e){say(e.message,1)});};
$('chg').onclick=function(){api('POST','/api/auth/password',{current:$('cur').value,password:$('new1').value}).then(function(){say('Mot de passe modifi\\u00e9.');$('cur').value=$('new1').value='';}).catch(function(e){say(e.message,1)});};
$('msave').onclick=function(){api('PUT','/api/auth/mail',{address:$('ma').value,password:$('mp').value,host:$('mh').value,port:$('mo').value||null}).then(function(){say('Adresse enregistr\u00e9e.');loadMail();}).catch(function(e){say(e.message,1)});};
$('mtest').onclick=function(){say('Envoi du test...');api('POST','/api/auth/mail/test').then(function(r){say(r.message);}).catch(function(e){say(e.message,1)});};
$('mdel').onclick=function(){if(!confirm('Supprimer ton adresse d\u2019envoi ?'))return;api('DELETE','/api/auth/mail').then(function(){say('Adresse supprim\u00e9e.');loadMail();}).catch(function(e){say(e.message,1)});};
function aiKeys(){var keys={};AI_NAMES.forEach(function(n){var v=$('k_'+n)&&$('k_'+n).value.replace(/\\s+/g,'');if(v)keys[n]=v;});return keys;}
$('aisave').onclick=function(){var keys=aiKeys(),g=keys.GEMINI_API_KEY;
  if(g&&g.length<20){say('Cette cl\u00e9 est trop courte : copie-la en entier avec l\u2019ic\u00f4ne copier de Google AI Studio.',1);return;}
  if(!g&&!$('aistate').textContent.startsWith('\u2713')){say('Colle d\u2019abord ta cl\u00e9 dans la case.',1);return;}
  say('Enregistrement et test en cours...');
  api('PUT','/api/auth/ai',{keys:keys,use_shared:$('ushared').checked}).then(function(){loadAi();return api('POST','/api/auth/ai/test',{provider:'gemini'});}).then(function(r){say((r.status==='ok'?'\u2713 Cl\u00e9 enregistr\u00e9e et fonctionnelle. ':'\u2717 Cl\u00e9 enregistr\u00e9e mais le test a \u00e9chou\u00e9 : ')+r.detail,r.status!=='ok');}).catch(function(e){say(e.message,1)});};
$('aisave2').onclick=function(){api('PUT','/api/auth/ai',{keys:aiKeys(),use_shared:$('ushared').checked}).then(function(){say('Cl\u00e9s enregistr\u00e9es.');loadAi();}).catch(function(e){say(e.message,1)});};
$('iadd').onclick=function(){api('POST','/api/auth/users/invite',{email:$('ie').value,admin:$('ia').checked}).then(function(r){say('Invitation cr\u00e9\u00e9e ('+r.user+').');$('ie').value='';$('ia').checked=false;load();}).catch(function(e){say(e.message,1)});};
$('gen').onclick=function(){var a=new Uint32Array(16);crypto.getRandomValues(a);var cs='abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789';$('np').value=Array.prototype.map.call(a,function(x){return cs[x%cs.length]}).join('');};
$('add').onclick=function(){api('POST','/api/auth/users',{user:$('nu').value,password:$('np').value,admin:$('na').checked}).then(function(){say('Compte '+$('nu').value+' cr\\u00e9\\u00e9.');$('nu').value=$('np').value='';$('na').checked=false;load();}).catch(function(e){say(e.message,1)});};
load();
</script></body></html>""".replace("__STYLE__", _STYLE)

_HEAD_RE = re.compile(rb"<head[^>]*>", re.I)
_BODY_END_RE = re.compile(rb"</body>", re.I)
_SCRIPT_TAG = b'<script src="/auth-ui.js"></script>'


def _inject_script(html: bytes) -> bytes:
    match = _HEAD_RE.search(html)
    if match:
        return html[: match.end()] + _SCRIPT_TAG + html[match.end():]
    ends = list(_BODY_END_RE.finditer(html))
    if ends:
        return html[: ends[-1].start()] + _SCRIPT_TAG + html[ends[-1].start():]
    return html + _SCRIPT_TAG


def _forbidden_for_user(method: str, path: str) -> bool:
    """True si un compte NON admin n'a pas le droit d'appeler cette route."""
    if path.startswith(("/api/env", "/api/backup", "/api/restore")):
        return True
    if method in ("GET", "HEAD", "OPTIONS"):
        return False
    return not (path.startswith("/api/campaigns") or path == "/api/templates/preview")


# --------------------------------------------------------------------------- middleware ASGI

class AuthMiddleware:
    def __init__(self, app):
        self.app = app
        self._fails: dict[str, list[float]] = {}
        self._hash_slots = asyncio.Semaphore(2)   # evite de saturer la RAM de la petite VM

    # -- utilitaires
    @staticmethod
    def _headers(scope) -> dict[str, str]:
        return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}

    @staticmethod
    def _client_ip(scope, headers) -> str:
        peer = (scope.get("client") or ("?", 0))[0]
        forwarded = headers.get("x-forwarded-for")
        if forwarded and peer in ("127.0.0.1", "::1"):
            return forwarded.split(",")[-1].strip() or peer
        return peer

    @staticmethod
    def _is_https(scope, headers) -> bool:
        return scope.get("scheme") == "https" or headers.get("x-forwarded-proto", "").lower() == "https"

    @staticmethod
    def _cookie(headers) -> str | None:
        for part in headers.get("cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE_NAME:
                return value
        return None

    @staticmethod
    def _security_headers(https: bool) -> list[tuple[bytes, bytes]]:
        items = [
            (b"x-frame-options", b"DENY"),
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"same-origin"),
            (b"x-robots-tag", b"noindex, nofollow"),
        ]
        if https:
            items.append((b"strict-transport-security", b"max-age=31536000"))
        return items

    @staticmethod
    def _same_origin(headers) -> bool:
        origin = headers.get("origin")
        return not origin or urlsplit(origin).netloc == headers.get("host", "")

    def _blocked(self, ip: str) -> bool:
        now = time.time()
        recent = [t for t in self._fails.get(ip, []) if now - t < FAIL_WINDOW]
        if recent:
            self._fails[ip] = recent
        else:
            self._fails.pop(ip, None)
        if len(self._fails) > 2000:
            self._fails.clear()
        return len(recent) >= MAX_FAILS

    async def _reply(self, send, status, body=b"", *, https=False, headers=(), ctype="text/html; charset=utf-8"):
        out = [(b"content-type", ctype.encode()), (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store")]
        out += list(headers) + self._security_headers(https)
        await send({"type": "http.response.start", "status": status, "headers": out})
        await send({"type": "http.response.body", "body": body})

    async def _json(self, send, status, obj, *, https=False, headers=()):
        await self._reply(send, status, json.dumps(obj, ensure_ascii=False).encode(), https=https, headers=headers,
                          ctype="application/json")

    async def _error(self, send, status, detail, *, https=False):
        await self._json(send, status, {"detail": detail}, https=https)

    async def _redirect(self, send, location, *, https=False, headers=()):
        await self._reply(send, 303, b"", https=https, headers=[(b"location", location.encode())] + list(headers))

    @staticmethod
    def _set_cookie(value: str, max_age: int, https: bool) -> tuple[bytes, bytes]:
        cookie = f"{COOKIE_NAME}={value}; Max-Age={max_age}; Path=/; HttpOnly; SameSite=Lax"
        if https:
            cookie += "; Secure"
        return (b"set-cookie", cookie.encode())

    @staticmethod
    async def _read_body(receive, limit=8192) -> bytes:
        chunks, size = [], 0
        while True:
            message = await receive()
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                return b""
            chunks.append(chunk)
            if not message.get("more_body"):
                return b"".join(chunks)

    async def _read_json(self, receive) -> dict:
        try:
            data = json.loads((await self._read_body(receive)) or b"{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    async def _check_password(self, user, password) -> bool:
        async with self._hash_slots:
            return await asyncio.to_thread(verify_password, user, password)

    async def _hash_and_save(self, user, password, admin=None):
        async with self._hash_slots:
            await asyncio.to_thread(set_password, user, password, admin)

    # -- point d'entree
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":          # lifespan (demarrage du scheduler) et websockets : on laisse passer
            return await self.app(scope, receive, send)

        headers = self._headers(scope)
        https = self._is_https(scope, headers)
        method, path = scope["method"], scope["path"]

        if not load_users():
            msg = "Aucun compte configure. Sur le serveur : python -m src.daily_briefing.auth set-password"
            return await self._reply(send, 503, msg.encode(), https=https, ctype="text/plain; charset=utf-8")

        user = session_user(self._cookie(headers))

        if path == "/privacy" and method == "GET":
            return await self._reply(send, 200, PRIVACY_HTML.encode(), https=https)

        if path == "/login":
            if method == "GET":
                if user:
                    return await self._redirect(send, "/", https=https)
                query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
                error = LOGIN_ERRORS.get(query.get("e", [""])[0], "")
                page = LOGIN_HTML.replace("__ERROR__", f'<div class="err">{error}</div>' if error else "")
                page = page.replace("__GOOGLE__", GOOGLE_BUTTON if google_login.enabled() else "")
                return await self._reply(send, 200, page.encode(), https=https)
            if method == "POST":
                return await self._handle_login(scope, receive, send, headers, https)
            return await self._reply(send, 405, b"", https=https)

        if path in ("/login/google", "/login/google/link", "/login/google/callback") and method == "GET":
            if path == "/login/google/callback":
                return await self._google_callback(scope, send, headers, https, user)
            if path == "/login/google/link" and not user:
                return await self._redirect(send, "/login", https=https)
            force = "consent=1" in scope.get("query_string", b"").decode("latin-1").split("&")
            return await self._google_start(send, headers, https, user if path.endswith("/link") else None, force)

        if path == "/logout" and method == "POST":
            if not self._same_origin(headers):
                return await self._reply(send, 403, b"", https=https)
            return await self._redirect(send, "/login", https=https, headers=[self._set_cookie("", 0, https)])

        if not user:
            if path == "/api/health":         # sonde minimale, sans aucune info interne
                return await self._reply(send, 200, b'{"ok":true}', https=https, ctype="application/json")
            if path.startswith("/api/"):
                return await self._error(send, 401, "Non authentifie", https=https)
            return await self._redirect(send, "/login", https=https)

        if method in UNSAFE_METHODS and not self._same_origin(headers):
            return await self._error(send, 403, "Origine refusee", https=https)

        users = load_users()
        admin = bool(users[user].get("admin"))

        if path == "/auth-ui.js":
            return await self._reply(send, 200, AUTH_UI_JS, https=https, ctype="application/javascript; charset=utf-8")
        if path == "/account" and method == "GET":
            return await self._reply(send, 200, ACCOUNT_HTML.encode(), https=https)
        if path.startswith("/api/auth/"):
            return await self._account_api(path, method, receive, send, https, user, admin, users)

        if not admin and _forbidden_for_user(method, path):
            return await self._error(send, 403, FORBIDDEN, https=https)

        rewrite = None
        match = CAMPAIGN_ID_RE.match(path)
        if match and not admin:
            owner = await asyncio.to_thread(owner_of, int(match.group(1)))
            if owner != user:
                return await self._error(send, 404, "Automatisation introuvable.", https=https)

        if path == "/api/campaigns" and method == "POST":
            rewrite = self._rewrite_create(user)
        elif match and method == "PUT":
            rewrite = self._rewrite_name_error
        elif not admin and method == "GET" and path in ("/api/campaigns", "/api/campaigns/send-jobs", "/api/activity-logs"):
            ids = await asyncio.to_thread(owned_ids, user)
            rewrite = self._rewrite_filter(path, ids)
        elif method == "GET" and path in ("/", "/index.html"):
            rewrite = self._rewrite_inject

        await self._passthrough(scope, receive, send, https, rewrite)

    # -- reecritures de reponses
    @staticmethod
    def _json_body(status, ctype, body):
        if "json" not in ctype:
            return None
        try:
            return json.loads(body)
        except ValueError:
            return None

    @staticmethod
    def _dump(data) -> bytes:
        return json.dumps(data, ensure_ascii=False).encode()

    async def _rewrite_inject(self, status, ctype, body):
        if status == 200 and ctype.startswith("text/html"):
            return _inject_script(body)
        return None

    async def _rewrite_name_error(self, status, ctype, body):
        data = self._json_body(status, ctype, body)
        if status == 400 and isinstance(data, dict) and "existe déjà" in str(data.get("detail", "")):
            return self._dump({"detail": "Ce nom d’automatisation est déjà utilisé (par toi ou par un autre compte). Choisis-en un autre."})
        return None

    def _rewrite_create(self, user):
        async def rewrite(status, ctype, body):
            data = self._json_body(status, ctype, body)
            if status == 200 and isinstance(data, dict) and isinstance(data.get("campaign"), dict) and "id" in data["campaign"]:
                await asyncio.to_thread(set_owner, int(data["campaign"]["id"]), user)
                return None
            return await self._rewrite_name_error(status, ctype, body)
        return rewrite

    def _rewrite_filter(self, path, ids):
        shown = {str(i) for i in ids}

        async def rewrite(status, ctype, body):
            data = self._json_body(status, ctype, body)
            if status != 200 or not isinstance(data, dict):
                return None
            if path == "/api/campaigns":
                data["campaigns"] = [c for c in data.get("campaigns", []) if str(c.get("id")) in shown]
            elif path == "/api/campaigns/send-jobs":
                data["jobs"] = {k: v for k, v in (data.get("jobs") or {}).items() if str(k) in shown}
            else:
                data["logs"] = [r for r in data.get("logs", []) if str((r.get("details") or {}).get("campaign_id", "")) in shown]
            return self._dump(data)
        return rewrite

    # -- API comptes
    async def _account_api(self, path, method, receive, send, https, user, admin, users):
        if path == "/api/auth/me" and method == "GET":
            return await self._json(send, 200, {"user": user, "admin": admin, "email": users[user].get("email", ""),
                                                "google_enabled": google_login.enabled()}, https=https)

        if path == "/api/auth/password" and method == "POST":
            body = await self._read_json(receive)
            if not await self._check_password(user, str(body.get("current", ""))):
                return await self._error(send, 400, "Mot de passe actuel incorrect.", https=https)
            try:
                await self._hash_and_save(user, str(body.get("password", "")))
            except ValueError as exc:
                return await self._error(send, 400, str(exc), https=https)
            cookie = self._set_cookie(make_token(user), SESSION_TTL, https)   # l'ancienne session devient invalide
            return await self._json(send, 200, {"ok": True}, https=https, headers=[cookie])

        if path.startswith("/api/auth/mail"):
            return await self._mail_api(path, method, receive, send, https, user)
        if path.startswith("/api/auth/ai"):
            return await self._ai_api(path, method, receive, send, https, user)

        if not admin:
            return await self._error(send, 403, FORBIDDEN, https=https)

        if path == "/api/auth/google-config" and method == "GET":
            return await self._json(send, 200, await asyncio.to_thread(google_login.public_config), https=https)
        if path == "/api/auth/google-config" and method == "PUT":
            body = await self._read_json(receive)
            try:
                await asyncio.to_thread(google_login.save_config, str(body.get("client_id", "")), str(body.get("client_secret", "")))
            except ValueError as exc:
                return await self._error(send, 400, str(exc), https=https)
            logger.info("Connexion Google configuree par %s", user)
            return await self._json(send, 200, {"ok": True, **google_login.public_config()}, https=https)

        if path == "/api/auth/users" and method == "GET":
            counts: dict[str, int] = {}
            for c in await asyncio.to_thread(all_campaigns):
                counts[c["owner"]] = counts.get(c["owner"], 0) + 1
            rows = [{"user": u, "admin": bool(r.get("admin")), "campaigns": counts.get(u, 0), "email": r.get("email", "")}
                    for u, r in sorted(users.items())]
            return await self._json(send, 200, {"users": rows}, https=https)

        if path == "/api/auth/users" and method == "POST":
            body = await self._read_json(receive)
            try:
                name = clean_name(str(body.get("user", "")))
                if name in users:
                    raise ValueError("Cet identifiant existe déjà.")
                await self._hash_and_save(name, str(body.get("password", "")), bool(body.get("admin")))
            except ValueError as exc:
                return await self._error(send, 400, str(exc), https=https)
            logger.info("Compte %s cree par %s", name, user)
            return await self._json(send, 200, {"ok": True}, https=https)

        if path == "/api/auth/users/invite" and method == "POST":
            body = await self._read_json(receive)
            try:
                name = invite_user(str(body.get("email", "")), bool(body.get("admin")))
            except ValueError as exc:
                return await self._error(send, 400, str(exc), https=https)
            logger.info("Invitation Google pour %s creee par %s", name, user)
            return await self._json(send, 200, {"ok": True, "user": name}, https=https)

        match = USER_PASSWORD_RE.match(path)
        if match and method == "POST":
            target = match.group(1)
            if target not in users:
                return await self._error(send, 404, "Compte introuvable.", https=https)
            body = await self._read_json(receive)
            try:
                await self._hash_and_save(target, str(body.get("password", "")))
            except ValueError as exc:
                return await self._error(send, 400, str(exc), https=https)
            extra = [self._set_cookie(make_token(user), SESSION_TTL, https)] if target == user else []
            return await self._json(send, 200, {"ok": True}, https=https, headers=extra)

        match = USER_RE.match(path)
        if match and method == "DELETE":
            target = match.group(1)
            if target not in users:
                return await self._error(send, 404, "Compte introuvable.", https=https)
            if target == user:
                return await self._error(send, 400, "Tu ne peux pas supprimer ton propre compte.", https=https)
            moved = await asyncio.to_thread(reassign_and_pause, target, user)
            delete_user(target)
            logger.info("Compte %s supprime par %s (%s campagnes rattachees)", target, user, moved)
            return await self._json(send, 200, {"ok": True, "reassigned": moved}, https=https)

        if path == "/api/auth/campaigns" and method == "GET":
            return await self._json(send, 200, {"campaigns": await asyncio.to_thread(all_campaigns)}, https=https)

        match = CAMPAIGN_OWNER_RE.match(path)
        if match and method == "POST":
            body = await self._read_json(receive)
            owner = str(body.get("owner", ""))
            if owner not in users:
                return await self._error(send, 400, "Compte inconnu.", https=https)
            await asyncio.to_thread(set_owner, int(match.group(1)), owner)
            return await self._json(send, 200, {"ok": True}, https=https)

        return await self._error(send, 404, "Introuvable.", https=https)

    # -- connexion Google (voir google_login.py)
    @staticmethod
    def _oauth_cookie(value: str, max_age: int, https: bool) -> tuple[bytes, bytes]:
        cookie = f"{google_login.OAUTH_COOKIE}={value}; Max-Age={max_age}; Path=/login/google; HttpOnly; SameSite=Lax"
        return (b"set-cookie", (cookie + ("; Secure" if https else "")).encode())

    async def _google_start(self, send, headers, https, link_user, force=False):
        if not google_login.enabled():
            return await self._redirect(send, "/login?e=5" if not link_user else "/account?g=off", https=https)
        redirect = google_login.redirect_uri(headers, https)
        url, verifier = google_login.new_flow(_sign, "link" if link_user else "login", link_user or "", redirect, force)
        await self._redirect(send, url, https=https, headers=[self._oauth_cookie(verifier, google_login.STATE_TTL, https)])

    async def _google_callback(self, scope, send, headers, https, user):
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        verifier = ""
        for part in headers.get("cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == google_login.OAUTH_COOKIE:
                verifier = value
        clear = [self._oauth_cookie("", 0, https)]
        state = google_login.check_state(_sign, query.get("state", [""])[0], verifier)
        mode = (state or {}).get("m", "login")
        fail = "/account?g=err" if mode == "link" else "/login?e=3"
        code = query.get("code", [""])[0]
        if not state or not code or "error" in query or not google_login.enabled():
            return await self._redirect(send, fail, https=https, headers=clear)
        try:
            ident = await asyncio.to_thread(google_login.exchange_full, code, verifier, google_login.redirect_uri(headers, https))
            email, verified = ident["email"], ident["verified"]
        except Exception:
            logger.warning("Connexion Google : échec de l'échange du code")
            return await self._redirect(send, fail, https=https, headers=clear)
        if not email or not verified:
            return await self._redirect(send, fail, https=https, headers=clear)
        users = load_users()
        owner = next((u for u, r in users.items() if (r.get("email") or "").lower() == email), None)
        if mode == "link":
            if not user or user != state.get("u"):
                return await self._redirect(send, "/login?e=3", https=https, headers=clear)
            if owner and owner != user:
                return await self._redirect(send, "/account?g=taken", https=https, headers=clear)
            users[user]["email"] = email
            _save_users(users)
            if await self._store_send_grant(user, email, ident, bool(state.get("f"))) == "retry":
                return await self._redirect(send, "/login/google/link?consent=1", https=https, headers=clear)
            return await self._redirect(send, "/account?g=ok", https=https, headers=clear)
        if not owner:
            logger.warning("Connexion Google refusée : adresse sans compte (%s)", email)
            return await self._redirect(send, "/login?e=4", https=https, headers=clear)
        logger.info("Connexion Google réussie de %s", owner)
        if await self._store_send_grant(owner, email, ident, bool(state.get("f"))) == "retry":
            return await self._redirect(send, "/login/google?consent=1", https=https, headers=clear)
        cookie = self._set_cookie(make_token(owner), SESSION_TTL, https)
        await self._redirect(send, "/", https=https, headers=clear + [cookie])

    async def _store_send_grant(self, user, email, ident, forced) -> str:
        """Garde le jeton d'envoi Gmail si l'utilisateur l'a accordé. Renvoie "retry" s'il faut redemander le consentement."""
        from . import user_mail
        if not ident.get("can_send"):
            return "no"
        token = ident.get("refresh_token") or ""
        if token:
            await asyncio.to_thread(user_mail.set_gmail, user, email, token)
            logger.info("Envoi par Google autorisé pour %s", user)
            return "ok"
        if forced or await asyncio.to_thread(user_mail.has_gmail, user):
            return "no"      # déjà enregistré, ou Google n'a pas renvoyé de jeton malgré le consentement
        return "retry"       # permission accordée mais pas de jeton : on redemande une fois avec consentement forcé

    # -- clés IA de l'utilisateur (voir user_ai.py)
    async def _ai_api(self, path, method, receive, send, https, user):
        from . import user_ai
        if path == "/api/auth/ai" and method == "GET":
            return await self._json(send, 200, await asyncio.to_thread(user_ai.public_ai, user), https=https)
        if path == "/api/auth/ai" and method == "PUT":
            body = await self._read_json(receive)
            try:
                await asyncio.to_thread(user_ai.set_ai, user, body.get("keys") if isinstance(body.get("keys"), dict) else {},
                                        body.get("clear") if isinstance(body.get("clear"), list) else [],
                                        body.get("use_shared") if isinstance(body.get("use_shared"), bool) else None)
            except ValueError as exc:
                return await self._error(send, 400, str(exc), https=https)
            return await self._json(send, 200, {"ok": True}, https=https)
        if path == "/api/auth/ai/test" and method == "POST":
            body = await self._read_json(receive)
            provider = str(body.get("provider", "gemini"))
            if provider not in user_ai.llm_service.PROVIDERS:
                return await self._error(send, 400, "Fournisseur inconnu.", https=https)
            result = await asyncio.to_thread(user_ai.test_provider, user, provider)
            return await self._json(send, 200, result, https=https)
        return await self._error(send, 404, "Introuvable.", https=https)

    # -- adresse d'envoi de l'utilisateur (voir user_mail.py)
    async def _mail_api(self, path, method, receive, send, https, user):
        from . import user_mail
        if path == "/api/auth/mail" and method == "GET":
            return await self._json(send, 200, await asyncio.to_thread(user_mail.public_mail, user), https=https)
        if path == "/api/auth/mail" and method == "PUT":
            body = await self._read_json(receive)
            try:
                await asyncio.to_thread(user_mail.set_mail, user, str(body.get("address", "")), str(body.get("password", "")),
                                        str(body.get("host", "")), body.get("port"))
            except ValueError as exc:
                return await self._error(send, 400, str(exc), https=https)
            return await self._json(send, 200, {"ok": True}, https=https)
        if path == "/api/auth/mail" and method == "DELETE":
            await asyncio.to_thread(user_mail.clear_mail, user)
            return await self._json(send, 200, {"ok": True}, https=https)
        if path == "/api/auth/mail/test" and method == "POST":
            try:
                message = await asyncio.to_thread(user_mail.send_test, user)
            except Exception as exc:
                text = str(exc)
                if "Username and Password not accepted" in text or "535" in text:
                    text = "Adresse ou mot de passe d'application refusé par le serveur mail."
                return await self._error(send, 400, text[:300], https=https)
            return await self._json(send, 200, {"ok": True, "message": message}, https=https)
        return await self._error(send, 404, "Introuvable.", https=https)

    async def _handle_login(self, scope, receive, send, headers, https):
        if not self._same_origin(headers):
            return await self._reply(send, 403, b"", https=https)
        ip = self._client_ip(scope, headers)
        if self._blocked(ip):
            return await self._redirect(send, "/login?e=2", https=https)
        form = parse_qs((await self._read_body(receive)).decode("utf-8", "replace"))
        name = form.get("username", [""])[0][:128].strip().lower()
        password = form.get("password", [""])[0][:256]
        if not await self._check_password(name, password):
            self._fails.setdefault(ip, []).append(time.time())
            logger.warning("Connexion refusee depuis %s", ip)
            await asyncio.sleep(FAIL_DELAY)
            return await self._redirect(send, "/login?e=1", https=https)
        self._fails.pop(ip, None)
        logger.info("Connexion reussie de %s depuis %s", name, ip)
        await self._redirect(send, "/", https=https, headers=[self._set_cookie(make_token(name), SESSION_TTL, https)])

    async def _passthrough(self, scope, receive, send, https, rewrite=None):
        extra = self._security_headers(https)
        if rewrite:   # on veut la reponse complete (pas de 304, pas de pathsend) pour pouvoir la modifier
            scope = dict(scope)
            scope["headers"] = [(k, v) for k, v in scope["headers"] if k not in (b"if-none-match", b"if-modified-since", b"range")]
            scope["extensions"] = {k: v for k, v in (scope.get("extensions") or {}).items() if k != "http.response.pathsend"}
        state: dict = {"start": None, "buf": None}

        async def wrapped(message):
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                present = {k.lower() for k, _ in hdrs}
                hdrs += [h for h in extra if h[0] not in present]
                message = {**message, "headers": hdrs}
                if rewrite:
                    state["start"], state["buf"] = message, []
                    return
            elif message["type"] == "http.response.body" and state["buf"] is not None:
                state["buf"].append(message.get("body", b""))
                if message.get("more_body"):
                    return
                body = b"".join(state["buf"])
                start = state["start"]
                ctype = next((v.decode("latin-1").lower() for k, v in start["headers"] if k.lower() == b"content-type"), "")
                new_body = await rewrite(start["status"], ctype, body)
                if new_body is not None:
                    body = new_body
                    keep = [(k, v) for k, v in start["headers"] if k.lower() not in (b"content-length", b"etag", b"last-modified")]
                else:
                    keep = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
                keep.append((b"content-length", str(len(body)).encode()))
                await send({**start, "headers": keep})
                await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        await self.app(scope, receive, wrapped)


# --------------------------------------------------------------------------- ligne de commande

def _cli(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    if command == "set-password":
        users = load_users()
        default_user = next(iter(users), "admin")
        user = input(f"Identifiant [{default_user}] : ").strip() or default_user
        password = getpass.getpass(f"Mot de passe ({MIN_PASSWORD_LENGTH} caractères minimum) : ")
        if password != getpass.getpass("Confirmer le mot de passe : "):
            print("Les deux mots de passe different.")
            return 1
        try:
            set_password(user, password)
        except ValueError as exc:
            print(exc)
            return 1
        print(f"Mot de passe enregistre pour '{user.strip().lower()}'. Ses anciennes sessions sont deconnectees.")
        return 0
    if command == "list-users":
        for name, record in sorted(load_users().items()):
            print(f"{name}\t{'admin' if record.get('admin') else 'utilisateur'}")
        return 0
    if command == "revoke-sessions":
        revoke_sessions()
        print("Toutes les sessions ont ete deconnectees.")
        return 0
    print("Usage : python -m src.daily_briefing.auth [set-password | list-users | revoke-sessions]")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
