import io
import sys
import tarfile
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from daily_briefing import backup_service, server, storage  # noqa: E402


class BackupBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        (root / "data" / "campaigns" / "campaign_1").mkdir(parents=True)
        (root / "data" / "logs").mkdir()
        (root / "data" / "backups").mkdir()
        (root / "data" / "users.json").write_text('{"users": {}}')
        (root / "data" / ".mail_key").write_bytes(b"k" * 44)
        (root / "data" / "campaigns" / "campaign_1" / "history.json").write_text("[]")
        (root / "data" / "logs" / "gros.log").write_text("x" * 1000)
        (root / "data" / "sources.db").write_bytes(b"live-db-must-not-be-copied-raw")
        (root / ".env").write_bytes(b"GEMINI_API_KEY=secret\n")
        self.patches = [
            mock.patch.object(storage, "DATA_DIR", root / "data"),
            mock.patch.object(storage, "PROJECT_ROOT", root),
            mock.patch.object(backup_service, "BACKUP_DIR", root / "data" / "backups" / "auto"),
            mock.patch.object(backup_service, "STATUS_FILE", root / "data" / "backups" / "auto" / "status.json"),
            mock.patch.object(backup_service.store, "get_database_bytes", lambda: b"SQLITE-SNAPSHOT"),
        ]
        for p in self.patches:
            p.start()
        self.root = root

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    @staticmethod
    def names(archive):
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            return {m.name: tar.extractfile(m).read() for m in tar.getmembers()}


class ArchiveTests(BackupBase):
    def test_archive_content(self):
        files = self.names(backup_service.build_archive())
        self.assertEqual(files["sources.db"], b"SQLITE-SNAPSHOT")
        self.assertIn("data/users.json", files)
        self.assertIn("data/.mail_key", files)
        self.assertIn("data/campaigns/campaign_1/history.json", files)
        self.assertEqual(files["dotenv"], b"GEMINI_API_KEY=secret\n")
        self.assertIn("MANIFEST.json", files)
        self.assertNotIn("data/sources.db", files)          # la copie cohérente remplace le fichier vivant
        self.assertFalse([n for n in files if "logs" in n or "backups" in n])

    def test_encrypt_roundtrip_and_wrong_phrase(self):
        blob = backup_service.encrypt(b"contenu", "phrase secrete")
        self.assertNotIn(b"contenu", blob)
        self.assertEqual(backup_service.decrypt(blob, "phrase secrete"), b"contenu")
        with self.assertRaises(ValueError):
            backup_service.decrypt(blob, "autre phrase")
        with self.assertRaises(ValueError):
            backup_service.decrypt(b"n'importe quoi", "x")

    def test_local_copies_are_pruned(self):
        for i in range(5):
            backup_service.write_local(b"a", keep=3, now=datetime(2026, 12, 1 + i, 3, 30))
        left = sorted(p.name for p in backup_service.BACKUP_DIR.glob("daily_briefing_*.tar.gz"))
        self.assertEqual(left, ["daily_briefing_20261203_033000.tar.gz", "daily_briefing_20261204_033000.tar.gz",
                                "daily_briefing_20261205_033000.tar.gz"])


class RunTests(BackupBase):
    def getenv(self, **values):
        return lambda key, default=None: values.get(key, default)

    def test_local_only_when_email_not_configured(self):
        with mock.patch.object(backup_service, "email_backup") as mail:
            result = backup_service.run_backup(self.getenv())
        mail.assert_not_called()
        self.assertTrue(result["local_ok"])
        self.assertFalse(result["emailed"])
        self.assertTrue(backup_service.done_today())

    def test_email_is_encrypted_and_never_clear(self):
        sent = {}
        def fake(blob, to, name, size):
            sent.update(blob=blob, to=to, name=name)
        with mock.patch.object(backup_service, "email_backup", fake):
            result = backup_service.run_backup(self.getenv(BACKUP_EMAIL_TO="moi@x.fr", BACKUP_PASSPHRASE="phrase"))
        self.assertTrue(result["emailed"])
        self.assertEqual(sent["to"], "moi@x.fr")
        self.assertNotIn(b"SQLITE-SNAPSHOT", sent["blob"])
        clear = backup_service.decrypt(sent["blob"], "phrase")
        self.assertIn("sources.db", self.names(clear))

    def test_email_without_passphrase_is_refused(self):
        with mock.patch.object(backup_service, "email_backup") as mail:
            result = backup_service.run_backup(self.getenv(BACKUP_EMAIL_TO="moi@x.fr"))
        mail.assert_not_called()
        self.assertIn("BACKUP_PASSPHRASE", result["message"])

    def test_email_failure_keeps_local_copy(self):
        with mock.patch.object(backup_service, "email_backup", side_effect=OSError("réseau")):
            result = backup_service.run_backup(self.getenv(BACKUP_EMAIL_TO="moi@x.fr", BACKUP_PASSPHRASE="p"))
        self.assertTrue(result["local_ok"])
        self.assertFalse(result["emailed"])
        self.assertIn("échoué", result["message"])

    def test_too_big_for_mail(self):
        with self.assertRaises(ValueError):
            backup_service.email_backup(b"x" * (backup_service.MAX_EMAIL_BYTES + 1), "a@b.fr", "f", 1)

    def test_settings_defaults_and_bounds(self):
        cfg = backup_service.settings(self.getenv(BACKUP_TIME="99:99", BACKUP_KEEP="abc"))
        self.assertEqual((cfg["time"], cfg["keep"]), ("03:30", 14))
        cfg = backup_service.settings(self.getenv(BACKUP_TIME="04:15", BACKUP_KEEP="500"))
        self.assertEqual((cfg["time"], cfg["keep"]), ("04:15", 120))

    def test_email_sends_through_user_mail(self):
        class Fake:
            sent = []
            def __init__(self, creds, timeout=30): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def sendmail(self, frm, to, text): Fake.sent.append((frm, to, text))
        with mock.patch.object(backup_service, "_mail_creds", lambda: {"sender": "a@b.fr"}), \
                mock.patch.object(backup_service.user_mail, "open_smtp", Fake):
            backup_service.email_backup(b"chiffre", "moi@x.fr", "f.enc", 7)
        self.assertEqual(Fake.sent[0][:2], ("a@b.fr", ["moi@x.fr"]))
        self.assertIn("f.enc", Fake.sent[0][2])


class CatchupTests(unittest.TestCase):
    camp = {"id": 5, "enabled": True, "frequency": "daily", "send_time": "08:00", "weekdays": []}

    def due(self, now, previous=None, attempted=None, prev_tick="auto", window=360):
        now = datetime.fromisoformat(now)
        if prev_tick == "auto":
            prev_tick = datetime.fromisoformat("2026-12-10T07:59:40") if now.hour == 8 and now.minute == 0 else None
        elif isinstance(prev_tick, str):
            prev_tick = datetime.fromisoformat(prev_tick)
        return server._run_due(self.camp, now, previous or {}, attempted or set(), prev_tick, window)

    def test_exact_minute(self):
        self.assertTrue(self.due("2026-12-10T08:00:10", prev_tick="2026-12-10T07:59:40"))
        self.assertFalse(self.due("2026-12-10T07:59:50", prev_tick="2026-12-10T07:59:20"))

    def test_not_sent_twice_in_same_process(self):
        self.assertFalse(self.due("2026-12-10T08:00:10", attempted={(5, "2026-12-10")}, prev_tick="2026-12-10T07:59:40"))
        # le tick suivant ne relance pas : la boucle a déjà passé 08:00
        self.assertFalse(self.due("2026-12-10T08:00:40", prev_tick="2026-12-10T08:00:10"))

    def test_server_down_at_send_time_is_caught_up(self):
        # coupé de 07:55 à 08:20 : au redémarrage le dernier passage date de 07:55
        self.assertTrue(self.due("2026-12-10T08:20:00", prev_tick="2026-12-10T07:55:00"))

    def test_catchup_window_is_limited(self):
        self.assertFalse(self.due("2026-12-10T15:00:00", prev_tick="2026-12-10T07:55:00"))
        self.assertTrue(self.due("2026-12-10T15:00:00", prev_tick="2026-12-10T07:55:00", window=600))

    def test_campaign_created_after_its_hour_does_not_fire(self):
        self.assertFalse(self.due("2026-12-10T15:00:00", prev_tick="2026-12-10T14:59:30"))

    def test_already_sent_today_is_not_repeated(self):
        done = {"started_at": "2026-12-10T08:00:12+01:00", "origin": "scheduled", "error": None}
        self.assertFalse(self.due("2026-12-10T08:20:00", previous=done, prev_tick="2026-12-10T07:55:00"))
        manual = {"started_at": "2026-12-10T07:30:00+01:00", "origin": "manual", "error": None}
        self.assertFalse(self.due("2026-12-10T08:20:00", previous=manual, prev_tick="2026-12-10T07:55:00"))
        self.assertTrue(self.due("2026-12-10T08:00:10", previous=manual, prev_tick="2026-12-10T07:59:40"))

    def test_interrupted_send_is_restarted(self):
        cut = {"started_at": "2026-12-10T08:00:12+01:00", "origin": "scheduled", "error": "Serveur redémarré pendant le traitement"}
        self.assertTrue(self.due("2026-12-10T08:05:00", previous=cut, prev_tick="2026-12-10T08:04:30"))
        self.assertFalse(self.due("2026-12-10T08:05:00", previous=cut, attempted={(5, "2026-12-10")}, prev_tick="2026-12-10T08:04:30"))

    def test_running_disabled_weekend_and_no_heartbeat(self):
        self.assertFalse(self.due("2026-12-10T08:00:10", previous={"running": True}, prev_tick="2026-12-10T07:59:40"))
        off = dict(self.camp, enabled=False)
        self.assertFalse(server._run_due(off, datetime(2026, 12, 10, 8, 0, 10), {}, set(), datetime(2026, 12, 10, 7, 59, 40)))
        wk = dict(self.camp, frequency="weekdays")
        self.assertFalse(server._run_due(wk, datetime(2026, 12, 12, 8, 0, 10), {}, set(), datetime(2026, 12, 12, 7, 59, 40)))  # samedi
        # premier démarrage sans fichier de pulsation : seule l'heure exacte compte
        self.assertTrue(server._run_due(self.camp, datetime(2026, 12, 10, 8, 0, 10), {}, set(), None))
        self.assertFalse(server._run_due(self.camp, datetime(2026, 12, 10, 8, 20, 0), {}, set(), None))


if __name__ == "__main__":
    unittest.main()
