// NoteDesk background worker. Read-only on Substack: it fetches your Notes' "View stats", never posts.
const HUB = 'http://127.0.0.1:8790';

// Clicking the toolbar icon opens the side panel.
chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(console.error);

// Every hour: stats for Notes from the last 8 days. Once a day: Notes up to 30 days old, because a paid
// subscriber or "Your Note made you $..." can arrive weeks after a Note posts.
chrome.runtime.onInstalled.addListener(() => chrome.alarms.create('stats', { periodInMinutes: 60, delayInMinutes: 1 }));
chrome.runtime.onStartup.addListener(() => chrome.alarms.create('stats', { periodInMinutes: 60, delayInMinutes: 1 }));
chrome.alarms.onAlarm.addListener((a) => { if (a.name === 'stats') runStats(false).catch(() => {}); });
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === 'stats-now') { runStats(true).then(reply, (e) => reply({ error: String(e) })); return true; }
  if (msg && msg.type === 'summary-now') { refreshSummary().then(reply, (e) => reply({ error: String(e) })); return true; }
  return false;
});

// Runs inside a signed-in substack.com tab, so the calls use your own session (same calls as the "View stats" page).
async function noteStatsInPage(ids) {
  const out = {};
  for (const id of ids) {
    const r = await fetch(`/api/v1/note_stats/c-${id}`, { credentials: 'include' });
    if (r.status === 429) break; // Substack asked us to slow down: stop here, try next hour
    if (r.ok) out[id] = (await r.json()).cards || [];
    await new Promise((res) => setTimeout(res, 800));
  }
  return out;
}

async function substackTab() {
  const tabs = await chrome.tabs.query({ url: 'https://substack.com/*' });
  return tabs.find((t) => t.active) || tabs[0] || null;
}

async function runStats(force) {
  const cfg = await (await fetch(`${HUB}/config`)).json(); // throws if the queue isn't running: nothing to do
  if (cfg.demo) return refreshSummary();
  const { lastDeep = 0, lastRun = 0 } = await chrome.storage.local.get(['lastDeep', 'lastRun']);
  if (!force && Date.now() - lastRun < 50 * 60e3) return refreshSummary(); // the panel already fetched this hour
  const deep = Date.now() - lastDeep > 23 * 3600e3;
  const ids = await (await fetch(`${HUB}/stats/recent?days=${deep ? 30 : 8}`)).json();
  const tab = await substackTab();
  if (ids.length && tab) {
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: 'MAIN', func: noteStatsInPage, args: [ids] });
    await fetch(`${HUB}/stats/views`, { method: 'POST', body: JSON.stringify(result || {}) });
    await chrome.storage.local.set({ lastRun: Date.now(), ...(deep ? { lastDeep: Date.now() } : {}), fetched: Object.keys(result || {}).length });
  }
  return refreshSummary();
}

// Badge: comments waiting for an answer. Alerts: a Note made a paid subscriber or money since last time.
async function refreshSummary() {
  const s = await (await fetch(`${HUB}/summary`)).json();
  if (s.error) throw new Error(s.error);
  const n = s.unanswered || 0;
  await chrome.action.setBadgeText({ text: n ? String(n) : '' });
  await chrome.action.setBadgeBackgroundColor({ color: '#dc2626' });
  await chrome.action.setTitle({ title: n ? `NoteDesk: ${n} comment${n === 1 ? '' : 's'} waiting for your answer` : 'Open NoteDesk' });
  await notifyMoney(s.money_by_note || {});
  await chrome.storage.local.set({ summary: s, summaryAt: Date.now() });
  return s;
}

const fmt = (o) => Object.entries(o || {}).map(([c, v]) => c === 'SUBSTACK' ? Number(v).toLocaleString()
  : new Intl.NumberFormat(undefined, { style: 'currency', currency: c, maximumFractionDigits: 2 }).format(v)).join(' + ');

async function notifyMoney(now) {
  const { seen } = await chrome.storage.local.get('seen');
  await chrome.storage.local.set({ seen: now });
  if (!seen) return; // first run: remember what's there, don't announce old news
  for (const [id, x] of Object.entries(now)) {
    const was = seen[id] || { paid: 0, revenue: {} };
    const morePaid = (x.paid || 0) - (was.paid || 0);
    const moreMoney = Object.fromEntries(Object.entries(x.revenue || {})
      .map(([c, v]) => [c, v - ((was.revenue || {})[c] || 0)]).filter(([, v]) => v > 0));
    if (morePaid <= 0 && !Object.keys(moreMoney).length) continue;
    const what = [Object.keys(moreMoney).length ? `made you ${fmt(moreMoney)}` : '',
                  morePaid > 0 ? `brought ${morePaid} new paid subscriber${morePaid === 1 ? '' : 's'}` : ''].filter(Boolean).join(' and ');
    chrome.notifications.create(`money-${id}-${Date.now()}`, {
      type: 'basic', iconUrl: 'icons/icon128.png', title: `💰 Your Note ${what}`, message: x.first, priority: 2,
    });
  }
}

chrome.notifications.onClicked.addListener(async (nid) => {
  const id = nid.split('-')[1];
  const { seen } = await chrome.storage.local.get('seen');
  const url = seen && seen[id] && seen[id].url;
  chrome.tabs.create({ url: url || `${HUB}/dashboard` });
});
