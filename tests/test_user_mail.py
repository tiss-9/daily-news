import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_auth import Base, PW, PW2  # noqa: E402
from src.daily_briefing import auth, user_mail  # noqa: E402

APP_PASSWORD = "abcd efgh ijkl mnop"


class FakeSMTP:
    sent = []

    def __init__(self, creds):
        self.creds = creds

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def sendmail(self, sender, to, text):
        FakeSMTP.sent.append((self.creds["sender"], sender, to, text))


class UserMailTests(Base):
    def setUp(self):
        super().setUp()
        user_mail.KEY_FILE = Path(self.tmp.name) / ".mail_key"
        FakeSMTP.sent = []
        auth.set_password("admin", PW)
        auth.set_password("alice", PW2)
        auth.set_owner(10, "alice")
        auth.set_owner(11, "admin")

    def test_password_is_encrypted_at_rest(self):
        user_mail.set_mail("alice", "alice@gmail.com", APP_PASSWORD)
        raw = auth.USERS_FILE.read_text(encoding="utf-8")
        self.assertNotIn("abcdefghijklmnop", raw)
        self.assertNotIn("abcd efgh", raw)
        creds = user_mail.credentials_for_user("alice")
        self.assertEqual((creds["sender"], creds["password"], creds["port"], creds["tls"]),
                         ("alice@gmail.com", "abcdefghijklmnop", 587, True))
        if os.name != "nt":      # les droits Unix n'existent pas sous Windows
            self.assertEqual(oct(user_mail.KEY_FILE.stat().st_mode & 0o777), "0o600")

    def test_changing_login_password_keeps_mail(self):
        user_mail.set_mail("alice", "alice@gmail.com", APP_PASSWORD)
        auth.set_password("alice", "encore-un-autre-mdp-789")
        self.assertTrue(user_mail.public_mail("alice")["configured"])
        self.assertEqual(user_mail.credentials_for_user("alice")["password"], "abcdefghijklmnop")

    def test_update_without_password_keeps_old_one(self):
        user_mail.set_mail("alice", "alice@gmail.com", APP_PASSWORD)
        user_mail.set_mail("alice", "alice2@gmail.com", "", port=465)
        creds = user_mail.credentials_for_user("alice")
        self.assertEqual((creds["sender"], creds["password"], creds["ssl"], creds["tls"]),
                         ("alice2@gmail.com", "abcdefghijklmnop", True, False))

    def test_validation(self):
        with self.assertRaises(ValueError):
            user_mail.set_mail("alice", "pas-un-mail", APP_PASSWORD)
        with self.assertRaises(ValueError):
            user_mail.set_mail("alice", "a@b.fr", "")
        with self.assertRaises(ValueError):
            user_mail.set_mail("alice", "a@b.fr", "x", host="evil host;")

    def test_sender_selection_per_campaign(self):
        with self.assertRaises(ValueError) as ctx:
            user_mail.credentials_for_campaign(10)            # alice sans adresse : refusé
        self.assertIn("Mon compte", str(ctx.exception))
        env = {"EMAIL_SENDER": "boss@x.fr", "EMAIL_PASSWORD": "pw", "SMTP_HOST": "smtp.x.fr", "SMTP_PORT": "465",
               "SMTP_USE_SSL": "true", "SMTP_USE_TLS": "false"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(user_mail.credentials_for_campaign(11)["sender"], "boss@x.fr")   # admin : repli .env
            self.assertEqual(user_mail.credentials_for_campaign(None)["sender"], "boss@x.fr")
            user_mail.set_mail("alice", "alice@gmail.com", APP_PASSWORD)
            self.assertEqual(user_mail.credentials_for_campaign(10)["sender"], "alice@gmail.com")  # jamais le mail admin
            user_mail.set_mail("admin", "me@gmail.com", APP_PASSWORD)
            self.assertEqual(user_mail.credentials_for_campaign(11)["sender"], "me@gmail.com")

    def test_alert_goes_to_owner_only(self):
        self.assertFalse(user_mail.send_alert(10, "Culture", "boom"))        # pas d'adresse : rien, pas d'exception
        user_mail.set_mail("alice", "alice@gmail.com", APP_PASSWORD)
        with mock.patch.object(user_mail, "open_smtp", lambda creds, timeout=30: FakeSMTP(creds)):
            self.assertTrue(user_mail.send_alert(10, "Culture", "LLMChainError: tout est saturé"))
        sender, frm, to, text = FakeSMTP.sent[0]
        self.assertEqual((sender, frm, to), ("alice@gmail.com", "alice@gmail.com", ["alice@gmail.com"]))
        self.assertIn("Culture", text)

    def test_alert_never_raises(self):
        user_mail.set_mail("alice", "alice@gmail.com", APP_PASSWORD)
        with mock.patch.object(user_mail, "open_smtp", side_effect=OSError("réseau")):
            self.assertFalse(user_mail.send_alert(10, "Culture", "x"))

    def test_api_routes_for_normal_user(self):
        who = self.cookie("alice", PW2)
        status, data = self.api(who, "GET", "/api/auth/mail")
        self.assertEqual((status, data["configured"]), (200, False))
        status, data = self.api(who, "PUT", "/api/auth/mail", {"address": "alice@gmail.com", "password": APP_PASSWORD})
        self.assertEqual(status, 200)
        status, data = self.api(who, "GET", "/api/auth/mail")
        self.assertEqual(data["address"], "alice@gmail.com")
        self.assertNotIn("abcdefgh", json.dumps(data))
        status, data = self.api(who, "PUT", "/api/auth/mail", {"address": "nope", "password": "x"})
        self.assertEqual(status, 400)
        with mock.patch.object(user_mail, "open_smtp", lambda creds, timeout=30: FakeSMTP(creds)):
            status, data = self.api(who, "POST", "/api/auth/mail/test")
        self.assertEqual(status, 200)
        self.assertEqual(FakeSMTP.sent[0][2], ["alice@gmail.com"])
        self.assertEqual(self.api(who, "DELETE", "/api/auth/mail")[0], 200)
        self.assertFalse(self.api(who, "GET", "/api/auth/mail")[1]["configured"])

    def test_mail_is_per_user(self):
        alice, admin = self.cookie("alice", PW2), self.cookie("admin", PW)
        self.api(alice, "PUT", "/api/auth/mail", {"address": "alice@gmail.com", "password": APP_PASSWORD})
        self.assertFalse(self.api(admin, "GET", "/api/auth/mail")[1]["configured"])

    def test_requires_login(self):
        from test_auth import call
        self.assertEqual(call(self.app, "GET", "/api/auth/mail")[0], 401)


if __name__ == "__main__":
    unittest.main()
