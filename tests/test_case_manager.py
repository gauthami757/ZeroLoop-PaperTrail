import tempfile
import unittest
from pathlib import Path

from src.resolution.case_manager import load_cases, sync_case_for_item


class TestCaseManager(unittest.TestCase):
    def test_creates_and_updates_persistent_case_across_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "test.db"
            cases_path = tmp_path / "cases.json"

            c1 = sync_case_for_item(
                vendor="FiberNet",
                invoice_no="FN-2026-11",
                amount=1299.0,
                currency="INR",
                anomalies=["PRICE_HIKE"],
                recommended_action="draft_price_dispute",
                run_id="run_1",
                db_path=db_path,
                cases_path=cases_path,
            )
            self.assertEqual(c1["case_id"], "PT-0001")
            self.assertEqual(c1["status"], "AWAITING_HUMAN_ACTION")

            c2 = sync_case_for_item(
                vendor="FiberNet",
                invoice_no="FN-2026-11",
                amount=1299.0,
                currency="INR",
                anomalies=["PAYMENT_DETAILS_CHANGED"],
                recommended_action="block_and_verify_payment_details",
                run_id="run_2",
                db_path=db_path,
                cases_path=cases_path,
            )
            self.assertEqual(c2["case_id"], "PT-0001")
            self.assertEqual(len(c2["history"]), 2)
            self.assertIn("PRICE_HIKE", c2["anomalies"])
            self.assertIn("PAYMENT_DETAILS_CHANGED", c2["anomalies"])

            reloaded = load_cases(cases_path)
            self.assertIn("PT-0001", reloaded["cases"])


if __name__ == "__main__":
    unittest.main(verbosity=2)