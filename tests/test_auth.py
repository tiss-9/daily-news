import asyncio
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.daily_briefing import auth  # noqa: E402

HTML = b"<html><head><title>x</title></head><body>hello</body></html>"
PW = "super-mot-de-passe-123"
PW2 = "un-autre-mot-de-passe-456"


class FakeServer:
    """Imite les routes campagnes / logs / sources de server.py."""

    def __init__(self):
        self.campaigns = {}
        self.next_id = 1
        self.calls = []

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        method, path = scope["method"], scope["path"]
        body = b""
        while True:
            m = await receive()
            body += m.get("body", b"")
            if not m.get("more_body"):
                break
        self.calls.append((method, path))
        status, ctype, out = 200, b"application/json", {"ok": True}
        if path in ("/", "/index.html"):
            ctype, out = b"text/html; charset=utf-8", HTML
        elif path == "/api/campaigns" and method == "GET":
            out = {"campaigns": list(self.campaigns.values())}
        elif path == "/api/campaigns" and method == "POST":
            payload = json.loads(body)
            if any(c["name"] == payload["name"] for c in self.campaigns.values()):
                status, out = 400, {"detail": "Ce lien existe déjà pour ce média."}
            else:
                camp = {"id": self.next_id, "name": payload["name"]}
                self.campaigns[self.next_id] = camp
                self.next_id += 1
                out = {"ok": True, "campaign": camp}
        elif path == "/api/campaigns/send-jobs":
            out = {"jobs": {str(i): {"name": c["name"]} for i, c in self.campaigns.items()}}
        elif path == "/api/activity-logs":
            out = {"logs": [{"details": {"campaign_id": i}, "message": c["name"]} for i, c in self.campaigns.items()]
                   + [{"details": {}, "message": "global"}], "has_more": False}
        elif path == "/api/health":
            out = {"ok": True, "database": "/secret/path.db"}
        if isinstance(out, (dict, list)):
            out = json.dumps(out, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", ctype), (b"content-length", str(len(out)).encode()), (b"etag", b"abc")]})
        await send({"type": "http.response.body", "body": out})


def call(app, method, path, headers=None, body=b"", client="1.2.3.4"):
    hdrs = [(b"host", b"example.test")] + [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    path, _, query = path.partition("?")
    scope = {"type": "http", "method": method, "path": path, "query_string": query.encode(),
             "headers": hdrs, "client": (client, 1234), "scheme": "http"}
    sent, pending = [], [{"type": "http.request", "body": body, "more_body": False}]

    async def receive():
        return pending.pop(0) if pending else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    resp_headers = {k.decode().lower(): v.decode() for k, v in sent[0]["headers"]}
    return sent[0]["status"], resp_headers, b"".join(m.get("body", b"") for m in sent[1:])


def login(app, user, password, **kw):
    form = f"username={user}&password={password}".encode()
    return call(app, "POST", "/login", {"content-type": "application/x-www-form-urlencoded"}, form, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        base = Path(self.tmp.name)
        auth.USERS_FILE, auth.AUTH_FILE, auth.SECRET_FILE = base / "users.json", base / "auth.json", base / ".session_secret"
        auth.DB_PATH = base / "sources.db"
        sqlite3.connect(auth.DB_PATH).executescript(
            "CREATE TABLE campaigns(id INTEGER PRIMARY KEY, name TEXT, enabled INTEGER DEFAULT 1);"
            "INSERT INTO campaigns VALUES(100,'Legacy',1);").connection.commit()
        auth.SCRYPT_N, auth.FAIL_DELAY = 2 ** 10, 0
        self.server = FakeServer()
        self.app = auth.AuthMiddleware(self.server)

    def tearDown(self):
        self.tmp.cleanup()

    def cookie(self, user="admin", password=PW):
        status, headers, _ = login(self.app, user, password)
        self.assertEqual((status, headers["location"]), (303, "/"))
        return {"cookie": headers["set-cookie"].split(";")[0]}

    def api(self, who, method, path, payload=None, **extra):
        body = json.dumps(payload).encode() if payload is not None else b""
        status, headers, out = call(self.app, method, path, {**who, **extra}, body)
        try:
            return status, json.loads(out)
        except ValueError:
            return status, out


class LoginTests(Base):
    def test_fail_closed_without_accounts(self):
        self.assertEqual(call(self.app, "GET", "/")[0], 503)

    def test_unauthenticated_is_blocked(self):
        auth.set_password("admin", PW)
        status, headers, _ = call(self.app, "GET", "/")
        self.assertEqual((status, headers["location"]), (303, "/login"))
        self.assertEqual(call(self.app, "GET", "/api/campaigns")[0], 401)
        self.assertEqual(call(self.app, "GET", "/account")[0], 303)
        self.assertEqual(json.loads(call(self.app, "GET", "/api/health")[2]), {"ok": True})
        self.assertEqual(self.server.calls, [])

    def test_login_flow_and_injection(self):
        auth.set_password("admin", PW)
        who = self.cookie("Admin")
        status, headers, body = call(self.app, "GET", "/", {**who, "if-none-match": "abc"})
        self.assertEqual(status, 200)
        self.assertIn(b'<head><script src="/auth-ui.js"></script>', body)
        self.assertEqual(headers["content-length"], str(len(body)))
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertEqual(call(self.app, "GET", "/auth-ui.js", who)[0], 200)
        self.assertIn(b"database", call(self.app, "GET", "/api/health", who)[2])

    def test_wrong_credentials_and_rate_limit(self):
        auth.set_password("admin", PW)
        status, headers, _ = login(self.app, "admin", "mauvais")
        self.assertEqual(headers["location"], "/login?e=1")
        self.assertEqual(login(self.app, "inconnu", PW)[1]["location"], "/login?e=1")
        for _ in range(auth.MAX_FAILS):
            login(self.app, "admin", "mauvais")
        self.assertEqual(login(self.app, "admin", PW)[1]["location"], "/login?e=2")
        self.assertEqual(login(self.app, "admin", PW, client="9.9.9.9")[1]["location"], "/")

    def test_csrf_origin(self):
        auth.set_password("admin", PW)
        who = self.cookie()
        self.assertEqual(call(self.app, "POST", "/api/campaigns", {**who, "origin": "https://evil.test"}, b"{}")[0], 403)
        self.assertEqual(call(self.app, "POST", "/login", {"origin": "https://evil.test"}, b"username=a&password=b")[0], 403)

    def test_tokens(self):
        auth.set_password("admin", PW)
        token = self.cookie()["cookie"].split("=", 1)[1]
        self.assertEqual(auth.session_user(token), "admin")
        body, sig = token.split(".")
        self.assertIsNone(auth.session_user(body + "." + "0" * len(sig)))
        auth.SESSION_TTL = -10
        expired = auth.make_token("admin")
        auth.SESSION_TTL = 30 * 86400
        self.assertIsNone(auth.session_user(expired))
        auth.revoke_sessions()
        self.assertIsNone(auth.session_user(token))

    def test_logout_and_secure_cookie(self):
        auth.set_password("admin", PW)
        _, headers, _ = call(self.app, "POST", "/logout", self.cookie())
        self.assertIn("Max-Age=0", headers["set-cookie"])
        _, headers, _ = call(self.app, "POST", "/login", {"x-forwarded-proto": "https", "content-type": "application/x-www-form-urlencoded"},
                             f"username=admin&password={PW}".encode())
        self.assertIn("Secure", headers["set-cookie"])

    def test_lifespan_passthrough(self):
        seen = []

        async def lifespan_app(scope, receive, send):
            seen.append(scope["type"])

        asyncio.run(auth.AuthMiddleware(lifespan_app)({"type": "lifespan"}, None, None))
        self.assertEqual(seen, ["lifespan"])

    def test_legacy_auth_json_migrates_to_admin(self):
        salt = b"s" * 16
        auth.AUTH_FILE.write_text(json.dumps({"user": "baptiste", "salt": salt.hex(), "n": auth.SCRYPT_N,
                                              "hash": auth._scrypt(PW, salt, auth.SCRYPT_N).hex()}))
        who = self.cookie("baptiste")
        me = self.api(who, "GET", "/api/auth/me")[1]
        self.assertEqual((me["user"], me["admin"]), ("baptiste", True))


class MultiUserTests(Base):
    def setUp(self):
        super().setUp()
        auth.set_password("admin", PW)
        self.admin = self.cookie("admin")
        for name in ("maeva", "paul"):
            self.assertEqual(self.api(self.admin, "POST", "/api/auth/users", {"user": name, "password": PW2})[0], 200)
        self.maeva, self.paul = self.cookie("maeva", PW2), self.cookie("paul", PW2)

    def test_first_account_is_admin_others_not(self):
        users = auth.load_users()
        self.assertTrue(users["admin"]["admin"])
        self.assertFalse(users["maeva"]["admin"])

    def test_campaigns_are_isolated(self):
        self.api(self.maeva, "POST", "/api/campaigns", {"name": "Culture M"})
        self.api(self.paul, "POST", "/api/campaigns", {"name": "Sport P"})
        names = lambda who: sorted(c["name"] for c in self.api(who, "GET", "/api/campaigns")[1]["campaigns"])
        self.assertEqual(names(self.maeva), ["Culture M"])
        self.assertEqual(names(self.paul), ["Sport P"])
        self.assertEqual(names(self.admin), ["Culture M", "Sport P"])
        self.assertEqual(len(self.api(self.maeva, "GET", "/api/campaigns/send-jobs")[1]["jobs"]), 1)
        logs = self.api(self.maeva, "GET", "/api/activity-logs")[1]["logs"]
        self.assertEqual([r["message"] for r in logs], ["Culture M"])

    def test_cannot_touch_someone_elses_campaign(self):
        self.api(self.paul, "POST", "/api/campaigns", {"name": "Sport P"})
        before = len(self.server.calls)
        for method, path in [("PUT", "/api/campaigns/1"), ("DELETE", "/api/campaigns/1"), ("POST", "/api/campaigns/1/send"),
                             ("POST", "/api/campaigns/1/test"), ("POST", "/api/campaigns/1/cancel")]:
            self.assertEqual(self.api(self.maeva, method, path, {})[0], 404, (method, path))
        self.assertEqual(self.api(self.maeva, "DELETE", "/api/campaigns/100")[0], 404)  # campagne sans proprietaire
        self.assertEqual(len(self.server.calls), before)                                # jamais transmis au serveur
        self.assertEqual(self.api(self.paul, "POST", "/api/campaigns/1/send", {})[0], 200)
        self.assertEqual(self.api(self.admin, "POST", "/api/campaigns/1/send", {})[0], 200)

    def test_duplicate_name_message(self):
        self.api(self.maeva, "POST", "/api/campaigns", {"name": "Dup"})
        status, data = self.api(self.paul, "POST", "/api/campaigns", {"name": "Dup"})
        self.assertEqual(status, 400)
        self.assertIn("nom d’automatisation", data["detail"])

    def test_non_admin_restrictions(self):
        for method, path in [("GET", "/api/env"), ("PUT", "/api/env"), ("POST", "/api/env/test-email"), ("GET", "/api/backup"),
                             ("POST", "/api/restore"), ("POST", "/api/links"), ("DELETE", "/api/media/3"), ("POST", "/api/source-groups"),
                             ("PUT", "/api/templates/classic"), ("PUT", "/api/settings"), ("POST", "/api/rss/check"),
                             ("GET", "/api/auth/users"), ("POST", "/api/auth/users"), ("DELETE", "/api/auth/users/paul"),
                             ("GET", "/api/auth/campaigns"), ("POST", "/api/auth/campaigns/1/owner")]:
            status, data = self.api(self.maeva, method, path, {})
            self.assertEqual(status, 403, (method, path))
        for method, path in [("GET", "/api/sources"), ("GET", "/api/templates"), ("POST", "/api/templates/preview"), ("GET", "/account")]:
            self.assertEqual(self.api(self.maeva, method, path, {})[0], 200, (method, path))
        self.assertEqual(self.api(self.admin, "GET", "/api/env")[0], 200)

    def test_account_admin_flags(self):
        me = self.api(self.maeva, "GET", "/api/auth/me")[1]
        self.assertEqual((me["user"], me["admin"]), ("maeva", False))
        me = self.api(self.admin, "GET", "/api/auth/me")[1]
        self.assertEqual((me["user"], me["admin"]), ("admin", True))

    def test_create_user_validation(self):
        for payload in ({"user": "Bad Name", "password": PW2}, {"user": "x", "password": PW2}, {"user": "ok", "password": "court"},
                        {"user": "maeva", "password": PW2}):
            self.assertEqual(self.api(self.admin, "POST", "/api/auth/users", payload)[0], 400, payload)
        self.assertEqual(self.api(self.admin, "POST", "/api/auth/users", {"user": "Nouveau", "password": PW2})[0], 200)
        self.assertIn("nouveau", auth.load_users())

    def test_change_own_password_keeps_session_and_kills_old(self):
        self.assertEqual(self.api(self.maeva, "POST", "/api/auth/password", {"current": "faux", "password": PW})[0], 400)
        self.assertEqual(self.api(self.maeva, "POST", "/api/auth/password", {"current": PW2, "password": "court"})[0], 400)
        status, headers, _ = call(self.app, "POST", "/api/auth/password", self.maeva,
                                  json.dumps({"current": PW2, "password": "nouveau-mdp-solide-1"}).encode())
        self.assertEqual(status, 200)
        new_cookie = {"cookie": headers["set-cookie"].split(";")[0]}
        self.assertEqual(self.api(new_cookie, "GET", "/api/auth/me")[0], 200)
        self.assertEqual(self.api(self.maeva, "GET", "/api/auth/me")[0], 401)
        self.assertEqual(login(self.app, "maeva", "nouveau-mdp-solide-1")[1]["location"], "/")

    def test_admin_resets_password(self):
        self.assertEqual(self.api(self.admin, "POST", "/api/auth/users/paul/password", {"password": "reset-par-admin-99"})[0], 200)
        self.assertEqual(self.api(self.paul, "GET", "/api/auth/me")[0], 401)
        self.assertEqual(self.api(self.admin, "POST", "/api/auth/users/inconnu/password", {"password": "reset-par-admin-99"})[0], 404)

    def test_delete_user_reassigns_and_pauses(self):
        self.api(self.paul, "POST", "/api/campaigns", {"name": "Sport P"})
        auth.set_owner(100, "paul")
        self.assertEqual(self.api(self.admin, "DELETE", "/api/auth/users/admin")[0], 400)    # pas soi-meme
        status, data = self.api(self.admin, "DELETE", "/api/auth/users/paul")
        self.assertEqual((status, data["reassigned"]), (200, 2))
        self.assertNotIn("paul", auth.load_users())
        self.assertEqual(self.api(self.paul, "GET", "/api/campaigns")[0], 401)
        self.assertEqual(auth.owner_of(1), "admin")
        con = sqlite3.connect(auth.DB_PATH)
        self.assertEqual(con.execute("SELECT enabled FROM campaigns WHERE id=100").fetchone()[0], 0)

    def test_admin_reassigns_campaign(self):
        status, data = self.api(self.admin, "GET", "/api/auth/campaigns")
        self.assertEqual(data["campaigns"], [{"id": 100, "name": "Legacy", "owner": "admin"}])
        self.assertEqual(self.api(self.admin, "POST", "/api/auth/campaigns/100/owner", {"owner": "inconnu"})[0], 400)
        self.assertEqual(self.api(self.admin, "POST", "/api/auth/campaigns/100/owner", {"owner": "maeva"})[0], 200)
        self.assertEqual(self.api(self.maeva, "POST", "/api/campaigns/100/send", {})[0], 200)
        users = {u["user"]: u["campaigns"] for u in self.api(self.admin, "GET", "/api/auth/users")[1]["users"]}
        self.assertEqual(users["maeva"], 1)


if __name__ == "__main__":
    unittest.main()
