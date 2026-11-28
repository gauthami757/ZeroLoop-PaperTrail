import re


def _locate_snippet(raw_text: str, terms: list[str]) -> tuple[int, str]:
    """
    Find the best matching line and 1-based page number in raw_text for any of the given search terms.
    Falls back to the first non-empty line on Page 1.
    """
    if not raw_text:
        return 1, "(no document text available)"

    current_page = 1
    first_non_empty = ""
    first_page = 1

    lines = raw_text.splitlines()
    for line in lines:
        page_m = re.match(r"^\s*\[Page\s+(\d+)\]", line, flags=re.IGNORECASE)
        if page_m:
            current_page = int(page_m.group(1))
            continue

        stripped = line.strip()
        if not stripped:
            continue

        if not first_non_empty:
            first_non_empty = stripped[:140]
            first_page = current_page

        for term in terms:
            if term and re.search(re.escape(term), stripped, flags=re.IGNORECASE):
                return current_page, stripped[:140]

    return first_page, first_non_empty or "(document content)"


def build_decision_evidence(
    bill: dict,
    analysis: dict,
    raw_text: str = "",
    injection_patterns: list[str] | None = None,
) -> list[dict]:
    """
    Build structured evidence records linking each anomaly/finding to:
      - anomaly code
      - extracted field
      - page number
      - relevant document snippet
      - explanation / detail
    """
    injection_patterns = injection_patterns or []
    anomalies = analysis.get("anomalies", [])
    reasons = analysis.get("reasons", [])
    payment_ref = analysis.get("payment_ref") or bill.get("payment_ref") or ""
    amount = bill.get("amount")
    currency = bill.get("currency") or ""
    due_date = bill.get("due_date") or ""
    invoice_no = bill.get("invoice_no") or ""
    vendor = bill.get("vendor") or ""

    field_hints: dict[str, tuple[str, list[str]]] = {
        "PAYMENT_DETAILS_CHANGED": ("payment_ref", [payment_ref, "account", "ending", "qr", "upi", "iban"]),
        "DUPLICATE_INVOICE": ("invoice_no", [invoice_no, "invoice", "bill no", vendor]),
        "ARITHMETIC_MISMATCH": ("amount / line_items", ["subtotal", "tax", "total", str(amount)]),
        "NEGATIVE_AMOUNT": ("amount", [str(amount), "amount", "total"]),
        "INVALID_AMOUNT": ("amount", [str(amount), "amount", "total"]),
        "MALFORMED_CURRENCY": ("currency", [currency, str(amount)]),
        "MISSING_DUE_DATE": ("due_date", ["due", "deadline", vendor]),
        "PRICE_HIKE": ("amount", [str(amount), currency, "amount", "total"]),
        "PRICE_DROP_CHECK": ("amount", [str(amount), currency, "amount", "total"]),
        "RENEWAL_NOTICE": ("category / due_date", ["renewal", "subscription", due_date]),
        "SCANNED_PDF_OCR_REQUIRED": ("document_pages", ["SCANNED_PDF_OCR_REQUIRED", "Page"]),
        "PROMPT_INJECTION_BLOCKED": ("raw_text", ["[BLOCKED_UNTRUSTED_INSTRUCTION_LINE]", "instruction", "override"]),
    }

    evidence_list: list[dict] = []
    for idx, code in enumerate(anomalies):
        field_name, terms = field_hints.get(code, ("document", [vendor, invoice_no, str(amount)]))
        page_num, snippet = _locate_snippet(raw_text, [t for t in terms if t])
        detail = reasons[idx] if idx < len(reasons) else f"Flagged {code} during policy evaluation."
        if code == "PROMPT_INJECTION_BLOCKED" and injection_patterns:
            detail = f"Blocked {len(injection_patterns)} prompt-injection pattern(s) while keeping untrusted text isolated."

        evidence_list.append({
            "anomaly": code,
            "field": field_name,
            "page": page_num,
            "snippet": snippet,
            "detail": detail,
        })

    return evidence_list


def format_evidence_lines(evidence_list: list[dict]) -> list[str]:
    """Render evidence records into human-readable lines for action package drafts."""
    if not evidence_list:
        return ["- No anomaly flags triggered; baseline fields verified against historical records."]

    lines: list[str] = []
    for item in evidence_list:
        lines.append(
            f"- [{item['anomaly']}] Field: {item['field']} | Page {item['page']} | "
            f"Snippet: \"{item['snippet']}\" -> {item['detail']}"
        )
    return lines