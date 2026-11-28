import argparse
import sys
import tempfile
from pathlib import Path

from src.agent import run_agent
from src.storage import get_pending_reviews, init_db, update_bill_decision


def main() -> int:
    parser = argparse.ArgumentParser(
        description="PaperTrail - Autonomous Bill, Renewal & Notice Agent (ZeroLoop)"
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Use Gemini API for extraction when GEMINI_API_KEY is set (defaults to offline mock mode).",
    )
    parser.add_argument(
        "--trap-pack",
        action="store_true",
        help="Run an isolated adversarial demo against trap_pack_samples/ using a fresh temp database.",
    )
    parser.add_argument(
        "--review",
        action="store_true",
        help="Interactively approve or reject pending bills/notices in SQLite.",
    )
    parser.add_argument(
        "--inbox",
        type=Path,
        default=Path("inbox"),
        help="Path to incoming bills/notices folder.",
    )
    parser.add_argument(
        "--outbox",
        type=Path,
        default=Path("outbox"),
        help="Path to generated drafts folder.",
    )
    parser.add_argument(
        "--traces",
        type=Path,
        default=Path("traces"),
        help="Path to execution trace JSON folder.",
    )
    args = parser.parse_args()

    if args.review:
        init_db()
        pending = get_pending_reviews()
        if not pending:
            print("[PAPERTRAIL REVIEW] No pending items awaiting human decision.")
            return 0
        print(f"[PAPERTRAIL REVIEW] {len(pending)} item(s) awaiting human approval:\n")
        for row in pending:
            print(
                f"  ID #{row['id']} | {row['vendor']} | Ref: {row['invoice_no'] or 'N/A'} | "
                f"{row['amount']} {row['currency']} | Due: {row['due_date'] or 'N/A'} | Status: {row['status']}"
            )
            choice = input("  Decision ([a]pprove / [r]eject / [s]kip): ").strip().lower()
            if choice in {"a", "approve"}:
                update_bill_decision(row["id"], "APPROVED")
                print(f"  -> Marked ID #{row['id']} as APPROVED.\n")
            elif choice in {"r", "reject"}:
                update_bill_decision(row["id"], "REJECTED")
                print(f"  -> Marked ID #{row['id']} as REJECTED.\n")
            else:
                print(f"  -> Skipped ID #{row['id']}.\n")
        return 0

    print("[PAPERTRAIL MONITOR] Starting autonomous run...")
    print(f"[PAPERTRAIL MONITOR] Mode: {'LIVE (Gemini)' if args.live else 'MOCK (Offline)'}")

    try:
        if args.trap_pack:
            trap_inbox = Path("trap_pack_samples")
            trap_outbox = args.outbox / "trap_pack_demo"
            print(f"[PAPERTRAIL MONITOR] Trap Pack demo watching: {trap_inbox}")
            with tempfile.TemporaryDirectory() as tmp_dir:
                temp_db = Path(tmp_dir) / "trap_demo.db"
                summary = run_agent(
                    live=args.live,
                    inbox_dir=trap_inbox,
                    outbox_dir=trap_outbox,
                    traces_dir=args.traces,
                    db_path=temp_db,
                )
        else:
            print(f"[PAPERTRAIL MONITOR] Watching inbox: {args.inbox}")
            summary = run_agent(
                live=args.live,
                inbox_dir=args.inbox,
                outbox_dir=args.outbox,
                traces_dir=args.traces,
            )
    except Exception as exc:
        print(f"[PAPERTRAIL MONITOR] Run stopped: {exc}")
        return 1

    print("[PAPERTRAIL MONITOR] Run completed.")
    print(f"  Run ID       : {summary['run_id']}")
    print(f"  Files seen   : {summary['files_seen']}")
    print(f"  Processed    : {summary['processed']}")
    print(f"  Skipped dupes: {summary['skipped_already_processed']}")
    print(f"  Flagged      : {summary['flagged']}")
    print(f"  Killed early : {summary['killed_early']}")
    print(f"  Trace saved  : {summary['trace_file']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())