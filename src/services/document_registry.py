from typing import Any

DOCUMENT_PROFILES: dict[str, dict[str, Any]] = {
    "electricity_bill": {
        "focus": "usage_and_charge_comparison",
        "read_only": False,
        "protect_sensitive": False,
    },
    "internet_bill": {
        "focus": "price_and_plan_changes",
        "read_only": False,
        "protect_sensitive": False,
    },
    "insurance_notice": {
        "focus": "premium_and_renewal_monitoring",
        "read_only": False,
        "protect_sensitive": True,
    },
    "rent_notice": {
        "focus": "amount_and_deadline_extraction",
        "read_only": False,
        "protect_sensitive": False,
    },
    "subscription_invoice": {
        "focus": "recurring_charge_tracking",
        "read_only": False,
        "protect_sensitive": False,
    },
    "phone_bill": {
        "focus": "unexpected_fee_detection",
        "read_only": False,
        "protect_sensitive": False,
    },
    "payment_receipt": {
        "focus": "payment_reconciliation",
        "read_only": False,
        "protect_sensitive": False,
    },
    "bank_statement": {
        "focus": "duplicate_and_unusual_transaction_review",
        "read_only": True,
        "protect_sensitive": True,
    },
    "general_bill": {
        "focus": "standard_anomaly_and_deadline_review",
        "read_only": False,
        "protect_sensitive": False,
    },
}


def classify_document_type(
    bill: dict[str, Any],
    raw_text: str = "",
    filename: str = "",
) -> dict[str, Any]:
    """
    Classify an incoming financial document into a canonical document profile
    and return its inspection focus and safety constraints.
    """
    cat = (bill.get("category") or "").strip().lower()
    vendor = (bill.get("vendor") or "").strip().lower()
    blob = f"{filename} {cat} {vendor} {raw_text}".lower()

    if any(k in blob for k in ("bank statement", "account statement", "opening balance", "closing balance", "debit/credit")):
        doc_type = "bank_statement"
    elif any(k in blob for k in ("payment receipt", "receipt", "transaction id", "utr", "paid in full")):
        doc_type = "payment_receipt"
    elif any(k in blob for k in ("electricity", "kwh", "meter reading", "power utility", "gridpower")):
        doc_type = "electricity_bill"
    elif any(k in blob for k in ("broadband", "fiber", "fibernet", "internet", "mbps", "gbps")):
        doc_type = "internet_bill"
    elif any(k in blob for k in ("insurance", "policy number", "premium", "coverage", "underwriter")):
        doc_type = "insurance_notice"
    elif any(k in blob for k in ("rent", "lease", "landlord", "tenancy", "monthly rent")):
        doc_type = "rent_notice"
    elif any(k in blob for k in ("mobile", "phone bill", "telecom", "roaming", "data pack")):
        doc_type = "phone_bill"
    elif any(k in blob for k in ("subscription", "auto-renew", "saas", "streaming", "monthly plan")):
        doc_type = "subscription_invoice"
    else:
        doc_type = "general_bill"

    profile = DOCUMENT_PROFILES[doc_type]
    return {
        "document_type": doc_type,
        "focus": profile["focus"],
        "read_only": profile["read_only"],
        "protect_sensitive": profile["protect_sensitive"],
    }