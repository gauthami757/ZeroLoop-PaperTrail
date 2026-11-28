def test_subscription_renewal_urgency(self):
        from src.analyser import analyze_bill

        res = analyze_bill(
            {
                "vendor": "CloudBox",
                "invoice_no": "SUB-88",
                "amount": 1199,
                "currency": "INR",
                "due_date": "2026-12-04",
                "category": "subscription",
            }
        )
        self.assertIn("RENEWAL_NOTICE", res["anomalies"])
        self.assertEqual(res["recommended_action"], "review_renewal_terms")
        self.assertEqual(res["urgency"], "high")