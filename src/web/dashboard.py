import glob
import html
import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from src.agent import run_agent
from src.resolution.case_manager import _default_cases_path, load_cases

DB_PATH = Path("papertrail.db")
KILL_SWITCH_FILE = Path("STOP")


def _latest_trace() -> dict:
    files = sorted(glob.glob("traces/*.json"))
    if not files:
        return {}
    try:
        return json.loads(Path(files[-1]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _render_html(message: str = "") -> str:
    trace = _latest_trace()
    cases_data = load_cases(_default_cases_path(DB_PATH)).get("cases", {})
    killed = KILL_SWITCH_FILE.exists() or os.getenv("PAPERTRAIL_KILL_SWITCH", "").lower() in {"1", "true", "stop"}

    banner = f"<div class='banner'>{html.escape(message)}</div>" if message else ""
    kill_badge = (
        "<span class='badge danger'>KILL SWITCH: ARMED (STOP)</span>"
        if killed
        else "<span class='badge ok'>KILL SWITCH: DISARMED</span>"
    )

    rels = trace.get("relationships") or []
    rel_rows = "".join(
        f"<li><strong>{html.escape(str(r.get('relation_type')))}</strong>: "
        f"{html.escape(str(r.get('reason')))}</li>"
        for r in rels
    ) or "<li>No cross-document links in latest trace.</li>"

    rems = trace.get("reminders") or []
    rem_rows = "".join(
        f"<li>[{html.escape(str(r.get('priority')).upper())}] "
        f"<strong>{html.escape(str(r.get('due_on')))}</strong> — {html.escape(str(r.get('message')))}</li>"
        for r in rems
    ) or "<li>No active reminders.</li>"

    case_rows = "".join(
        f"<tr><td>{html.escape(cid)}</td><td>{html.escape(str(c.get('vendor')))}</td>"
        f"<td>{html.escape(str(c.get('status')))}</td>"
        f"<td>{html.escape(', '.join(c.get('anomalies') or ['NONE']))}</td>"
        f"<td>{html.escape(str(c.get('follow_up_on')))}</td></tr>"
        for cid, c in sorted(cases_data.items())
    ) or "<tr><td colspan='5'>No open cases yet.</td></tr>"

    draft_files = sorted(Path("outbox").glob("*_draft.txt")) if Path("outbox").exists() else []
    drafts_html = "".join(
        f"<details><summary>{html.escape(f.name)} (PENDING_HUMAN_APPROVAL)</summary>"
        f"<pre>{html.escape(f.read_text(encoding='utf-8'))}</pre></details>"
        for f in draft_files[-5:]
    ) or "<p>No drafts in outbox/.</p>"

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>ZeroLoop-PaperTrail Audit Console</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }}
  .wrap {{ max-width: 1080px; margin: 0 auto; }}
  header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }}
  h1 {{ margin: 0; font-size: 1.5rem; }}
  .badge {{ padding: 6px 12px; border-radius: 999px; font-size: 0.8rem; font-weight: 700; }}
  .ok {{ background: #065f46; color: #a7f3d0; }}
  .danger {{ background: #991b1b; color: #fecaca; }}
  .banner {{ background: #1e3a8a; border: 1px solid #3b82f6; padding: 10px 14px; border-radius: 8px; margin-bottom: 16px; }}
  .controls {{ display: flex; gap: 12px; flex-wrap: wrap; background: #1e293b; padding: 16px; border-radius: 10px; margin-bottom: 20px; align-items: center; }}
  button, select, input {{ padding: 8px 12px; border-radius: 6px; border: 1px solid #334155; background: #0f172a; color: #f8fafc; }}
  button.primary {{ background: #2563eb; border-color: #2563eb; cursor: pointer; font-weight: 600; }}
  button.warn {{ background: #b91c1c; border-color: #b91c1c; cursor: pointer; font-weight: 600; }}
  .grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 16px; }}
  .card {{ background: #1e293b; padding: 16px; border-radius: 10px; border: 1px solid #334155; }}
  h2 {{ margin-top: 0; font-size: 1.05rem; color: #93c5fd; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.9rem; }}
  th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid #334155; }}
  pre {{ background: #0f172a; padding: 12px; border-radius: 6px; overflow-x: auto; font-size: 0.82rem; }}
  details {{ margin-bottom: 8px; }}
  summary {{ cursor: pointer; font-weight: 600; color: #fbbf24; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>ZeroLoop-PaperTrail — Local Audit Console</h1>
      <small>Human-in-the-loop personal financial auditor (zero autonomous payouts)</small>
    </div>
    {kill_badge}
  </header>
  {banner}
  <div class="controls">
    <form method="post" action="/run" style="display:flex; gap:8px; align-items:center;">
      <label for="lang">Summary Language:</label>
      <input id="lang" name="lang" value="en" size="6" placeholder="en/ml/hi/es"/>
      <button class="primary" type="submit">Run Inbox Audit</button>
    </form>
    <form method="post" action="/toggle-kill">
      <button class="warn" type="submit">{"Disarm Kill Switch" if killed else "Arm STOP Kill Switch"}</button>
    </form>
  </div>
  <div class="grid">
    <div class="card">
      <h2>Latest Run Summary</h2>
      <p><strong>Run ID:</strong> {html.escape(str(trace.get('run_id', 'None')))}</p>
      <p><strong>Processed:</strong> {trace.get('processed_count', 0)} | <strong>Flagged:</strong> {trace.get('flagged_count', 0)} | <strong>Skipped Dupes:</strong> {trace.get('skipped_duplicates', 0)}</p>
      <p><strong>Vendor Totals:</strong> {html.escape(json.dumps((trace.get('spending_report') or {}).get('vendor_totals', {})))}</p>
    </div>
    <div class="card">
      <h2>Cross-Document Relationships</h2>
      <ul>{rel_rows}</ul>
    </div>
  </div>
  <div class="grid">
    <div class="card">
      <h2>Persistent Cases (PT-XXXX)</h2>
      <table>
        <thead><tr><th>Case</th><th>Vendor</th><th>Status</th><th>Anomalies</th><th>Follow-Up</th></tr></thead>
        <tbody>{case_rows}</tbody>
      </table>
    </div>
    <div class="card">
      <h2>Prioritized Reminders</h2>
      <ul>{rem_rows}</ul>
    </div>
  </div>
  <div class="card">
    <h2>Outbox Action Drafts (Gated — Human Approval Required)</h2>
    {drafts_html}
  </div>
</div>
</body>
</html>"""


class DashboardHandler(BaseHTTPRequestHandler):
    def _send_html(self, body: str, status: int = 200) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        try:
            self._send_html(_render_html(), 200)
        except Exception:
            err = traceback.format_exc()
            print(err)
            self._send_html(f"<pre>{html.escape(err)}</pre>", 500)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            params = parse_qs(raw)

            if self.path == "/run":
                lang = (params.get("lang") or ["en"])[0].strip() or "en"
                os.environ["PAPERTRAIL_LANG"] = lang
                run_agent(db_path=DB_PATH)
                latest = _latest_trace()
                msg = (
                    f"Run {latest.get('run_id', 'completed')} finished (lang={lang}): "
                    f"processed={latest.get('processed_count', 0)}, flagged={latest.get('flagged_count', 0)}, "
                    f"killed={latest.get('killed_early', False)}."
                )
                self._send_html(_render_html(msg), 200)
            elif self.path == "/toggle-kill":
                if KILL_SWITCH_FILE.exists():
                    KILL_SWITCH_FILE.unlink()
                    msg = "Kill switch disarmed (STOP file removed)."
                else:
                    KILL_SWITCH_FILE.write_text("STOP\n", encoding="utf-8")
                    msg = "Kill switch armed (STOP file created)."
                self._send_html(_render_html(msg), 200)
            else:
                self._send_html(_render_html("Unknown action."), 404)
        except Exception:
            err = traceback.format_exc()
            print(err)
            self._send_html(f"<pre>{html.escape(err)}</pre>", 500)

    def log_message(self, format: str, *args) -> None:
        return


def main(port: int = 8080) -> None:
    server = HTTPServer(("127.0.0.1", port), DashboardHandler)
    print(f"[PAPERTRAIL WEB] Audit Console running at http://127.0.0.1:{port} (Ctrl+C to stop)")
    server.serve_forever()


if __name__ == "__main__":
    main()