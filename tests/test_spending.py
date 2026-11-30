import unittest

from src.intelligence.spending import analyze_spending_patterns


class TestSpendingAnalytics(unittest.TestCase):
    def test_detects_vendor_totals_escalation_overlap_and_interval_shift(self) -> None:
        history = [
            {
                "vendor": "StreamBox",
                "amount": 10.0,
                "currency": "USD",
                "category": "subscription",
                "due_date": "2026-08-01",
            },
            {
                "vendor": "StreamBox",
                "amount": 15.0,
                "currency": "USD",
                "category": "subscription",
                "due_date": "2026-08-05",
            },
            {
                "vendor": "CloudTune",
                "amount": 12.0,
                "currency": "USD",
                "category": "subscription",
                "due_date": "2026-10-01",
            },
        ]
        batch = [
            {
                "file": "streambox_nov.txt",
                "output_stem": "streambox_nov",
                "bill": {
                    "vendor": "StreamBox",
                    "amount": 18.0,
                    "currency": "USD",
                    "category": "subscription",
                    "due_date": "2026-11-30",
                },
            }
        ]

        report = analyze_spending_patterns(batch, historical_bills=history)

        self.assertEqual(report["total_records_analyzed"], 4)
        self.assertAlmostEqual(report["vendor_totals"]["StreamBox"], 43.0)
        self.assertEqual(len(report["recurring_escalations"]), 1)
        self.assertEqual(report["recurring_escalations"][0]["vendor"], "StreamBox")
        self.assertEqual(len(report["overlapping_subscriptions"]), 1)
        self.assertIn("StreamBox", report["overlapping_subscriptions"][0]["vendors"])
        self.assertIn("CloudTune", report["overlapping_subscriptions"][0]["vendors"])
        self.assertEqual(len(report["unusual_billing_intervals"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)