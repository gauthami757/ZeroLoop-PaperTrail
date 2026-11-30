from datetime import date, datetime, timezone
from typing import Any


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def build_reminders(
    items: list[dict[str, Any]],
    cases_store: dict[str, Any] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """
    Build deduplicated, priority-ordered reminders from upcoming/overdue due dates,
    contract notice windows, and persistent case follow-up dates.
    """
    ref_day = today or datetime.now(timezone.utc).date()
    reminders: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()

    def add_reminder(
        *,
        kind: str,
        target: str,
        due_on: str,
        priority: str,
        message: str,
    ) -> None:
        key = (kind, target.lower(), due_on)
        if key in seen_keys:
            return
        seen_keys.add(key)
        reminders.append(
            {
                "kind": kind,
                "target": target,
                "due_on": due_on,
                "priority": priority,
                "message": message,
            }
        )

    for item in items:
        bill = item.get("bill") or {}
        vendor = (bill.get("vendor") or item.get("output_stem") or "Vendor").strip()
        inv_no = (bill.get("invoice_no") or "").strip()
        target_label = f"{vendor} ({inv_no})" if inv_no else vendor
        due_str = (bill.get("due_date") or "").strip()
        due_dt = _parse_date(due_str)

        if due_dt is not None:
            days_left = (due_dt - ref_day).days
            if days_left < 0:
                add_reminder(
                    kind="BILL_OVERDUE",
                    target=target_label,
                    due_on=due_dt.isoformat(),
                    priority="high",
                    message=f"{target_label} is overdue by {abs(days_left)} day(s) (due {due_dt.isoformat()}).",
                )
            elif days_left <= 7:
                add_reminder(
                    kind="BILL_DUE_SOON",
                    target=target_label,
                    due_on=due_dt.isoformat(),
                    priority="high" if days_left <= 3 else "medium",
                    message=f"{target_label} is due in {days_left} day(s) ({due_dt.isoformat()}).",
                )

        contracts = item.get("contract_terms") or {}
        notice_days_list = contracts.get("cancellation_notice_days") or []
        if notice_days_list:
            max_notice = max(int(d) for d in notice_days_list if int(d) > 0)
            target_date = due_dt
            for d_str in contracts.get("dates_mentioned") or []:
                parsed = _parse_date(d_str)
                if parsed is not None and (target_date is None or parsed < target_date):
                    target_date = parsed
            if target_date is not None:
                notice_deadline = target_date.fromordinal(target_date.toordinal() - max_notice)
                days_to_notice = (notice_deadline - ref_day).days
                prio = "high" if days_to_notice <= 7 else "medium"
                add_reminder(
                    kind="CANCELLATION_NOTICE_WINDOW",
                    target=vendor,
                    due_on=notice_deadline.isoformat(),
                    priority=prio,
                    message=(
                        f"Submit cancellation/review notice for {vendor} by {notice_deadline.isoformat()} "
                        f"({max_notice} days ahead of {target_date.isoformat()})."
                    ),
                )

    cases_dict = (cases_store or {}).get("cases") or {}
    for case_id, c in sorted(cases_dict.items()):
        if not isinstance(c, dict) or c.get("status") == "RESOLVED":
            continue
        follow_str = (c.get("follow_up_on") or "").strip()
        follow_dt = _parse_date(follow_str)
        if follow_dt is not None:
            days_until = (follow_dt - ref_day).days
            prio = "high" if days_until <= 0 else "medium"
            add_reminder(
                kind="CASE_FOLLOW_UP",
                target=case_id,
                due_on=follow_dt.isoformat(),
                priority=prio,
                message=f"Follow up on case {case_id} ({c.get('vendor') or 'Vendor'}) scheduled for {follow_dt.isoformat()}.",
            )

    priority_rank = {"high": 0, "medium": 1, "low": 2}
    reminders.sort(key=lambda r: (priority_rank.get(r["priority"], 3), r["due_on"], r["target"]))
    return reminders