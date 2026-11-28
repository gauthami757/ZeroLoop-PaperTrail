import html
import json
import sqlite3
import tempfile
import urllib.parse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from src.agent import run_agent
from src.audit import get_audit_events, verify_audit_chain
from src.safety import KILL_SWITCH_FILE
from src.storage import DB_PATH, init_db, update_bill_decision

HOST = "127.0.0.1"
PORT = 8000


def _list_all_bills(db_path: Path = DB_PATH) -> list[dict]:
    init_db(db_path)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM bills ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]


def _list_drafts() -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for folder in [Path("outbox"), Path("outbox/trap_pack_demo")]:
        if folder.exists():
            for p in sorted(folder.glob("*.txt")):
                items.append((str(p), p.read_text(encoding="utf-8", errors="replace")))
    return items


def _render_page(banner: str = "") -> str:
    kill_active = KILL_SWITCH_FILE.exists()
    bills = _list_all_bills()
    drafts = _list_drafts()
    chain_valid, chain_count = verify_audit_chain(DB_PATH)
    recent_audit = list(reversed(get_audit_events(DB_PATH)[-12:]))

    banner_html = (
        f'<div class="banner">{html.escape(banner)}</div>' if banner else ""
    )

    rows_html = []
    for b in bills:
        anomalies = ", ".join(json.loads(b.get("anomalies_json") or "[]")) or "None"
        pay_ref = (b.get("payment_ref") or "").strip()
        pay_line = f"<br><small class=\"muted\">Pay Ref: {html.escape(pay_ref)}</small>" if pay_ref else ""
        status = b["status"]
        badge_cls = (
            "badge-flagged"
            if "FLAGGED" in status or status == "REJECTED"
            else "badge-approved"
            if status == "APPROVED"
            else "badge-pending"
        )
        actions_html = ""
        if status in {"FLAGGED_FOR_REVIEW", "READY_FOR_APPROVAL"}:
            actions_html = f"""
            <form method="post" action="/decision" style="display:inline;">
              <input type="hidden" name="bill_id" value="{b['id']}">
              <button name="decision" value="APPROVED" class="btn-approve">Approve</button>
              <button name="decision" value="REJECTED" class="btn-reject">Reject</button>
            </form>
            """
        else:
            actions_html = '<span class="muted">Finalized</span>'

        rows_html.append(
            f"""
            <tr>
              <td>#{b['id']}</td>
              <td><strong>{html.escape(b['vendor'])}</strong><br><small>{html.escape(b.get('invoice_no') or 'N/A')}</small>{pay_line}</td>
              <td>{b['amount']:.2f} {html.escape(b['currency'])}</td>
              <td>{html.escape(b.get('due_date') or 'N/A')}</td>
              <td>{html.escape(anomalies)}</td>
              <td><span class="badge {badge_cls}">{html.escape(status)}</span></td>
              <td>{actions_html}</td>
            </tr>
            """
        )

    table_body = (
        "\n".join(rows_html)
        if rows_html
        else '<tr><td colspan="7" class="muted">No bills logged yet. Click Run Agent above.</td></tr>'
    )

    drafts_html = []
    for path_str, content in drafts:
        drafts_html.append(
            f"""
            <details class="draft-card">
              <summary>{html.escape(path_str)}</summary>
              <pre>{html.escape(content)}</pre>
            </details>
            """
        )

    audit_rows = []
    for ev in recent_audit:
        bill_label = f"#{ev['bill_id']}" if ev.get("bill_id") is not None else "-"
        audit_rows.append(
            f"""
            <tr>
              <td>{ev['seq']}</td>
              <td><strong>{html.escape(ev['event_type'])}</strong></td>
              <td>{html.escape(bill_label)}</td>
              <td><code>{html.escape((ev.get('entry_hash') or '')[:14])}...</code></td>
              <td><small class="muted">{html.escape(ev.get('created_at') or '')}</small></td>
            </tr>
            """
        )

    audit_body = (
        "\n".join(audit_rows)
        if audit_rows
        else '<tr><td colspan="5" class="muted">No audit events recorded yet.</td></tr>'
    )

    chain_badge = (
        f'<span class="badge badge-approved">VERIFIED ({chain_count} events)</span>'
        if chain_valid
        else f'<span class="badge badge-flagged">CHAIN BROKEN ({chain_count} events)</span>'
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>PaperTrail — Autonomous Bill &amp; Contract Governance</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }}
    .container {{ max-width: 1080px; margin: 0 auto; }}
    h1 {{ margin: 0 0 4px; font-size: 1.75rem; }}
    .subtitle {{ color: #94a3b8; margin-bottom: 20px; }}
    .banner {{ background: #1e293b; border-left: 4px solid #38bdf8; padding: 12px 16px; border-radius: 6px; margin-bottom: 18px; }}
    .controls {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 22px; }}
    button {{ cursor: pointer; border: none; border-radius: 6px; padding: 9px 14px; font-weight: 600; font-size: 0.9rem; }}
    .btn-primary {{ background: #38bdf8; color: #0f172a; }}
    .btn-live {{ background: #a855f7; color: #fff; }}
    .btn-trap {{ background: #f59e0b; color: #0f172a; }}
    .btn-kill-on {{ background: #ef4444; color: #fff; }}
    .btn-kill-off {{ background: #22c55e; color: #0f172a; }}
    .btn-approve {{ background: #22c55e; color: #0f172a; padding: 5px 10px; font-size: 0.8rem; }}
    .btn-reject {{ background: #ef4444; color: #fff; padding: 5px 10px; font-size: 0.8rem; margin-left: 4px; }}
    .card {{ background: #1e293b; border-radius: 10px; padding: 18px; margin-bottom: 22px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 10px 8px; border-bottom: 1px solid #334155; }}
    th {{ color: #94a3b8; font-weight: 600; }}
    .badge {{ padding: 3px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }}
    .badge-flagged {{ background: rgba(239,68,68,0.2); color: #fca5a5; }}
    .badge-pending {{ background: rgba(245,158,11,0.2); color: #fcd34d; }}
    .badge-approved {{ background: rgba(34,197,94,0.2); color: #86efac; }}
    .muted {{ color: #94a3b8; }}
    textarea, input[type=text] {{ width: 100%; box-sizing: border-box; background: #0f172a; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: 8px; margin-top: 6px; margin-bottom: 10px; font-family: inherit; }}
    .draft-card {{ background: #0f172a; border: 1px solid #334155; border-radius: 6px; padding: 10px; margin-bottom: 8px; }}
    summary {{ cursor: pointer; font-weight: 600; color: #38bdf8; }}
    pre {{ white-space: pre-wrap; font-size: 0.85rem; color: #cbd5e1; margin-top: 8px; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>PaperTrail <span style="color:#38bdf8;">(ZeroLoop)</span></h1>
    <div class="subtitle">Autonomous Bill, Renewal &amp; Contract Governance &bull; Human-in-the-Loop Control Plane</div>
    {banner_html}

    <div class="controls">
      <form method="post" action="/run">
        <input type="hidden" name="mode" value="mock">
        <button class="btn-primary" type="submit">Run Agent (Mock)</button>
      </form>
      <form method="post" action="/run">
        <input type="hidden" name="mode" value="live">
        <button class="btn-live" type="submit">Run Agent (Live Gemini)</button>
      </form>
      <form method="post" action="/run">
        <input type="hidden" name="mode" value="trap">
        <button class="btn-trap" type="submit">Run Adversarial Trap Pack</button>
      </form>
      <form method="post" action="/kill-switch">
        <button class="{'btn-kill-off' if kill_active else 'btn-kill-on'}" type="submit">
          {'Disable Kill Switch (Currently ARMED)' if kill_active else 'Arm Emergency Kill Switch'}
        </button>
      </form>
    </div>

    <div class="card">
      <h2 style="margin-top:0;">Human Approval Queue (SQLite Memory)</h2>
      <table>
        <thead>
          <tr>
            <th>ID</th><th>Vendor / Ref</th><th>Amount</th><th>Due Date</th><th>Flags</th><th>Status</th><th>Human Action</th>
          </tr>
        </thead>
        <tbody>
          {table_body}
        </tbody>
      </table>
    </div>

    <div class="card">
      <h2 style="margin-top:0;">Ingest New Bill / Notice into Inbox</h2>
      <form method="post" action="/ingest">
        <label>Filename (e.g., <code>internet_dec.txt</code>)</label>
        <input type="text" name="filename" value="notice_new.txt" required>
        <label>Document Content (supports any language + untrusted text sanitization)</label>
        <textarea name="content" rows="5" required>Vendor: CloudStream Pro
Invoice No: CSP-2026-12
Amount: 1499 INR
Due Date: 2026-12-03
Category: subscription</textarea>
        <button class="btn-primary" type="submit">Save to Inbox &amp; Run Agent</button>
      </form>
    </div>

    <div class="card">
      <h2 style="margin-top:0;">Generated Outbox Action Packages (<code>PENDING_HUMAN_APPROVAL</code>)</h2>
      {''.join(drafts_html) if drafts_html else '<p class="muted">No drafts generated yet.</p>'}
    </div>

    <div class="card">
      <h2 style="margin-top:0;">Append-Only Audit Trail &nbsp; {chain_badge}</h2>
      <table>
        <thead>
          <tr>
            <th>#</th><th>Event Type</th><th>Bill</th><th>Hash Chain</th><th>Timestamp</th>
          </tr>
        </thead>
        <tbody>
          {audit_body}
        </tbody>
      </table>
    </div>
  </div>
</body>
</html>"""


class PaperTrailHandler(BaseHTTPRequestHandler):
    def _send_html(self, content: str) -> None:
        encoded = content.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _read_form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        parsed = urllib.parse.parse_qs(raw)
        return {k: v[0] for k, v in parsed.items()}

    def do_GET(self) -> None:
        self._send_html(_render_page())

    def do_POST(self) -> None:
        form = self._read_form()
        banner = ""
        try:
            if self.path == "/run":
                mode = form.get("mode", "mock")
                if mode == "trap":
                    with tempfile.TemporaryDirectory() as tmp:
                        summary = run_agent(
                            live=False,
                            inbox_dir=Path("trap_pack_samples"),
                            outbox_dir=Path("outbox/trap_pack_demo"),
                            db_path=Path(tmp) / "trap.db",
                        )
                    banner = f"Trap Pack completed: {summary['processed']} processed, {summary['flagged']} flagged."
                else:
                    summary = run_agent(live=(mode == "live"))
                    banner = (
                        f"Run {summary['run_id']} ({mode.upper()}) finished: "
                        f"{summary['processed']} processed, {summary['skipped_already_processed']} skipped, {summary['flagged']} flagged."
                    )
            elif self.path == "/kill-switch":
                if KILL_SWITCH_FILE.exists():
                    KILL_SWITCH_FILE.unlink()
                    banner = "Emergency Kill Switch DISABLED. Agent runs permitted."
                else:
                    KILL_SWITCH_FILE.write_text("STOP", encoding="utf-8")
                    banner = "Emergency Kill Switch ARMED. All agent runs are now halted."
            elif self.path == "/decision":
                bill_id = int(form["bill_id"])
                decision = form["decision"]
                update_bill_decision(bill_id, decision)
                banner = f"Updated Bill #{bill_id} to {decision}."
            elif self.path == "/ingest":
                safe_name = Path(form.get("filename", "notice_new.txt")).name
                if not safe_name.endswith((".txt", ".json")):
                    safe_name += ".txt"
                inbox = Path("inbox")
                inbox.mkdir(exist_ok=True)
                (inbox / safe_name).write_text(form.get("content", ""), encoding="utf-8")
                summary = run_agent(live=False)
                banner = f"Saved {safe_name} to inbox and processed ({summary['flagged']} flagged)."
        except Exception as exc:
            banner = f"Stopped / Alert: {exc}"

        self._send_html(_render_page(banner))

    def log_message(self, format: str, *args) -> None:
        return


def main() -> None:
    init_db()
    server = HTTPServer((HOST, PORT), PaperTrailHandler)
    print(f"[PAPERTRAIL WEB] Dashboard live at http://{HOST}:{PORT} (Press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[PAPERTRAIL WEB] Server stopped.")


if __name__ == "__main__":
    main()