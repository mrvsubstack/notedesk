"""The NoteDesk dashboard: subscribers, Notes and their stats, review cards, your queue and money, on one page.

    open http://127.0.0.1:8790/dashboard while the queue server runs   (live)
    python3 hub/dashboard.py            # or write it to dashboard.html once
    python3 hub/dashboard.py --sample   # made-up numbers -> dashboard-sample.html

Review cards: 1, 3 and 7 days after a Note posts, it's compared with your other Notes at the same age.
Score = likes + 2 x restacks + 2 x replies. Twice your usual score or more: "Do more like this".
Half or less: "Rework or drop". Views are added when Substack shows them.
"""
import json, statistics, sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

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
    return (n.get("views") or {}).get("summary") or {}


def add_up(notes, key):
    out = {}
    for n in notes:
        for k, v in (summ(n).get(key) or {}).items():
            out[k] = out.get(k, 0) + (v or 0)
    return dict(sorted(out.items(), key=lambda x: -x[1]))


def review_cards(notes, now):
    cards = []
    for days, label in CHECKPOINTS:
        peers = [score(s) for n in notes.values() if (s := at_age(n, days))]
        usual = statistics.median(peers) if len(peers) >= 5 else None
        for nid, n in notes.items():
            s = at_age(n, days)
            if not s or now - ts(s[0]) > timedelta(days=7):
                continue  # only fresh cards
            sc = score(s)
            if usual is None:
                verdict, tone = "Not enough Notes yet to compare", "neutral"
            elif sc == 0 and usual == 0:
                verdict, tone = "No reactions yet (same as usual)", "neutral"
            elif sc >= max(2 * usual, 1):
                verdict, tone = "Do more like this", "good"
            elif sc <= usual / 2:
                verdict, tone = "Rework or drop this angle", "bad"
            else:
                verdict, tone = "About usual", "neutral"
            sm = summ(n)
            views, clicks, avg = sm.get("impressions"), (sm.get("kinds") or {}).get("Link click"), sm.get("average")
            cards.append({"clicks": clicks, "avg": avg, "label": label, "first": n["first"], "url": n["url"], "likes": s[1], "restacks": s[2],
                          "replies": s[3], "score": sc, "usual": usual, "views": views, "verdict": verdict, "tone": tone,
                          "when": s[0]})
    tone_rank = {"good": 0, "bad": 1, "neutral": 2}
    return sorted(cards, key=lambda c: (tone_rank[c["tone"]], c["when"]), reverse=False)[:12]


def queue_summary(cfg):
    from note_format import parse  # same parser as the queue
    q = ROOT / cfg.get("queue_dir", "queue")
    up, sched = [], 0
    for p in sorted(q.glob("*.md")):
        got = parse(p)
        if not got:
            continue
        head, body = got
        if head.get("status") == "approved":
            up.append({"when": head.get("when"), "first": body.strip().split("\n")[0].replace("**", "")[:90]})
        elif head.get("status") == "scheduled":
            sched += 1
    return {"approved": up[:6], "approved_count": len(up), "scheduled": sched}


def remember_subscribers(free, paid):
    hist_path = DATA / "history.json"
    hist = funnel.load(hist_path, {})
    hist[date.today().isoformat()] = {"free": free, "paid": paid}
    DATA.mkdir(exist_ok=True)
    hist_path.write_text(json.dumps(hist, indent=1))
    return [{"d": d, **v} for d, v in sorted(hist.items())][-60:]


def real_data():
    cfg = funnel.load(ROOT / "config.json", {})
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
                     "kinds": add_up(week, "kinds"), "surfaces": add_up(week, "surfaces"), "audience": add_up(week, "audience")},
            "cards": review_cards(notes, now), "queue": queue_summary(cfg)}


def sample_data():
    f = funnel.sample_data()
    hist = [{"d": (date(2031, 1, 1) + timedelta(days=7 * i)).isoformat(), "free": 11000 + 140 * i, "paid": 30 + i} for i in range(9)]
    card = lambda label, first, l, r, rp, v, verdict, tone: {"clicks": v // 60, "avg": 880, "label": label, "first": first, "url": "#", "likes": l, "restacks": r,
                                                            "replies": rp, "score": l + 2 * r + 2 * rp, "usual": 12, "views": v,
                                                            "verdict": verdict, "tone": tone}
    return {"sample": True, "handle": "yourhandle", "asof": "sample", "stats_at": "sample", "free": 12000, "free_date": None,
            "money": f["money"], "error": None, "rows": f["rows"], "history": hist,
            "week": {"notes": 21, "likes": 340, "restacks": 41, "replies": 57, "views": 18400, "clicks": 260,
                     "kinds": {"Like": 340, "Link click": 260, "Profile visit": 120, "Restack": 41},
                     "surfaces": {"Feed": 9800, "Notes": 4100, "Profile page": 2300, "Notifications": 1400, "Search": 800},
                     "audience": {"Unconnected": 6200, "Followers": 3900, "Subscribers": 2100}},
            "cards": [card("Day 3", "YOUR FIRST LINE DECIDES WHETHER ANYONE READS THE SECOND.", 48, 9, 6, 3100, "Do more like this", "good"),
                      card("Day 1", "THE PROMPT I USE BEFORE EVERY DRAFT.", 15, 1, 2, 900, "About usual", "neutral"),
                      card("Day 7", "WHY I STOPPED POSTING THREADS.", 3, 0, 0, 260, "Rework or drop this angle", "bad")],
            "queue": {"approved": [{"when": "2031-01-05 09:00", "first": "YOUR FIRST LINE DECIDES WHETHER ANYONE READS THE SECOND."},
                                   {"when": "2031-01-05 13:00", "first": "LONG PROMPTS GO IN A CODE BLOCK."}],
                      "approved_count": 2, "scheduled": 14}}


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#f4f5f7;--card:#fff;--line:#e4e6eb;--fg:#15171c;--muted:#666c78;--soft:#f1f2f5;--accent:#ff5a1f;--ok:#15803d;--okbg:#e7f6ec;--bad:#b42318;--badbg:#fdecea;--warnbg:#fff4d6;--warn:#7a4b00}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0e1013;--card:#171a1f;--line:#272b33;--fg:#eceef2;--muted:#9aa0ab;--soft:#1e2229;--ok:#4ade80;--okbg:#10291b;--bad:#f87171;--badbg:#2e1414;--warnbg:#2e240f;--warn:#f5cf7a;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#0e1013;--card:#171a1f;--line:#272b33;--fg:#eceef2;--muted:#9aa0ab;--soft:#1e2229;--ok:#4ade80;--okbg:#10291b;--bad:#f87171;--badbg:#2e1414;--warnbg:#2e240f;--warn:#f5cf7a;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 -apple-system,system-ui,sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding-block:20px 48px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1{font-size:24px;margin:0;letter-spacing:-.02em} h2{font-size:16px;margin:0 0 10px}
.sub{color:var(--muted);margin:4px 0 16px}
.banner{background:var(--warnbg);color:var(--warn);border-radius:10px;padding:10px 14px;margin-bottom:14px;font-weight:600}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));margin-bottom:14px}
.two{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));margin-bottom:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;min-width:0}
.k{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;font-weight:700}
.v{font-size:28px;font-weight:800;letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin-top:4px}
.v small{font-size:13px;color:var(--muted);font-weight:500}
.note{color:var(--muted);font-size:12.5px;margin-top:6px}
.na{color:var(--muted)}
.rc{border:1px solid var(--line);border-radius:12px;padding:12px;display:flex;flex-direction:column;gap:6px;min-width:0}
.rc .t{font-weight:600;font-size:13px;overflow-wrap:anywhere}
.rc .nums{font-size:12.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.pill{align-self:flex-start;font-size:12px;font-weight:700;border-radius:999px;padding:2px 9px;background:var(--soft);color:var(--muted)}
.pill.good{background:var(--okbg);color:var(--ok)} .pill.bad{background:var(--badbg);color:var(--bad)}
.cards{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}
.list{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:8px}
.list li{display:flex;gap:10px;font-size:13px;min-width:0}
.list time{font-variant-numeric:tabular-nums;color:var(--muted);white-space:nowrap}
.list span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tbl{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
.tbl th,.tbl td{padding:8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
.tbl th:first-child,.tbl td:first-child{text-align:left} .tbl th{font-size:12px;color:var(--muted);font-weight:600}
.scroll{overflow-x:auto}
svg text{fill:var(--muted);font-size:11px}
a{color:inherit}
</style></head><body><div class="wrap" id="app"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const n = v => v === null || v === undefined ? '<span class="na">–</span>' : Number(v).toLocaleString();
const cur = (v, c) => new Intl.NumberFormat(undefined, {style: 'currency', currency: c, maximumFractionDigits: 0}).format(v);
const money = o => !o ? '<span class="na">–</span>' : Object.entries(o).map(([c, v]) => cur(v, c)).join('<span class="na"> + </span>');
const m = D.money, w = D.week, q = D.queue;
const stale = D.free_date && !D.sample && (Date.now() - new Date(D.free_date)) / 864e5 > 7;
function bars(o, hint) {
  const e = Object.entries(o || {}), max = Math.max(1, ...e.map(x => x[1]));
  if (!e.length) return '<p class="note">Appears after NoteDesk fetches your Note stats.</p>';
  return `<p class="note" style="margin:-4px 0 10px">${hint}</p>` + e.map(([k, v]) => `<div style="display:grid;grid-template-columns:110px 1fr 56px;gap:8px;align-items:center;font-size:13px;margin:5px 0">
    <span>${esc(k)}</span><span style="background:var(--soft);border-radius:4px;height:10px;overflow:hidden"><i style="display:block;height:100%;width:${(100 * v / max).toFixed(1)}%;background:var(--accent)"></i></span>
    <span style="text-align:right;font-variant-numeric:tabular-nums">${n(v)}</span></div>`).join('');
}
function chart(h) {
  const pts = h.filter(x => x.free != null);
  if (pts.length < 2) return '<p class="note">The line appears after two weekly entries of free subscribers.</p>';
  const W = 520, H = 120, P = 28, lo = Math.min(...pts.map(x => x.free)), hi = Math.max(...pts.map(x => x.free));
  const x = i => P + i * (W - 2 * P) / (pts.length - 1), y = v => H - 18 - (hi === lo ? 0.5 : (v - lo) / (hi - lo)) * (H - 36);
  const d = pts.map((p, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(p.free).toFixed(1)).join(' ');
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Free subscribers over time"><path d="${d}" fill="none" stroke="var(--accent)" stroke-width="2.5"/>
    <circle cx="${x(pts.length - 1)}" cy="${y(pts[pts.length - 1].free)}" r="4" fill="var(--accent)"/>
    <text x="${P}" y="${H - 2}">${pts[0].d}</text><text x="${W - P}" y="${H - 2}" text-anchor="end">${pts[pts.length - 1].d}</text>
    <text x="4" y="${y(hi) + 4}">${hi.toLocaleString()}</text><text x="4" y="${y(lo) - 6}">${lo.toLocaleString()}</text></svg>`;
}
document.getElementById('app').innerHTML = `
  ${D.sample ? '<div class="banner">Sample data. These are made-up numbers to show what NoteDesk tracks. They are not anyone\'s real results.</div>' : ''}
  ${D.error ? `<div class="banner">${esc(D.error)}</div>` : ''}
  ${stale ? `<div class="banner">Free subscribers were last typed in on ${esc(D.free_date)}. Update data/growth_sources.json from Substack.</div>` : ''}
  <h1>NoteDesk</h1>
  <p class="sub">@${esc(D.handle)}${D.sample ? '' : ` · numbers ${esc(D.asof)} · Note stats ${esc((D.stats_at || 'not collected yet').replace('T', ' ').slice(0, 16))} UTC`}</p>
  <div class="grid">
    <div class="card"><div class="k">Free subscribers</div><div class="v">${n(D.free)}</div><div class="note">${D.sample ? 'Typed weekly from Substack' : 'Typed from Substack' + (D.free_date ? ' on ' + esc(D.free_date) : '')}</div></div>
    <div class="card"><div class="k">Paid members</div><div class="v">${n(m.active)}</div><div class="note">From Stripe${m.cancelling ? ' · ' + m.cancelling + ' cancelling at renewal' : ''}${m.past_due ? ' · ' + m.past_due + ' payment failed' : ''}. Comps aren't in Stripe.</div></div>
    <div class="card"><div class="k">Monthly revenue</div><div class="v" style="font-size:${m.mrr && Object.keys(m.mrr).length > 1 ? 21 : 28}px">${money(m.mrr)}</div><div class="note">Before fees, per currency</div></div>
    <div class="card"><div class="k">Notes, last 7 days</div><div class="v">${n(w.notes)}</div><div class="note">${n(w.likes)} likes · ${n(w.restacks)} restacks · ${n(w.replies)} replies</div></div>
    <div class="card"><div class="k">Impressions, last 7 days</div><div class="v">${n(w.views)}</div><div class="note">${w.views == null ? 'Open NoteDesk on a Substack tab to fetch them from Substack\'s Note stats.' : 'Times your Notes were shown on screen'}</div></div>
    <div class="card"><div class="k">Link clicks, last 7 days</div><div class="v">${n(w.clicks)}</div><div class="note">${w.views == null ? '–' : 'Clicks on links in your Notes: the step before a sign-up'}</div></div>
  </div>
  <div class="two">
    <div class="card"><h2>Free subscribers over time</h2>${chart(D.history)}</div>
    <div class="card"><h2>Queue</h2><p class="note" style="margin-top:0">${q.approved_count} approved and waiting · ${q.scheduled} scheduled</p>
      <ul class="list">${q.approved.map(a => `<li><time>${esc(a.when)}</time><span>${esc(a.first)}</span></li>`).join('') || '<li class="na">Nothing waiting. Approve Notes in the queue folder.</li>'}</ul></div>
  </div>
  <div class="two">
    <div class="card"><h2>Where your Notes were seen</h2>${bars(w.surfaces, 'Impressions by place. Feed and Notes mean Substack is showing you to new readers.')}</div>
    <div class="card"><h2>Who saw them</h2>${bars(w.audience, 'Unique people by type. Unconnected = not following or subscribed yet.')}
      ${Object.keys(w.kinds || {}).length ? '<p class="note">What they did: ' + Object.entries(w.kinds).map(([k, v]) => esc(k).toLowerCase() + ' ' + n(v)).join(' · ') + '</p>' : ''}</div>
  </div>
  <div class="card" style="margin-bottom:14px"><h2>Review cards</h2>
    <p class="note" style="margin:-4px 0 12px">Each Note on day 1, 3 and 7, compared with your usual Note at the same age. Score = likes + 2 × restacks + 2 × replies.</p>
    <div class="cards">${D.cards.map(c => `<div class="rc"><span class="pill ${c.tone}">${esc(c.verdict)}</span><div class="t">${esc(c.first)}</div>
      <div class="nums">${c.label} · ${n(c.likes)} likes · ${n(c.restacks)} restacks · ${n(c.replies)} replies</div>
      ${c.views != null ? `<div class="nums">${n(c.views)} impressions${c.avg != null ? ' (your average ' + n(c.avg) + ')' : ''}${c.clicks ? ' · ' + n(c.clicks) + ' link clicks' : ''}</div>` : ''}
      <div class="nums">Score ${c.score}${c.usual != null ? ' vs usual ' + c.usual : ''}${c.url !== '#' ? ` · <a href="${esc(c.url)}" target="_blank" rel="noopener">open</a>` : ''}</div></div>`).join('') || '<p class="na">Cards appear one day after a Note posts.</p>'}</div></div>
  <div class="card"><h2>Platform by platform</h2><div class="scroll"><table class="tbl">
    <thead><tr><th>Platform</th><th>Posts</th><th>Reach</th><th>Free sign-ups</th><th>Paid</th><th>Sign-ups that paid</th></tr></thead>
    <tbody>${D.rows.map(r => `<tr><td><b>${esc(r.name)}</b></td><td>${n(r.sent)}</td><td>${n(r.reach)}</td><td>${n(r.free)}</td><td>${n(r.paid)}</td>
      <td>${r.paid != null && r.free ? (100 * r.paid / r.free).toFixed(1) + '%' : '<span class="na">–</span>'}</td></tr>`).join('') || '<tr><td colspan="6" class="na">Fill data/growth_sources.json from Substack → Stats → Growth sources.</td></tr>'}</tbody></table></div></div>
`;
</script></body></html>
"""


def render(data, title):
    return PAGE.replace("__TITLE__", title).replace("__DATA__", json.dumps(data).replace("</", "<\\/"))


def main():
    sample = "--sample" in sys.argv
    out = ROOT / ("dashboard-sample.html" if sample else "dashboard.html")
    out.write_text(render(sample_data() if sample else real_data(), "NoteDesk Sample" if sample else "NoteDesk Dashboard"))
    print(f"wrote {out.name}")


if __name__ == "__main__":
    main()
