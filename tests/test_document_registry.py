import unittest

from src.services.document_registry import classify_document_type


class TestDocumentRegistry(unittest.TestCase):
    def test_classifies_bank_statement_as_read_only_and_protected(self) -> None:
        info = classify_document_type(
            bill={"vendor": "State Bank", "category": "banking"},
            raw_text="Monthly Bank Statement\nOpening Balance: 10000\nClosing Balance: 8500\n",
            filename="stmt_nov.pdf",
        )
        self.assertEqual(info["document_type"], "bank_statement")
        self.assertTrue(info["read_only"])
        self.assertTrue(info["protect_sensitive"])

    def test_classifies_utilities_telecom_rent_insurance_and_receipts(self) -> None:
        cases = [
            ("kWh meter reading electricity", "electricity_bill"),
            ("FiberNet 300 Mbps broadband", "internet_bill"),
            ("Policy Number INS-99 Premium due", "insurance_notice"),
            ("Monthly Rent and Lease Notice", "rent_notice"),
            ("Mobile roaming phone bill", "phone_bill"),
            ("Payment Receipt UTR 987654", "payment_receipt"),
        ]
        for text, expected in cases:
            res = classify_document_type(bill={}, raw_text=text)
            self.assertEqual(res["document_type"], expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)