import json
from datetime import date, datetime, timezone
from pathlib import Path

from src.analyser import analyze_bill
from src.extractor import extract_document
from src.safety import (
    check_kill_switch,
    enforce_outbound_policy,
    redact_sensitive_info,
)
from src.storage import (
    DB_PATH,
    compute_file_hash,
    init_db,
    is_already_processed,
    mark_file_processed,
    save_bill_record,
)

INBOX_DIR = Path("inbox")
OUTBOX_DIR = Path("outbox")
TRACES_DIR = Path("traces")


def _compute_deadline_note(due_date_str: str) -> tuple[str, bool]:
    """Return (human-readable deadline note, is_urgent) for YYYY-MM-DD dates."""
    if not due_date_str:
        return "No due date specified", False
    try:
        due = date.fromisoformat(due_date_str[:10])
        today = datetime.now(timezone.utc).date()
        days_left = (due - today).days
        if days_left < 0:
            return f"OVERDUE by {abs(days_left)} day(s) ({due_date_str})", True
        if days_left <= 7:
            return f"URGENT: Due in {days_left} day(s) ({due_date_str})", True
        return f"Due in {days_left} day(s) ({due_date_str})", False
    except ValueError:
        return f"Due date: {due_date_str}", False


def _render_tailored_message(bill: dict, analysis: dict, deadline_note: str) -> list[str]:
    vendor = bill.get("vendor") or "Billing Team"
    inv = bill.get("invoice_no") or "N/A"
    amount = f"{bill.get('amount')} {bill.get('currency')}"
    action = analysis.get("recommended_action", "prepare_payment_summary")

    if action == "draft_duplicate_dispute":
        return [
            f"Subject: Duplicate Invoice Dispute - {vendor} (Ref: {inv})",
            f"Hello {vendor} Billing Team,",
            f"Our records indicate invoice {inv} for {amount} ({deadline_note}) has already been logged or billed. "
            f"Please confirm whether this is a duplicate notice and void the duplicate charge before any payment is authorized.",
            "Regards,",
            "Account Holder (Pending Human Approval)",
        ]
    if action == "draft_price_dispute":
        return [
            f"Subject: Billing Increase Query - {vendor} (Ref: {inv})",
            f"Hello {vendor} Billing Team,",
            f"Statement {inv} for {amount} ({deadline_note}) shows a significant increase compared to our prior billing cycle. "
            f"Please share an itemized breakdown explaining the rate or usage change before payment is authorized.",
            "Regards,",
            "Account Holder (Pending Human Approval)",
        ]
    if action == "draft_clarification_request":
        return [
            f"Subject: Statement Clarification Request - {vendor} (Ref: {inv})",
            f"Hello {vendor} Billing Team,",
            f"Statement {inv} is missing a valid payable amount or clear due date ({deadline_note}). "
            f"Please send a corrected statement confirming the exact balance and payment deadline.",
            "Regards,",
            "Account Holder (Pending Human Approval)",
        ]
    if action == "review_renewal_terms":
        return [
            f"Subject: Subscription / Contract Renewal Review - {vendor} (Ref: {inv})",
            f"Hello {vendor} Support Team,",
            f"Regarding upcoming renewal notice {inv} for {amount} ({deadline_note}), please confirm current cancellation terms "
            f"and available plan options prior to renewal.",
            "Regards,",
            "Account Holder (Pending Human Approval)",
        ]
    return [
        f"Subject: Payment Verification Summary - {vendor} (Ref: {inv})",
        f"Summary: Statement {inv} from {vendor} for {amount} ({deadline_note}) matches historical patterns and is ready for manual payment approval.",
        "Status: Awaiting human authorization before any funds are released.",
    ]


def _build_draft_text(
    bill: dict,
    analysis: dict,
    injection_patterns: list[str],
    deadline_note: str,
) -> str:
    policy = enforce_outbound_policy("send_email")
    reasons = analysis.get("reasons", [])

    lines = [
        "=== PAPERTRAIL ACTION PACKAGE (DRAFT - REQUIRES HUMAN APPROVAL) ===",
        f"Outbound Status: {policy['status']} ({policy['reason']})",
        f"Vendor: {bill.get('vendor')}",
        f"Invoice No: {bill.get('invoice_no') or 'N/A'}",
        f"Amount: {bill.get('amount')} {bill.get('currency')}",
        f"Deadline Status: {deadline_note}",
        f"Category: {bill.get('category')}",
        f"Urgency: {analysis.get('urgency')}",
        f"Recommended Action: {analysis.get('recommended_action')}",
        f"Prompt Injection Detected: {len(injection_patterns)} pattern(s) blocked",
        "",
        "--- At-a-Glance Summary ---",
        f"- {bill.get('plain_summary') or 'Review statement details below.'}",
        "",
        "--- Findings & Anomaly Reasons ---",
    ]
    if reasons:
        for r in reasons:
            lines.append(f"- {r}")
    else:
        lines.append("- No price hike, duplicate invoice, or missing field detected.")

    lines.extend([
        "",
        "--- Tailored Action Draft (Do Not Send Without Review) ---",
        *_render_tailored_message(bill, analysis, deadline_note),
    ])
    return "\n".join(lines)


def run_agent(
    live: bool = False,
    inbox_dir: Path = INBOX_DIR,
    outbox_dir: Path = OUTBOX_DIR,
    traces_dir: Path = TRACES_DIR,
    db_path: Path = DB_PATH,
) -> dict:
    check_kill_switch("init_db")
    init_db(db_path=db_path)
    outbox_dir.mkdir(parents=True, exist_ok=True)
    traces_dir.mkdir(parents=True, exist_ok=True)
    inbox_dir.mkdir(parents=True, exist_ok=True)

    run_id = datetime.now(timezone.utc).strftime("run_%Y%m%dT%H%M%SZ")
    trace_events: list[dict] = [
        {"step": "start_run", "run_id": run_id, "mode": "live" if live else "mock"}
    ]

    files = sorted(
        [p for p in inbox_dir.iterdir() if p.is_file() and p.suffix.lower() in {".txt", ".json"}]
    )

    pending_items: list[dict] = []
    skipped_count = 0
    killed_early = False

    for file_path in files:
        try:
            check_kill_switch(f"extract_file:{file_path.name}")
        except RuntimeError as exc:
            killed_early = True
            trace_events.append({
                "step": "kill_switch",
                "file": file_path.name,
                "detail": str(exc),
            })
            break

        file_hash = compute_file_hash(file_path)
        if is_already_processed(file_hash, db_path=db_path):
            skipped_count += 1
            trace_events.append({
                "step": "skip_duplicate_file",
                "file": file_path.name,
                "file_hash": file_hash[:12],
            })
            continue

        raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        if file_path.suffix.lower() == ".json":
            try:
                parsed_json = json.loads(raw_text)
                raw_text = json.dumps(parsed_json, indent=2)
            except json.JSONDecodeError:
                pass

        extracted = extract_document(raw_text, file_path.name, live=live)
        pending_items.append({
            "file_path": file_path,
            "file_hash": file_hash,
            "bill": extracted["bill"],
            "injection_patterns": extracted["injection_patterns"],
        })

    pending_items.sort(key=lambda item: item["bill"].get("due_date") or "9999-12-31")

    processed_count = 0
    flagged_count = 0

    for item in pending_items:
        file_path = item["file_path"]
        file_hash = item["file_hash"]
        bill = item["bill"]
        inj_patterns = item["injection_patterns"]

        try:
            check_kill_switch(f"analyze_file:{file_path.name}")
        except RuntimeError as exc:
            killed_early = True
            trace_events.append({
                "step": "kill_switch",
                "file": file_path.name,
                "detail": str(exc),
            })
            break

        analysis = analyze_bill(bill, db_path=db_path)
        deadline_note, is_urgent_deadline = _compute_deadline_note(bill.get("due_date", ""))
        if is_urgent_deadline and analysis["urgency"] == "normal":
            analysis["urgency"] = "high"

        anomalies = analysis["anomalies"]
        if anomalies or inj_patterns or is_urgent_deadline:
            flagged_count += 1

        status = "FLAGGED_FOR_REVIEW" if (anomalies or inj_patterns) else "READY_FOR_APPROVAL"
        bill_id = save_bill_record(
            file_hash=file_hash,
            vendor=bill["vendor"],
            invoice_no=bill["invoice_no"],
            amount=bill["amount"],
            currency=bill["currency"],
            due_date=bill["due_date"],
            category=bill["category"],
            anomalies=anomalies + (["PROMPT_INJECTION_BLOCKED"] if inj_patterns else []),
            status=status,
            db_path=db_path,
        )
        mark_file_processed(file_hash, file_path.name, db_path=db_path)

        draft_content = _build_draft_text(bill, analysis, inj_patterns, deadline_note)
        draft_path = outbox_dir / f"{file_path.stem}_draft.txt"
        draft_path.write_text(redact_sensitive_info(draft_content), encoding="utf-8")

        processed_count += 1
        trace_events.append({
            "step": "processed_file",
            "bill_id": bill_id,
            "file": file_path.name,
            "vendor": bill["vendor"],
            "amount": bill["amount"],
            "currency": bill["currency"],
            "deadline_note": deadline_note,
            "anomalies": anomalies,
            "injections_blocked": len(inj_patterns),
            "outbox_draft": str(draft_path),
            "outbound_status": "PENDING_HUMAN_APPROVAL",
        })

    summary = {
        "run_id": run_id,
        "files_seen": len(files),
        "processed": processed_count,
        "skipped_already_processed": skipped_count,
        "flagged": flagged_count,
        "killed_early": killed_early,
        "events": trace_events,
    }

    trace_path = traces_dir / f"{run_id}.json"
    safe_trace = json.loads(redact_sensitive_info(json.dumps(summary)))
    trace_path.write_text(json.dumps(safe_trace, indent=2), encoding="utf-8")
    summary["trace_file"] = str(trace_path)
    return summary