import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def _default_cases_path(db_path: Path) -> Path:
    return db_path.parent / "papertrail_cases.json"


def load_cases(cases_path: Path) -> dict[str, Any]:
    if not cases_path.exists():
        return {"next_num": 1, "cases": {}}
    try:
        data = json.loads(cases_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("cases"), dict):
            data.setdefault("next_num", len(data["cases"]) + 1)
            return data
    except (json.JSONDecodeError, OSError):
        pass
    return {"next_num": 1, "cases": {}}


def save_cases(store: dict[str, Any], cases_path: Path) -> None:
    cases_path.parent.mkdir(parents=True, exist_ok=True)
    cases_path.write_text(json.dumps(store, indent=2), encoding="utf-8")


def sync_case_for_item(
    *,
    vendor: str,
    invoice_no: str,
    amount: float,
    currency: str,
    anomalies: list[str],
    recommended_action: str,
    run_id: str,
    db_path: Path,
    cases_path: Path | None = None,
) -> dict[str, Any]:
    """
    Create or update a persistent case record (e.g., PT-0001) across runs for
    flagged items or open disputes/renewals requiring human action.
    """
    target_path = cases_path or _default_cases_path(db_path)
    store = load_cases(target_path)
    cases: dict[str, dict[str, Any]] = store["cases"]

    norm_vendor = (vendor or "unknown").strip().lower()
    norm_inv = (invoice_no or "").strip().upper()
    lookup_key = f"{norm_vendor}::{norm_inv}" if norm_inv else f"{norm_vendor}::{round(float(amount or 0.0), 2)}"

    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    follow_up_date = (now_dt + timedelta(days=3)).date().isoformat()

    matched_case: dict[str, Any] | None = None
    for existing in cases.values():
        if existing.get("lookup_key") == lookup_key and existing.get("status") != "RESOLVED":
            matched_case = existing
            break

    status = "AWAITING_HUMAN_ACTION" if anomalies else "MONITORING"

    if matched_case is None:
        num = int(store.get("next_num", 1))
        case_id = f"PT-{num:04d}"
        store["next_num"] = num + 1
        matched_case = {
            "case_id": case_id,
            "lookup_key": lookup_key,
            "vendor": vendor or "Unknown",
            "invoice_no": norm_inv or "N/A",
            "amount": float(amount or 0.0),
            "currency": (currency or "").strip().upper(),
            "status": status,
            "recommended_action": recommended_action,
            "anomalies": list(dict.fromkeys(anomalies)),
            "follow_up_on": follow_up_date,
            "created_at": now_iso,
            "updated_at": now_iso,
            "history": [
                {
                    "run_id": run_id,
                    "at": now_iso,
                    "event": "CASE_OPENED",
                    "anomalies": list(dict.fromkeys(anomalies)),
                }
            ],
        }
        cases[case_id] = matched_case
    else:
        matched_case["amount"] = float(amount or matched_case.get("amount") or 0.0)
        matched_case["status"] = status
        matched_case["recommended_action"] = recommended_action
        matched_case["anomalies"] = list(
            dict.fromkeys((matched_case.get("anomalies") or []) + list(anomalies))
        )
        matched_case["follow_up_on"] = follow_up_date
        matched_case["updated_at"] = now_iso
        matched_case.setdefault("history", []).append(
            {
                "run_id": run_id,
                "at": now_iso,
                "event": "CASE_UPDATED_IN_RUN",
                "anomalies": list(dict.fromkeys(anomalies)),
            }
        )

    save_cases(store, target_path)
    return matched_case