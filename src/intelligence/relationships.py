import re
from typing import Any


def _norm_vendor(val: str | None) -> str:
    return re.sub(r"\s+", " ", (val or "").strip().lower())


def _extract_invoice_tokens(text: str) -> set[str]:
    if not text:
        return set()
    matches = re.findall(r"\b[A-Z]{1,6}[-_]\d[\w-]{1,20}\b", text.upper())
    return {m.strip() for m in matches}


def _classify_doc_role(doc: dict[str, Any]) -> str:
    raw = (doc.get("raw_text") or "").lower()
    cat = (doc.get("category") or "").lower()
    stem = (doc.get("output_stem") or doc.get("file") or "").lower()
    blob = f"{stem} {cat} {raw}"

    if any(k in blob for k in ("receipt", "paid", "payment confirmation", "transaction id", "utr", "settled")):
        return "receipt"
    if any(k in blob for k in ("overdue", "past due", "late notice", "final demand", "delinquent")):
        return "overdue_notice"
    if any(k in blob for k in ("revised", "amended", "credit note", "adjustment", "corrected bill")):
        return "revised_invoice"
    if any(k in blob for k in ("contract", "agreement", "terms of service", "lock-in", "cancellation notice", "policy")):
        return "contract"
    if any(k in blob for k in ("renewal", "auto-renew", "subscription")):
        return "renewal_notice"
    return "invoice"


def _find_snippet(raw_text: str, needles: list[str]) -> str:
    if not raw_text:
        return ""
    for line in raw_text.splitlines():
        low = line.lower()
        for needle in needles:
            if needle and needle.lower() in low:
                return line.strip()[:160]
    first_line = next((ln.strip() for ln in raw_text.splitlines() if ln.strip()), "")
    return first_line[:160]


def find_document_relationships(
    items: list[dict[str, Any]],
    historical_bills: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    history = historical_bills or []
    relationships: list[dict[str, Any]] = []

    enriched: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        bill = item.get("bill") or {}
        raw = item.get("raw_text") or ""
        inv_no = (bill.get("invoice_no") or "").strip().upper()
        tokens = _extract_invoice_tokens(raw)
        if inv_no:
            tokens.add(inv_no)
        enriched.append(
            {
                "index": idx,
                "label": item.get("output_stem") or item.get("file") or f"doc_{idx + 1}",
                "file": item.get("file") or "",
                "vendor_norm": _norm_vendor(bill.get("vendor")),
                "vendor": bill.get("vendor") or "",
                "invoice_no": inv_no,
                "tokens": tokens,
                "amount": float(bill.get("amount") or 0.0),
                "currency": (bill.get("currency") or "").strip().upper(),
                "due_date": bill.get("due_date") or "",
                "category": (bill.get("category") or "").strip().lower(),
                "role": _classify_doc_role({**bill, "raw_text": raw, "file": item.get("file")}),
                "raw_text": raw,
            }
        )

    for i, a in enumerate(enriched):
        for j, b in enumerate(enriched):
            if i == j:
                continue

            same_vendor = bool(a["vendor_norm"] and a["vendor_norm"] == b["vendor_norm"])
            shared_refs = a["tokens"] & b["tokens"]
            same_amount = (
                a["amount"] > 0
                and b["amount"] > 0
                and abs(a["amount"] - b["amount"]) < 1e-6
                and a["currency"] == b["currency"]
            )
            amt_label = f"{a['amount']} {a['currency']}".strip()
            ref_label = ", ".join(sorted(shared_refs)) or amt_label

            if a["role"] == "receipt" and b["role"] in {"invoice", "revised_invoice", "overdue_notice"}:
                if (same_vendor and (shared_refs or same_amount)) or shared_refs:
                    reason = f"Receipt '{a['label']}' matches '{b['label']}' via {ref_label}."
                    relationships.append(
                        {
                            "source_doc": a["label"],
                            "target_doc": b["label"],
                            "relation_type": "PAYMENT_RECEIPT_FOR",
                            "confidence": "high" if shared_refs else "medium",
                            "reason": reason,
                            "evidence_snippet": _find_snippet(
                                a["raw_text"], list(shared_refs) + ["paid", "receipt", str(a["amount"])]
                            ),
                        }
                    )

            if a["role"] == "overdue_notice" and b["role"] in {"invoice", "revised_invoice", "receipt"}:
                if (same_vendor and (shared_refs or same_amount)) or shared_refs:
                    reason = (
                        f"Overdue notice '{a['label']}' references '{b['label']}' "
                        f"({ref_label}); verify if already settled."
                    )
                    relationships.append(
                        {
                            "source_doc": a["label"],
                            "target_doc": b["label"],
                            "relation_type": "OVERDUE_NOTICE_FOR",
                            "confidence": "high" if shared_refs else "medium",
                            "reason": reason,
                            "evidence_snippet": _find_snippet(
                                a["raw_text"], list(shared_refs) + ["overdue", "past due", "notice"]
                            ),
                        }
                    )

            if a["role"] == "revised_invoice" and b["role"] == "invoice":
                if (same_vendor and (shared_refs or (a["category"] and a["category"] == b["category"]))) or shared_refs:
                    delta = round(a["amount"] - b["amount"], 2)
                    reason = (
                        f"Revised bill '{a['label']}' ({a['amount']} {a['currency']}) relates to '{b['label']}' "
                        f"({b['amount']} {b['currency']}); net difference: {delta:+.2f} {a['currency']}."
                    )
                    relationships.append(
                        {
                            "source_doc": a["label"],
                            "target_doc": b["label"],
                            "relation_type": "REVISED_INVOICE_OF",
                            "confidence": "high" if shared_refs else "medium",
                            "reason": reason,
                            "evidence_snippet": _find_snippet(
                                a["raw_text"], list(shared_refs) + ["revised", "amended", "adjustment"]
                            ),
                        }
                    )

            if a["role"] in {"contract", "renewal_notice"} and b["role"] in {"invoice", "revised_invoice", "overdue_notice"}:
                if same_vendor or (a["category"] and a["category"] == b["category"]):
                    reason = (
                        f"Agreement/renewal document '{a['label']}' applies to '{b['label']}' "
                        f"({b['vendor'] or b['category']})."
                    )
                    relationships.append(
                        {
                            "source_doc": a["label"],
                            "target_doc": b["label"],
                            "relation_type": "GOVERNED_BY_CONTRACT",
                            "confidence": "high" if same_vendor else "low",
                            "reason": reason,
                            "evidence_snippet": _find_snippet(
                                a["raw_text"], ["renewal", "notice", "contract", "rate", "term", "cancel"]
                            ),
                        }
                    )

        for hist in history:
            h_vendor = _norm_vendor(hist.get("vendor"))
            h_inv = (hist.get("invoice_no") or "").strip().upper()
            h_amt = float(hist.get("amount") or 0.0)
            if h_vendor and h_vendor == a["vendor_norm"] and h_inv and h_inv in a["tokens"] and a["role"] in {"receipt", "overdue_notice", "revised_invoice"}:
                rel_type = {
                    "receipt": "PAYMENT_RECEIPT_FOR",
                    "overdue_notice": "OVERDUE_NOTICE_FOR",
                    "revised_invoice": "REVISED_INVOICE_OF",
                }[a["role"]]
                relationships.append(
                    {
                        "source_doc": a["label"],
                        "target_doc": f"db_bill_#{hist.get('id')}:{h_inv}",
                        "relation_type": rel_type,
                        "confidence": "high",
                        "reason": (
                            f"'{a['label']}' references historical bill #{hist.get('id')} ({h_inv}, "
                            f"{h_amt} {hist.get('currency')}, status: {hist.get('status')})."
                        ),
                        "evidence_snippet": _find_snippet(a["raw_text"], [h_inv, str(h_amt)]),
                    }
                )

    seen: set[tuple[str, str, str]] = set()
    unique_rels: list[dict[str, Any]] = []
    for rel in relationships:
        key = (rel["source_doc"], rel["target_doc"], rel["relation_type"])
        if key not in seen:
            seen.add(key)
            unique_rels.append(rel)

    return unique_rels