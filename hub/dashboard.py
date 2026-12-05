"""The NoteDesk dashboard: subscribers, Notes and their stats, review cards, your queue and money, on one page.

    open http://127.0.0.1:8790/dashboard while the queue server runs   (live)
    python3 hub/dashboard.py            # or write it to dashboard.html once
    python3 hub/dashboard.py --sample   # made-up numbers -> dashboard-sample.html

Review cards: 1, 3 and 7 days after a Note posts, it's compared with your other Notes at the same age.
Score = likes + 2 x restacks + 2 x replies. Five times your usual score (and at least 10), or five times your
usual impressions (and at least 500): "Went viral". Twice your usual score or more: "Do more like this".
Half or less: "Rework or drop". Views are added when Substack shows them.
"""
import json, statistics, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import funnel
from stats import load as load_notes

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CHECKPOINTS = [(1, "Day 1"), (3, "Day 3"), (7, "Day 7")]


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def score(snap):
    return snap[1] + 2 * snap[2] + 2 * snap[3]


def at_age(note, days):
    """The first snapshot taken `days` after the Note posted, within a window (12h for day 1, a day after that).
    A reading taken much later would flatter the Note, so it doesn't count."""
    due = ts(note["date"]) + timedelta(days=days)
    window = timedelta(hours=12 if days == 1 else 24)
    return next((s for s in note["snapshots"] if due <= ts(s[0]) <= due + window), None)


def summ(n):
    """The Note's stats, re-read from the saved cards so cards added later (revenue, subscribers) count too."""
    v = n.get("views") or {}
    if v.get("cards"):
        from stats import summarize
        return summarize(v["cards"])
    return v.get("summary") or {}


def conversions(n):
    """Paid and free subscribers Substack credits to this Note, from its Note stats.
    Looks at the interaction rows and at any extra card (Substack's "new paid subscribers" style cards):
    a name with "paid" counts as paid, another name with "subscri" counts as free. Money cards are left out here."""
    sm = summ(n)
    rows = dict(sm.get("kinds") or {})
    for cid, c in (sm.get("extra") or {}).items():
        if c.get("type") == "currency":
            continue
        card = f"{cid} {c.get('title')}"
        if c.get("items") and "subscri" in card.lower():
            for k, v in c["items"].items():  # rows like "Paid" / "Free" under a subscribers card
                rows[f"{k} subscription" if "paid" in k.lower() else f"free {k} subscription"] = v
        elif isinstance(c.get("value"), (int, float)):
            rows[card] = c["value"]
    paid = free = 0
    for k, v in rows.items():
        name = k.lower()
        if "paid" in name and "revenue" not in name:
            paid += v or 0
        elif "subscri" in name:
            free += v or 0
    return paid, free


def revenue(n):
    """Money Substack credits to this Note, per currency ({"USD": 12.0}). Only cards Substack marks as money."""
    out = {}
    for cid, c in (summ(n).get("extra") or {}).items():
        name = f"{cid} {c.get('title')}".lower()
        if isinstance(c.get("value"), (int, float)) and (c.get("type") == "currency" or "revenue" in name or "earn" in name):
            cur = (c.get("currency") or "Substack").upper()
            out[cur] = out.get(cur, 0) + c["value"]
    return out


def add_rev(notes):
    out = {}
    for n in notes:
        for k, v in revenue(n).items():
            out[k] = out.get(k, 0) + v
    return out


def new_followers(n):
    return sum(c["value"] for cid, c in (summ(n).get("extra") or {}).items()
               if "follow" in f"{cid} {c.get('title')}".lower() and isinstance(c.get("value"), (int, float)))


def add_up(notes, key):
    out = {}
    for n in notes:
        for k, v in (summ(n).get(key) or {}).items():
            out[k] = out.get(k, 0) + (v or 0)
    return dict(sorted(out.items(), key=lambda x: -x[1]))


def viral(sc, usual, views, avg):
    """Far beyond your usual Note: 5x the score (min 10) or 5x the impressions (min 500)."""
    by_score = usual is not None and sc >= max(5 * usual, 10)
    by_views = bool(views and avg) and views >= max(5 * avg, 500)
    return by_score or by_views


def review_cards(notes, now):
    """One card per Note on day 1, 3 and 7, with one of four verdicts: Went viral, Do more like this, About usual,
    Rework or drop this angle. It compares the Note's score (likes + 2 x restacks + 2 x replies) with your usual Note
    at the same age. While your usual score is 0 (few reactions yet), it compares impressions instead: Substack's own
    average for the Note, or else your usual Note's impressions."""
    cards = []
    for days, label in CHECKPOINTS:
        aged = [(n, s) for n in notes.values() if (s := at_age(n, days))]
        usual = statistics.median([score(s) for _, s in aged]) if len(aged) >= 5 else None
        imps = [summ(n).get("impressions") for n, _ in aged if summ(n).get("impressions") is not None]
        usual_imp = statistics.median(imps) if len(imps) >= 5 else None
        for nid, n in notes.items():
            s = at_age(n, days)
            if not s or now - ts(s[0]) > timedelta(days=7):
                continue  # only fresh cards
            sc = score(s)
            sm = summ(n)
            views, clicks, avg = sm.get("impressions"), (sm.get("kinds") or {}).get("Link click"), sm.get("average")
            base_imp = avg or usual_imp
            if usual:                                   # reactions to compare
                ratio, basis = sc / usual, "score"
            elif views is not None and base_imp:        # few reactions yet: compare impressions
                ratio, basis = views / base_imp, "impressions"
                if max(views, base_imp) < 5:            # 1 vs 2 impressions is noise, not a verdict
                    ratio = 1
            elif usual == 0:                            # nothing to compare but zero
                ratio, basis = (2 if sc else 1), "score"
            else:
                ratio, basis = None, None
            if viral(sc, usual, views, avg) or (ratio is not None and ratio >= 5 and (sc >= 10 or (views or 0) >= 500)):
                verdict, tone = "Went viral", "viral"
            elif ratio is None:
                verdict, tone = "Not enough Notes yet to compare", "neutral"
            elif ratio >= 2:
                verdict, tone = "Do more like this", "good"
            elif ratio <= 0.5:
                verdict, tone = "Rework or drop this angle", "bad"
            else:
                verdict, tone = "About usual", "neutral"
            paid, free = conversions(n)
            cards.append({"paid": paid, "free": free, "revenue": revenue(n), "clicks": clicks, "avg": base_imp if basis == "impressions" else avg,
                          "label": label, "first": n["first"], "url": n["url"], "likes": s[1], "restacks": s[2],
                          "replies": s[3], "score": sc, "usual": usual, "views": views, "verdict": verdict, "tone": tone,
                          "basis": basis, "when": s[0]})
    tone_rank = {"viral": 0, "good": 1, "bad": 2, "neutral": 3}
    return sorted(cards, key=lambda c: (tone_rank[c["tone"]], c["when"]))[:24]


def queue_summary(cfg, tz=None):
    from note_format import parse  # same parser as the queue
    q = ROOT / cfg.get("queue_dir", "queue")
    up, sched, upcoming = [], 0, []
    now = datetime.now(timezone.utc)
    for p in sorted(q.glob("*.md")):
        got = parse(p)
        if not got:
            continue
        head, body = got
        first = body.strip().split("\n")[0].replace("**", "")[:90]
        if head.get("status") == "approved":
            up.append({"when": head.get("when"), "first": first})
        elif head.get("status") == "scheduled":
            sched += 1
        if head.get("status") in ("approved", "scheduled") and head.get("when") and tz:
            try:
                at = datetime.strptime(head["when"], "%Y-%m-%d %H:%M").replace(tzinfo=tz)
            except ValueError:
                continue
            if at >= now:
                upcoming.append({"when": head["when"], "first": first, "status": head["status"], "iso": at.isoformat()})
    nxt = min(upcoming, key=lambda x: x["iso"]) if upcoming else None
    return {"approved": up[:6], "approved_count": len(up), "scheduled": sched, "next": nxt}


def daily_series(notes, now, tz, days=30):
    """One row per day for the last `days` days: Notes posted that day and what they got so far."""
    today = now.astimezone(tz).date()
    rows = {today - timedelta(days=i): {"notes": 0, "imp": 0, "clicks": 0, "eng": 0,
                                         "s": {"Feed": 0, "Notes": 0, "Profile page": 0, "Search": 0, "Other": 0}}
            for i in range(days)}
    for n in notes.values():
        d = ts(n["date"]).astimezone(tz).date()
        if d not in rows:
            continue
        r, sm = rows[d], summ(n)
        last = n["snapshots"][-1] if n["snapshots"] else [None, 0, 0, 0]
        r["notes"] += 1
        r["eng"] += last[1] + last[2] + last[3]
        r["imp"] += sm.get("impressions") or 0
        r["clicks"] += (sm.get("kinds") or {}).get("Link click") or 0
        for k, v in (sm.get("surfaces") or {}).items():
            r["s"][k if k in r["s"] else "Other"] += v or 0
    return [{"d": d.isoformat(), **rows[d]} for d in sorted(rows)]


def best_note(notes, now, tz):
    """The week's best Note: highest score (likes + 2 x restacks + 2 x replies), then most impressions.
    Falls back to the latest Note when nothing posted this week."""
    week = [n for n in notes.values() if now - timedelta(days=7) <= ts(n["date"]) <= now]
    if not week:
        return latest_note(notes, now, tz)
    last = lambda n: n["snapshots"][-1] if n["snapshots"] else [None, 0, 0, 0]
    n = max(week, key=lambda x: (sum(revenue(x).values()), conversions(x)[0], score(last(x)), summ(x).get("impressions") or 0, x["date"]))
    out = latest_note({"x": n}, now, tz)
    out["num"] = sum(1 for m in notes.values() if ts(m["date"]) <= ts(n["date"]))
    out["label"] = "Best Note this week"
    out["score"] = score(last(n))
    out["of"] = len(week)
    return out


def latest_note(notes, now, tz):
    posted = [n for n in notes.values() if ts(n["date"]) <= now]
    if not posted:
        return None
    n = max(posted, key=lambda x: ts(x["date"]))
    sm, last = summ(n), (n["snapshots"][-1] if n["snapshots"] else [None, 0, 0, 0])
    return {"first": n["first"], "url": n["url"], "when": ts(n["date"]).astimezone(tz).strftime("%b %-d, %H:%M"),
            "iso": ts(n["date"]).isoformat(), "num": len(posted), "likes": last[1], "restacks": last[2], "replies": last[3],
            "imp": sm.get("impressions"), "avg": sm.get("average"), "clicks": (sm.get("kinds") or {}).get("Link click"),
            "label": "Latest Note", "paid": conversions(n)[0], "free": conversions(n)[1], "revenue": revenue(n), "followers": new_followers(n)}


def comments_summary():
    import comments
    c = comments.load()
    if not c:
        return None
    items = c.get("items", [])
    return {"at": c.get("at"), "days": c.get("days", 7), "new": len(items), "notes": sum(i["kind"] == "Note" for i in items),
            "posts": sum(i["kind"] == "Post" for i in items), "open": [i for i in items if not i["answered"]][:8],
            "unanswered": sum(not i["answered"] for i in items), "errors": c.get("errors", [])}


def remember_subscribers(free, paid):
    hist_path = DATA / "history.json"
    hist = funnel.load(hist_path, {})
    hist[date.today().isoformat()] = {"free": free, "paid": paid}
    DATA.mkdir(exist_ok=True)
    hist_path.write_text(json.dumps(hist, indent=1))
    return [{"d": d, **v} for d, v in sorted(hist.items())][-60:]


def real_data():
    cfg = funnel.load(ROOT / "config.json", {})
    tz = ZoneInfo(cfg.get("timezone") or "America/New_York")
    f = funnel.real_data()
    db = load_notes()
    notes, now = db.get("notes", {}), datetime.now(timezone.utc)
    week = [n for n in notes.values() if now - timedelta(days=7) <= ts(n["date"]) <= now]
    last = lambda n: n["snapshots"][-1] if n["snapshots"] else [None, 0, 0, 0]
    views = [summ(n)["impressions"] for n in week if summ(n).get("impressions") is not None]
    gs = funnel.load(DATA / "growth_sources.json", {})
    hist = remember_subscribers(gs.get("free_total"), f["money"]["active"])
    return {"sample": False, "handle": cfg.get("expected_handle"), "asof": f["asof"],
            "stats_at": db.get("collected_at"), "free": gs.get("free_total"), "free_date": gs.get("date"),
            "money": f["money"], "error": f.get("error"), "rows": f["rows"], "history": hist,
            "week": {"notes": len(week), "likes": sum(last(n)[1] for n in week), "restacks": sum(last(n)[2] for n in week),
                     "replies": sum(last(n)[3] for n in week), "views": sum(views) if views else None,
                     "clicks": add_up(week, "kinds").get("Link click") if views else None,
                     "kinds": add_up(week, "kinds"), "surfaces": add_up(week, "surfaces"), "audience": add_up(week, "audience"),
                     "revenue_notes": add_rev(week), "followers_notes": sum(new_followers(n) for n in week),
                     "paid_notes": sum(conversions(n)[0] for n in week), "free_notes": sum(conversions(n)[1] for n in week),
                     "converters": sorted([{"first": n["first"], "url": n["url"], "paid": conversions(n)[0], "free": conversions(n)[1], "revenue": revenue(n)}
                                           for n in week if conversions(n)[0] or revenue(n)], key=lambda x: (-sum(x["revenue"].values()), -x["paid"]))[:5]},
            "cards": review_cards(notes, now), "queue": queue_summary(cfg, tz),
            "tz": str(tz), "daily": daily_series(notes, now, tz), "latest": best_note(notes, now, tz),
            "comments": comments_summary(), "inbox": funnel.load(DATA / "inbox.json", None),
            "paid_from_notes": ((gs.get("sources") or {}).get("substack") or {}).get("paid"), "sources_date": gs.get("date")}


def sample_data():
    f = funnel.sample_data()
    hist = [{"d": (date(2031, 1, 1) + timedelta(days=7 * i)).isoformat(), "free": 11000 + 140 * i, "paid": 232 + i} for i in range(9)]
    card = lambda label, first, l, r, rp, v, verdict, tone: {"paid": 3 if tone == "viral" else 1 if tone == "good" else 0,
                                                            "revenue": {"USD": 24.0} if tone == "viral" else {"USD": 8.0} if tone == "good" else {},
                                                            "free": v // 300, "clicks": v // 60, "avg": 880, "label": label, "first": first, "url": "#", "likes": l, "restacks": r,
                                                            "replies": rp, "score": l + 2 * r + 2 * rp, "usual": 12, "views": v,
                                                            "verdict": verdict, "tone": tone}
    return {"sample": True, "handle": "yourhandle", "asof": "sample", "stats_at": "sample", "free": 12000, "free_date": None,
            "money": f["money"], "error": None, "rows": f["rows"], "history": hist,
            "week": {"notes": 21, "likes": 340, "restacks": 41, "replies": 57, "views": 18400, "clicks": 260,
                     "kinds": {"Like": 340, "Link click": 260, "Profile visit": 120, "Restack": 41, "Free subscription": 38, "Paid subscription": 4},
                     "paid_notes": 4, "free_notes": 38, "revenue_notes": {"USD": 32.0}, "followers_notes": 96,
                     "converters": [{"first": "YOUR FIRST LINE DECIDES WHETHER ANYONE READS THE SECOND.", "url": "#", "paid": 3, "free": 21, "revenue": {"USD": 24.0}},
                                    {"first": "STOP SAVING PROMPTS YOU NEVER REUSE.", "url": "#", "paid": 1, "free": 9, "revenue": {"USD": 8.0}}],
                     "surfaces": {"Feed": 9800, "Notes": 4100, "Profile page": 2300, "Notifications": 1400, "Search": 800},
                     "audience": {"Unconnected": 6200, "Followers": 3900, "Subscribers": 2100}},
            "cards": [card("Day 3", "YOUR FIRST LINE DECIDES WHETHER ANYONE READS THE SECOND.", 186, 31, 24, 6400, "Went viral", "viral"),
                      card("Day 3", "STOP SAVING PROMPTS YOU NEVER REUSE.", 48, 9, 6, 3100, "Do more like this", "good"),
                      card("Day 1", "THE PROMPT I USE BEFORE EVERY DRAFT.", 15, 1, 2, 900, "About usual", "neutral"),
                      card("Day 7", "WHY I STOPPED POSTING THREADS.", 3, 0, 0, 260, "Rework or drop this angle", "bad")],
            "queue": {"approved": [{"when": "2031-01-05 09:00", "first": "YOUR FIRST LINE DECIDES WHETHER ANYONE READS THE SECOND."},
                                   {"when": "2031-01-05 13:00", "first": "LONG PROMPTS GO IN A CODE BLOCK."}],
                      "approved_count": 2, "scheduled": 14,
                      "next": {"when": "2031-01-05 09:00", "first": "YOUR FIRST LINE DECIDES WHETHER ANYONE READS THE SECOND.",
                               "status": "approved", "iso": None}},
            "tz": "America/New_York", "daily": sample_daily(), "paid_from_notes": 6, "sources_date": "sample",
            "inbox": {"date": "sample", "new": 9, "unanswered": 2},
            "comments": {"at": "sample", "days": 7, "new": 23, "notes": 17, "posts": 6, "unanswered": 3, "errors": [],
                         "open": [{"kind": "Note", "who": "A reader", "date": "2031-01-04T15:10:00Z", "url": "#", "where": "THE PROMPT I USE BEFORE EVERY DRAFT.",
                                   "text": "Does this work for long-form posts too, or only Notes?", "answered": False},
                                  {"kind": "Post", "who": "Another reader", "date": "2031-01-03T09:20:00Z", "url": "#", "where": "How I plan a week of Notes",
                                   "text": "Where do you keep the prompts so you can find them later?", "answered": False},
                                  {"kind": "Note", "who": "A subscriber", "date": "2031-01-02T21:05:00Z", "url": "#", "where": "LONG PROMPTS GO IN A CODE BLOCK.",
                                   "text": "Tried it this morning. Saved me a rewrite.", "answered": False}]},
            "latest": {"first": "YOUR FIRST LINE DECIDES WHETHER ANYONE READS THE SECOND.", "url": "#", "when": "Jan 2, 09:00", "iso": None, "num": 209,
                       "likes": 186, "restacks": 31, "replies": 24, "imp": 6400, "avg": 880, "clicks": 96, "label": "Best Note this week",
                       "score": 296, "of": 21, "paid": 3, "free": 21, "revenue": {"USD": 24.0}, "followers": 58}}


def sample_daily():
    """Made-up daily rows for the sample page: a slow climb with a few spikes."""
    out = []
    for i in range(30):
        base = 300 + 22 * i + (900 if i in (17, 24, 27) else 0) + (i * 37 % 140)
        s = {"Feed": int(base * .5), "Notes": int(base * .22), "Profile page": int(base * .13), "Search": int(base * .06),
             "Other": int(base * .09)}
        out.append({"d": (date(2030, 12, 6) + timedelta(days=i)).isoformat(), "notes": 2 + (i > 9) + (i > 19), "imp": sum(s.values()),
                    "clicks": base // 70, "eng": base // 25, "s": s})
    return out


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#eef1f6;--bg2:#f7f3f6;--card:#fff;--line:#e6e8ee;--fg:#14161b;--muted:#6b7280;--faint:#9aa1ad;--soft:#f2f4f7;--accent:#ff5a1f;--accentbg:#fff1ea;
  --ok:#16a34a;--okbg:#e8f7ee;--bad:#dc2626;--badbg:#fdecec;--warnbg:#fff4d6;--warn:#7a4b00;--shadow:0 1px 2px rgba(16,24,40,.04),0 8px 24px rgba(16,24,40,.06);
  --c1:#3b82f6;--c2:#ef4444;--c3:#f59e0b;--c4:#8b5cf6;--c5:#cbd2dc;--tab:#fff}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0d0f13;--bg2:#120f14;--card:#171a20;--line:#262a33;--fg:#eceef2;--muted:#9aa0ab;--faint:#6f7682;--soft:#1f232b;--accentbg:#2c1a10;
  --ok:#4ade80;--okbg:#10291b;--bad:#f87171;--badbg:#2e1414;--warnbg:#2e240f;--warn:#f5cf7a;--shadow:0 1px 2px rgba(0,0,0,.3);--c5:#3a404b;--tab:#262a33;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#0d0f13;--bg2:#120f14;--card:#171a20;--line:#262a33;--fg:#eceef2;--muted:#9aa0ab;--faint:#6f7682;--soft:#1f232b;--accentbg:#2c1a10;
  --ok:#4ade80;--okbg:#10291b;--bad:#f87171;--badbg:#2e1414;--warnbg:#2e240f;--warn:#f5cf7a;--shadow:0 1px 2px rgba(0,0,0,.3);--c5:#3a404b;--tab:#262a33;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:linear-gradient(135deg,var(--bg) 0%,var(--bg2) 100%) fixed;background-color:var(--bg);color:var(--fg);font:14px/1.5 -apple-system,system-ui,"Segoe UI",sans-serif}
.wrap{max-width:1280px;margin:0 auto;padding-block:14px 48px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h2{font-size:16px;margin:0 0 10px;letter-spacing:-.01em}
a{color:inherit}
.num{font-variant-numeric:tabular-nums}
.banner{background:var(--warnbg);color:var(--warn);border-radius:12px;padding:10px 14px;margin-bottom:12px;font-weight:600}
/* top bar */
.top{display:flex;align-items:center;gap:12px 14px;flex-wrap:wrap;margin-bottom:14px}
.brand{display:flex;align-items:baseline;gap:8px}
.brand b{font-size:20px;letter-spacing:-.02em}.brand b i{font-style:normal;color:var(--accent)}
.brand span{color:var(--faint);font-size:12px}
.tabs{display:flex;gap:2px;background:var(--soft);border-radius:10px;padding:3px}
.tabs a{text-decoration:none;font-size:13px;padding:4px 12px;border-radius:8px;color:var(--muted)}
.tabs a.on{background:var(--tab);color:var(--fg);font-weight:700;box-shadow:var(--shadow)}
.pills{display:flex;gap:6px;flex-wrap:wrap;margin-left:auto}
.st{font-size:12px;background:var(--card);border:1px solid var(--line);border-radius:999px;padding:3px 10px;color:var(--muted);white-space:nowrap}
.st::before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--ok);margin-right:6px;vertical-align:1px}
.st.warn::before{background:#f59e0b}.st.sample{background:var(--warnbg);color:var(--warn);border-color:transparent;font-weight:700}.st.sample::before{background:#f59e0b}.st.off::before{background:var(--faint)}
.clock{display:flex;align-items:baseline;gap:8px}@media (max-width:1560px){.clock small,.brand span,.st.acct{display:none}.tabs a{padding:4px 10px}}.clock small{color:var(--faint);font-size:12px}.clock b{font-size:26px;font-weight:600;letter-spacing:-.02em}
/* panels */
.card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:18px;min-width:0;box-shadow:var(--shadow)}
.hero{display:grid;gap:14px;grid-template-columns:minmax(0,1.45fr) minmax(0,1fr) minmax(0,.95fr);margin-bottom:14px}
@media (max-width:1060px){.hero{grid-template-columns:repeat(2,minmax(0,1fr))}.hero>.ins{grid-column:1/-1}}
@media (max-width:720px){.hero{grid-template-columns:minmax(0,1fr)}.pills{margin-left:0}.latest .cover{min-height:180px;transform:none}}
.k{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;font-weight:700}
.note{color:var(--muted);font-size:12.5px;margin-top:6px}
.na{color:var(--faint)}
/* latest Note */
.latest{display:grid;grid-template-columns:200px minmax(0,1fr);gap:18px}.latest>div{min-width:0}
@media (max-width:560px){.latest{grid-template-columns:1fr}}
.cover{position:relative;border-radius:14px;background:linear-gradient(160deg,#fff7ef,#ffe1cf);color:#1a1a1a;padding:34px 16px 16px;min-height:300px;transform:rotate(-2deg);box-shadow:0 10px 24px rgba(255,90,31,.18);overflow:hidden}
.cover .no{position:absolute;top:10px;left:-4px;background:var(--accent);color:#fff;font-size:11px;font-weight:800;padding:3px 10px 3px 12px;border-radius:0 8px 8px 0}
.cover .hd{font-weight:900;font-size:19px;line-height:1.15;letter-spacing:-.02em;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:6;-webkit-box-orient:vertical;overflow:hidden}
.cover .hd mark{background:#c8f25a;color:inherit;padding:0 2px}
.cover .by{position:absolute;bottom:12px;left:16px;right:16px;font-size:11px;color:#6b4a3a;display:flex;justify-content:space-between}
.cover .live{position:absolute;bottom:34px;left:12px;background:#fff;border-radius:999px;font-size:11px;font-weight:700;padding:2px 9px;color:#14161b;box-shadow:0 2px 6px rgba(0,0,0,.1)}
.cover .live::before{content:"";display:inline-block;width:6px;height:6px;border-radius:50%;background:#16a34a;margin-right:5px;vertical-align:1px}
.eyebrow{color:var(--accent);font-size:12px;font-weight:700}
.title{font-size:21px;font-weight:800;line-height:1.25;letter-spacing:-.02em;margin:4px 0 6px;overflow-wrap:anywhere}
.when{display:inline-block;background:var(--soft);border-radius:8px;padding:3px 9px;font-size:12.5px;color:var(--muted);margin-bottom:12px}
.chips{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:12px}
.chip{display:flex;gap:8px;justify-content:space-between;align-items:center;background:var(--soft);border-radius:10px;padding:7px 10px;font-size:13px}
.chip b{font-variant-numeric:tabular-nums}.chip .up{color:var(--ok);font-weight:700}
.next{border-top:1px dashed var(--line);padding-top:10px;font-size:12.5px;color:var(--muted);display:flex;gap:8px;flex-wrap:wrap}
.next b{color:var(--fg)}
/* readers */
.big{font-size:44px;font-weight:800;letter-spacing:-.03em;line-height:1.05;font-variant-numeric:tabular-nums;margin:6px 0 8px}
.tags{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}
.tag{font-size:12px;background:var(--soft);border-radius:7px;padding:2px 8px;color:var(--muted);font-variant-numeric:tabular-nums}
.tag.up{background:var(--okbg);color:var(--ok);font-weight:600}
.legend{display:flex;gap:10px;flex-wrap:wrap;font-size:11.5px;color:var(--muted)}
.legend i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px;vertical-align:0}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap}
svg text{fill:var(--faint);font-size:10px}
/* insights */
.ins ul{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:8px}
.ins li{background:var(--soft);border-radius:12px;padding:7px 10px;display:grid;grid-template-columns:auto 1fr;gap:9px;font-size:12.5px;line-height:1.42;border:1.5px solid transparent}
.ins li.hot{border-color:var(--bad);background:var(--badbg)}
.ins li span{font-size:11px;font-weight:800;color:var(--ok);background:var(--okbg);border-radius:6px;padding:1px 6px;align-self:start;white-space:nowrap}
.ins li.hot span{color:var(--bad);background:var(--card)}
.ins li b{font-variant-numeric:tabular-nums}
/* metric cards */
.mets{display:grid;gap:12px;grid-template-columns:repeat(4,minmax(0,1fr));margin-bottom:14px}
@media (max-width:1100px){.mets{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:620px){.mets{grid-template-columns:repeat(2,minmax(0,1fr))}}
.met{padding:14px 14px 12px;display:flex;flex-direction:column;position:relative;overflow:hidden}
.met::before{content:"";position:absolute;inset:0 0 auto 0;height:70px;background:linear-gradient(180deg,var(--tint),transparent);opacity:.5;pointer-events:none}
.met .h{display:flex;align-items:center;gap:8px;position:relative}
.met .h svg{flex:none}
.met .h b{font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}.met .h small{margin-left:auto;color:var(--faint);font-size:11px;white-space:nowrap}
.mini{list-style:none;margin:10px 0 6px;padding:0;font-size:12.5px;display:flex;flex-direction:column;gap:4px}.mini li{display:flex;justify-content:space-between;background:var(--soft);border-radius:8px;padding:4px 8px;font-variant-numeric:tabular-nums}
.met .v{font-size:26px;font-weight:800;letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin:8px 0 6px;position:relative;line-height:1.15;overflow-wrap:anywhere}
.met .sp{margin:6px -14px 4px;height:64px}
.met .f{display:grid;grid-template-columns:1fr 1fr;gap:6px;font-size:11px;color:var(--faint);border-top:1px solid var(--line);padding-top:8px;margin-top:auto}
.met .f b{display:block;color:var(--fg);font-size:13px;font-variant-numeric:tabular-nums}
/* lower sections */
.two{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));margin-bottom:14px}
.rc{border:1px solid var(--line);border-radius:12px;padding:12px;display:flex;flex-direction:column;gap:6px;min-width:0}
.rc .t{font-weight:600;font-size:13px;overflow-wrap:anywhere}
.rc .nums{font-size:12.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.pill{align-self:flex-start;font-size:12px;font-weight:700;border-radius:999px;padding:2px 9px;background:var(--soft);color:var(--muted)}
.pill.good{background:var(--okbg);color:var(--ok)} .pill.bad{background:var(--badbg);color:var(--bad)}
.pill.viral{background:linear-gradient(90deg,#ff5a1f,#e1306c,#8b5cf6);color:#fff}
.rc.viral{border-color:transparent;background:linear-gradient(var(--card),var(--card)) padding-box,linear-gradient(90deg,#ff5a1f,#e1306c,#8b5cf6) border-box;border:1.5px solid transparent}
.btn{font:inherit;font-size:12px;font-weight:700;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:999px;padding:4px 12px;cursor:pointer}
.btn:hover{border-color:var(--accent)}.btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.cm{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:8px}
.cm li{background:var(--soft);border-radius:12px;padding:9px 11px;font-size:13px;min-width:0}
.cm li small{display:block;color:var(--muted);font-size:11.5px;margin-bottom:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cm li a{text-decoration:none}
pre.brief{white-space:pre-wrap;font:12px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--soft);border-radius:12px;padding:12px;max-height:340px;overflow:auto;margin:10px 0 0}
details summary{cursor:pointer;color:var(--muted);font-size:13px}
details.quiet{margin-top:12px;border-top:1px dashed var(--line);padding-top:10px}
.cards{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}
.list{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:8px}
.list li{display:flex;gap:10px;font-size:13px;min-width:0}
.list time{font-variant-numeric:tabular-nums;color:var(--muted);white-space:nowrap}
.list span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tbl{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
.tbl th,.tbl td{padding:8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
.tbl th:first-child,.tbl td:first-child{text-align:left} .tbl th{font-size:12px;color:var(--muted);font-weight:600}
.scroll{overflow-x:auto}
.foot{color:var(--faint);font-size:12px;text-align:center;margin-top:18px}
</style></head><body><div class="wrap" id="app"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const n = v => v === null || v === undefined ? '<span class="na">–</span>' : Number(v).toLocaleString();
const cur = (v, c) => new Intl.NumberFormat(undefined, {style: 'currency', currency: c, maximumFractionDigits: 0}).format(v);
const money = o => !o || !Object.keys(o).length ? '<span class="na">–</span>' : Object.entries(o).map(([c, v]) => cur(v, c)).join('<span class="na"> + </span>');
const m = D.money || {}, w = D.week, q = D.queue, day = D.daily || [], L = D.latest;
const stale = D.free_date && !D.sample && (Date.now() - new Date(D.free_date)) / 864e5 > 7;
const noteMoney = o => !o || !Object.keys(o).length ? '<span class="na">–</span>' : Object.entries(o).map(([c, v]) => c === 'SUBSTACK' ? Number(v).toLocaleString() : cur(v, c)).join(' + ');
const firstDay = day.findIndex(r => r.imp || r.notes);
const chartDays = firstDay < 0 ? day : day.slice(Math.min(firstDay, Math.max(0, day.length - 7)));
const quietCard = c => D.cards.indexOf(c) >= 8;
const pl = (v, one, many) => n(v) + ' ' + (Number(v) === 1 ? one : (many || one + 's'));
const pct = (a, b) => b ? (100 * a / b).toFixed(1) + '%' : '–';
const sum = (a, k) => a.reduce((t, x) => t + (x[k] || 0), 0);
const COLORS = {'Feed': 'var(--c1)', 'Notes': 'var(--c2)', 'Profile page': 'var(--c3)', 'Search': 'var(--c4)', 'Other': 'var(--c5)'};

// --- small icons (simple shapes, no brand marks) ---
const ic = {
  sub: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><path d="M6 6.5h10M6 9.5h10M6 12.5h10v4l-5-2.5-5 2.5z" stroke="#fff" stroke-width="1.6" fill="none" stroke-linejoin="round"/></svg>`,
  paid: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><path d="M11 5l1.8 3.8 4.2.5-3.1 2.9.8 4.1L11 14.3 7.3 16.3l.8-4.1L5 9.3l4.2-.5z" fill="#fff"/></svg>`,
  cash: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><rect x="4.5" y="7" width="13" height="8" rx="1.5" stroke="#fff" stroke-width="1.6" fill="none"/><circle cx="11" cy="11" r="1.8" fill="#fff"/></svg>`,
  note: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><path d="M6.5 6h9v7l-3 3h-6z" stroke="#fff" stroke-width="1.6" fill="none" stroke-linejoin="round"/><path d="M8.5 9h5M8.5 11.5h3" stroke="#fff" stroke-width="1.6"/></svg>`,
  eye: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><path d="M4.5 11s2.4-4.2 6.5-4.2 6.5 4.2 6.5 4.2-2.4 4.2-6.5 4.2S4.5 11 4.5 11z" stroke="#fff" stroke-width="1.6" fill="none"/><circle cx="11" cy="11" r="1.9" fill="#fff"/></svg>`,
  talk: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><path d="M5.5 7.5a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v4.5a2 2 0 0 1-2 2H10l-3 2.5V14h0a2 2 0 0 1-1.5-2z" stroke="#fff" stroke-width="1.6" fill="none" stroke-linejoin="round"/></svg>`,
  dm: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><rect x="5" y="6.5" width="12" height="9" rx="1.5" stroke="#fff" stroke-width="1.6" fill="none"/><path d="M5.5 7.5l5.5 4 5.5-4" stroke="#fff" stroke-width="1.6" fill="none"/></svg>`,
  click: c => `<svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><rect width="22" height="22" rx="6" fill="${c}"/><path d="M8 6l7.5 5.2-3.3.8 1.9 3.6-1.5.8-1.9-3.6L8 15z" fill="#fff"/></svg>`,
};

// --- charts ---
function spark(vals, color) {
  const v = vals.filter(x => x != null);
  if (v.length < 2) return '<div class="note" style="margin:18px 14px 0">The line starts after two readings.</div>';
  const W = 200, H = 64, lo = Math.min(...v), hi = Math.max(...v);
  const x = i => i * W / (v.length - 1), y = a => H - 6 - (hi === lo ? .35 : (a - lo) / (hi - lo)) * (H - 14);
  const line = v.map((a, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(a).toFixed(1)).join(' ');
  const id = 'g' + Math.random().toString(36).slice(2, 8);
  return `<svg class="sp" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" width="100%" aria-hidden="true">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${color}" stop-opacity=".28"/><stop offset="1" stop-color="${color}" stop-opacity="0"/></linearGradient></defs>
    <path d="${line} L${W} ${H} L0 ${H}Z" fill="url(#${id})"/><path d="${line}" fill="none" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`;
}
function stacked(rows) {
  if (!sum(rows, 'imp')) return '<p class="note">Bars appear once NoteDesk has fetched impressions for your Notes.</p>';
  const W = 520, H = 300, P = 40, bw = (W - P) / rows.length, max = Math.max(1, ...rows.map(r => r.imp));
  const nice = Math.pow(10, Math.floor(Math.log10(max))), top = Math.ceil(max / nice) * nice;
  const y = v => H - 18 - v / top * (H - 30);
  let g = [0, .5, 1].map(f => `<line x1="${P}" x2="${W}" y1="${y(top * f)}" y2="${y(top * f)}" stroke="var(--line)" stroke-dasharray="${f ? '3 3' : ''}"/><text x="${P - 4}" y="${y(top * f) + 3}" text-anchor="end">${(top * f).toLocaleString()}</text>`).join('');
  rows.forEach((r, i) => {
    let acc = 0;
    Object.keys(COLORS).forEach(k => {
      const v = (r.s || {})[k] || 0; if (!v) return;
      const y0 = y(acc), y1 = y(acc + v); acc += v;
      g += `<rect x="${(P + i * bw + bw * .18).toFixed(1)}" y="${y1.toFixed(1)}" width="${(bw * .64).toFixed(1)}" height="${Math.max(.8, y0 - y1).toFixed(1)}" rx="1.5" fill="${COLORS[k]}"><title>${r.d} · ${k}: ${v.toLocaleString()}</title></rect>`;
    });
  });
  const lab = i => `<text x="${(P + i * bw + bw / 2).toFixed(1)}" y="${H - 3}" text-anchor="middle">${rows[i].d.slice(5)}</text>`;
  g += [0, Math.floor(rows.length / 3), Math.floor(2 * rows.length / 3), rows.length - 1].map(lab).join('');
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Impressions per day by place, last ${rows.length} days">${g}</svg>`;
}

// --- derived numbers (all from the data above, nothing made up) ---
const hist = D.history || [];
function delta(key, days) {
  const pts = hist.filter(h => h[key] != null); if (pts.length < 2) return null;
  const last = pts[pts.length - 1], cut = new Date(last.d) - days * 864e5;
  const base = [...pts].reverse().find(h => new Date(h.d) <= cut);
  return base ? last[key] - base[key] : null;
}
const readers = D.free != null ? D.free + (m.active || 0) : null;
const d7 = day.slice(-7), d7imp = sum(d7, 'imp'), d7clk = sum(d7, 'clicks');
const surf = w.surfaces || {}, aud = w.audience || {};
const totS = Object.values(surf).reduce((a, b) => a + b, 0), totA = Object.values(aud).reduce((a, b) => a + b, 0);
const pull = (surf['Profile page'] || 0) + (surf['Search'] || 0), push = (surf['Feed'] || 0) + (surf['Notes'] || 0);
const bestDay = d7.reduce((b, r) => r.imp > (b ? b.imp : -1) ? r : b, null);

const insights = [];
if (totS) insights.push(push >= pull
  ? ['Reach', `<b>${pct(push, totS)}</b> of this week's impressions came from Feed and Notes: Substack is showing you to new readers.`]
  : ['Reach', `<b>${pct(pull, totS)}</b> of this week's impressions came from your profile and search: people already looking for you. Feed and Notes brought <b>${pct(push, totS)}</b>.`]);
if (totA) insights.push(['Audience', `<b>${n(aud['Unconnected'] || 0)}</b> of <b>${n(totA)}</b> people who saw your Notes don't follow or subscribe yet.`]);
if (bestDay && bestDay.imp) insights.push(['Best day', `<b>${bestDay.d.slice(5)}</b> had the most impressions this week: <b>${n(bestDay.imp)}</b> from ${n(bestDay.notes)} Notes.`]);
if (w.notes && !w.views && insights.length < 6) insights.push(['Notes', `<b>${n(w.notes)}</b> Notes in 7 days got <b>${n(w.likes)}</b> ${w.likes === 1 ? 'like' : 'likes'}, <b>${n(w.restacks)}</b> ${w.restacks === 1 ? 'restack' : 'restacks'} and <b>${n(w.replies)}</b> ${w.replies === 1 ? 'reply' : 'replies'}.`]);
if (m.active != null && !w.paid_notes) insights.push(['Money', `<b>${n(m.active)}</b> paying${m.cancelling ? `, <b>${m.cancelling}</b> cancelling at renewal` : ''}${m.past_due ? `, <b>${m.past_due}</b> failed payment` : ''}.`]);
const viralCard = (D.cards || []).find(c => c.tone === 'viral');
if (viralCard) insights.unshift(['Viral', `<b>"${esc(viralCard.first.slice(0, 60))}"</b> went far past your usual Note: score <b>${viralCard.score}</b> vs <b>${viralCard.usual ?? '–'}</b>. Write the next one in the same pattern.`, 'hot']);
const C = D.comments, IB = D.inbox;
if (w.paid_notes) { const top = (w.converters || [])[0];
  insights.unshift(['Money', `Your Notes made <b>${w.paid_notes}</b> paid ${w.paid_notes === 1 ? 'subscriber' : 'subscribers'}${w.revenue_notes && Object.keys(w.revenue_notes).length ? ' and <b>' + noteMoney(w.revenue_notes) + '</b>' : ''} this week${top ? `, the most from "${esc(top.first.slice(0, 50))}"` : ''}. Write the next one in that pattern.`, 'hot']); }
if (C && C.unanswered) insights.unshift(['Reply', `<b>${C.unanswered}</b> ${C.unanswered === 1 ? 'comment is' : 'comments are'} waiting for your answer. Replies keep readers coming back.`, 'hot']);
if (w.views && !(C && C.unanswered) && !viralCard) insights.push(['Clicks', `<b>${n(w.clicks || 0)}</b> link clicks from <b>${n(w.views)}</b> impressions (<b>${pct(w.clicks || 0, w.views)}</b>). Clicks are the step before a sign-up.`, 'hot']);
else if (w.views) insights.push(['Clicks', `<b>${n(w.clicks || 0)}</b> link clicks from <b>${n(w.views)}</b> impressions (<b>${pct(w.clicks || 0, w.views)}</b>).`]);

const statsAge = D.stats_at && !D.sample ? (Date.now() - new Date(D.stats_at.replace(' ', 'T') + (D.stats_at.includes('+') || D.stats_at.endsWith('Z') ? '' : 'Z'))) / 36e5 : 0;
const ago = h => h < 1 ? 'just now' : h < 24 ? Math.round(h) + 'h ago' : Math.round(h / 24) + 'd ago';
const nx = q.next;
function countdown(iso) {
  if (!iso) return '';
  const s = (new Date(iso) - Date.now()) / 1000; if (s <= 0) return 'due now';
  const dd = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600), mm = Math.floor(s % 3600 / 60);
  return 'in ' + (dd ? dd + 'd ' : '') + hh + 'h ' + String(mm).padStart(2, '0') + 'm';
}
const hook = t => { const e = esc(t), words = e.split(' '); if (words.length < 4) return e; const k = Math.min(words.length - 1, 3);
  return words.slice(0, k).join(' ') + ' <mark>' + words[k] + '</mark> ' + words.slice(k + 1).join(' '); };

function met(icon, color, label, unit, value, tags, series, f1, f2) {
  return `<div class="card met" style="--tint:${color}"><div class="h">${icon(color)}<b>${label}</b><small>${unit}</small></div>
    <div class="v">${value}</div><div class="tags" style="margin:0">${tags}</div>${typeof series === 'string' ? series : series.length ? spark(series, color) : '<div style="height:20px"></div>'}
    <div class="f"><div>${f1[0]}<b>${f1[1]}</b></div><div>${f2[0]}<b>${f2[1]}</b></div></div></div>`;
}
const tg = (label, v) => v == null ? '' : `<span class="tag ${v > 0 ? 'up' : ''}">${label} ${v > 0 ? '+' : ''}${Number(v).toLocaleString()}</span>`;
const startTag = '<span class="tag">Tracking starts today</span>';

document.getElementById('app').innerHTML = `
  ${D.error ? `<div class="banner">${esc(D.error)}</div>` : ''}
  ${stale ? `<div class="banner">Free subscribers were last typed in on ${esc(D.free_date)}. Update data/growth_sources.json from Substack.</div>` : ''}
  <header class="top">
    <div class="brand"><b>Note<i>Desk</i></b><span>Substack Notes</span></div>
    <nav class="tabs" aria-label="Sections"><a class="on" href="#overview">Overview</a><a href="#reach">Reach</a><a href="#review">Review</a><a href="#talk">Comments</a><a href="#money">Money</a></nav>
    <div class="pills">${D.sample ? '<span class="st sample" title="Made-up numbers to show what NoteDesk tracks. Not anyone\'s real results.">Sample data</span>' : ''}
      <span class="st ${D.sample ? '' : statsAge > 6 ? 'warn' : ''}">Stats ${D.sample ? 'fresh' : D.stats_at ? ago(statsAge) : 'not fetched'}</span>
      <span class="st ${m.active == null ? 'off' : ''}">Stripe ${m.active == null ? 'off' : 'on'}</span>
      <span class="st acct" title="NoteDesk refuses to schedule on any other account">@${esc(D.handle)} only</span>
      <span class="st ${q.scheduled ? '' : 'off'}">${q.scheduled} scheduled</span>
    </div>
    <button class="btn" id="copy" type="button" title="Copies this week's numbers as plain text to paste into Claude">Copy for Claude</button>
    <div class="clock"><small id="cd"></small><b id="ck" class="num"></b></div>
  </header>

  <section class="hero" id="overview">
    <div class="card">${L ? `<div class="latest">
      <div class="cover"><span class="no">Note #${n(L.num)}</span><div class="hd">${hook(L.first)}</div>
        <span class="live">${L.revenue && Object.keys(L.revenue).length ? '💰 made ' + noteMoney(L.revenue) : L.paid ? '💰 ' + L.paid + ' paid ' + (L.paid === 1 ? 'subscriber' : 'subscribers') : L.score != null ? 'score ' + n(L.score) : n(L.likes + L.restacks + L.replies) + ' reactions'}</span><div class="by"><span>@${esc(D.handle)}</span><span>${esc(L.when)}</span></div></div>
      <div><div class="eyebrow">${esc(L.label || 'Latest Note')}${L.of ? ` · top of ${n(L.of)}` : ''}</div>
        <div class="title">${L.url && L.url !== '#' ? `<a href="${esc(L.url)}" target="_blank" rel="noopener" style="text-decoration:none">${esc(L.first)}</a>` : esc(L.first)}</div>
        <span class="when">Posted ${esc(L.when)}${D.sample ? '' : ' ET'}</span>
        <div class="chips">
          <div class="chip">Impressions <b>${n(L.imp)}</b></div>
          <div class="chip">Usual <b>${L.avg ? n(L.avg) : '<span class="na">–</span>'}</b></div>
          <div class="chip">Likes <b>${n(L.likes)}</b></div>
          <div class="chip">Restacks <b>${n(L.restacks)}</b></div>
          <div class="chip">Replies <b>${n(L.replies)}</b></div>
          <div class="chip">Link clicks <b>${n(L.clicks)}</b></div>
          <div class="chip" style="${L.paid ? 'background:var(--okbg);color:var(--ok)' : ''}">Paid subs <b>${n(L.paid)}</b></div>
          <div class="chip">Free subs <b>${n(L.free)}</b></div>
          <div class="chip" style="${L.revenue && Object.keys(L.revenue).length ? 'background:var(--okbg);color:var(--ok)' : ''}">Made <b>${noteMoney(L.revenue)}</b></div>
          <div class="chip">New followers <b>${n(L.followers ?? null)}</b></div>
        </div>
        <div class="next">${nx ? `<span>Next up</span><b>${esc(nx.when)}</b><span>${esc(countdown(nx.iso))}</span><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%">${esc(nx.first)}</span>` : '<span>Nothing queued. Approve a Note in the queue folder.</span>'}</div>
      </div></div>` : '<div class="eyebrow">Latest Note</div><p class="note">Your latest Note shows here after NoteDesk fetches your Note stats.</p>'}
    </div>

    <div class="card">
      <div class="row"><div class="k">Notes impressions</div><span class="note" style="margin:0">last 7 days</span></div>
      <div class="big">${n(w.views)}</div>
      <div class="tags"><span class="tag">${pl(w.notes, 'Note')}</span><span class="tag">${pl(w.likes, 'like')}</span><span class="tag">${pl(w.restacks, 'restack')}</span><span class="tag">${pl(w.clicks, 'link click')}</span><span class="tag">${n(readers)} readers</span></div>
      <div class="row" style="margin-bottom:4px"><span class="note" style="margin:0">Impressions per day · last ${chartDays.length} days</span>
        <div class="legend">${Object.keys(COLORS).map(k => `<span><i style="background:${COLORS[k]}"></i>${k}</span>`).join('')}</div></div>
      ${stacked(chartDays)}
    </div>

    <div class="card ins"><div class="row"><h2 style="margin:0">Insights</h2><span class="note" style="margin:0">from the last 7 days</span></div>
      <ul>${insights.slice(0, 6).map(([t, h, hot]) => `<li class="${hot || ''}"><span>${t}</span><div>${h}</div></li>`).join('') || '<li><span>Start</span><div>Insights appear after NoteDesk fetches your first Note stats.</div></li>'}</ul>
    </div>
  </section>

  <section class="mets" aria-label="Key numbers">
    ${met(ic.sub, '#ff5a1f', 'New subscribers', '7 days', delta('free', 7) == null ? '<span class="na">–</span>' : (delta('free', 7) > 0 ? '+' : '') + n(delta('free', 7)), delta('free', 30) == null ? startTag : tg('30 days', delta('free', 30)), hist.map(h => h.free), ['Free total', n(D.free)], ['Typed on', D.free_date ? new Date(D.free_date + 'T12:00').toLocaleDateString('en-US', {month: 'short', day: 'numeric'}) : (D.sample ? 'weekly' : '–')])}
    ${met(ic.paid, '#16a34a', 'Paid members', 'Stripe', n(m.active), (m.new_7d != null ? tg('new 7 days', m.new_7d) || '<span class="tag">No new this week</span>' : '<span class="tag">Stripe not connected</span>') + (w.paid_notes ? `<span class="tag up">💰 ${w.paid_notes} from Notes${w.revenue_notes && Object.keys(w.revenue_notes).length ? ', ' + noteMoney(w.revenue_notes) : ''}</span>` : ''), hist.map(h => h.paid), ['From Notes, 7 days', n(w.paid_notes ?? null)], ['Lost, 7 days', n(m.lost_7d ?? null)])}
    ${met(ic.cash, '#0ea5e9', 'Revenue', 'monthly', `<span style="font-size:${m.mrr && Object.keys(m.mrr).length > 1 ? 19 : 26}px">${money(m.mrr)}</span>`, '<span class="tag">Per currency, never added</span>', m.mrr && Object.keys(m.mrr).length ? '<ul class="mini">' + Object.entries(m.mrr).map(([c, v]) => `<li><span>${c}</span><b>${cur(v, c)}</b></li>`).join('') + '</ul>' : [], ['Added, 7 days', m.new_mrr_7d && Object.keys(m.new_mrr_7d).length ? '+' + money(m.new_mrr_7d) : (m.new_7d === 0 ? '0' : '–')], ['Lost, 7 days', m.lost_mrr_7d && Object.keys(m.lost_mrr_7d).length ? '−' + money(m.lost_mrr_7d) : (m.lost_7d === 0 ? '0' : '–')])}
    ${met(ic.talk, '#e1306c', 'New comments', '7 days', C ? n(C.new) : '<span class="na">–</span>', C ? (C.unanswered ? `<span class="tag" style="background:var(--badbg);color:var(--bad);font-weight:700">${C.unanswered} not answered</span>` : '<span class="tag up">All answered</span>') : '<span class="tag">Run hub/comments.py</span>', [], ['On Notes', C ? n(C.notes) : '–'], ['On posts', C ? n(C.posts) : '–'])}
    ${met(ic.dm, '#f59e0b', 'New DMs', '7 days', IB ? n(IB.new) : '<span class="na">–</span>', IB ? (IB.unanswered ? `<span class="tag" style="background:var(--badbg);color:var(--bad);font-weight:700">${IB.unanswered} not answered</span>` : '<span class="tag up">All answered</span>') : '<span class="tag">Not connected yet</span>', [], ['Updated', IB ? esc(IB.date) : '–'], ['Source', IB ? 'inbox.json' : 'Inbox tab, coming'])}
    ${met(ic.note, '#ef4444', 'Notes', '7 days', n(w.notes), `<span class="tag">${n(sum(day, 'notes'))} in 30 days</span>`, day.map(r => r.notes), ['Likes', n(w.likes)], ['Replies', n(w.replies)])}
    ${met(ic.eye, '#3b82f6', 'Impressions', '7 days', n(w.views), `<span class="tag">${n(sum(day, 'imp'))} in 30 days</span>`, day.map(r => r.imp), ['Per Note', w.notes && w.views != null ? n(Math.round(w.views / w.notes)) : '–'], ['Restacks', n(w.restacks)])}
    ${met(ic.click, '#8b5cf6', 'Link clicks', '7 days', n(w.clicks), `<span class="tag">${w.views ? pct(w.clicks || 0, w.views) + ' of impressions' : 'Needs Note stats'}</span>`, day.map(r => r.clicks), ['30 days', n(sum(day, 'clicks'))], ['Profile visits', n((w.kinds || {})['Profile visit'] || 0)])}
  </section>

  <div class="two" id="reach">
    <div class="card"><h2>Where your Notes were seen</h2>${bars(w.surfaces, 'Impressions by place. Feed and Notes mean Substack is showing you to new readers.')}</div>
    <div class="card"><h2>Who saw them</h2>${bars(w.audience, 'Unique people by type. Unconnected = not following or subscribed yet.')}
      ${Object.keys(w.kinds || {}).length ? '<p class="note">What they did: ' + Object.entries(w.kinds).map(([k, v]) => esc(k).toLowerCase() + ' ' + n(v)).join(' · ') + '</p>' : ''}</div>
  </div>
  <div class="card" style="margin-bottom:14px" id="review"><h2>Review cards</h2>
    <p class="note" style="margin:-4px 0 12px">Each Note on day 1, 3 and 7, compared with your usual Note at the same age. Score = likes + 2 × restacks + 2 × replies; while your usual score is 0, impressions are compared instead. <b>Went viral</b> = 5× usual · <b>Do more</b> = 2× · <b>Rework</b> = half or less.</p>
    <div class="cards">${D.cards.filter(c => !quietCard(c)).map(c => `<div class="rc ${c.tone === 'viral' ? 'viral' : ''}"><span class="pill ${c.tone}">${c.tone === 'viral' ? '🔥 ' : ''}${esc(c.verdict)}</span><div class="t">${esc(c.first)}</div>
      ${c.paid || c.free ? `<div class="nums" style="color:var(--ok);font-weight:700">💰 ${c.revenue && Object.keys(c.revenue).length ? 'made ' + noteMoney(c.revenue) + ' · ' : ''}${n(c.paid)} paid · ${n(c.free)} free subscriptions</div>` : ''}
      <div class="nums">${c.label} · ${pl(c.likes, 'like')} · ${pl(c.restacks, 'restack')} · ${pl(c.replies, 'reply', 'replies')}</div>
      ${c.views != null ? `<div class="nums">${pl(c.views, 'impression')}${c.avg ? ' (your average ' + n(c.avg) + ')' : ''}${c.clicks ? ' · ' + pl(c.clicks, 'link click') : ''}</div>` : ''}
      <div class="nums">${c.basis === 'impressions' ? `Compared on impressions: ${n(c.views)} vs usual ${n(Math.round(c.avg))}` : `Score ${c.score}${c.usual != null ? ' vs usual ' + c.usual : ''}`}${c.url !== '#' ? ` · <a href="${esc(c.url)}" target="_blank" rel="noopener">open</a>` : ''}</div></div>`).join('') || (D.cards.length ? '' : '<p class="na">Cards appear one day after a Note posts.</p>')}</div>
    ${D.cards.filter(quietCard).length ? `<details class="quiet"><summary>${D.cards.filter(quietCard).length} more ${D.cards.filter(quietCard).length === 1 ? 'card' : 'cards'}</summary><ul class="list" style="margin-top:8px">${D.cards.filter(quietCard).map(c => `<li><time>${esc(c.label)}</time><span class="pill ${c.tone}" style="flex:none">${esc(c.verdict)}</span><span>${c.url !== '#' ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.first)}</a>` : esc(c.first)}</span></li>`).join('')}</ul></details>` : ''}</div>
  <div class="two" id="talk">
    <div class="card"><h2>Comments waiting for you</h2>
      <p class="note" style="margin-top:0">${C ? `${n(C.new)} new in ${C.days} days · ${n(C.unanswered)} not answered${C.errors && C.errors.length ? ' · could not read ' + esc(C.errors.join('; ')) : ''}` : 'Run python3 hub/comments.py (the queue server does it every hour).'}</p>
      <ul class="cm">${C && C.open.length ? C.open.map(i => `<li><small>${esc(i.kind)} · ${esc(i.where)}</small><a href="${esc(i.url)}" target="_blank" rel="noopener"><b>${esc(i.who)}:</b> ${esc(i.text)}</a></li>`).join('') : `<li class="na">${C ? 'Nothing waiting. Every comment has an answer.' : 'No comments collected yet.'}</li>`}</ul></div>
    <div class="card"><div class="row"><h2 style="margin:0">For Claude</h2><button class="btn" id="copy2" type="button">Copy</button></div>
      <p class="note">The week in plain text: best Note, verdicts, comments to answer, money per currency. Paste it into Claude, or point Claude Code at <code>data/claude-brief.md</code> (rewritten every time the dashboard updates).</p>
      <details><summary>Show the brief</summary><pre class="brief">${esc(D.brief)}</pre></details></div>
  </div>
  <div class="two">
    <div class="card"><h2>Queue</h2><p class="note" style="margin-top:0">${q.approved_count} approved and waiting · ${q.scheduled} scheduled</p>
      <ul class="list">${q.approved.map(a => `<li><time>${esc(a.when)}</time><span>${esc(a.first)}</span></li>`).join('') || '<li class="na">Nothing waiting. Approve Notes in the queue folder.</li>'}</ul></div>
    <div class="card" id="money"><h2>Platform by platform</h2><div class="scroll"><table class="tbl">
      <thead><tr><th>Platform</th><th>Posts</th><th>Reach</th><th>Free sign-ups</th><th>Paid</th><th>Sign-ups that paid</th></tr></thead>
      <tbody>${D.rows.map(r => `<tr><td><b>${esc(r.name)}</b></td><td>${n(r.sent)}</td><td>${n(r.reach)}</td><td>${n(r.free)}</td><td>${n(r.paid)}</td>
        <td>${r.paid != null && r.free ? (100 * r.paid / r.free).toFixed(1) + '%' : '<span class="na">–</span>'}</td></tr>`).join('') || '<tr><td colspan="6" class="na">Fill data/growth_sources.json from Substack → Stats → Growth sources.</td></tr>'}</tbody></table></div></div>
  </div>
  <p class="foot">NoteDesk · runs on your computer · nothing posts without your click${D.sample ? ' · sample data: made-up numbers, not anyone\'s real results' : ' · numbers ' + esc(D.asof)}</p>
`;
function bars(o, hint) {
  const e = Object.entries(o || {}).filter(x => x[1]), max = Math.max(1, ...e.map(x => x[1]));
  if (!e.length) return '<p class="note">Appears after NoteDesk fetches your Note stats.</p>';
  return `<p class="note" style="margin:-4px 0 10px">${hint}</p>` + e.map(([k, v]) => `<div style="display:grid;grid-template-columns:110px 1fr 56px;gap:8px;align-items:center;font-size:13px;margin:6px 0">
    <span><i style="display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:${COLORS[k] || 'var(--accent)'}"></i>${esc(k)}</span><span style="background:var(--soft);border-radius:5px;height:10px;overflow:hidden"><i style="display:block;height:100%;width:${(100 * v / max).toFixed(1)}%;background:${COLORS[k] || 'var(--accent)'};border-radius:5px"></i></span>
    <span style="text-align:right;font-variant-numeric:tabular-nums">${n(v)}</span></div>`).join('');
}
function tick() {
  const tz = D.tz || 'America/New_York', now = new Date();
  document.getElementById('ck').textContent = now.toLocaleTimeString('en-US', {timeZone: tz, hour: '2-digit', minute: '2-digit', hour12: false});
  document.getElementById('cd').textContent = now.toLocaleDateString('en-US', {timeZone: tz, weekday: 'short', month: 'short', day: 'numeric'}) + ' · ' + (tz.split('/').pop().replace('_', ' '));
}
tick(); setInterval(tick, 30000);
for (const id of ['copy', 'copy2']) document.getElementById(id).addEventListener('click', async e => {
  const b = e.currentTarget, was = b.textContent;
  try { await navigator.clipboard.writeText(D.brief); b.textContent = 'Copied'; }
  catch { const t = document.createElement('textarea'); t.value = D.brief; document.body.append(t); t.select(); document.execCommand('copy'); t.remove(); b.textContent = 'Copied'; }
  setTimeout(() => b.textContent = was, 1600);
});
</script></body></html>
"""


def money_by_note(days=30):
    """Notes from the last `days` days that Substack credits with money or subscribers: {note id: {...}}.
    The extension compares this with what it saw last time and tells you when a Note makes money."""
    notes, now = load_notes().get("notes", {}), datetime.now(timezone.utc)
    out = {}
    for nid, n in notes.items():
        if now - ts(n["date"]) > timedelta(days=days):
            continue
        paid, free = conversions(n)
        rev = revenue(n)
        if paid or free or rev:
            out[nid] = {"first": n["first"], "url": n["url"], "paid": paid, "free": free, "revenue": rev}
    return out


def summary(d):
    """The short version for the extension's side panel."""
    w, m, c, q, L = d["week"], d.get("money") or {}, d.get("comments") or {}, d["queue"], d.get("latest")
    tz = ZoneInfo(d.get("tz") or "America/New_York")
    today = datetime.now(tz).strftime("%Y-%m-%d")
    today_n = sum(1 for a in q.get("approved", []) if str(a.get("when", "")).startswith(today))
    return {"sample": d.get("sample"), "handle": d.get("handle"), "best": L, "week": {k: w.get(k) for k in (
                "notes", "views", "likes", "restacks", "replies", "clicks", "paid_notes", "free_notes", "revenue_notes", "followers_notes")},
            "paid": m.get("active"), "paid_new_7d": m.get("new_7d"), "mrr": m.get("mrr"),
            "comments_new": c.get("new"), "unanswered": c.get("unanswered"), "open": (c.get("open") or [])[:3],
            "dms": (d.get("inbox") or {}).get("new"), "dms_unanswered": (d.get("inbox") or {}).get("unanswered"),
            "queue_waiting": q.get("approved_count"), "scheduled": q.get("scheduled"), "today": today_n, "next": q.get("next"),
            "money_by_note": {} if d.get("sample") else money_by_note(), "brief": brief(d)}


def brief(d):
    """The week in plain text for Claude (or any AI): paste it in, or point Claude at data/claude-brief.md."""
    num = lambda v: "unknown" if v is None else f"{v:,}" if isinstance(v, int) else str(v)
    w, m, q, L, c, ib = d["week"], d.get("money") or {}, d["queue"], d.get("latest"), d.get("comments"), d.get("inbox")
    lines = [f"# NoteDesk brief: @{d.get('handle')} on Substack", "",
             ("SAMPLE DATA: made-up numbers, not real results." if d.get("sample") else f"Numbers as of {d.get('asof')}. Note stats collected {d.get('stats_at') or 'never'} (UTC)."),
             "Use only these numbers. Anything marked unknown was not collected; don't guess it.", "",
             "## Last 7 days",
             f"- Notes posted: {num(w.get('notes'))}. Likes {num(w.get('likes'))}, restacks {num(w.get('restacks'))}, replies {num(w.get('replies'))}.",
             f"- Impressions: {num(w.get('views'))}. Link clicks: {num(w.get('clicks'))}.",
             f"- Where seen: " + (", ".join(f"{k} {v:,}" for k, v in (w.get('surfaces') or {}).items()) or "unknown") + ".",
             f"- Who saw them: " + (", ".join(f"{k} {v:,}" for k, v in (w.get('audience') or {}).items()) or "unknown") + "."]
    if L:
        lines += ["", f"## {L.get('label', 'Latest Note')}", f"\"{L['first']}\" ({L['when']}, {L['url']})",
                  f"- Likes {num(L.get('likes'))}, restacks {num(L.get('restacks'))}, replies {num(L.get('replies'))}, impressions {num(L.get('imp'))} "
                  f"(usual {num(L.get('avg'))}), link clicks {num(L.get('clicks'))}."]
    if d.get("cards"):
        lines += ["", "## Review cards (day 1, 3 and 7 vs your usual Note)"]
        quiet = [k for k in d["cards"] if k["tone"] == "neutral"]
        shown = [k for k in d["cards"] if k["tone"] != "neutral"] + quiet[:3]
        usual = lambda v: "not enough Notes yet" if v is None else f"{v:g}"
        lines += [f"- {k['verdict']}: \"{k['first']}\" ({k['label']}, score {k['score']} vs usual {usual(k['usual'])})" for k in shown]
        if len(quiet) > 3:
            lines.append(f"- {len(quiet) - 3} more Notes about usual or with no reactions yet.")
    cur = lambda o: ", ".join(f"{k} {v:,.0f}" for k, v in (o or {}).items()) or "none"
    lines += ["", "## Money this week",
              f"- Paid subscribers Substack credits to a Note (Note stats): {num(w.get('paid_notes'))}; free: {num(w.get('free_notes'))}; new followers: {num(w.get('followers_notes'))}.",
              f"- Money Substack credits to Notes: {cur(w.get('revenue_notes'))} (per currency; 'SUBSTACK' = the currency your Substack reports in)."]
    lines += [f"  - \"{x['first']}\": made {cur(x.get('revenue'))}, {x['paid']} paid, {x['free']} free ({x['url']})" for x in w.get("converters") or []]
    if m.get("new_7d") is not None:
        lines += [f"- New paid in Stripe: {m['new_7d']}, adding {cur(m.get('new_mrr_7d'))} a month. Joined on: {', '.join(m.get('new_days_7d') or []) or 'none'}.",
                  f"- Lost in Stripe: {num(m.get('lost_7d'))}, taking away {cur(m.get('lost_mrr_7d'))} a month.",
                  "- Money is per currency: never add currencies together. A join on the same day as a Note is not proof the Note caused it; only Note stats credit a Note."]
    else:
        lines.append("- Stripe not connected: new and lost paid members unknown.")
    lines += ["", "## Readers and money",
              f"- Free subscribers: {num(d.get('free'))} (typed from Substack on {d.get('free_date') or 'unknown'}).",
              f"- Paid members (Stripe): {num(m.get('active'))}; new in 7 days: {num(m.get('new_7d'))}; cancelling at renewal: {num(m.get('cancelling'))}; failed payment: {num(m.get('past_due'))}. Comps aren't in Stripe.",
              f"- Paid sign-ups Substack credits to Notes (Growth sources, 30 days): {num(d.get('paid_from_notes'))}.",
              "- Monthly revenue before fees, per currency (never add them together): " + (", ".join(f"{k} {v:,.0f}" for k, v in (m.get('mrr') or {}).items()) or "unknown") + "."]
    lines += ["", "## Conversations"]
    if c:
        lines.append(f"- New comments in {c['days']} days: {c['new']} ({c['notes']} on Notes, {c['posts']} on posts). Not answered yet: {c['unanswered']}.")
        lines += [f"  - {i['who']} on \"{i['where']}\": \"{i['text']}\" ({i['url']})" for i in c["open"]]
    else:
        lines.append("- Comments: not collected yet (python3 hub/comments.py).")
    lines.append(f"- New DMs: {num(ib.get('new'))}, not answered: {num(ib.get('unanswered'))} (as of {ib.get('date')})." if ib else "- DMs: not connected yet.")
    nx = q.get("next")
    lines += ["", "## Queue", f"- {q['approved_count']} approved and waiting, {q['scheduled']} scheduled."
              + (f" Next: {nx['when']} \"{nx['first']}\"." if nx else "")]
    lines += ["", "## Ask Claude", "- What made the best Note work, and which three Notes should I write next in the same pattern?",
              "- Draft replies to the unanswered comments in my voice (I approve each one).",
              "- Which numbers above moved the wrong way, and what is the one change to try this week?"]
    return "\n".join(lines) + "\n"


def render(data, title):
    data = dict(data, brief=brief(data))
    if not data.get("sample"):
        DATA.mkdir(exist_ok=True)
        (DATA / "claude-brief.md").write_text(data["brief"])
    return PAGE.replace("__TITLE__", title).replace("__DATA__", json.dumps(data).replace("</", "<\\/"))


def main():
    sample = "--sample" in sys.argv
    out = ROOT / ("dashboard-sample.html" if sample else "dashboard.html")
    out.write_text(render(sample_data() if sample else real_data(), "NoteDesk Sample" if sample else "NoteDesk Dashboard"))
    print(f"wrote {out.name}")


if __name__ == "__main__":
    main()
