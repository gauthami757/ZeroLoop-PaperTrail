import re
from datetime import date, datetime, timezone
from pathlib import Path

from src.storage import DB_PATH, get_vendor_history, has_duplicate_invoice

RENEWAL_CATEGORIES = {"subscription", "renewal", "contract"}
KNOWN_CURRENCIES = {"USD", "EUR", "GBP", "INR", "JPY", "CAD", "AUD", "CHF", "SGD", "AED"}


def _days_until_due(due_date_str: str) -> int | None:
    if not due_date_str:
        return None
    try:
        due = date.fromisoformat(due_date_str[:10])
        today = datetime.now(timezone.utc).date()
        return (due - today).days
    except ValueError:
        return None


def extract_payment_destination(raw_text: str) -> str:
    """Extract payment account ending, QR/UPI/IBAN reference, or payment method hint."""
    if not raw_text:
        return ""
    patterns = [
        r"(?:account|acct|iban|upi|wallet|qr)\s*(?:ending\s*(?:in)?|no\.?|number|#|:|\s*[-–—])\s*([A-Za-z0-9@._-]{3,32})",
        r"\bending\s+(?:in\s+)?(\d{3,8})\b",
    ]
    found: list[str] = []
    for pat in patterns:
        for m in re.finditer(pat, raw_text, flags=re.IGNORECASE):
            val = m.group(1).strip().upper()
            if val and val not in found:
                found.append(val)
    if re.search(r"\b(?:new\s+qr|qr\s+code|scan\s+to\s+pay|changed\s+qr|payment\s+qr)\b", raw_text, re.IGNORECASE):
        qr_match = re.search(r"(?:qr\s*(?:id|code|ref)?\s*[:#-]?\s*)([A-Za-z0-9_-]{3,24})", raw_text, re.IGNORECASE)
        tag = f"QR:{qr_match.group(1).upper()}" if qr_match else "QR_MENTIONED"
        if tag not in found:
            found.append(tag)
    return " | ".join(found)


def check_invoice_arithmetic(raw_text: str, stated_amount: float) -> list[str]:
    """
    Verify line items -> subtotal, and subtotal + tax -> total.
    Returns human-readable mismatch descriptions (empty list if consistent or no breakdown present).
    """
    if not raw_text:
        return []
    mismatches: list[str] = []

    line_items: list[float] = []
    subtotal_val: float | None = None
    tax_val: float | None = None
    total_val: float | None = None

    for line in raw_text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        num_match = re.search(r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:USD|EUR|GBP|INR|JPY|CAD|AUD)?\s*$", clean, re.IGNORECASE)
        if not num_match:
            continue
        val = float(num_match.group(1).replace(",", ""))
        lower = clean.lower()

        if re.search(r"\b(?:grand\s*total|total\s*amount|amount\s*due|total)\b", lower) and "subtotal" not in lower:
            total_val = val
        elif re.search(r"\b(?:subtotal|sub-total|sub\s*total)\b", lower):
            subtotal_val = val
        elif re.search(r"\b(?:tax|gst|vat|service\s*tax|surcharge)\b", lower):
            tax_val = (tax_val or 0.0) + val
        elif re.search(r"^(?:[-*•]\s*)?(?:item|line|charge|fee|service|plan|\d+\.)\b", lower):
            line_items.append(val)

    tol = 0.02
    if line_items:
        items_sum = round(sum(line_items), 2)
        target_for_items = subtotal_val if subtotal_val is not None else (total_val if total_val is not None else stated_amount)
        if target_for_items > 0 and abs(items_sum - target_for_items) > tol:
            mismatches.append(
                f"Line items sum to {items_sum:.2f}, which does not match expected {target_for_items:.2f}."
            )

    if subtotal_val is not None and tax_val is not None:
        expected_with_tax = round(subtotal_val + tax_val, 2)
        compare_total = total_val if total_val is not None else stated_amount
        if compare_total > 0 and abs(expected_with_tax - compare_total) > tol:
            mismatches.append(
                f"Subtotal ({subtotal_val:.2f}) + tax ({tax_val:.2f}) = {expected_with_tax:.2f}, "
                f"but stated total is {compare_total:.2f}."
            )
    elif total_val is not None and stated_amount > 0 and abs(total_val - stated_amount) > tol:
        mismatches.append(
            f"Stated invoice total ({total_val:.2f}) differs from extracted amount ({stated_amount:.2f})."
        )

    return mismatches


def analyze_bill(
    bill: dict,
    db_path: Path = DB_PATH,
    raw_text: str = "",
) -> dict:
    """
    Compare a parsed bill against historical vendor records, payment destinations,
    invoice arithmetic, renewal rules, and sanity checks.
    """
    vendor = (bill.get("vendor") or "Unknown Vendor").strip()
    invoice_no = (bill.get("invoice_no") or "").strip()
    amount = float(bill.get("amount") or 0.0)
    currency = (bill.get("currency") or "USD").strip().upper()
    due_date = (bill.get("due_date") or "").strip()
    category = (bill.get("category") or "general_bill").strip().lower()
    payment_ref = (bill.get("payment_ref") or extract_payment_destination(raw_text)).strip()

    anomalies: list[str] = []
    reasons: list[str] = []

    if amount < 0:
        anomalies.append("NEGATIVE_AMOUNT")
        anomalies.append("INVALID_AMOUNT")
        reasons.append(f"Bill amount is negative ({amount:.2f} {currency}); reject or verify credit/error.")
    elif amount == 0:
        anomalies.append("INVALID_AMOUNT")
        reasons.append(f"Bill amount is {amount} {currency}, which is missing or non-positive.")

    if not re.fullmatch(r"[A-Z]{3}", currency) or currency not in KNOWN_CURRENCIES:
        anomalies.append("MALFORMED_CURRENCY")
        reasons.append(f"Unrecognized or malformed currency code '{currency}'; verify currency before approval.")

    if not due_date:
        anomalies.append("MISSING_DUE_DATE")
        reasons.append("No due date was found in the document; request clarification on payment/renewal deadline.")

    if has_duplicate_invoice(vendor, invoice_no, db_path=db_path):
        anomalies.append("DUPLICATE_INVOICE")
        reasons.append(f"Invoice '{invoice_no}' from '{vendor}' already exists in history (even if filename differs).")

    for math_err in check_invoice_arithmetic(raw_text, amount):
        anomalies.append("ARITHMETIC_MISMATCH")
        reasons.append(f"Invoice math mismatch: {math_err}")

    history = get_vendor_history(vendor, db_path=db_path)

    if payment_ref and history:
        prev_refs = [
            (h.get("payment_ref") or "").strip()
            for h in history
            if (h.get("payment_ref") or "").strip()
        ]
        if prev_refs and payment_ref not in prev_refs:
            anomalies.append("PAYMENT_DETAILS_CHANGED")
            reasons.append(
                f"Payment destination changed from '{prev_refs[-1]}' to '{payment_ref}' for '{vendor}'. "
                f"Block payment approval and verify independently via trusted vendor contact."
            )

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

    if "PAYMENT_DETAILS_CHANGED" in anomalies:
        recommended_action = "block_and_verify_payment_details"
        urgency = "high"
    elif "DUPLICATE_INVOICE" in anomalies:
        recommended_action = "draft_duplicate_dispute"
        urgency = "high"
    elif "ARITHMETIC_MISMATCH" in anomalies or "NEGATIVE_AMOUNT" in anomalies:
        recommended_action = "draft_billing_dispute"
        urgency = "high"
    elif "PRICE_HIKE" in anomalies:
        recommended_action = "draft_price_dispute"
        urgency = "high"
    elif "INVALID_AMOUNT" in anomalies or "MISSING_DUE_DATE" in anomalies or "MALFORMED_CURRENCY" in anomalies:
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
        "payment_ref": payment_ref,
    }