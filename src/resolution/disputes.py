from typing import Any

DISPUTE_TRIGGER_ANOMALIES = {
    "PRICE_HIKE",
    "ARITHMETIC_MISMATCH",
    "DUPLICATE_INVOICE",
    "PAYMENT_DETAILS_CHANGED",
    "NEGATIVE_AMOUNT",
}


def build_dispute_package(
    *,
    bill: dict[str, Any],
    analysis: dict[str, Any],
    relationships: list[dict[str, Any]] | None = None,
    contract_terms: dict[str, Any] | None = None,
    historical_bills: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """
    Assemble an evidence-linked dispute package for flagged/disputed bills.
    Returns None when no dispute-worthy anomaly or conflict is present.
    """
    anomalies = list(dict.fromkeys(analysis.get("anomalies") or []))
    triggered = [a for a in anomalies if a in DISPUTE_TRIGGER_ANOMALIES]
    rels = relationships or []
    contracts = contract_terms or {}
    history = historical_bills or []

    has_conflict_rel = any(
        r.get("relation_type") in {"OVERDUE_NOTICE_FOR", "REVISED_INVOICE_OF", "PAYMENT_RECEIPT_FOR"}
        for r in rels
    )
    if not triggered and not has_conflict_rel:
        return None

    vendor = (bill.get("vendor") or "Vendor").strip()
    inv_no = (bill.get("invoice_no") or "N/A").strip()
    currency = (bill.get("currency") or "").strip().upper()
    current_amount = float(bill.get("amount") or 0.0)

    vendor_key = vendor.lower()
    prior_amounts = [
        float(h.get("amount") or 0.0)
        for h in history
        if (h.get("vendor") or "").strip().lower() == vendor_key and float(h.get("amount") or 0.0) > 0
    ]
    baseline_amount = prior_amounts[-1] if prior_amounts else None
    discrepancy = (
        round(current_amount - baseline_amount, 2)
        if baseline_amount is not None
        else None
    )

    evidence_items: list[str] = [
        f"Current document: {vendor} | Invoice: {inv_no} | Amount: {current_amount} {currency}".strip(),
    ]
    if baseline_amount is not None:
        evidence_items.append(
            f"Prior {vendor} record baseline: {baseline_amount} {currency} (delta: {discrepancy:+.2f} {currency})".strip()
        )
    for r in rels:
        evidence_items.append(
            f"Linked record [{r.get('relation_type')}]: {r.get('reason')}".strip()
        )
    for clause in contracts.get("key_clauses") or []:
        evidence_items.append(f"Contract/policy clause: {clause}")
    for step in contracts.get("recommended_steps") or []:
        evidence_items.append(f"Contract check action: {step}")

    dispute_points = triggered or [
        r.get("relation_type", "CROSS_DOC_DISCREPANCY") for r in rels
    ]

    summary_lines = [
        f"Dispute Review for {vendor} (Invoice {inv_no}): {', '.join(dispute_points)}.",
        f"Billed amount: {current_amount} {currency}"
        + (f" vs prior {baseline_amount} {currency} ({discrepancy:+.2f} {currency})." if discrepancy is not None else "."),
        "All statements above are derived from recorded documents and history; verify terms before sending.",
    ]

    return {
        "dispute_required": True,
        "vendor": vendor,
        "invoice_no": inv_no,
        "billed_amount": current_amount,
        "currency": currency,
        "baseline_amount": baseline_amount,
        "discrepancy": discrepancy,
        "triggers": dispute_points,
        "evidence_package": evidence_items,
        "letter_draft_summary": " ".join(summary_lines),
    }