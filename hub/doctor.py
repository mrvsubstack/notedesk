"""Checks your NoteDesk setup and says what to fix. Changes nothing.

    python3 hub/doctor.py
"""
import json, os, re, socket, sys, urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).parent))
problems = 0


def say(ok, text, fix=""):
    global problems
    problems += not ok
    print(("  ✓ " if ok else "  ✗ ") + text + (f"\n      → {fix}" if fix and not ok else ""))


def main():
    print("NoteDesk doctor\n")
    say(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]}", "Install Python 3.9 or newer from python.org")
    try:
        from zoneinfo import ZoneInfo
    except ImportError:
        say(False, "zoneinfo missing", "Use Python 3.9 or newer")
        return
    cfg_path = ROOT / "config.json"
    if not cfg_path.exists():
        say(False, "config.json not found", "Copy config.example.json to config.json and fill it in")
        return
    try:
        cfg = json.loads(cfg_path.read_text())
        say(True, "config.json reads fine")
    except Exception as e:
        say(False, f"config.json isn't valid JSON ({e})", "Check for a missing comma or quote")
        return
    handle = cfg.get("expected_handle", "")
    say(bool(handle) and handle != "your-substack-handle", f"Substack handle: @{handle}",
        "Set expected_handle to your handle, without the @ (it's in your profile link: substack.com/@handle)")
    try:
        tz = ZoneInfo(cfg.get("timezone", "America/New_York"))
        say(True, f"Timezone: {tz}")
    except Exception:
        say(False, f"Unknown timezone {cfg.get('timezone')!r}", "Use a name like America/New_York, Europe/London, Africa/Nairobi")
        return
    img = cfg.get("image_url", "")
    say(not img or img.startswith("https://"), "Default image: " + (img[:60] + "…" if img else "none (Notes go out as text)"),
        "image_url must be a public https:// link, or empty")

    queue = ROOT / cfg.get("queue_dir", "queue")
    say(queue.is_dir(), f"Queue folder: {queue.relative_to(ROOT)}", f"Create the folder {queue}")
    if queue.is_dir():
        from note_format import parse, to_body_json
        counts = {}
        for path in sorted(queue.glob("*.md")):
            got = parse(path)
            if not got:
                say(False, f"{path.name}: no header", "Start the file with --- / when: / status: / ---")
                continue
            head, body = got
            counts[head.get("status", "?")] = counts.get(head.get("status", "?"), 0) + 1
            if head.get("status") != "approved":
                continue
            try:
                when = datetime.strptime(head["when"], "%Y-%m-%d %H:%M").replace(tzinfo=tz)
            except Exception:
                say(False, f"{path.name}: can't read when: {head.get('when')!r}", "Write it as 2026-12-10 07:00")
                continue
            if when <= datetime.now(tz):
                say(False, f"{path.name}: time {head['when']} has passed", "Give it a future time")
            if body.count("```") % 2:
                say(False, f"{path.name}: a code block isn't closed", "Add the closing ``` line")
            if not to_body_json(body)["content"]:
                say(False, f"{path.name}: the Note is empty", "Write the Note under the header")
        say(True, "Notes: " + (", ".join(f"{v} {k}" for k, v in sorted(counts.items())) or "none yet"))

    gs = ROOT / "data" / "growth_sources.json"
    if gs.exists():
        try:
            g = json.loads(gs.read_text())
            age = (datetime.now().date() - datetime.strptime(g.get("date", ""), "%Y-%m-%d").date()).days
            say(age <= 7, f"Free subscribers typed {age} day(s) ago", "Update data/growth_sources.json from Substack (weekly)")
        except Exception:
            say(False, "data/growth_sources.json can't be read", "Copy growth_sources.example.json again and fill it in")
    else:
        say(True, "Free subscribers: not set up (optional, see README)")

    port = cfg.get("port", 8790)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/config", timeout=2) as r:
            live = json.load(r)
        say(True, f"Queue is running on port {port}" + (" (demo mode)" if live.get("demo") else ""))
    except Exception:
        with socket.socket() as s:
            busy = s.connect_ex(("127.0.0.1", port)) == 0
        say(False, f"Queue isn't running on port {port}" + (" (another program is using that port)" if busy else ""),
            "Start it: python3 hub/queue_server.py" if not busy else "Pick another port in config.json and in extension/manifest.json")

    print("\nChrome: open the NoteDesk panel on a substack.com tab and click Check setup to confirm the signed-in account.")
    print(f"\n{'All good.' if not problems else f'{problems} thing(s) to fix.'}")


if __name__ == "__main__":
    main()
