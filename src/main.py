import argparse
import sys
from pathlib import Path

from src.agent import run_agent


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

    print("[PAPERTRAIL MONITOR] Starting autonomous run...")
    print(f"[PAPERTRAIL MONITOR] Mode: {'LIVE (Gemini)' if args.live else 'MOCK (Offline)'}")
    print(f"[PAPERTRAIL MONITOR] Watching inbox: {args.inbox}")

    try:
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