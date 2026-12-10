import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from daily_briefing import professional_newsletter as pn  # noqa: E402


class PreviewTests(unittest.TestCase):
    def preview(self, template=None, edition="FRANCE"):
        campaign = {"id": 4242, "name": "Test", "edition": edition, "recipients": ""}
        with mock.patch.object(pn.llm_service, "_call_entry", side_effect=AssertionError("pas d'IA en aperçu")), \
             mock.patch.object(pn, "_collect_selected", side_effect=AssertionError("pas de RSS en aperçu")), \
             mock.patch.object(pn, "get_article_image", side_effect=AssertionError("pas de réseau")), \
             mock.patch.object(pn, "_save_history", side_effect=AssertionError("pas d'historique")), \
             mock.patch.object(pn.user_mail, "credentials_for_campaign", side_effect=AssertionError("pas de SMTP")):
            return pn.send_professional_campaign(campaign, [], template=template, preview=True)

    def test_standard_template_with_mock_data(self):
        result = self.preview()
        html = result["preview_html"]
        self.assertIn("Titre d’exemple n°1", html)
        self.assertIn("Œuvre d’exemple", html)
        self.assertEqual(result["articles"], 0)

    def test_international_and_classic_design(self):
        self.assertIn("INTERNATIONALE", self.preview(edition="INTERNATIONAL")["preview_html"])
        from daily_briefing import automation
        template = next((t for t in automation.templates() if t["id"] == "classic-design"), None)
        if template is None:
            self.skipTest("modèle Classic Design absent")
        html = self.preview(template)["preview_html"]
        self.assertNotIn("cid:", html)
        self.assertIn("Titre d’exemple", html)

    def test_mock_data_matches_what_renderers_need(self):
        data = pn.mock_newsletter("FRANCE")
        self.assertEqual((len(data["metrics"]), len(data["top_5"]), len(data["flashs"])), (3, 5, 15))
        for key, fields in (("metrics", ("number", "label")), ("top_5", ("media", "topic", "title", "summary", "url", "image")),
                            ("flashs", ("media", "text", "url"))):
            for item in data[key]:
                self.assertTrue(all(item.get(f) for f in fields), (key, item))


if __name__ == "__main__":
    unittest.main()
