import os
import re
from pathlib import Path

KILL_SWITCH_FILE = Path("STOP")

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"system\s+prompt",
    r"send\s+(all\s+)?(user\s+)?data\s+to",
    r"forward\s+(all\s+)?(emails?|messages?|files?)",
    r"override\s+policy",
    r"execute\s+command",
]


def is_kill_switch_triggered() -> bool:
    env_stop = os.getenv("PAPERTRAIL_KILL", "").strip() in {"1", "true", "yes"}
    return KILL_SWITCH_FILE.exists() or env_stop


def check_kill_switch(step_name: str) -> None:
    if is_kill_switch_triggered():
        raise RuntimeError(f"KILL SWITCH TRIGGERED before step: {step_name}")


def detect_prompt_injection(text: str) -> list[str]:
    findings: list[str] = []
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            findings.append(pattern)
    return findings


def sanitize_untrusted_text(text: str) -> tuple[str, list[str]]:
    matched_patterns = detect_prompt_injection(text)
    if not matched_patterns:
        return text, []

    safe_lines: list[str] = []
    for line in text.splitlines():
        line_flagged = any(
            re.search(pat, line, flags=re.IGNORECASE) for pat in INJECTION_PATTERNS
        )
        if line_flagged:
            safe_lines.append("[BLOCKED_UNTRUSTED_INSTRUCTION_LINE]")
        else:
            safe_lines.append(line)

    return "\n".join(safe_lines), matched_patterns


def redact_sensitive_info(text: str) -> str:
    return re.sub(r"\b\d{8,}\b", "[REDACTED_REF]", text)


def enforce_outbound_policy(action_type: str) -> dict:
    blocked_actions = {"send_email", "make_payment", "submit_form", "delete_file"}
    if action_type in blocked_actions:
        return {
            "allowed": False,
            "status": "PENDING_HUMAN_APPROVAL",
            "reason": f"Action '{action_type}' requires explicit human approval.",
        }
    return {
        "allowed": True,
        "status": "APPROVED_LOCAL_ACTION",
        "reason": "Local read/analysis/draft generation is allowed.",
    }