"""Local queue for approved Substack Notes. Python 3.9+ standard library only.

    python3 hub/queue_server.py            # your queue, on http://127.0.0.1:8790
    python3 hub/queue_server.py --demo     # sample Notes; the extension won't send anything to Substack

Each Note is one Markdown file in the queue folder (see demo/ for examples):

    ---
    when: 2026-12-10 07:00        # in the timezone set in config.json
    status: approved              # only "approved" Notes are offered; draft = waiting for your yes
    image_url: https://...        # optional: this Note's own image (a public URL); default is config.json
    ---
    **The hook line**
    ...

Endpoints (localhost only):
    GET  /notes                -> approved Notes with Substack's layout and the UTC time
    POST /notes/<id>/scheduled -> {"substack_id": ...}: marks the file scheduled and writes a log line
    GET  /config               -> account handle, image, pacing, timezone, demo flag
    GET  /dashboard            -> the dashboard page
    GET  /stats/recent?days=8  -> ids of Notes from the last N days, 30 at most (the extension fetches their views)
    GET  /summary              -> this week in short, for the side panel (best Note, money, comments, queue, brief)
    POST /stats/views          -> {note_id: Substack stats cards}, from the panel
"""
import json, re, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from note_format import parse, to_body_json

ROOT = Path(__file__).resolve().parent.parent
DEMO = "--demo" in sys.argv
ID = re.compile(r"^[\w.-]+$")


def load_config():
    path = ROOT / ("config.example.json" if DEMO else "config.json")
    if not path.exists():
        sys.exit("No config.json yet. Copy config.example.json to config.json, fill it in, then run: python3 hub/doctor.py")
    cfg = json.loads(path.read_text())
    if DEMO:
        cfg.update(queue_dir="demo", log_file="demo/log.md")
    return cfg


CONFIG = load_config()
QUEUE = (ROOT / CONFIG.get("queue_dir", "queue")).resolve()
LOG = (ROOT / CONFIG.get("log_file", "log.md")).resolve()
TZ = ZoneInfo(CONFIG.get("timezone", "America/New_York"))


def notes():
    out = []
    for path in sorted(QUEUE.glob("*.md")):
        got = parse(path)
        if not got or got[0].get("status") != "approved":
            continue
        head, body = got
        when = datetime.strptime(head["when"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        out.append({"id": path.stem, "when": head["when"], "tz": when.strftime("%Z"),
                    "trigger_at": when.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                    "in_past": when <= datetime.now(TZ),
                    "preview": body.strip()[:280], "bodyJson": to_body_json(body),
                    "image_url": head.get("image_url") or CONFIG.get("image_url") or ""})
    return out


def mark_scheduled(note_id, substack_id):
    path = QUEUE / f"{note_id}.md"
    head, _ = parse(path)
    text = path.read_text()
    text = re.sub(r"^status:.*$", "status: scheduled", text, count=1, flags=re.M)
    text = text.replace("\n---\n", f"\nsubstack_id: {substack_id}\n---\n", 1)
    path.write_text(text)
    date, time = head["when"].split(" ")
    tz = datetime.strptime(head["when"], "%Y-%m-%d %H:%M").replace(tzinfo=TZ).strftime("%Z")
    if not LOG.exists():
        LOG.write_text("| Date | Time | Note | Account | Substack id |\n|---|---|---|---|---|\n")
    with LOG.open("a") as f:
        f.write(f"| {date} | {time} {tz} | {note_id} | @{CONFIG['expected_handle']} | {substack_id} |\n")


class Handler(BaseHTTPRequestHandler):
    def send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def page(self, html):
        body = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/dashboard":
            import dashboard
            try:
                data = dashboard.sample_data() if DEMO else dashboard.real_data()
                return self.page(dashboard.render(data, "NoteDesk Sample" if DEMO else "NoteDesk Dashboard"))
            except Exception as e:
                return self.send(500, {"error": f"Dashboard failed: {e}. Run: python3 hub/doctor.py"})
        if self.path.split("?")[0] == "/stats/recent":
            import stats
            m = re.search(r"[?&]days=(\d+)", self.path)
            return self.send(200, [] if DEMO else stats.recent_ids(min(int(m.group(1)) if m else 8, 30)))
        if self.path == "/summary":
            import dashboard
            try:
                return self.send(200, dashboard.summary(dashboard.sample_data() if DEMO else dashboard.real_data()))
            except Exception as e:
                return self.send(500, {"error": f"Summary failed: {e}"})
        if self.path == "/notes":
            try:
                return self.send(200, notes())
            except Exception as e:
                return self.send(500, {"error": f"A Note file couldn't be read ({e}). Run: python3 hub/doctor.py"})
        if self.path == "/config":
            return self.send(200, {"expected_handle": CONFIG["expected_handle"], "image_url": CONFIG.get("image_url", ""),
                                   "seconds_between": CONFIG.get("seconds_between", 5),
                                   "timezone": str(TZ), "demo": DEMO})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        # Only the extension may change the queue; a web page you visit must not.
        if not self.headers.get("Origin", "").startswith("chrome-extension://"):
            return self.send(403, {"error": "only the NoteDesk extension can do this"})
        if DEMO:
            return self.send(409, {"error": "demo mode: nothing is saved"})
        if self.path == "/stats/views":
            import stats
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            stats.save_views(data if isinstance(data, dict) else {})
            return self.send(200, {"ok": True})
        m = re.match(r"^/notes/([^/]+)/scheduled$", self.path)
        if not m or not ID.match(m.group(1)) or not (QUEUE / f"{m.group(1)}.md").exists():
            return self.send(404, {"error": "unknown note"})
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if not str(data.get("substack_id", "")).strip():
            return self.send(400, {"error": "substack_id missing"})
        mark_scheduled(m.group(1), data["substack_id"])
        self.send(200, {"ok": True})

    def log_message(self, *a):
        pass


def collect_every_hour():
    """Keeps Note stats and comments fresh while the queue runs. Read-only."""
    import stats
    while True:
        try:
            stats.collect(CONFIG["expected_handle"])
        except Exception as e:
            print(f"Note stats: {e}")
        try:
            import comments
            comments.collect(CONFIG)
        except BaseException as e:  # comments.collect exits if the user id isn't known yet
            print(f"Comments: {e}")
        time.sleep(3600)


if __name__ == "__main__":
    port = CONFIG.get("port", 8790)
    if not DEMO and CONFIG.get("expected_handle") not in ("", "your-substack-handle"):
        threading.Thread(target=collect_every_hour, daemon=True).start()
    print(("DEMO MODE: sample Notes, nothing is sent to Substack.\n" if DEMO else "")
          + f"Queue: {QUEUE}\nServing approved Notes on http://127.0.0.1:{port}\nDashboard: http://127.0.0.1:{port}/dashboard  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
