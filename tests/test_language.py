import os
import unittest
from unittest.mock import patch

from src.services.language import build_multilingual_explanation, resolve_target_language


class TestMultilingualService(unittest.TestCase):
    def test_preserves_figures_and_dates_across_languages(self) -> None:
        bill = {
            "vendor": "GridPower",
            "invoice_no": "GP-2026-11",
            "amount": 1450.0,
            "currency": "INR",
            "due_date": "2026-12-15",
        }
        analysis = {"anomalies": ["PRICE_HIKE"]}

        for code in ("en", "ml", "hi", "ta", "es", "fr", "de", "ar", "ja"):
            out = build_multilingual_explanation(bill, analysis, target_lang=code)
            self.assertEqual(out["language"], code)
            self.assertIn("1450.0", out["explanation"])
            self.assertIn("INR", out["explanation"])
            self.assertIn("2026-12-15", out["explanation"])
            self.assertIn("PRICE_HIKE", out["explanation"])

    def test_reads_env_var_and_defaults_to_en(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PAPERTRAIL_LANG", None)
            self.assertEqual(resolve_target_language(), "en")
        with patch.dict(os.environ, {"PAPERTRAIL_LANG": "fr-FR"}, clear=False):
            self.assertEqual(resolve_target_language(), "fr")


if __name__ == "__main__":
    unittest.main(verbosity=2)
