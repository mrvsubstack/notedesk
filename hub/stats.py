"""Collects how your Notes are doing, into data/notes.json. Read-only.

    python3 hub/stats.py        # once (the queue server also runs it every hour while it's on)

Likes, restacks and replies come from your public Substack profile, so this works without a browser.
Impressions, link clicks, where a Note was seen and who saw it come from Substack's "View stats" page, which needs your signed-in tab: the NoteDesk panel fetches
those and sends them to the queue server (see save_views).
"""
import json, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
NOTES = DATA / "notes.json"
UA = {"User-Agent": "NoteDesk (open source; github.com)", "Accept": "application/json"}
KEEP_DAYS = 30


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return json.load(r)


def load():
    try:
        return json.loads(NOTES.read_text())
    except Exception:
        return {"user_id": None, "notes": {}}


def save(db):
    DATA.mkdir(exist_ok=True)
    tmp = NOTES.with_suffix(".tmp")
    tmp.write_text(json.dumps(db))
    tmp.replace(NOTES)


def first_line(body):
    line = (body or "").strip().split("\n")[0]
    return line[:120]


def collect(handle):
    """Adds one snapshot of likes, restacks and replies for every Note from the last KEEP_DAYS days."""
    db = load()
    if not db.get("user_id") or db.get("handle") != handle:
        db["user_id"], db["handle"] = get(f"https://substack.com/api/v1/user/{handle}/public_profile")["id"], handle
    now = datetime.now(timezone.utc)
    cutoff, cursor, seen = now - timedelta(days=KEEP_DAYS), None, 0
    while True:
        url = f"https://substack.com/api/v1/reader/feed/profile/{db['user_id']}?types=note"
        d = get(url + (f"&cursor={urllib.request.quote(cursor)}" if cursor else ""))
        notes = [i["comment"] for i in d.get("items", []) if i.get("comment") and i["comment"].get("user_id") == db["user_id"]]
        for c in notes:
            posted = datetime.fromisoformat(c["date"].replace("Z", "+00:00"))
            if posted < cutoff:
                continue
            n = db["notes"].setdefault(str(c["id"]), {"date": c["date"], "first": first_line(c.get("body")),
                                                      "url": f"https://substack.com/@{handle}/note/c-{c['id']}",
                                                      "snapshots": [], "views": None})
            n["snapshots"].append([now.isoformat(timespec="minutes"), c.get("reaction_count", 0),
                                   c.get("restacks", 0), c.get("children_count", 0)])
            n["snapshots"] = n["snapshots"][-200:]
            seen += 1
        cursor = d.get("nextCursor")
        oldest = min((datetime.fromisoformat(c["date"].replace("Z", "+00:00")) for c in notes), default=cutoff)
        if not cursor or oldest < cutoff:
            break
        time.sleep(1)  # be gentle with Substack
    db["notes"] = {k: v for k, v in db["notes"].items()
                   if datetime.fromisoformat(v["date"].replace("Z", "+00:00")) >= cutoff - timedelta(days=7)}
    db["collected_at"] = now.isoformat(timespec="minutes")
    save(db)
    return seen


def summarize(cards):
    """Turns Substack's Note stats cards into plain numbers:
    impressions (times shown on screen), your average at the same age, interactions and their kinds
    (likes, link clicks...), where it was seen (surfaces) and who saw it (audience: unique people by type)."""
    out = {"impressions": None, "average": None, "interactions": None, "kinds": {}, "surfaces": {}, "audience": {}, "extra": {}}
    for c in cards or []:
        cid, head = c.get("cardId"), (c.get("headers") or [{}])[0]
        if cid == "impressions":
            out["impressions"] = head.get("value")
            for series in (c.get("graphData") or {}).get("series", []):
                if not series.get("isPrimary") and series.get("values"):
                    out["average"] = series["values"][-1].get("value")
        elif cid == "interactions":
            out["interactions"] = head.get("value")
            out["kinds"] = {i["title"]: i.get("value", 0) for i in c.get("items", []) if i.get("title")}
        elif cid in ("surfaces", "audience"):
            out[cid] = {i["title"]: i.get("value", 0) for i in c.get("items", []) if i.get("title")}
        elif cid:
            # Any other card Substack shows (revenue, new paid and free subscribers, new followers...): kept as-is,
            # so new cards are picked up without a code change. valueType says if the number is money.
            out["extra"][cid] = {"title": head.get("title") or cid, "value": head.get("value"),
                                 "type": head.get("valueType"), "currency": head.get("currency") or head.get("currencyCode"),
                                 "items": {i["title"]: i.get("value", 0) for i in c.get("items", []) if i.get("title")}}
    return out


def save_views(found):
    """found: {note_id: stats cards from Substack}. Called by the queue server when the panel sends them."""
    db = load()
    stamp = datetime.now(timezone.utc).isoformat(timespec="minutes")
    for note_id, cards in found.items():
        if str(note_id) in db["notes"] and isinstance(cards, list):
            kept = [c for c in cards if c.get("type") != "note"][:10]
            summary = summarize(kept)
            db["notes"][str(note_id)]["views"] = {"at": stamp, "value": summary["impressions"], "summary": summary, "cards": kept}
    save(db)


def recent_ids(days=8):
    now = datetime.now(timezone.utc)
    return [k for k, v in load()["notes"].items()
            if now - timedelta(days=days) <= datetime.fromisoformat(v["date"].replace("Z", "+00:00")) <= now]


if __name__ == "__main__":
    cfg = json.loads((ROOT / "config.json").read_text())
    print(f"{collect(cfg['expected_handle'])} Notes checked -> {NOTES.relative_to(ROOT)}")
