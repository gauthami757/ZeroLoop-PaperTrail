import json
import os
import re
import urllib.error
import urllib.request

from src.safety import sanitize_untrusted_text

DEFAULT_GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")


def _regex_extract(clean_text: str, filename: str) -> dict:
    vendor_match = re.search(r"(?im)^(?:vendor|biller|from)\s*:\s*(.+)$", clean_text)
    inv_match = re.search(r"(?im)^(?:invoice(?:\s*no|\s*#)?|ref(?:erence)?)\s*:\s*(.+)$", clean_text)
    amt_match = re.search(
        r"(?im)^(?:amount(?:\s*due)?|total)\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]{3})?",
        clean_text,
    )
    due_match = re.search(r"(?im)^(?:due\s*date|deadline|renewal\s*date)\s*:\s*(\d{4}-\d{2}-\d{2})", clean_text)
    cat_match = re.search(r"(?im)^category\s*:\s*(.+)$", clean_text)

    vendor = vendor_match.group(1).strip() if vendor_match else filename.rsplit(".", 1)[0]
    invoice_no = inv_match.group(1).strip() if inv_match else ""
    amount = float(amt_match.group(1)) if amt_match else 0.0
    currency = (amt_match.group(2) or "INR").upper() if amt_match else "INR"
    due_date = due_match.group(1).strip() if due_match else ""
    category = cat_match.group(1).strip().lower() if cat_match else "general_bill"

    return {
        "vendor": vendor,
        "invoice_no": invoice_no,
        "amount": amount,
        "currency": currency,
        "due_date": due_date,
        "category": category,
        "plain_summary": f"{vendor} bill/notice ({category}) for {amount:.2f} {currency}"
        + (f", due {due_date}." if due_date else " with no due date listed."),
    }


def _gemini_extract(clean_text: str, api_key: str) -> dict:
    prompt = (
        "Extract structured billing fields from the sanitized document below. "
        "Return ONLY valid JSON with keys: vendor (string), invoice_no (string), "
        "amount (number), currency (3-letter string, default INR), "
        "due_date (YYYY-MM-DD or empty string), category (electricity, water, internet, "
        "subscription, renewal, contract, utility, or general_bill), and "
        "plain_summary (a clear 1-sentence plain-language summary written in the SAME language as the document).\n\n"
        f"DOCUMENT:\n{clean_text}"
    )
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{DEFAULT_GEMINI_MODEL}:generateContent?key={api_key}"
    )
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    raw_reply = body["candidates"][0]["content"]["parts"][0]["text"].strip()
    raw_reply = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_reply).strip()
    parsed = json.loads(raw_reply)
    return {
        "vendor": str(parsed.get("vendor") or "Unknown Vendor").strip(),
        "invoice_no": str(parsed.get("invoice_no") or "").strip(),
        "amount": float(parsed.get("amount") or 0.0),
        "currency": str(parsed.get("currency") or "INR").strip().upper(),
        "due_date": str(parsed.get("due_date") or "").strip(),
        "category": str(parsed.get("category") or "general_bill").strip().lower(),
        "plain_summary": str(parsed.get("plain_summary") or "").strip(),
    }


def extract_document(raw_text: str, filename: str, live: bool = False) -> dict:
    clean_text, injection_patterns = sanitize_untrusted_text(raw_text)
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()

    if live and api_key:
        try:
            bill = _gemini_extract(clean_text, api_key)
            mode_used = f"live:{DEFAULT_GEMINI_MODEL}"
        except (urllib.error.URLError, KeyError, ValueError, json.JSONDecodeError):
            bill = _regex_extract(clean_text, filename)
            mode_used = "mock_fallback"
    else:
        bill = _regex_extract(clean_text, filename)
        mode_used = "mock"

    if not bill.get("plain_summary"):
        bill["plain_summary"] = (
            f"{bill['vendor']} ({bill['category']}) for {bill['amount']:.2f} {bill['currency']}."
        )

    return {
        "bill": bill,
        "injection_patterns": injection_patterns,
        "extraction_mode": mode_used,
    }