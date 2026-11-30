import os
from typing import Any

LANGUAGE_TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "header": "Summary (EN)",
        "vendor": "Vendor",
        "invoice": "Invoice",
        "amount": "Amount",
        "due": "Due Date",
        "flags": "Flags",
        "approval": "Requires human approval before any outbound action.",
    },
    "ml": {
        "header": "Summary (ML - Malayalam)",
        "vendor": "\u0d35\u0d46\u0d23\u0d4d\u0d1f\u0d7c",
        "invoice": "\u0d07\u0d7b\u0d35\u0d4b\u0d2f\u0d4d\u0d38\u0d4d",
        "amount": "\u0d24\u0d41\u0d15",
        "due": "\u0d05\u0d35\u0d38\u0d3e\u0d28 \u0d24\u0d40\u0d2f\u0d24\u0d3f",
        "flags": "\u0d2b\u0d4d\u0d32\u0d3e\u0d17\u0d41\u0d15\u0d7e",
        "approval": "Human approval required before any outbound action.",
    },
    "hi": {
        "header": "Summary (HI - Hindi)",
        "vendor": "\u0935\u093f\u0915\u094d\u0930\u0947\u0924\u093e",
        "invoice": "\u091a\u093e\u0932\u093e\u0928",
        "amount": "\u0930\u093e\u0936\u093f",
        "due": "\u0928\u093f\u092f\u0924 \u0924\u093f\u0925\u093f",
        "flags": "\u092b\u094d\u0932\u0948\u0917",
        "approval": "Human approval required before any outbound action.",
    },
    "ta": {
        "header": "Summary (TA - Tamil)",
        "vendor": "\u0bb5\u0bbf\u0bb1\u0bcd\u0baa\u0ba9\u0bc8\u0baf\u0bbe\u0bb3\u0bb0\u0bcd",
        "invoice": "\u0bb5\u0bbf\u0bb2\u0bc8\u0baa\u0bcd\u0baa\u0b9f\u0bcd\u0b9f\u0bbf\u0baf\u0bb2\u0bcd",
        "amount": "\u0ba4\u0bca\u0b95\u0bc8",
        "due": "\u0b95\u0b9f\u0bc8\u0b9a\u0bbf \u0ba4\u0bc7\u0ba4\u0bbf",
        "flags": "\u0b95\u0bc1\u0bb1\u0bbf\u0baf\u0bc0\u0b9f\u0bc1\u0b95\u0bb3\u0bcd",
        "approval": "Human approval required before any outbound action.",
    },
    "es": {
        "header": "Resumen (ES - Spanish)",
        "vendor": "Proveedor",
        "invoice": "Factura",
        "amount": "Importe",
        "due": "Vencimiento",
        "flags": "Alertas",
        "approval": "Requiere aprobacion humana antes de cualquier envio o pago.",
    },
    "fr": {
        "header": "Resume (FR - French)",
        "vendor": "Fournisseur",
        "invoice": "Facture",
        "amount": "Montant",
        "due": "Echeance",
        "flags": "Alertes",
        "approval": "Approbation humaine requise avant toute action sortante.",
    },
    "de": {
        "header": "Zusammenfassung (DE - German)",
        "vendor": "Anbieter",
        "invoice": "Rechnung",
        "amount": "Betrag",
        "due": "Falligkeitsdatum",
        "flags": "Hinweise",
        "approval": "Menschliche Freigabe vor jeder ausgehenden Aktion erforderlich.",
    },
}


def resolve_target_language(target_lang: str | None = None) -> str:
    raw = (target_lang or os.getenv("PAPERTRAIL_LANG") or "en").strip().lower()
    if not raw:
        return "en"
    return raw.split("-")[0].split("_")[0]


def build_multilingual_explanation(
    bill: dict[str, Any],
    analysis: dict[str, Any],
    target_lang: str | None = None,
) -> dict[str, Any]:
    """
    Generate a structured summary in any requested target language (via argument
    or PAPERTRAIL_LANG env var, defaulting to 'en') while preserving exact
    figures, currencies, invoice numbers, and dates.
    """
    lang = resolve_target_language(target_lang)
    tpl = LANGUAGE_TEMPLATES.get(
        lang,
        {
            "header": f"Summary ({lang.upper()})",
            "vendor": "Vendor",
            "invoice": "Invoice",
            "amount": "Amount",
            "due": "Due Date",
            "flags": "Flags",
            "approval": "Requires human approval before any outbound action.",
        },
    )

    vendor = bill.get("vendor") or "Unknown Vendor"
    inv_no = bill.get("invoice_no") or "N/A"
    amount = bill.get("amount")
    currency = bill.get("currency") or ""
    due_date = bill.get("due_date") or "N/A"
    anomalies = list(dict.fromkeys(analysis.get("anomalies") or []))
    flags_text = ", ".join(anomalies) if anomalies else "NONE"

    summary = (
        f"{tpl['vendor']}: {vendor} | {tpl['invoice']}: {inv_no} | "
        f"{tpl['amount']}: {amount} {currency} | {tpl['due']}: {due_date} | "
        f"{tpl['flags']}: {flags_text}."
    ).strip()

    return {
        "language": lang,
        "header": tpl["header"],
        "explanation": summary,
        "approval_note": tpl["approval"],
        "preserved_values": {
            "vendor": vendor,
            "invoice_no": inv_no,
            "amount": amount,
            "currency": currency,
            "due_date": due_date,
        },
    }