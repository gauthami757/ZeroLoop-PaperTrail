from datetime import date, datetime, timezone
from pathlib import Path

from src.storage import DB_PATH, get_vendor_history, has_duplicate_invoice

RENEWAL_CATEGORIES = {"subscription", "renewal", "contract"}


def _days_until_due(due_date_str: str) -> int | None:
    if not due_date_str:
        return None
    try:
        due = date.fromisoformat(due_date_str[:10])
        today = datetime.now(timezone.utc).date()
        return (due - today).days
    except ValueError:
        return None


def analyze_bill(bill: dict, db_path: Path = DB_PATH) -> dict:
    """
    Compare a parsed bill against historical vendor records, renewal rules, and sanity checks.
    Returns a dict with 'anomalies', 'reasons', 'recommended_action', and 'urgency'.
    """
    vendor = (bill.get("vendor") or "Unknown Vendor").strip()
    invoice_no = (bill.get("invoice_no") or "").strip()
    amount = float(bill.get("amount") or 0.0)
    currency = (bill.get("currency") or "INR").strip().upper()
    due_date = (bill.get("due_date") or "").strip()
    category = (bill.get("category") or "general_bill").strip().lower()

    anomalies: list[str] = []
    reasons: list[str] = []

    if amount <= 0:
        anomalies.append("INVALID_AMOUNT")
        reasons.append(f"Bill amount is {amount} {currency}, which is missing or non-positive.")

    if not due_date:
        anomalies.append("MISSING_DUE_DATE")
        reasons.append("No due date was found in the document; verify payment/renewal deadline.")

    if has_duplicate_invoice(vendor, invoice_no, db_path=db_path):
        anomalies.append("DUPLICATE_INVOICE")
        reasons.append(f"Invoice '{invoice_no}' from '{vendor}' already exists in history.")

    history = get_vendor_history(vendor, db_path=db_path)
    if history and amount > 0:
        last_bill = history[-1]
        prev_amount = float(last_bill.get("amount") or 0.0)
        if prev_amount > 0:
            diff = amount - prev_amount
            pct_change = (diff / prev_amount) * 100.0
            if pct_change > 15.0:
                anomalies.append("PRICE_HIKE")
                reasons.append(
                    f"Amount {amount:.2f} {currency} is +{pct_change:.1f}% higher than previous "
                    f"{prev_amount:.2f} {currency} from {vendor}."
                )
            elif pct_change < -15.0:
                anomalies.append("PRICE_DROP_CHECK")
                reasons.append(
                    f"Amount {amount:.2f} {currency} is {pct_change:.1f}% lower than previous "
                    f"{prev_amount:.2f} {currency} from {vendor}; verify partial billing or credit."
                )

    days_left = _days_until_due(due_date)
    if category in RENEWAL_CATEGORIES:
        anomalies.append("RENEWAL_NOTICE")
        if days_left is not None and days_left <= 14:
            reasons.append(
                f"Renewal for '{vendor}' ({category}) is due in {days_left} day(s); "
                f"review cancellation or plan terms immediately."
            )
        else:
            reasons.append(
                f"Recurring {category} notice from '{vendor}'; confirm auto-renewal terms and rate."
            )

    if "DUPLICATE_INVOICE" in anomalies:
        recommended_action = "draft_duplicate_dispute"
        urgency = "high"
    elif "PRICE_HIKE" in anomalies:
        recommended_action = "draft_price_dispute"
        urgency = "high"
    elif "INVALID_AMOUNT" in anomalies or "MISSING_DUE_DATE" in anomalies:
        recommended_action = "draft_clarification_request"
        urgency = "medium"
    elif category in RENEWAL_CATEGORIES:
        recommended_action = "review_renewal_terms"
        urgency = "high" if (days_left is not None and days_left <= 14) else "medium"
    else:
        recommended_action = "prepare_payment_summary"
        urgency = "normal"

    return {
        "anomalies": anomalies,
        "reasons": reasons,
        "recommended_action": recommended_action,
        "urgency": urgency,
    }