from collections import defaultdict
from datetime import date
from typing import Any


def _parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def analyze_spending_patterns(
    items: list[dict[str, Any]],
    historical_bills: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Analyze vendor-wise totals, subscription/recurring escalation, overlapping
    categories, and billing-date intervals across current batch items and prior bills.
    """
    history = historical_bills or []
    records: list[dict[str, Any]] = []

    for h in history:
        amt = float(h.get("amount") or 0.0)
        if amt <= 0:
            continue
        records.append(
            {
                "vendor": (h.get("vendor") or "Unknown").strip(),
                "amount": amt,
                "currency": (h.get("currency") or "").strip().upper(),
                "category": (h.get("category") or "general").strip().lower(),
                "due_date": h.get("due_date") or "",
                "source": "history",
            }
        )

    for item in items:
        bill = item.get("bill") or {}
        amt = float(bill.get("amount") or 0.0)
        if amt <= 0:
            continue
        records.append(
            {
                "vendor": (bill.get("vendor") or "Unknown").strip(),
                "amount": amt,
                "currency": (bill.get("currency") or "").strip().upper(),
                "category": (bill.get("category") or "general").strip().lower(),
                "due_date": bill.get("due_date") or "",
                "source": item.get("output_stem") or item.get("file") or "batch",
            }
        )

    by_vendor: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_category_vendors: dict[str, set[str]] = defaultdict(set)
    vendor_totals: dict[str, float] = defaultdict(float)

    for r in records:
        v_key = r["vendor"].lower()
        by_vendor[v_key].append(r)
        vendor_totals[r["vendor"]] = round(vendor_totals[r["vendor"]] + r["amount"], 2)
        if r["category"] and r["category"] != "general":
            by_category_vendors[r["category"]].add(r["vendor"])

    overlapping_categories: list[dict[str, Any]] = []
    for cat, vendors in sorted(by_category_vendors.items()):
        if len(vendors) >= 2 and cat in {"subscription", "streaming", "cloud", "internet", "saas"}:
            overlapping_categories.append(
                {
                    "category": cat,
                    "vendors": sorted(vendors),
                    "note": f"Multiple active vendors ({len(vendors)}) under '{cat}': {', '.join(sorted(vendors))}.",
                }
            )

    recurring_escalations: list[dict[str, Any]] = []
    unusual_intervals: list[dict[str, Any]] = []

    for v_key, rows in by_vendor.items():
        if len(rows) < 2:
            continue
        vendor_name = rows[0]["vendor"]
        amounts = [r["amount"] for r in rows]
        first_amt, last_amt = amounts[0], amounts[-1]
        if first_amt > 0 and last_amt > first_amt * 1.15:
            pct = round(((last_amt - first_amt) / first_amt) * 100.0, 1)
            recurring_escalations.append(
                {
                    "vendor": vendor_name,
                    "initial_amount": first_amt,
                    "latest_amount": last_amt,
                    "increase_pct": pct,
                    "note": f"{vendor_name} rose +{pct}% ({first_amt} -> {last_amt}) across {len(rows)} records.",
                }
            )

        parsed_dates = sorted(
            d for d in (_parse_iso_date(r.get("due_date")) for r in rows) if d is not None
        )
        if len(parsed_dates) >= 2:
            gaps = [(parsed_dates[i] - parsed_dates[i - 1]).days for i in range(1, len(parsed_dates))]
            if gaps and (min(gaps) < 15 or max(gaps) > 65):
                unusual_intervals.append(
                    {
                        "vendor": vendor_name,
                        "interval_days": gaps,
                        "note": f"{vendor_name} shows irregular billing intervals ({gaps} days between due dates).",
                    }
                )

    return {
        "total_records_analyzed": len(records),
        "vendor_totals": dict(vendor_totals),
        "recurring_escalations": recurring_escalations,
        "overlapping_subscriptions": overlapping_categories,
        "unusual_billing_intervals": unusual_intervals,
    }