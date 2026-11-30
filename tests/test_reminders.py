import unittest
from datetime import date

from src.resolution.reminders import build_reminders


class TestReminderScheduler(unittest.TestCase):
    def test_prioritizes_overdue_notice_window_and_case_followup_without_dupes(self) -> None:
        today = date(2026, 11, 30)
        items = [
            {
                "output_stem": "elec_bill",
                "bill": {
                    "vendor": "GridPower",
                    "invoice_no": "GP-101",
                    "due_date": "2026-11-28",
                },
                "contract_terms": {
                    "cancellation_notice_days": [30],
                    "dates_mentioned": ["2026-12-25"],
                },
            },
            {
                "output_stem": "elec_bill_dup",
                "bill": {
                    "vendor": "GridPower",
                    "invoice_no": "GP-101",
                    "due_date": "2026-11-28",
                },
            },
        ]
        cases_store = {
            "cases": {
                "PT-0001": {
                    "vendor": "GridPower",
                    "status": "AWAITING_HUMAN_ACTION",
                    "follow_up_on": "2026-12-03",
                }
            }
        }

        rems = build_reminders(items, cases_store=cases_store, today=today)
        kinds = [r["kind"] for r in rems]

        self.assertEqual(kinds.count("BILL_OVERDUE"), 1)
        self.assertIn("CANCELLATION_NOTICE_WINDOW", kinds)
        self.assertIn("CASE_FOLLOW_UP", kinds)
        self.assertEqual(rems[0]["priority"], "high")


if __name__ == "__main__":
    unittest.main(verbosity=2)