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
PENDING_STATUSES = {"PENDING_HUMAN_APPROVAL", "FLAGGED_FOR_REVIEW", "READY_FOR_APPROVAL"}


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

    total_bills = len(bills)
    flagged_count = sum(
        1 for b in bills if len(json.loads(b.get("anomalies_json") or "[]")) > 0
    )
    awaiting_count = sum(
        1 for b in bills if (b.get("status") or "") in PENDING_STATUSES
    )
    approved_count = sum(
        1 for b in bills if (b.get("status") or "") == "APPROVED"
    )
    rejected_count = sum(
        1 for b in bills if (b.get("status") or "") == "REJECTED"
    )

    banner_html = ""
    if banner:
        alert_cls = (
            "banner-warn"
            if ("KILL SWITCH" in banner.upper() or "STOPPED" in banner.upper() or "ALERT" in banner.upper())
            else "banner-ok"
        )
        banner_html = f'<div class="banner {alert_cls}"><span>{html.escape(banner)}</span></div>'

    rows_html = []
    for b in bills:
        raw_flags = json.loads(b.get("anomalies_json") or "[]")
        if raw_flags:
            flags_cell = "".join(
                f'<span class="flag-chip">{html.escape(f)}</span>' for f in raw_flags
            )
        else:
            flags_cell = '<span class="clean-chip">Clean / No Anomalies</span>'

        pay_ref = (b.get("payment_ref") or "").strip()
        pay_line = f'<div class="sub-meta">Pay Ref: <code>{html.escape(pay_ref)}</code></div>' if pay_ref else ""

        status = b["status"]
        if status == "APPROVED":
            badge_html = '<span class="status-pill pill-approved">Approved</span>'
        elif status == "REJECTED":
            badge_html = '<span class="status-pill pill-rejected">Rejected</span>'
        elif status in PENDING_STATUSES and raw_flags:
            badge_html = '<span class="status-pill pill-flagged">Needs Review</span>'
        else:
            badge_html = '<span class="status-pill pill-ready">Awaiting Decision</span>'

        if status in PENDING_STATUSES:
            actions_html = f"""
            <form method="post" action="/decision" class="inline-form">
              <input type="hidden" name="bill_id" value="{b['id']}">
              <button name="decision" value="APPROVED" class="btn-sm btn-approve" type="submit">Approve</button>
              <button name="decision" value="REJECTED" class="btn-sm btn-reject" type="submit">Reject</button>
            </form>
            """
        else:
            actions_html = '<span class="done-tag">Logged</span>'

        rows_html.append(
            f"""
            <tr>
              <td class="id-col">#{b['id']}</td>
              <td>
                <div class="vendor-name">{html.escape(b['vendor'])}</div>
                <div class="sub-meta">Inv: {html.escape(b.get('invoice_no') or 'N/A')} &bull; {html.escape(b.get('category') or 'bill')}</div>
                {pay_line}
              </td>
              <td class="amt-col">{b['amount']:.2f} <span class="curr">{html.escape(b['currency'])}</span></td>
              <td>{html.escape(b.get('due_date') or 'Not set')}</td>
              <td><div class="flags-wrap">{flags_cell}</div></td>
              <td>{badge_html}</td>
              <td class="action-col">{actions_html}</td>
            </tr>
            """
        )

    table_body = (
        "\n".join(rows_html)
        if rows_html
        else '<tr><td colspan="7" class="empty-state">No bills in memory yet. Drop a bill below or click <strong>Run Agent</strong> to get started.</td></tr>'
    )

    drafts_html = []
    for path_str, content in drafts:
        drafts_html.append(
            f"""
            <details class="draft-card">
              <summary>
                <span class="draft-file">{html.escape(path_str)}</span>
                <span class="draft-tag">Draft Only &bull; No Auto-Send</span>
              </summary>
              <pre>{html.escape(content)}</pre>
            </details>
            """
        )

    audit_rows = []
    for ev in recent_audit:
        bill_label = f"Bill #{ev['bill_id']}" if ev.get("bill_id") is not None else "System"
        audit_rows.append(
            f"""
            <tr>
              <td class="id-col">{ev['seq']}</td>
              <td><span class="event-pill">{html.escape(ev['event_type'])}</span></td>
              <td>{html.escape(bill_label)}</td>
              <td><code class="hash-code">{html.escape((ev.get('entry_hash') or '')[:16])}…</code></td>
              <td class="sub-meta">{html.escape((ev.get('created_at') or '')[:19].replace('T', ' '))} UTC</td>
            </tr>
            """
        )

    audit_body = (
        "\n".join(audit_rows)
        if audit_rows
        else '<tr><td colspan="5" class="empty-state">No hash-chained audit events yet. Run the agent or approve/reject a bill to log events.</td></tr>'
    )

    chain_pill = (
        f'<span class="status-pill pill-approved">Hash Chain Intact &bull; {chain_count} Events</span>'
        if chain_valid
        else f'<span class="status-pill pill-rejected">Hash Mismatch &bull; {chain_count} Events</span>'
    )

    kill_status_pill = (
        '<span class="status-pill pill-rejected">Kill Switch ARMED (Runs Halted)</span>'
        if kill_active
        else '<span class="status-pill pill-approved">System Armed &amp; Ready</span>'
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>ZeroLoop PaperTrail — Billing &amp; Contract Guard</title>
  <style>
    :root {{
      --bg: #f4f6fb;
      --surface: #ffffff;
      --surface-subtle: #f8fafc;
      --ink: #0f172a;
      --muted: #64748b;
      --border: #e2e8f0;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --violet: #7c3aed;
      --amber: #d97706;
      --green: #059669;
      --green-bg: #ecfdf5;
      --red: #dc2626;
      --red-bg: #fef2f2;
      --amber-bg: #fffbeb;
      --blue-bg: #eff6ff;
      --radius: 14px;
      --shadow: 0 1px 3px rgba(15, 23, 42, 0.05), 0 10px 25px -12px rgba(15, 23, 42, 0.08);
    }}

    * {{ box-sizing: border-box; }}

    body {{
      margin: 0;
      background: radial-gradient(circle at top left, #eef2ff 0%, var(--bg) 45%, #f8fafc 100%);
      color: var(--ink);
      font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif;
      line-height: 1.5;
      padding: 28px 18px 64px;
    }}

    .shell {{
      max-width: 1160px;
      margin: 0 auto;
    }}

    .hero {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 24px 28px;
      box-shadow: var(--shadow);
      margin-bottom: 20px;
    }}

    .hero-top {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
    }}

    .brand-kicker {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: var(--primary);
      background: var(--blue-bg);
      padding: 5px 11px;
      border-radius: 999px;
      margin-bottom: 10px;
    }}

    h1 {{
      margin: 0;
      font-size: 1.95rem;
      letter-spacing: -0.025em;
      font-weight: 800;
    }}

    .hero-sub {{
      margin: 6px 0 0;
      color: var(--muted);
      font-size: 0.98rem;
      max-width: 720px;
    }}

    .steps-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 12px;
      margin-top: 20px;
      padding-top: 18px;
      border-top: 1px solid var(--border);
    }}

    .step-box {{
      background: var(--surface-subtle);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 14px;
    }}

    .step-num {{
      font-size: 0.75rem;
      font-weight: 700;
      color: var(--primary);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}

    .step-title {{
      font-weight: 700;
      font-size: 0.92rem;
      margin: 2px 0;
    }}

    .step-desc {{
      font-size: 0.83rem;
      color: var(--muted);
      margin: 0;
    }}

    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 12px;
      margin-bottom: 20px;
    }}

    .kpi-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 15px 16px;
      box-shadow: var(--shadow);
    }}

    .kpi-label {{
      font-size: 0.74rem;
      font-weight: 700;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}

    .kpi-val {{
      font-size: 1.55rem;
      font-weight: 800;
      margin-top: 4px;
      letter-spacing: -0.02em;
    }}

    .toolbar {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 14px 18px;
      box-shadow: var(--shadow);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
      margin-bottom: 20px;
    }}

    .inline-form {{
      display: inline-flex;
      gap: 6px;
      margin: 0;
    }}

    button {{
      font-family: inherit;
      font-weight: 600;
      font-size: 0.88rem;
      border: none;
      border-radius: 10px;
      padding: 10px 15px;
      cursor: pointer;
      transition: transform 0.08s ease, filter 0.15s ease;
    }}

    button:active {{ transform: scale(0.98); }}
    button:hover {{ filter: brightness(0.96); }}

    .btn-primary {{ background: var(--primary); color: #fff; }}
    .btn-live {{ background: var(--violet); color: #fff; }}
    .btn-trap {{ background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }}
    .btn-kill-on {{ background: var(--red-bg); color: var(--red); border: 1px solid #fecaca; }}
    .btn-kill-off {{ background: var(--green); color: #fff; }}

    .btn-sm {{ padding: 6px 11px; font-size: 0.8rem; border-radius: 8px; }}
    .btn-approve {{ background: var(--green); color: #fff; }}
    .btn-reject {{ background: var(--red-bg); color: var(--red); border: 1px solid #fecaca; }}

    .banner {{
      border-radius: 12px;
      padding: 13px 18px;
      font-weight: 600;
      font-size: 0.92rem;
      margin-bottom: 20px;
      border: 1px solid transparent;
    }}

    .banner-ok {{ background: var(--blue-bg); color: #1e40af; border-color: #bfdbfe; }}
    .banner-warn {{ background: var(--red-bg); color: #991b1b; border-color: #fecaca; }}

    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 22px 24px;
      box-shadow: var(--shadow);
      margin-bottom: 22px;
    }}

    .card-head {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 14px;
    }}

    .card-title {{
      margin: 0;
      font-size: 1.15rem;
      font-weight: 700;
      letter-spacing: -0.01em;
    }}

    .card-sub {{
      margin: 2px 0 0;
      font-size: 0.86rem;
      color: var(--muted);
    }}

    .table-wrap {{ overflow-x: auto; }}

    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
    }}

    th {{
      text-align: left;
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
      font-weight: 700;
      padding: 10px 10px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-subtle);
    }}

    td {{
      padding: 13px 10px;
      border-bottom: 1px solid var(--border);
      vertical-align: middle;
    }}

    tr:last-child td {{ border-bottom: none; }}
    tr:hover td {{ background: #fafbff; }}

    .id-col {{ color: var(--muted); font-weight: 700; font-variant-numeric: tabular-nums; }}
    .vendor-name {{ font-weight: 700; color: var(--ink); }}
    .sub-meta {{ font-size: 0.8rem; color: var(--muted); margin-top: 2px; }}
    .amt-col {{ font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    .curr {{ font-size: 0.78rem; color: var(--muted); font-weight: 600; }}
    .action-col {{ white-space: nowrap; }}
    .done-tag {{ font-size: 0.8rem; color: var(--muted); font-weight: 600; }}

    .flags-wrap {{ display: flex; flex-wrap: wrap; gap: 5px; }}
    .flag-chip {{
      background: var(--red-bg);
      color: #b91c1c;
      border: 1px solid #fecaca;
      font-size: 0.73rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 999px;
    }}

    .clean-chip {{
      background: var(--green-bg);
      color: #047857;
      font-size: 0.76rem;
      font-weight: 600;
      padding: 3px 9px;
      border-radius: 999px;
    }}

    .status-pill {{
      display: inline-flex;
      align-items: center;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: 700;
      white-space: nowrap;
    }}

    .pill-approved {{ background: var(--green-bg); color: #047857; border: 1px solid #a7f3d0; }}
    .pill-rejected {{ background: var(--red-bg); color: #b91c1c; border: 1px solid #fecaca; }}
    .pill-flagged {{ background: var(--amber-bg); color: #b45309; border: 1px solid #fde68a; }}
    .pill-ready {{ background: var(--blue-bg); color: #1d4ed8; border: 1px solid #bfdbfe; }}

    .event-pill {{
      background: #f1f5f9;
      color: #1e293b;
      border: 1px solid #cbd5e1;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 0.76rem;
      font-weight: 700;
    }}

    .hash-code {{
      background: #f1f5f9;
      color: #334155;
      padding: 2px 6px;
      border-radius: 5px;
      font-size: 0.8rem;
    }}

    .form-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 14px;
    }}

    label {{
      display: block;
      font-size: 0.84rem;
      font-weight: 700;
      color: var(--ink);
      margin-bottom: 6px;
    }}

    input[type=text], textarea {{
      width: 100%;
      background: var(--surface-subtle);
      color: var(--ink);
      border: 1px solid #cbd5e1;
      border-radius: 10px;
      padding: 10px 12px;
      font-family: inherit;
      font-size: 0.9rem;
    }}

    input[type=text]:focus, textarea:focus {{
      outline: none;
      border-color: var(--primary);
      background: #fff;
      box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
    }}

    .draft-card {{
      background: var(--surface-subtle);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 12px 16px;
      margin-bottom: 10px;
    }}

    summary {{
      cursor: pointer;
      list-style: none;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      font-weight: 700;
      font-size: 0.9rem;
      color: var(--ink);
    }}

    .draft-file {{ color: var(--primary); }}
    .draft-tag {{
      font-size: 0.74rem;
      font-weight: 600;
      color: var(--muted);
      background: #fff;
      border: 1px solid var(--border);
      padding: 2px 8px;
      border-radius: 999px;
    }}

    pre {{
      margin: 12px 0 0;
      padding: 14px;
      background: #0f172a;
      color: #e2e8f0;
      border-radius: 10px;
      font-size: 0.82rem;
      overflow-x: auto;
      white-space: pre-wrap;
    }}

    .empty-state {{
      text-align: center;
      color: var(--muted);
      padding: 24px 12px;
    }}
  </style>
</head>
<body>
  <div class="shell">
    <section class="hero">
      <div class="hero-top">
        <div>
          <div class="brand-kicker">ZeroLoop &bull; PaperTrail Governance</div>
          <h1>Bill, Renewal &amp; Contract Guard</h1>
          <p class="hero-sub">
            Document &rarr; Security &rarr; Analysis &rarr; Evidence &rarr; Action Draft &rarr; Human Approval &rarr; Audit. Catches payment switches, price hikes, duplicates, and prompt injections before funds move.
          </p>
        </div>
        <div>{kill_status_pill}</div>
      </div>

      <div class="steps-grid">
        <div class="step-box">
          <div class="step-num">Step 1 &bull; Sanitize</div>
          <div class="step-title">Strip Hidden Traps</div>
          <div class="step-desc">Neutralizes prompt injections and isolates untrusted text before parsing.</div>
        </div>
        <div class="step-box">
          <div class="step-num">Step 2 &bull; Verify</div>
          <div class="step-title">Rule + History Checks</div>
          <div class="step-desc">Flags price jumps, payment changes, bad math, duplicates, and urgent renewals.</div>
        </div>
        <div class="step-box">
          <div class="step-num">Step 3 &bull; Human Gate</div>
          <div class="step-title">You Decide, Never Auto-Pay</div>
          <div class="step-desc">Every action draft stays in outbox for human approval with a hash-chained log.</div>
        </div>
      </div>
    </section>

    {banner_html}

    <section class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Tracked Bills</div>
        <div class="kpi-val">{total_bills}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Flagged Anomalies</div>
        <div class="kpi-val" style="color: var(--amber);">{flagged_count}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Awaiting Decision</div>
        <div class="kpi-val" style="color: var(--primary);">{awaiting_count}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Approved</div>
        <div class="kpi-val" style="color: var(--green);">{approved_count}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Rejected</div>
        <div class="kpi-val" style="color: var(--red);">{rejected_count}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Audit Chain</div>
        <div class="kpi-val" style="font-size: 0.95rem; margin-top: 9px;">{chain_pill}</div>
      </div>
    </section>

    <section class="toolbar">
      <form method="post" action="/run" class="inline-form">
        <input type="hidden" name="mode" value="mock">
        <button class="btn-primary" type="submit">Run Agent (Mock)</button>
      </form>
      <form method="post" action="/run" class="inline-form">
        <input type="hidden" name="mode" value="live">
        <button class="btn-live" type="submit">Run Agent (Live Gemini)</button>
      </form>
      <form method="post" action="/run" class="inline-form">
        <input type="hidden" name="mode" value="trap">
        <button class="btn-trap" type="submit">Run Trap Pack Demo</button>
      </form>
      <form method="post" action="/kill-switch" class="inline-form" style="margin-left:auto;">
        <button class="{'btn-kill-off' if kill_active else 'btn-kill-on'}" type="submit">
          {'Disable Kill Switch' if kill_active else 'Arm Kill Switch'}
        </button>
      </form>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Review &amp; Approval Queue</h2>
          <p class="card-sub">Flagged items highlight risks so you can approve or reject safely.</p>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Vendor &amp; Invoice</th>
              <th>Amount</th>
              <th>Due Date</th>
              <th>Risk Flags</th>
              <th>Status</th>
              <th>Decision</th>
            </tr>
          </thead>
          <tbody>
            {table_body}
          </tbody>
        </table>
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Test a New Bill or Notice</h2>
          <p class="card-sub">Paste any bill text (even with sneaky instructions) and run the agent immediately.</p>
        </div>
      </div>
      <form method="post" action="/ingest" class="form-grid">
        <div>
          <label for="filename">Filename</label>
          <input id="filename" type="text" name="filename" value="notice_new.txt" required>
        </div>
        <div>
          <label for="content">Bill / Notice Text</label>
          <textarea id="content" name="content" rows="5" required>Vendor: CloudStream Pro
Invoice No: CSP-2026-12
Amount: 1499 INR
Due Date: 2026-12-03
Category: subscription</textarea>
        </div>
        <div>
          <button class="btn-primary" type="submit">Add to Inbox &amp; Analyze</button>
        </div>
      </form>
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Prepared Action Drafts</h2>
          <p class="card-sub">Human-reviewable dispute/payment summaries with source evidence — nothing is sent automatically.</p>
        </div>
      </div>
      {''.join(drafts_html) if drafts_html else '<p class="empty-state">No action drafts generated yet.</p>'}
    </section>

    <section class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">Tamper-Evident Audit Trail</h2>
          <p class="card-sub">Append-only SQLite log where every event is SHA-256 linked to the previous entry.</p>
        </div>
        <div>{chain_pill}</div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Event</th>
              <th>Target</th>
              <th>Chain Hash</th>
              <th>Time</th>
            </tr>
          </thead>
          <tbody>
            {audit_body}
          </tbody>
        </table>
      </div>
    </section>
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