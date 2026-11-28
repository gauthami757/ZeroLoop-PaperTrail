import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from src.agent import run_agent
from src.audit import get_audit_events, verify_audit_chain
from src.safety import KILL_SWITCH_FILE
from src.storage import get_pending_reviews, update_bill_decision


class TestAuditAndRecovery(unittest.TestCase):
    def setUp(self) -> None:
        self._kill_was_present = KILL_SWITCH_FILE.exists()
        self._kill_backup = (
            KILL_SWITCH_FILE.read_text(encoding="utf-8") if self._kill_was_present else None
        )
        if KILL_SWITCH_FILE.exists():
            KILL_SWITCH_FILE.unlink()

    def tearDown(self) -> None:
        if KILL_SWITCH_FILE.exists():
            KILL_SWITCH_FILE.unlink()
        if self._kill_was_present and self._kill_backup is not None:
            KILL_SWITCH_FILE.write_text(self._kill_backup, encoding="utf-8")

    def test_append_only_hash_chain_and_interruption_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox = root / "inbox"
            outbox = root / "outbox"
            traces = root / "traces"
            db_path = root / "audit.db"
            inbox.mkdir()

            (inbox / "bill1.txt").write_text(
                "Vendor: MetroWater\n"
                "Invoice No: MW-501\n"
                "Amount: 45.00 USD\n"
                "Due Date: 2026-12-20\n"
                "Category: water\n",
                encoding="utf-8",
            )
            run_agent(live=False, inbox_dir=inbox, outbox_dir=outbox, traces_dir=traces, db_path=db_path)

            pending = get_pending_reviews(db_path=db_path)
            self.assertEqual(len(pending), 1)
            self.assertTrue(update_bill_decision(pending[0]["id"], "APPROVED", db_path=db_path))

            # Trigger interruption via kill switch, then resume in a subsequent run
            KILL_SWITCH_FILE.write_text("STOP", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                run_agent(live=False, inbox_dir=inbox, outbox_dir=outbox, traces_dir=traces, db_path=db_path)

            KILL_SWITCH_FILE.unlink()
            run_agent(live=False, inbox_dir=inbox, outbox_dir=outbox, traces_dir=traces, db_path=db_path)

            events = get_audit_events(db_path=db_path)
            event_types = [e["event_type"] for e in events]
            for expected_type in [
                "DOCUMENT_RECEIVED",
                "SECURITY_CHECKS_COMPLETED",
                "EXTRACTION_COMPLETED",
                "HUMAN_APPROVAL_REQUESTED",
                "HUMAN_DECISION_RECORDED",
                "PROCESSING_INTERRUPTED",
                "CASE_RESUMED",
            ]:
                self.assertIn(expected_type, event_types)

            valid, total = verify_audit_chain(db_path=db_path)
            self.assertTrue(valid)
            self.assertGreaterEqual(total, 7)

            # Verify append-only triggers reject UPDATE and DELETE
            with closing(sqlite3.connect(db_path)) as conn:
                with self.assertRaises(sqlite3.DatabaseError):
                    conn.execute("UPDATE audit_events SET event_type = 'TAMPERED' WHERE seq = 1")
                with self.assertRaises(sqlite3.DatabaseError):
                    conn.execute("DELETE FROM audit_events WHERE seq = 1")


if __name__ == "__main__":
    unittest.main(verbosity=2)