import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from src.audit import append_audit_event, init_audit_table

DB_PATH = Path("data_papertrail.db")


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_bills_columns(conn: sqlite3.Connection) -> None:
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(bills)").fetchall()}
    if "payment_ref" not in cols:
        conn.execute("ALTER TABLE bills ADD COLUMN payment_ref TEXT DEFAULT ''")


def init_db(db_path: Path = DB_PATH) -> None:
    with closing(get_connection(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_files (
                file_hash TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                processed_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_hash TEXT NOT NULL,
                vendor TEXT NOT NULL,
                invoice_no TEXT,
                amount REAL NOT NULL,
                currency TEXT NOT NULL,
                due_date TEXT,
                category TEXT,
                payment_ref TEXT DEFAULT '',
                anomalies_json TEXT,
                status TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        _ensure_bills_columns(conn)
        conn.commit()
    init_audit_table(db_path)


def compute_file_hash(file_path: Path) -> str:
    data = file_path.read_bytes()
    return hashlib.sha256(data).hexdigest()


def is_already_processed(file_hash: str, db_path: Path = DB_PATH) -> bool:
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(
            "SELECT 1 FROM processed_files WHERE file_hash = ?", (file_hash,)
        ).fetchone()
        return row is not None


def mark_file_processed(file_hash: str, filename: str, db_path: Path = DB_PATH) -> None:
    with closing(get_connection(db_path)) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO processed_files (file_hash, filename) VALUES (?, ?)",
            (file_hash, filename),
        )
        conn.commit()


def get_vendor_history(vendor: str, db_path: Path = DB_PATH) -> list[dict]:
    with closing(get_connection(db_path)) as conn:
        _ensure_bills_columns(conn)
        rows = conn.execute(
            "SELECT * FROM bills WHERE LOWER(vendor) = LOWER(?) ORDER BY id ASC",
            (vendor,),
        ).fetchall()
        return [dict(r) for r in rows]


def has_duplicate_invoice(vendor: str, invoice_no: str, db_path: Path = DB_PATH) -> bool:
    if not invoice_no:
        return False
    with closing(get_connection(db_path)) as conn:
        row = conn.execute(
            "SELECT 1 FROM bills WHERE LOWER(vendor) = LOWER(?) AND invoice_no = ?",
            (vendor, invoice_no),
        ).fetchone()
        return row is not None


def save_bill_record(
    file_hash: str,
    vendor: str,
    invoice_no: str,
    amount: float,
    currency: str,
    due_date: str,
    category: str,
    anomalies: list[str],
    status: str,
    payment_ref: str = "",
    db_path: Path = DB_PATH,
) -> int:
    with closing(get_connection(db_path)) as conn:
        _ensure_bills_columns(conn)
        cur = conn.execute(
            """
            INSERT INTO bills (
                file_hash, vendor, invoice_no, amount, currency,
                due_date, category, payment_ref, anomalies_json, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_hash,
                vendor,
                invoice_no,
                amount,
                currency,
                due_date,
                category,
                payment_ref,
                json.dumps(anomalies),
                status,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_pending_reviews(db_path: Path = DB_PATH) -> list[dict]:
    with closing(get_connection(db_path)) as conn:
        _ensure_bills_columns(conn)
        rows = conn.execute(
            """
            SELECT * FROM bills
            WHERE status IN ('FLAGGED_FOR_REVIEW', 'READY_FOR_APPROVAL')
            ORDER BY id ASC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def update_bill_decision(bill_id: int, decision: str, db_path: Path = DB_PATH) -> bool:
    normalized = decision.strip().upper()
    if normalized not in {"APPROVED", "REJECTED"}:
        raise ValueError("Decision must be APPROVED or REJECTED")
    with closing(get_connection(db_path)) as conn:
        cur = conn.execute(
            "UPDATE bills SET status = ? WHERE id = ?",
            (normalized, bill_id),
        )
        conn.commit()
        updated = cur.rowcount > 0
    if updated:
        append_audit_event(
            db_path=db_path,
            event_type="HUMAN_DECISION_RECORDED",
            payload={"decision": normalized, "note": "Action package decision only; outbound actions remain gated."},
            bill_id=bill_id,
        )
    return updated