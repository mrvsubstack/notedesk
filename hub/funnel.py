"""Money funnel for a Substack writer: posts -> reach -> free sign-ups -> paid -> money, per platform.

    python3 hub/funnel.py            # your numbers -> funnel.html (stays on your computer, git-ignored)
    python3 hub/funnel.py --sample   # made-up numbers -> funnel-sample.html (safe to show anyone)

Your numbers come from:
  data/growth_sources.json   what you copy from Substack > Stats > Growth sources (see growth_sources.example.json)
  log.md                     Notes NoteDesk scheduled in the last 30 days (counted automatically)
  Stripe (optional)          paid members and monthly revenue, read-only. Put a restricted key with
                             "Subscriptions: Read" in the environment variable named in config.json
                             (default STRIPE_API_KEY), or in data/keys.env as STRIPE_API_KEY=rk_live_...
Revenue is shown per currency and never added across currencies. Comped members aren't in Stripe.
"""
import json, os, re, sys, urllib.parse, urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ET = ZoneInfo("America/New_York")
DAYS = 30
NAMES = {"substack": "Substack Notes", "x": "X", "pinterest": "Pinterest", "linkedin": "LinkedIn", "facebook": "Facebook",
         "instagram": "Instagram", "youtube": "YouTube", "reddit": "Reddit", "threads": "Threads", "tiktok": "TikTok"}


def load(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def get_json(url, api_key):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def stripe_key(cfg):
    name = cfg.get("stripe_key_env", "STRIPE_API_KEY")
    if os.environ.get(name):
        return os.environ[name]
    keys = Path(os.path.expanduser(cfg["stripe_key_file"])) if cfg.get("stripe_key_file") else DATA / "keys.env"
    if keys.exists():
        for line in keys.read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"')
    return None


def monthly_amounts(s):
    """What one subscription is worth per month, per currency, in cents (yearly / 12, coupons taken off)."""
    coupons = {}
    for x in (s.get("discounts") or []) + ([s["discount"]] if s.get("discount") else []):
        c = x.get("coupon") if isinstance(x, dict) else None
        if isinstance(c, dict):
            coupons[c.get("id")] = c  # the same coupon can be listed twice
    out = {}
    for item in s["items"]["data"]:
        price, qty = item["price"], item.get("quantity", 1) or 1
        interval, amount = price["recurring"]["interval"], (price.get("unit_amount") or 0) * qty
        for c in coupons.values():
            if c.get("percent_off"):
                amount = amount * (100 - c["percent_off"]) / 100
            elif c.get("amount_off"):
                amount = max(0, amount - c["amount_off"])
        cur = price.get("currency", "usd").upper()
        out[cur] = out.get(cur, 0) + round(amount / 12 if interval == "year" else amount)
    return out, bool(coupons)


def stripe_money(api_key):
    """Paid members and money from Stripe, counts only (no names or emails are kept).
    Plans come in several currencies, so revenue is kept per currency (mrr_by_currency, in cents) and never added
    across currencies. Yearly plans count as 1/12 a month; percent or amount coupons are taken off.
    Comped members are not in Stripe, so they are not counted here.
    new_by_month / canceled_by_month: paid members won and lost."""
    subs = []
    for status in ("active", "trialing", "past_due", "canceled"):
        after = None
        while True:
            q = {"status": status, "limit": 100, "expand[]": "data.discounts", **({"starting_after": after} if after else {})}
            d = get_json("https://api.stripe.com/v1/subscriptions?" + urllib.parse.urlencode(q), api_key)
            subs += d["data"]
            if not d.get("has_more"):
                break
            after = d["data"][-1]["id"]
    month = lambda ts: datetime.fromtimestamp(ts, ET).strftime("%Y-%m")
    out = {"active": 0, "monthly": 0, "yearly": 0, "past_due": 0, "cancelling": 0, "discounted": 0,
           "mrr_by_currency": {}, "new_by_month": {}, "canceled_by_month": {}, "new_7d": 0,
           "lost_7d": 0, "new_mrr_7d": {}, "lost_mrr_7d": {}, "new_days_7d": []}
    week_ago = datetime.now(ET).timestamp() - 7 * 86400
    for s in subs:
        amounts, _ = monthly_amounts(s)
        if s["created"] >= week_ago:  # counts, money and the day only: no names or emails
            out["new_7d"] += 1
            out["new_days_7d"].append(datetime.fromtimestamp(s["created"], ET).strftime("%Y-%m-%d"))
            for cur, v in amounts.items():
                out["new_mrr_7d"][cur] = out["new_mrr_7d"].get(cur, 0) + v
        ended = s.get("ended_at") or s.get("canceled_at")
        if s["status"] == "canceled" and ended and ended >= week_ago:
            out["lost_7d"] += 1
            for cur, v in amounts.items():
                out["lost_mrr_7d"][cur] = out["lost_mrr_7d"].get(cur, 0) + v
        out["new_by_month"][month(s["created"])] = out["new_by_month"].get(month(s["created"]), 0) + 1
        if s["status"] == "canceled":
            when = s.get("ended_at") or s.get("canceled_at") or s["created"]
            out["canceled_by_month"][month(when)] = out["canceled_by_month"].get(month(when), 0) + 1
            continue
        if s["status"] == "past_due":  # payment failed: not counted as paying until it goes through
            out["past_due"] += 1
            continue
        out["active"] += 1
        out["cancelling"] += bool(s.get("cancel_at_period_end"))
        out["discounted"] += bool(monthly_amounts(s)[1])
        for item in s["items"]["data"]:
            out["yearly" if item["price"]["recurring"]["interval"] == "year" else "monthly"] += 1
        for cur, v in amounts.items():
            out["mrr_by_currency"][cur] = out["mrr_by_currency"].get(cur, 0) + v
    return out


def stripe_cached(cfg, max_age_min=60):
    """Stripe numbers, read at most once an hour (kept in data/stripe.json). Returns (numbers, error)."""
    cache = DATA / "stripe.json"
    c = load(cache, {})
    if c.get("at") and (datetime.now(ET) - datetime.fromisoformat(c["at"])).total_seconds() < max_age_min * 60:
        return c.get("money", {}), c.get("error")
    key = stripe_key(cfg)
    if not key:
        return {}, None
    try:
        money, err = stripe_money(key), None
    except Exception as e:
        money, err = c.get("money", {}), f"Stripe: {e}"
    DATA.mkdir(exist_ok=True)
    cache.write_text(json.dumps({"at": datetime.now(ET).isoformat(timespec="minutes"), "money": money, "error": err}))
    return money, err


def notes_sent(cfg, today):
    log = ROOT / cfg.get("log_file", "log.md")
    n = 0
    if log.exists():
        for line in log.read_text().splitlines():
            m = re.match(r"\|\s*(\d{4}-\d{2}-\d{2})\s*\|", line)
            if m and today - timedelta(days=DAYS) < date.fromisoformat(m.group(1)) <= today:
                n += 1
    return n


def real_data():
    cfg = load(ROOT / "config.json", {})
    today = date.today()
    gs = load(DATA / "growth_sources.json", {})
    sources = {k: v for k, v in gs.get("sources", {}).items() if not k.startswith("_")}
    sent = notes_sent(cfg, today)
    if sent:
        sources.setdefault("substack", {}).setdefault("posts", sent)
    rows = [{"key": k, "name": NAMES.get(k, k.title()), "sent": v.get("posts"), "reach": v.get("reach"),
             "free": v.get("signups"), "paid": v.get("paid")} for k, v in sources.items()]
    st, err = stripe_cached(cfg)
    months = sorted(set(st.get("new_by_month", {})) | set(st.get("canceled_by_month", {})))[-6:]
    return {"sample": False, "asof": datetime.now(ET).strftime("%Y-%m-%d %H:%M ET"), "sources_date": gs.get("date"),
            "rows": rows, "error": err, "free_total": gs.get("free_total"),
            "money": {"active": st.get("active"), "monthly": st.get("monthly"), "yearly": st.get("yearly"),
                      "past_due": st.get("past_due"), "new_7d": st.get("new_7d"), "lost_7d": st.get("lost_7d"),
                      "new_mrr_7d": {c: v / 100 for c, v in (st.get("new_mrr_7d") or {}).items()},
                      "lost_mrr_7d": {c: v / 100 for c, v in (st.get("lost_mrr_7d") or {}).items()},
                      "new_days_7d": sorted(st.get("new_days_7d") or []), "cancelling": st.get("cancelling"), "discounted": st.get("discounted"),
                      "mrr": {c: v / 100 for c, v in sorted((st.get("mrr_by_currency") or {}).items(), key=lambda x: -x[1])} or None,
                      "months": [{"m": m, "won": st["new_by_month"].get(m, 0), "lost": st["canceled_by_month"].get(m, 0)} for m in months]}}


def sample_data():
    """Made-up, round numbers. The page labels them as sample data."""
    rows = [("substack", 720, 410000, 380, 9), ("x", 720, 96000, 120, 2), ("pinterest", 1100, 54000, 60, 1),
            ("linkedin", 60, 31000, 45, 2), ("facebook", 90, 12000, 15, 0)]
    return {"sample": True, "asof": "sample", "sources_date": "sample", "error": None, "free_total": 12000,
            "rows": [{"key": k, "name": NAMES[k], "sent": s, "reach": r, "free": f, "paid": p} for k, s, r, f, p in rows],
            "money": {"active": 240, "new_7d": 3, "lost_7d": 1, "new_mrr_7d": {"USD": 24.0}, "lost_mrr_7d": {"USD": 8.0},
                      "new_days_7d": ["2031-01-02", "2031-01-02", "2031-01-04"], "monthly": 150, "yearly": 90, "past_due": 1, "cancelling": 2, "discounted": 3,
                      "mrr": {"USD": 12000.0},
                      "months": [{"m": m, "won": w, "lost": l} for m, w, l in
                                 [("Jun", 4, 1), ("Jul", 5, 2), ("Aug", 6, 1), ("Sep", 5, 3), ("Oct", 8, 2), ("Nov", 9, 2)]]}}


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#f4f5f7;--card:#fff;--line:#e4e6eb;--fg:#15171c;--muted:#666c78;--soft:#f1f2f5;--accent:#ff5a1f;--accentbg:#fff0e9;--ok:#15803d;--bad:#b42318;--warnbg:#fff4d6;--warn:#7a4b00}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0e1013;--card:#171a1f;--line:#272b33;--fg:#eceef2;--muted:#9aa0ab;--soft:#1e2229;--accentbg:#2c1a10;--ok:#4ade80;--bad:#f87171;--warnbg:#2e240f;--warn:#f5cf7a;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#0e1013;--card:#171a1f;--line:#272b33;--fg:#eceef2;--muted:#9aa0ab;--soft:#1e2229;--accentbg:#2c1a10;--ok:#4ade80;--bad:#f87171;--warnbg:#2e240f;--warn:#f5cf7a;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 -apple-system,system-ui,sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding-block:20px 48px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1{font-size:24px;margin:0;letter-spacing:-.02em}
.sub{color:var(--muted);margin:4px 0 16px}
.banner{background:var(--warnbg);color:var(--warn);border-radius:10px;padding:10px 14px;margin-bottom:16px;font-weight:600}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));margin-bottom:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;min-width:0}
.k{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;font-weight:700}
.v{font-size:30px;font-weight:800;letter-spacing:-.02em;font-variant-numeric:tabular-nums;margin-top:4px}
.v small{font-size:13px;color:var(--muted);font-weight:500}
h2{font-size:16px;margin:0 0 10px}
.tbl{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
.tbl th,.tbl td{padding:9px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
.tbl th:first-child,.tbl td:first-child{text-align:left}
.tbl th{font-size:12px;color:var(--muted);font-weight:600}
.scroll{overflow-x:auto}
.na{color:var(--muted)}
.bar{height:6px;border-radius:3px;background:var(--accent);margin-top:4px}
.months{display:flex;gap:10px;align-items:flex-end;height:140px;padding-top:10px}
.mo{flex:1;display:flex;flex-direction:column;align-items:center;gap:4px;font-size:12px;color:var(--muted)}
.cols{display:flex;gap:3px;align-items:flex-end;height:100px}
.cols i{display:block;width:12px;border-radius:3px 3px 0 0}
.won{background:var(--ok)}.lost{background:var(--bad)}
.legend{font-size:12px;color:var(--muted);margin-top:8px}
.legend b{display:inline-block;width:10px;height:10px;border-radius:2px;margin:0 4px -1px 10px}
.note{color:var(--muted);font-size:13px;margin-top:10px}
</style></head><body><div class="wrap">
<div id="app"></div>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const n = v => v === null || v === undefined ? '<span class="na">not in yet</span>' : Number(v).toLocaleString();
const pct = (a, b) => (a == null || !b) ? '<span class="na">–</span>' : (100 * a / b).toFixed(a / b < 0.01 ? 2 : 1) + '%';
const cur = (v, c) => new Intl.NumberFormat(undefined, {style: 'currency', currency: c, maximumFractionDigits: 0}).format(v);
const money = o => !o ? '<span class="na">–</span>' : Object.entries(o).map(([c, v]) => cur(v, c)).join('<span class="na"> + </span>');
const m = D.money, rows = D.rows;
const maxFree = Math.max(1, ...rows.map(r => r.free || 0));
const freeSum = rows.reduce((s, r) => s + (r.free || 0), 0), paidSum = rows.reduce((s, r) => s + (r.paid || 0), 0);
const anySources = rows.some(r => r.free != null);
const best = anySources ? rows.filter(r => r.free).sort((a, b) => (b.paid / b.free) - (a.paid / a.free))[0] : null;
const maxMo = Math.max(1, ...m.months.flatMap(x => [x.won, x.lost]));
document.getElementById('app').innerHTML = `
  ${D.error ? `<div class="banner">${D.error}</div>` : ''}
  ${D.sample ? '<div class="banner">Sample data. These are made-up numbers to show how the funnel works. They are not anyone\'s real results.</div>' : ''}
  <h1>Money funnel</h1>
  <p class="sub">Which platform brings readers, which readers pay, and what it adds up to. Last 30 days${D.sample ? '' : ' · updated ' + D.asof + ' · sources typed ' + (D.sources_date || 'never')}.</p>
  <div class="grid">
    <div class="card"><div class="k">Paid members</div><div class="v">${n(m.active)}</div><div class="note">${n(m.monthly)} monthly · ${n(m.yearly)} yearly${m.cancelling ? ' · ' + m.cancelling + ' cancelling at renewal' : ''}${m.past_due ? ' · ' + m.past_due + ' payment failed (not counted)' : ''}. Comps are not in Stripe, so not counted.</div></div>
    <div class="card"><div class="k">Monthly revenue</div><div class="v" style="font-size:${m.mrr && Object.keys(m.mrr).length > 1 ? 22 : 30}px">${money(m.mrr)}<small> /mo</small></div><div class="note">Before Substack and Stripe fees. Yearly plans count as 1/12 a month, coupons taken off. Each currency shown on its own.</div></div>
    <div class="card"><div class="k">Free → paid</div><div class="v">${pct(m.active, D.free_total)}</div><div class="note">of ${n(D.free_total)} free subscribers</div></div>
    <div class="card"><div class="k">Best payer source</div><div class="v" style="font-size:22px">${best ? best.name : '<span class="na">not in yet</span>'}</div><div class="note">${best ? pct(best.paid, best.free) + ' of its sign-ups paid' : 'Type Growth sources into data/growth_sources.json'}</div></div>
  </div>
  <div class="card" style="margin-bottom:14px"><h2>Platform by platform</h2><div class="scroll"><table class="tbl">
    <thead><tr><th>Platform</th><th>Posts sent</th><th>Reach</th><th>Free sign-ups</th><th>Sign-ups per 1k reach</th><th>Paid</th><th>Sign-ups that paid</th></tr></thead>
    <tbody>${rows.map(r => `<tr><td><b>${r.name}</b>${r.free ? `<div class="bar" style="width:${Math.max(4, 100 * r.free / maxFree)}%"></div>` : ''}</td>
      <td>${n(r.sent)}</td><td>${n(r.reach)}</td><td>${n(r.free)}</td>
      <td>${r.free != null && r.reach ? (1000 * r.free / r.reach).toFixed(2) : '<span class="na">–</span>'}</td>
      <td>${n(r.paid)}</td><td>${pct(r.paid, r.free)}</td></tr>`).join('')}
      <tr><td><b>Total</b></td><td>${n(rows.reduce((s, r) => s + (r.sent || 0), 0))}</td><td></td><td>${anySources ? n(freeSum) : n(null)}</td><td></td><td>${anySources ? n(paidSum) : n(null)}</td><td>${anySources ? pct(paidSum, freeSum) : ''}</td></tr>
    </tbody></table></div>
    <p class="note">Sign-ups and paid come from Substack's Growth sources page. Reach is what each platform reports${D.sample ? '' : '; blank means the platform gave none'}.</p></div>
  <div class="card"><h2>Paid members won and lost</h2>
    <div class="months">${m.months.map(x => `<div class="mo"><div class="cols"><i class="won" style="height:${100 * x.won / maxMo}%" title="${x.won} won"></i><i class="lost" style="height:${100 * x.lost / maxMo}%" title="${x.lost} lost"></i></div><span>${x.m}</span><span>+${x.won} / −${x.lost}</span></div>`).join('') || '<span class="na">No Stripe data yet</span>'}</div>
    <div class="legend"><b class="won"></b>won <b class="lost"></b>lost</div></div>
`;
</script></body></html>
"""


def main():
    sample = "--sample" in sys.argv
    data = sample_data() if sample else real_data()
    out = ROOT / ("funnel-sample.html" if sample else "funnel.html")
    title = "Money Funnel Sample" if sample else "Money Funnel"
    out.write_text(PAGE.replace("__TITLE__", title).replace("__DATA__", json.dumps(data).replace("</", "<\\/")))
    print(f"wrote {out.name}" + (f"  ({data['error']})" if data.get("error") else ""))


if __name__ == "__main__":
    main()
