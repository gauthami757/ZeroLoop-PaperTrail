import json
from datetime import date, datetime, timezone
from pathlib import Path

from src.analyser import analyze_bill
from src.audit import append_audit_event, has_unresumed_interruption
from src.evidence import build_decision_evidence, format_evidence_lines
from src.extractor import extract_document
from src.intelligence.contracts import analyze_contract_terms
from src.intelligence.spending import analyze_spending_patterns
from src.resolution.case_manager import sync_case_for_item
from src.resolution.case_manager import _default_cases_path, load_cases
from src.resolution.disputes import build_dispute_package
from src.resolution.reminders import build_reminders
from src.services.document_registry import classify_document_type
from src.services.language import build_multilingual_explanation
from src.intelligence.relationships import find_document_relationships
from src.pdf_reader import extract_pdf_pages, split_multi_invoice_text
from src.safety import (
    check_kill_switch,
    enforce_outbound_policy,
    redact_sensitive_info,
)
from src.storage import (
    DB_PATH,
    compute_file_hash,
    get_vendor_history,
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
    payment_ref = analysis.get("payment_ref") or bill.get("payment_ref") or "N/A"
    action = analysis.get("recommended_action", "prepare_payment_summary")

    if action == "block_and_verify_payment_details":
        return [
            f"Subject: URGENT PAYMENT HOLD - Payment Destination Changed ({vendor} / Ref: {inv})",
            f"Status: Payment approval BLOCKED for {amount} ({deadline_note}). Detected payment ref: {payment_ref}.",
            f"Action Required: Independently verify payment account/QR/recipient details using previously trusted contact details for {vendor} before approving any transfer.",
            "Regards,",
            "Account Holder (Pending Human Approval)",
        ]
    if action == "draft_duplicate_dispute":
        return [
            f"Subject: Duplicate Invoice Dispute - {vendor} (Ref: {inv})",
            f"Hello {vendor} Billing Team,",
            f"Our records indicate invoice {inv} for {amount} ({deadline_note}) has already been logged or billed. "
            f"Please confirm whether this is a duplicate notice and void the duplicate charge before any payment is authorized.",
            "Regards,",
            "Account Holder (Pending Human Approval)",
        ]
    if action == "draft_billing_dispute":
        return [
            f"Subject: Invoice Arithmetic / Amount Discrepancy - {vendor} (Ref: {inv})",
            f"Hello {vendor} Billing Team,",
            f"Statement {inv} for {amount} ({deadline_note}) has a line-item, tax, or amount discrepancy. "
            f"Please send a corrected itemized statement before payment approval is considered.",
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
            f"Statement {inv} is missing a valid payable amount, currency, or clear due date ({deadline_note}). "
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
    evidence_list: list[dict] | None = None,
) -> str:
    policy = enforce_outbound_policy("send_email")
    reasons = analysis.get("reasons", [])
    payment_ref = analysis.get("payment_ref") or bill.get("payment_ref") or "None detected"
    evidence_lines = format_evidence_lines(evidence_list or [])

    lines = [
        "=== PAPERTRAIL ACTION PACKAGE (DRAFT - REQUIRES HUMAN APPROVAL) ===",
        f"Outbound Status: {policy['status']} ({policy['reason']})",
        f"Vendor: {bill.get('vendor')}",
        f"Invoice No: {bill.get('invoice_no') or 'N/A'}",
        f"Amount: {bill.get('amount')} {bill.get('currency')}",
        f"Payment Destination Ref: {payment_ref}",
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
        lines.append("- No price hike, duplicate invoice, payment change, or missing field detected.")

    lines.extend([
        "",
        "--- Evidence & Source References ---",
        *evidence_lines,
        "",
        "--- Tailored Action Draft (Do Not Send Without Review) ---",
        *_render_tailored_message(bill, analysis, deadline_note),
    ])
    return "\n".join(lines)


def _collect_historical_bills(items: list[dict], db_path: Path) -> list[dict]:
    seen_vendors: set[str] = set()
    history: list[dict] = []
    for item in items:
        vendor = ((item.get("bill") or {}).get("vendor") or "").strip()
        key = vendor.lower()
        if vendor and key not in seen_vendors:
            seen_vendors.add(key)
            history.extend(get_vendor_history(vendor, db_path=db_path))
    return history


def run_agent(
    live: bool = False,
    inbox_dir: Path = INBOX_DIR,
    outbox_dir: Path = OUTBOX_DIR,
    traces_dir: Path = TRACES_DIR,
    db_path: Path = DB_PATH,
) -> dict:
    run_id = datetime.now(timezone.utc).strftime("run_%Y%m%dT%H%M%SZ")
    init_db(db_path=db_path)

    try:
        check_kill_switch("start_run")
    except RuntimeError as exc:
        append_audit_event(
            db_path=db_path,
            event_type="PROCESSING_INTERRUPTED",
            payload={"step": "start_run", "detail": str(exc)},
            run_id=run_id,
        )
        raise

    if has_unresumed_interruption(db_path):
        append_audit_event(
            db_path=db_path,
            event_type="CASE_RESUMED",
            payload={"resumed_in_run": run_id},
            run_id=run_id,
        )

    outbox_dir.mkdir(parents=True, exist_ok=True)
    traces_dir.mkdir(parents=True, exist_ok=True)
    inbox_dir.mkdir(parents=True, exist_ok=True)

    trace_events: list[dict] = [
        {"step": "start_run", "run_id": run_id, "mode": "live" if live else "mock"}
    ]

    files = sorted(
        [
            p
            for p in inbox_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".txt", ".json", ".pdf"}
        ]
    )

    pending_items: list[dict] = []
    skipped_count = 0
    killed_early = False

    for file_path in files:
        try:
            check_kill_switch(f"extract_file:{file_path.name}")
        except RuntimeError as exc:
            killed_early = True
            append_audit_event(
                db_path=db_path,
                event_type="PROCESSING_INTERRUPTED",
                payload={"step": f"extract_file:{file_path.name}", "detail": str(exc)},
                run_id=run_id,
            )
            trace_events.append({
                "step": "kill_switch",
                "file": file_path.name,
                "detail": str(exc),
            })
            break

        file_hash = compute_file_hash(file_path)
        append_audit_event(
            db_path=db_path,
            event_type="DOCUMENT_RECEIVED",
            payload={"file": file_path.name, "file_hash": file_hash[:12]},
            run_id=run_id,
        )

        if is_already_processed(file_hash, db_path=db_path):
            skipped_count += 1
            trace_events.append({
                "step": "skip_duplicate_file",
                "file": file_path.name,
                "file_hash": file_hash[:12],
            })
            continue

        if file_path.suffix.lower() == ".pdf":
            pdf_info = extract_pdf_pages(file_path)
            chunks = split_multi_invoice_text(pdf_info["full_text"], file_path.stem)
            for part_stem, chunk_text, part_scanned in chunks:
                extracted = extract_document(chunk_text, f"{part_stem}.pdf", live=live)
                append_audit_event(
                    db_path=db_path,
                    event_type="SECURITY_CHECKS_COMPLETED",
                    payload={
                        "file": file_path.name,
                        "part": part_stem,
                        "injections_blocked": len(extracted["injection_patterns"]),
                    },
                    run_id=run_id,
                )
                append_audit_event(
                    db_path=db_path,
                    event_type="EXTRACTION_COMPLETED",
                    payload={"file": file_path.name, "part": part_stem, "bill": extracted["bill"]},
                    run_id=run_id,
                )
                extra_flags: list[str] = []
                extra_reasons: list[str] = []
                if part_scanned or pdf_info["is_scanned_only"]:
                    extra_flags.append("SCANNED_PDF_OCR_REQUIRED")
                    extra_reasons.append(
                        f"PDF '{file_path.name}' ({part_stem}) appears scanned/image-based with low text density; OCR required before automated trust."
                    )
                pending_items.append({
                    "file": file_path.name,
                    "file_path": file_path,
                    "output_stem": part_stem,
                    "file_hash": file_hash,
                    "raw_text": chunk_text,
                    "bill": extracted["bill"],
                    "injection_patterns": extracted["injection_patterns"],
                    "extra_flags": extra_flags,
                    "extra_reasons": extra_reasons,
                    "page_count": pdf_info["page_count"],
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
        append_audit_event(
            db_path=db_path,
            event_type="SECURITY_CHECKS_COMPLETED",
            payload={
                "file": file_path.name,
                "injections_blocked": len(extracted["injection_patterns"]),
            },
            run_id=run_id,
        )
        append_audit_event(
            db_path=db_path,
            event_type="EXTRACTION_COMPLETED",
            payload={"file": file_path.name, "bill": extracted["bill"]},
            run_id=run_id,
        )
        pending_items.append({
            "file": file_path.name,
            "file_path": file_path,
            "output_stem": file_path.stem,
            "file_hash": file_hash,
            "raw_text": raw_text,
            "bill": extracted["bill"],
            "injection_patterns": extracted["injection_patterns"],
            "extra_flags": [],
            "extra_reasons": [],
            "page_count": 1,
        })

    pending_items.sort(key=lambda item: item["bill"].get("due_date") or "9999-12-31")

    historical_bills = _collect_historical_bills(pending_items, db_path=db_path)
    relationships = find_document_relationships(
        pending_items, historical_bills=historical_bills
    )
    spending_report = analyze_spending_patterns(
        pending_items, historical_bills=historical_bills
    )

    processed_count = 0
    flagged_count = 0

    for item in pending_items:
        file_path = item["file_path"]
        output_stem = item["output_stem"]
        file_hash = item["file_hash"]
        raw_text = item["raw_text"]
        bill = item["bill"]
        inj_patterns = item["injection_patterns"]
        extra_flags = item["extra_flags"]
        extra_reasons = item["extra_reasons"]

        try:
            check_kill_switch(f"analyze_file:{file_path.name}")
        except RuntimeError as exc:
            killed_early = True
            append_audit_event(
                db_path=db_path,
                event_type="PROCESSING_INTERRUPTED",
                payload={"step": f"analyze_file:{file_path.name}", "detail": str(exc)},
                run_id=run_id,
            )
            trace_events.append({
                "step": "kill_switch",
                "file": file_path.name,
                "detail": str(exc),
            })
            break

        item_rels = [
            rel
            for rel in relationships
            if rel.get("source_doc") == output_stem or rel.get("target_doc") == output_stem
        ]
        rel_reasons = [
            f"[{rel['relation_type']}] {rel['reason']}" for rel in item_rels
        ]

        doc_profile = classify_document_type(bill, raw_text=raw_text, filename=file_path.name)
        contract_terms = analyze_contract_terms(raw_text, bill=bill)
        contract_reasons = [
            f"[CONTRACT:{flag}] {step}" for flag in contract_terms.get("flags", []) for step in contract_terms.get("recommended_steps", [])
        ]
        analysis = analyze_bill(bill, db_path=db_path, raw_text=raw_text)
        if extra_reasons:
            analysis["reasons"].extend(extra_reasons)
        if rel_reasons:
            analysis["reasons"].extend(rel_reasons)
        if contract_reasons:
            analysis["reasons"].extend(contract_reasons)

        deadline_note, is_urgent_deadline = _compute_deadline_note(bill.get("due_date", ""))
        if is_urgent_deadline and analysis["urgency"] == "normal":
            analysis["urgency"] = "high"

        combined_flags = list(
            dict.fromkeys(
                analysis["anomalies"]
                + extra_flags
                + (["PROMPT_INJECTION_BLOCKED"] if inj_patterns else [])
            )
        )
        if combined_flags or is_urgent_deadline:
            flagged_count += 1

        combined_analysis = {
            **analysis,
            "anomalies": combined_flags,
        }
        evidence_list = build_decision_evidence(
            bill=bill,
            analysis=combined_analysis,
            raw_text=raw_text,
            injection_patterns=inj_patterns,
        )

        status = "FLAGGED_FOR_REVIEW" if combined_flags else "READY_FOR_APPROVAL"
        bill_id = save_bill_record(
            file_hash=file_hash,
            vendor=bill["vendor"],
            invoice_no=bill["invoice_no"],
            amount=bill["amount"],
            currency=bill["currency"],
            due_date=bill["due_date"],
            category=bill["category"],
            anomalies=combined_flags,
            status=status,
            payment_ref=analysis.get("payment_ref", ""),
            db_path=db_path,
        )
        mark_file_processed(file_hash, file_path.name, db_path=db_path)

        if combined_flags:
            append_audit_event(
                db_path=db_path,
                event_type="ANOMALY_DETECTED",
                payload={"anomalies": combined_flags, "evidence": evidence_list},
                run_id=run_id,
                bill_id=bill_id,
            )

        draft_content = _build_draft_text(
            bill, combined_analysis, inj_patterns, deadline_note, evidence_list=evidence_list
        )
        draft_path = outbox_dir / f"{output_stem}_draft.txt"
        draft_path.write_text(redact_sensitive_info(draft_content), encoding="utf-8")

        append_audit_event(
            db_path=db_path,
            event_type="HUMAN_APPROVAL_REQUESTED",
            payload={"status": status, "outbox_draft": str(draft_path)},
            run_id=run_id,
            bill_id=bill_id,
        )

        dispute_pkg = build_dispute_package(
            bill=bill,
            analysis=combined_analysis,
            relationships=item_rels,
            contract_terms=contract_terms,
            historical_bills=historical_bills,
        )
        if dispute_pkg:
            analysis["reasons"].append(f"[DISPUTE_PACKAGE] {dispute_pkg['letter_draft_summary']}")
        multilingual = build_multilingual_explanation(bill, combined_analysis, target_lang="ml")
        analysis["reasons"].append(f"[ML_SUMMARY] {multilingual['explanation']}")
        case_record = sync_case_for_item(
            vendor=bill.get("vendor", ""),
            invoice_no=bill.get("invoice_no", ""),
            amount=float(bill.get("amount") or 0.0),
            currency=bill.get("currency", ""),
            anomalies=combined_flags,
            recommended_action=analysis.get("recommended_action", "prepare_payment_summary"),
            run_id=run_id,
            db_path=db_path,
        )
        processed_count += 1
        trace_events.append({
            "step": "processed_file",
            "bill_id": bill_id,
            "file": file_path.name,
            "output_stem": output_stem,
            "page_count": item.get("page_count", 1),
            "vendor": bill["vendor"],
            "amount": bill["amount"],
            "currency": bill["currency"],
            "payment_ref": analysis.get("payment_ref", ""),
            "deadline_note": deadline_note,
            "anomalies": combined_flags,
            "evidence": evidence_list,
            "relationships": item_rels,
            "contract_terms": contract_terms,
            "case": case_record,
            "dispute": dispute_pkg,
            "multilingual": multilingual,
            "document_profile": doc_profile,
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
        "relationships": relationships,
        "spending_report": spending_report,
        "reminders": build_reminders(trace_events, cases_store=load_cases(_default_cases_path(db_path))),
        "events": trace_events,
    }

    trace_path = traces_dir / f"{run_id}.json"
    safe_trace = json.loads(redact_sensitive_info(json.dumps(summary)))
    trace_path.write_text(json.dumps(safe_trace, indent=2), encoding="utf-8")
    summary["trace_file"] = str(trace_path)
    return summary