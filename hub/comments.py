"""New comments on your Notes and posts, and which ones you haven't answered yet. Read-only.

    python3 hub/comments.py     # once (the queue server also runs it every hour while it's on)

Writes data/comments.json. Uses Substack's public endpoints, the same ones your profile page and post pages use:
  replies to a Note:     substack.com/api/v1/reader/comment/<note id>/replies
  comments on a post:    <your publication>/api/v1/post/<post id>/comments
A comment counts as answered when you replied anywhere under it.
"""
import json, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from stats import UA, load as load_notes

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "comments.json"
DAYS = 7


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        return json.load(r)


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def everyone_below(c):
    """All user ids in the replies under a comment, at any depth."""
    ids = []
    for k in ("children", "descendantComments"):
        for x in c.get(k) or []:
            x = x.get("comment", x) if isinstance(x, dict) else {}
            ids.append(x.get("user_id"))
            ids += everyone_below(x)
    return ids


def item(kind, where, url, c, me):
    body = " ".join((c.get("body") or "").split())
    return {"kind": kind, "where": where[:90], "url": url, "id": c.get("id"), "who": c.get("name") or "someone",
            "date": c.get("date"), "text": body[:160], "answered": me in everyone_below(c)}


def note_replies(db, me, since):
    out = []
    for nid, n in db.get("notes", {}).items():
        last = n["snapshots"][-1] if n.get("snapshots") else None
        if not last or not last[3]:
            continue  # no replies on this Note
        d = get(f"https://substack.com/api/v1/reader/comment/{nid}/replies")
        for b in d.get("commentBranches") or []:
            c = dict(b.get("comment") or {}, descendantComments=b.get("descendantComments"))
            if c.get("user_id") != me and c.get("date") and ts(c["date"]) >= since:
                out.append(item("Note", n["first"], n["url"], c, me))
        time.sleep(1)
    return out


def post_comments(pub, me, since):
    """Comments on your posts from the last 30 days (only posts that have comments are opened)."""
    if not pub:
        return []
    pub = pub.rstrip("/")
    posts = get(f"{pub}/api/v1/archive?sort=new&limit=12")
    posts = posts.get("posts", posts) if isinstance(posts, dict) else posts
    out = []
    for p in posts:
        if not p.get("comment_count") or ts(p["post_date"]) < since - timedelta(days=23):
            continue
        d = get(f"{pub}/api/v1/post/{p['id']}/comments?all_comments=true&sort=newest_first")
        for c in d.get("comments") or []:
            if c.get("user_id") != me and c.get("date") and ts(c["date"]) >= since:
                out.append(item("Post", p.get("title") or "", f"{pub}/p/{p.get('slug')}", c, me))
        time.sleep(1)
    return out


def collect(cfg):
    db = load_notes()
    me = db.get("user_id")
    if not me:
        raise SystemExit("Run python3 hub/stats.py first: it finds your Substack user id.")
    since = datetime.now(timezone.utc) - timedelta(days=DAYS)
    found, errors = [], []
    for name, fn in (("Notes", lambda: note_replies(db, me, since)), ("posts", lambda: post_comments(cfg.get("substack_url"), me, since))):
        try:
            found += fn()
        except Exception as e:
            errors.append(f"{name}: {e}")
    found.sort(key=lambda x: x["date"], reverse=True)
    DATA.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="minutes"), "days": DAYS,
                               "items": found, "errors": errors}, indent=1))
    return found, errors


def load():
    try:
        return json.loads(OUT.read_text())
    except Exception:
        return None


if __name__ == "__main__":
    cfg = json.loads((ROOT / "config.json").read_text())
    found, errors = collect(cfg)
    print(f"{len(found)} new comments in {DAYS} days, {sum(not x['answered'] for x in found)} not answered -> data/comments.json")
    for e in errors:
        print("  could not read", e)
