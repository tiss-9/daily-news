"""Migration tests use temporary files only; they never touch the user's data."""
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from src.daily_briefing import storage


class LocalStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.legacy_db = self.root / "sources.db"
        self.legacy_artworks = self.root / "artwork_history"
        self.legacy_artworks.mkdir()
        with sqlite3.connect(self.legacy_db) as connection:
            connection.executescript("CREATE TABLE media(id INTEGER); CREATE TABLE links(id INTEGER); INSERT INTO media VALUES(42);")
        self.patches = [
            patch.object(storage, "DATA_DIR", self.data),
            patch.object(storage, "DATABASE_PATH", self.data / "sources.db"),
            patch.object(storage, "LEGACY_DATABASE", self.legacy_db),
            patch.object(storage, "LEGACY_ACTIVITY_LOG", self.root / "email_activity.log"),
            patch.object(storage, "LEGACY_ARTWORK_DIR", self.legacy_artworks),
            patch.dict(os.environ, {"DAILY_BRIEFING_DB": ""}),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_first_copy_is_idempotent_and_safe_with_concurrent_starts(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            paths = list(executor.map(lambda _: storage.prepare_database(), range(4)))
        self.assertTrue(all(path == self.data / "sources.db" for path in paths))
        with sqlite3.connect(paths[0]) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("SELECT * FROM media").fetchall(), [(42,)])
            connection.execute("INSERT INTO media VALUES (99)")
        storage.prepare_database()
        with sqlite3.connect(paths[0]) as connection:
            self.assertEqual(connection.execute("SELECT * FROM media").fetchall(), [(42,), (99,)])
        with sqlite3.connect(self.legacy_db) as connection:
            self.assertEqual(connection.execute("SELECT * FROM media").fetchall(), [(42,)])

    def test_database_override_is_not_populated_from_legacy(self):
        with patch.dict(os.environ, {"DAILY_BRIEFING_DB": str(self.data / "sources.db")}):
            path = storage.prepare_database()
        self.assertFalse(path.exists())

    def test_histories_and_journal_are_copied_once_even_for_old_campaigns(self):
        source = self.legacy_artworks / "campaign_3.json"
        source.write_text('[{"title":"Exemple"}]', encoding="utf-8")
        (self.root / "email_activity.log").write_text("original\n", encoding="utf-8")
        storage.migrate_legacy_campaign_histories()
        target = self.data / "campaigns" / "campaign_3" / "artwork_history.json"
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), [{"title": "Exemple"}])
        target.write_text("[]", encoding="utf-8")
        self.assertEqual(storage.campaign_artwork_path(3).read_text(encoding="utf-8"), "[]")
        log = storage.activity_log_path()
        self.assertEqual(log.read_text(encoding="utf-8"), "original\n")
        log.write_text("actualisé\n", encoding="utf-8")
        self.assertEqual(storage.activity_log_path().read_text(encoding="utf-8"), "actualisé\n")
        self.assertTrue(source.exists())

    def test_invalid_history_is_not_overwritten_and_metadata_has_no_recipient_addresses(self):
        bad = self.legacy_artworks / "campaign_2.json"
        bad.write_text("not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            storage.campaign_artwork_path(2)
        self.assertEqual(bad.read_text(encoding="utf-8"), "not json")
        self.assertFalse((self.data / "campaigns" / "campaign_2" / "artwork_history.json").exists())
        folder = storage.sync_campaign_folder({"id": 8, "name": "Test", "recipients": "one@example.test,two@example.test"})
        metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["recipient_count"], 2)
        self.assertNotIn("recipients", metadata)
        self.assertNotIn("example.test", json.dumps(metadata))


if __name__ == "__main__":
    unittest.main()
