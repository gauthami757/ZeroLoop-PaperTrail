import unittest

from src.services.language import build_multilingual_explanation, normalize_language


class TestMultilingualService(unittest.TestCase):
    def test_preserves_figures_and_dates_in_malayalam_and_spanish(self) -> None:
        bill = {
            "vendor": "GridPower",
            "invoice_no": "GP-2026-11",
            "amount": 1450.0,
            "currency": "INR",
            "due_date": "2026-12-15",
        }
        analysis = {"anomalies": ["PRICE_HIKE"]}

        ml_out = build_multilingual_explanation(bill, analysis, target_lang="ml")
        self.assertEqual(ml_out["language"], "ml")
        self.assertIn("1450.0", ml_out["explanation"])
        self.assertIn("INR", ml_out["explanation"])
        self.assertIn("2026-12-15", ml_out["explanation"])
        self.assertIn("PRICE_HIKE", ml_out["explanation"])

        es_out = build_multilingual_explanation(bill, analysis, target_lang="es")
        self.assertEqual(es_out["language"], "es")
        self.assertIn("1450.0", es_out["explanation"])
        self.assertIn("2026-12-15", es_out["explanation"])

    def test_unknown_language_falls_back_to_en(self) -> None:
        self.assertEqual(normalize_language("xx"), "en")


if __name__ == "__main__":
    unittest.main(verbosity=2)