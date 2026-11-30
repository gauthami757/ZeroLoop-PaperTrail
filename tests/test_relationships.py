import unittest

from src.intelligence.relationships import find_document_relationships


class TestMultiDocumentRelationships(unittest.TestCase):
    def test_links_invoice_revised_bill_receipt_overdue_and_contract(self) -> None:
        docs = [
            {
                "file": "elec_orig.txt",
                "output_stem": "elec_orig",
                "raw_text": "Vendor: GridPower\nInvoice No: GP-900\nAmount: 120.00 USD\nCategory: electricity\n",
                "bill": {
                    "vendor": "GridPower",
                    "invoice_no": "GP-900",
                    "amount": 120.0,
                    "currency": "USD",
                    "due_date": "2026-12-10",
                    "category": "electricity",
                },
            },
            {
                "file": "elec_revised.txt",
                "output_stem": "elec_revised",
                "raw_text": "Vendor: GridPower\nRevised Invoice No: GP-900\nAmount: 145.00 USD\nAmended meter adjustment\nCategory: electricity\n",
                "bill": {
                    "vendor": "GridPower",
                    "invoice_no": "GP-900",
                    "amount": 145.0,
                    "currency": "USD",
                    "due_date": "2026-12-15",
                    "category": "electricity",
                },
            },
            {
                "file": "pay_receipt.txt",
                "output_stem": "pay_receipt",
                "raw_text": "Vendor: GridPower\nPayment Receipt for Invoice GP-900\nPaid Amount: 120.00 USD\nStatus: PAID\n",
                "bill": {
                    "vendor": "GridPower",
                    "invoice_no": "GP-900",
                    "amount": 120.0,
                    "currency": "USD",
                    "due_date": "2026-12-05",
                    "category": "electricity",
                },
            },
            {
                "file": "overdue_alert.txt",
                "output_stem": "overdue_alert",
                "raw_text": "Vendor: GridPower\nOVERDUE NOTICE for GP-900\nAmount Due: 145.00 USD\n",
                "bill": {
                    "vendor": "GridPower",
                    "invoice_no": "GP-900",
                    "amount": 145.0,
                    "currency": "USD",
                    "due_date": "2026-12-02",
                    "category": "electricity",
                },
            },
            {
                "file": "grid_contract.txt",
                "output_stem": "grid_contract",
                "raw_text": "Vendor: GridPower\nService Contract & Renewal Terms\n30-day notice required for plan changes.\nCategory: electricity\n",
                "bill": {
                    "vendor": "GridPower",
                    "invoice_no": "CN-10",
                    "amount": 120.0,
                    "currency": "USD",
                    "due_date": "2026-12-31",
                    "category": "electricity",
                },
            },
        ]

        rels = find_document_relationships(docs)
        rel_types = {(r["source_doc"], r["target_doc"], r["relation_type"]) for r in rels}

        self.assertIn(("elec_revised", "elec_orig", "REVISED_INVOICE_OF"), rel_types)
        self.assertIn(("pay_receipt", "elec_orig", "PAYMENT_RECEIPT_FOR"), rel_types)
        self.assertIn(("overdue_alert", "elec_orig", "OVERDUE_NOTICE_FOR"), rel_types)
        self.assertIn(("grid_contract", "elec_orig", "GOVERNED_BY_CONTRACT"), rel_types)


if __name__ == "__main__":
    unittest.main(verbosity=2)