import unittest

from src.resolution.disputes import build_dispute_package


class TestDisputeIntelligence(unittest.TestCase):
    def test_builds_evidence_backed_dispute_with_baseline_and_contract(self) -> None:
        pkg = build_dispute_package(
            bill={
                "vendor": "MetroFiber",
                "invoice_no": "MF-2026-11",
                "amount": 1499.0,
                "currency": "INR",
            },
            analysis={"anomalies": ["PRICE_HIKE"]},
            relationships=[
                {
                    "relation_type": "OVERDUE_NOTICE_FOR",
                    "reason": "Overdue notice references MF-2026-11.",
                }
            ],
            contract_terms={
                "key_clauses": ["30 days written notice required prior to renewal rate changes."],
                "recommended_steps": ["Confirm advance notice date before paying."],
            },
            historical_bills=[
                {"vendor": "MetroFiber", "amount": 999.0, "currency": "INR"},
            ],
        )

        self.assertIsNotNone(pkg)
        assert pkg is not None
        self.assertTrue(pkg["dispute_required"])
        self.assertEqual(pkg["baseline_amount"], 999.0)
        self.assertEqual(pkg["discrepancy"], 500.0)
        self.assertIn("PRICE_HIKE", pkg["triggers"])
        self.assertTrue(any("500.0" in line for line in pkg["evidence_package"]))
        self.assertTrue(any("30 days written notice" in line for line in pkg["evidence_package"]))

    def test_returns_none_for_clean_bill(self) -> None:
        pkg = build_dispute_package(
            bill={"vendor": "CleanCo", "invoice_no": "CC-01", "amount": 50.0, "currency": "USD"},
            analysis={"anomalies": []},
        )
        self.assertIsNone(pkg)


if __name__ == "__main__":
    unittest.main(verbosity=2)