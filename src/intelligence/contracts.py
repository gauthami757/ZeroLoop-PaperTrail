import re
from typing import Any


def _extract_snippets(lines: list[str], keywords: tuple[str, ...], limit: int = 3) -> list[str]:
    hits: list[str] = []
    for line in lines:
        clean = line.strip()
        if not clean:
            continue
        low = clean.lower()
        if any(k in low for k in keywords):
            hits.append(clean[:180])
            if len(hits) >= limit:
                break
    return hits


def _extract_notice_days(text: str) -> list[int]:
    days_found: list[int] = []
    for match in re.finditer(
        r"\b(\d{1,3})\s*(?:-|\s)?day[s]?\s+(?:prior\s+|advance\s+|written\s+)?notice\b",
        text.lower(),
    ):
        days_found.append(int(match.group(1)))
    for match in re.finditer(
        r"\bnotice\s+(?:period\s+of\s+|at\s+least\s+)?(\d{1,3})\s*day[s]?\b",
        text.lower(),
    ):
        val = int(match.group(1))
        if val not in days_found:
            days_found.append(val)
    return days_found


def _extract_dates(text: str) -> list[str]:
    iso_dates = re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", text)
    month_dates = re.findall(
        r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
        r"\s+\d{1,2}(?:,\s*20\d{2})?\b",
        text,
        flags=re.IGNORECASE,
    )
    combined: list[str] = []
    for d in iso_dates + month_dates:
        clean = d.strip()
        if clean not in combined:
            combined.append(clean)
    return combined[:6]


def analyze_contract_terms(text: str, bill: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Extract renewal, cancellation notice, introductory pricing, end-date, and
    termination penalty signals from a contract, policy, or renewal notice.
    """
    raw = text or ""
    lines = raw.splitlines()
    low = raw.lower()
    bill_info = bill or {}

    auto_renewal = any(
        k in low for k in ("auto-renew", "auto renew", "automatically renew", "renews automatically", "renewal term")
    )
    notice_days = _extract_notice_days(raw)
    dates_found = _extract_dates(raw)

    intro_signals = _extract_snippets(
        lines,
        ("introductory", "promo", "promotional", "trial", "first 3 months", "first 6 months", "after 12 months", "rate increase", "price hike"),
    )
    penalty_signals = _extract_snippets(
        lines,
        ("penalty", "penalties", "early termination", "cancellation fee", "exit fee", "liquidated damages", "lock-in", "lock in"),
    )
    renewal_signals = _extract_snippets(
        lines,
        ("renew", "cancel", "cancellation", "notice", "term", "expire", "expiration", "end date"),
    )

    flags: list[str] = []
    if auto_renewal:
        flags.append("AUTO_RENEWAL_DETECTED")
    if intro_signals:
        flags.append("INTRO_OR_RATE_CHANGE_TERM")
    if penalty_signals:
        flags.append("TERMINATION_PENALTY_TERM")
    if notice_days and max(notice_days) >= 30:
        flags.append("ADVANCE_CANCELLATION_WINDOW")

    vendor = bill_info.get("vendor") or "Vendor"
    action_items: list[str] = []
    if notice_days:
        action_items.append(f"Set a cancellation/review reminder at least {max(notice_days)} day(s) before renewal/end date.")
    elif auto_renewal:
        action_items.append("Verify exact cancellation deadline before automatic renewal triggers.")
    if intro_signals:
        action_items.append("Check post-introductory rate vs. current billed amount before approving payment.")
    if penalty_signals:
        action_items.append("Review early-exit or lock-in penalty terms before cancelling or switching plans.")
    if not action_items:
        action_items.append(f"Confirm billing cycle, end date, and cancellation rules with {vendor}.")

    return {
        "auto_renewal": auto_renewal,
        "cancellation_notice_days": notice_days,
        "dates_mentioned": dates_found,
        "intro_or_rate_clauses": intro_signals,
        "penalty_clauses": penalty_signals,
        "key_clauses": renewal_signals,
        "flags": flags,
        "recommended_steps": action_items,
    }