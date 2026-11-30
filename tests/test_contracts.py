import unittest

from src.intelligence.contracts import analyze_contract_terms


class TestContractIntelligence(unittest.TestCase):
    def test_extracts_renewal_notice_intro_rate_and_penalty(self) -> None:
        sample = (
            "FiberNet Broadband Agreement\n"
            "Introductory offer of 799 INR/month applies for the first 3 months; "
            "standard renewal rate is 1299 INR/month thereafter.\n"
            "Plan automatically renews unless cancelled with 30 days advance notice.\n"
            "Contract end date: 2027-05-31.\n"
            "Early termination fee of 1500 INR applies during lock-in period.\n"
        )
        result = analyze_contract_terms(sample, bill={"vendor": "FiberNet"})

        self.assertTrue(result["auto_renewal"])
        self.assertIn(30, result["cancellation_notice_days"])
        self.assertIn("2027-05-31", result["dates_mentioned"])
        self.assertIn("AUTO_RENEWAL_DETECTED", result["flags"])
        self.assertIn("INTRO_OR_RATE_CHANGE_TERM", result["flags"])
        self.assertIn("TERMINATION_PENALTY_TERM", result["flags"])
        self.assertTrue(any("30 day(s)" in step for step in result["recommended_steps"]))

    def test_handles_plain_bill_without_contract_terms(self) -> None:
        result = analyze_contract_terms("Vendor: Local Dairy\nAmount: 250 INR\nDue Date: 2026-12-05\n")
        self.assertFalse(result["auto_renewal"])
        self.assertEqual(result["cancellation_notice_days"], [])
        self.assertEqual(result["flags"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)