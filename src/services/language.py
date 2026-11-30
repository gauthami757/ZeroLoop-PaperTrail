from typing import Any

SUPPORTED_LANGUAGES = {"en", "ml", "hi", "es"}

_HEADERS = {
    "en": "Multilingual Summary (EN)",
    "ml": "ബഹുഭാഷാ സംഗ്രഹം (ML - Malayalam)",
    "hi": "बहुभाषी सारांश (HI - Hindi)",
    "es": "Resumen Multilingüe (ES - Spanish)",
}


def normalize_language(lang: str | None) -> str:
    code = (lang or "en").strip().lower()
    return code if code in SUPPORTED_LANGUAGES else "en"


def build_multilingual_explanation(
    bill: dict[str, Any],
    analysis: dict[str, Any],
    target_lang: str = "ml",
) -> dict[str, Any]:
    """
    Generate a structured explanation in the target language while preserving
    exact figures, currencies, invoice numbers, and dates from the bill.
    """
    lang = normalize_language(target_lang)
    vendor = bill.get("vendor") or "Unknown Vendor"
    inv_no = bill.get("invoice_no") or "N/A"
    amount = bill.get("amount")
    currency = bill.get("currency") or ""
    due_date = bill.get("due_date") or "N/A"
    anomalies = list(dict.fromkeys(analysis.get("anomalies") or []))
    flags_text = ", ".join(anomalies) if anomalies else "NONE"

    if lang == "ml":
        summary = (
            f"വെണ്ടർ: {vendor} | ഇൻവോയ്സ്: {inv_no} | തുക: {amount} {currency} | "
            f"അവസാന തീയതി: {due_date} | ഫ്ലാഗുകൾ: {flags_text}."
        ).strip()
        approval_note = "മാനവ അനുമതി (Human Approval) ഇല്ലാതെ പേയ്‌മെന്റ്/അയയ്ക്കൽ നടക്കില്ല."
    elif lang == "hi":
        summary = (
            f"विक्रेता: {vendor} | चालान: {inv_no} | राशि: {amount} {currency} | "
            f"नियत तिथि: {due_date} | फ्लैग: {flags_text}."
        ).strip()
        approval_note = "मानव स्वीकृति (Human Approval) के बिना कोई कार्रवाई नहीं की जाएगी।"
    elif lang == "es":
        summary = (
            f"Proveedor: {vendor} | Factura: {inv_no} | Importe: {amount} {currency} | "
            f"Vencimiento: {due_date} | Alertas: {flags_text}."
        ).strip()
        approval_note = "Requiere aprobación humana antes de cualquier envío o pago."
    else:
        summary = (
            f"Vendor: {vendor} | Invoice: {inv_no} | Amount: {amount} {currency} | "
            f"Due Date: {due_date} | Flags: {flags_text}."
        ).strip()
        approval_note = "Requires human approval before any outbound action."

    return {
        "language": lang,
        "header": _HEADERS[lang],
        "explanation": summary,
        "approval_note": approval_note,
        "preserved_values": {
            "vendor": vendor,
            "invoice_no": inv_no,
            "amount": amount,
            "currency": currency,
            "due_date": due_date,
        },
    }