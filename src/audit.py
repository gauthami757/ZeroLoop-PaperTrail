import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

GENESIS_HASH = "0" * 64


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_audit_table(db_path: Path) -> None:
    with closing(_connect(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                prev_event_id TEXT,
                event_type TEXT NOT NULL,
                run_id TEXT,
                bill_id INTEGER,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_no_update
            BEFORE UPDATE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'audit_events is append-only: updates are forbidden');
            END;
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS trg_audit_no_delete
            BEFORE DELETE ON audit_events
            BEGIN
                SELECT RAISE(ABORT, 'audit_events is append-only: deletes are forbidden');
            END;
            """
        )
        conn.commit()


def _compute_entry_hash(
    prev_hash: str,
    event_id: str,
    event_type: str,
    payload_json: str,
    created_at: str,
) -> str:
    raw = f"{prev_hash}|{event_id}|{event_type}|{payload_json}|{created_at}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def append_audit_event(
    db_path: Path,
    event_type: str,
    payload: dict,
    run_id: str | None = None,
    bill_id: int | None = None,
) -> dict:
    init_audit_table(db_path)
    event_id = f"evt_{uuid.uuid4().hex[:12]}"
    created_at = datetime.now(timezone.utc).isoformat()
    payload_json = json.dumps(payload, sort_keys=True, default=str)

    with closing(_connect(db_path)) as conn:
        last_row = conn.execute(
            "SELECT event_id, entry_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_event_id = last_row["event_id"] if last_row else None
        prev_hash = last_row["entry_hash"] if last_row else GENESIS_HASH

        entry_hash = _compute_entry_hash(
            prev_hash=prev_hash,
            event_id=event_id,
            event_type=event_type,
            payload_json=payload_json,
            created_at=created_at,
        )

        conn.execute(
            """
            INSERT INTO audit_events (
                event_id, prev_event_id, event_type, run_id, bill_id,
                payload_json, created_at, prev_hash, entry_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                prev_event_id,
                event_type,
                run_id,
                bill_id,
                payload_json,
                created_at,
                prev_hash,
                entry_hash,
            ),
        )
        conn.commit()

    return {
        "event_id": event_id,
        "prev_event_id": prev_event_id,
        "event_type": event_type,
        "run_id": run_id,
        "bill_id": bill_id,
        "created_at": created_at,
        "prev_hash": prev_hash,
        "entry_hash": entry_hash,
    }


def get_audit_events(db_path: Path, bill_id: int | None = None) -> list[dict]:
    init_audit_table(db_path)
    with closing(_connect(db_path)) as conn:
        if bill_id is not None:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE bill_id = ? ORDER BY seq ASC",
                (bill_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM audit_events ORDER BY seq ASC").fetchall()
        return [dict(r) for r in rows]


def has_unresumed_interruption(db_path: Path) -> bool:
    init_audit_table(db_path)
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(
            """
            SELECT event_type FROM audit_events
            WHERE event_type IN ('PROCESSING_INTERRUPTED', 'CASE_RESUMED')
            ORDER BY seq DESC LIMIT 1
            """
        ).fetchone()
        return bool(rows and rows["event_type"] == "PROCESSING_INTERRUPTED")


def verify_audit_chain(db_path: Path) -> tuple[bool, int]:
    """Verify hash chain across all audit_events rows. Returns (is_valid, total_events)."""
    rows = get_audit_events(db_path)
    expected_prev_hash = GENESIS_HASH
    for row in rows:
        if row["prev_hash"] != expected_prev_hash:
            return False, len(rows)
        recomputed = _compute_entry_hash(
            prev_hash=row["prev_hash"],
            event_id=row["event_id"],
            event_type=row["event_type"],
            payload_json=row["payload_json"],
            created_at=row["created_at"],
        )
        if recomputed != row["entry_hash"]:
            return False, len(rows)
        expected_prev_hash = row["entry_hash"]
    return True, len(rows)