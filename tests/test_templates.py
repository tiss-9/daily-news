"""Template registration, preview and campaign selection without network or SMTP."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_TEMP = tempfile.TemporaryDirectory()

from src.daily_briefing import automation, classic_design, server, source_store, storage  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class TemplateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db = Path(_TEMP.name) / "sources.db"
        data = Path(_TEMP.name) / "data"
        cls.patches = [
            patch.object(storage, "DATA_DIR", data),
            patch.object(storage, "DATABASE_PATH", db),
            patch.object(source_store, "DB_PATH", db),
            patch.dict(os.environ, {"DAILY_BRIEFING_DB": str(db)}),
        ]
        for item in cls.patches:
            item.start()
        automation.init()
        cls.client = TestClient(server.app)  # No lifespan: scheduler and RSS worker stay stopped.

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        for item in reversed(cls.patches):
            item.stop()
        _TEMP.cleanup()

    def test_template_is_registered_and_renders_preview(self):
        response = self.client.get("/api/templates")
        self.assertEqual(response.status_code, 200)
        template = next(item for item in response.json()["templates"] if item["id"] == "classic-design")
        self.assertEqual(template["name"], "Classic Design")
        preview = self.client.post("/api/templates/preview", json={"id": "classic-design", "html": template["html"]})
        self.assertEqual(preview.status_code, 200)
        body = preview.json()["html"]
        self.assertNotIn("{{", body)
        self.assertEqual(body.count("Brève de démonstration n°"), 15)
        self.assertEqual(body.count("Un résumé de démonstration"), 5)
        self.assertIn("/assets/classic-design/metric-1.jpg", body)
        self.assertIn("<strong", body)

    def test_campaign_selection_persists_and_edited_template_is_not_replaced(self):
        template = next(item for item in automation.templates() if item["id"] == "classic-design")
        edited = template["html"].replace("À la une.", "Les cinq analyses.")
        automation.save_template("classic-design", "Classic Design", "Test", edited)
        campaign = automation.save_campaign({
            "name": "Test isolé", "template_id": "classic-design", "frequency": "daily", "send_time": "08:00",
            "recipients": "", "media_ids": [], "link_ids": [1], "group_selection": {"groups": []}, "enabled": False,
        })
        automation.init()
        self.assertEqual(next(item for item in automation.campaigns() if item["id"] == campaign["id"])["template_id"], "classic-design")
        self.assertEqual(next(item for item in automation.templates() if item["id"] == "classic-design")["html"], edited)
        self.assertTrue((Path(_TEMP.name) / "data" / "campaigns" / f"campaign_{campaign['id']}" / "metadata.json").exists())
        self.assertTrue(classic_design.required_tags())


if __name__ == "__main__":
    unittest.main()
