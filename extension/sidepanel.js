const HUB = 'http://127.0.0.1:8790';
const $ = (id) => document.getElementById(id);
let cfg = null;

// Runs inside the signed-in substack.com tab, so the calls use the user's own session.
// These are the same calls Substack's Notes page makes; they are not an official API and may change.
async function scheduleInPage(note, cfg) {
  const json = (body) => ({ method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const me = await fetch('/api/v1/user/profile/self', { credentials: 'include' });
  if (!me.ok) return { error: `Not signed in to Substack (HTTP ${me.status}). Nothing scheduled.` };
  const user = await me.json();
  if (user.handle !== cfg.expected_handle) return { error: `Signed in as @${user.handle}, expected @${cfg.expected_handle}. Nothing scheduled.` };
  const attachmentIds = [];
  if (cfg.image_url) {
    const att = await fetch('/api/v1/comment/attachment', json({ url: cfg.image_url, type: 'image' }));
    if (!att.ok) return { error: `Image attachment failed (HTTP ${att.status}). Nothing scheduled.` };
    attachmentIds.push((await att.json()).id);
  }
  const res = await fetch('/api/v1/comment/draft', json({
    bodyJson: note.bodyJson, attachmentIds, tabId: 'for-you', surface: 'feed',
    replyMinimumRole: 'everyone', trigger_at: note.trigger_at,
  }));
  if (!res.ok) return { error: `Substack refused it (HTTP ${res.status}): ${(await res.text()).slice(0, 160)}` };
  const draft = await res.json();
  return { ok: true, id: draft.id, handle: user.handle };
}

// Read-only: which account is signed in on substack.com.
async function whoAmI() {
  const me = await fetch('/api/v1/user/profile/self', { credentials: 'include' });
  return me.ok ? { handle: (await me.json()).handle } : { error: me.status };
}

// Note stats are fetched by the background worker (background.js) every hour, even with this panel closed.
async function fetchViews(force) {
  if (force) $('status').textContent = 'Fetching Note stats…';
  const r = await chrome.runtime.sendMessage({ type: force ? 'stats-now' : 'summary-now' });
  if (r && !r.error) showWeek(r);
  if (force) $('status').textContent = r && r.error ? 'Note stats: open a substack.com tab and start the queue.' : 'Note stats updated.';
}

// "This week" strip: the dashboard in five lines.
const esc = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const num = (v) => v === null || v === undefined ? '–' : Number(v).toLocaleString();
const money = (o) => !o || !Object.keys(o).length ? '' : Object.entries(o).map(([c, v]) => c === 'SUBSTACK' ? num(v)
  : new Intl.NumberFormat(undefined, { style: 'currency', currency: c, maximumFractionDigits: 0 }).format(v)).join(' + ');
let brief = '';
function showWeek(s) {
  if (!s || s.error) return;
  brief = s.brief || '';
  const w = s.week || {}, b = s.best;
  const made = money(w.revenue_notes);
  const rows = [
    b ? `<div class="best"><span>${esc(b.label || 'Best Note')}</span><a href="${esc(b.url)}" target="_blank" rel="noopener">${esc(b.first)}</a>
         <small>${b.revenue && Object.keys(b.revenue).length ? '💰 made ' + money(b.revenue) + ' · ' : ''}${b.paid ? b.paid + ' paid · ' : ''}${num(b.imp)} impressions · ${num(b.likes)} likes</small></div>` : '',
    `<div class="tiles">
       <div class="${w.paid_notes || made ? 'win' : ''}"><b>${made || num(w.paid_notes)}</b><span>${made ? 'made by Notes' : 'paid from Notes'}</span></div>
       <div class="${s.unanswered ? 'warn' : ''}"><b>${num(s.unanswered)}</b><span>comments to answer</span></div>
       <div><b>${num(w.views)}</b><span>impressions, 7 days</span></div>
       <div><b>${num(s.today)}</b><span>Notes going out today</span></div>
     </div>`,
    (s.open || []).length ? `<ul class="open">${s.open.map((c) => `<li><a href="${esc(c.url)}" target="_blank" rel="noopener"><b>${esc(c.who)}:</b> ${esc(c.text)}</a></li>`).join('')}</ul>` : '',
  ];
  $('week').innerHTML = rows.join('');
  $('week').hidden = false;
  $('copyBtn').hidden = !brief;
}

function localTime(iso) {
  return new Date(iso).toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
}

async function substackTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab && /^https:\/\/substack\.com\//.test(tab.url || '')) return tab;
  const [any] = await chrome.tabs.query({ url: 'https://substack.com/*' });
  return any || null;
}

let lastRun = 0;
let running = false; // a batch is going: single buttons wait
let stop = false;    // Stop button pressed during a batch
const BATCH_MAX = 10; // Substack sees one tab scheduling in a burst: keep each batch small
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Sends one Note to Substack and marks its queue file. Returns the line to show under the Note; throws on failure.
async function sendOne(note) {
  if (cfg.demo) return `Demo: this would schedule the Note for ${note.when} ${note.tz}. Nothing was sent.`;
  lastRun = Date.now();
  const tab = await substackTab();
  if (!tab) throw new Error('Open substack.com in a tab first (signed in), then click again.');
  const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: 'MAIN', func: scheduleInPage, args: [note, { ...cfg, image_url: note.image_url }] });
  if (!result || result.error) throw new Error(result ? result.error : 'No answer from the Substack tab.');
  const r = await fetch(`${HUB}/notes/${encodeURIComponent(note.id)}/scheduled`, { method: 'POST', body: JSON.stringify({ substack_id: result.id }) });
  return r.ok ? `Scheduled for ${note.when} ${note.tz} and logged.` : `Scheduled in Substack (id ${result.id}), but the queue file was not updated: mark it by hand.`;
}

// Side panels can't show confirm() pop-ups, so confirming is a second click on the same button within 10 seconds.
function arm(button, label, idle, msg, text) {
  if (button.dataset.armed === '1') { button.dataset.armed = ''; button.textContent = idle; return true; }
  button.dataset.armed = '1'; button.textContent = label;
  msg.className = 'msg'; msg.textContent = text;
  setTimeout(() => { if (button.dataset.armed === '1' && !button.disabled) { button.dataset.armed = ''; button.textContent = idle; msg.textContent = ''; } }, 10000);
  return false;
}

async function schedule(note, button, msg) {
  if (running) { msg.className = 'msg'; msg.textContent = 'A batch is running. Wait for it to finish.'; return; }
  const wait = (cfg.seconds_between * 1000) - (Date.now() - lastRun);
  if (wait > 0) { msg.className = 'msg'; msg.textContent = `Pacing: wait ${Math.ceil(wait / 1000)}s so Substack doesn't rate-limit you.`; return; }
  if (!arm(button, `Click again to schedule: ${note.when} ${note.tz} on @${cfg.expected_handle}`, 'Schedule this Note', msg,
    `That is ${localTime(note.trigger_at)} your time. Not sure? Wait 10 seconds and it resets.`)) return;
  button.disabled = true;
  msg.className = 'msg'; msg.textContent = 'Scheduling…';
  try { msg.className = 'msg ok'; msg.textContent = await sendOne(note); }
  catch (e) { button.disabled = false; msg.className = 'msg bad'; msg.textContent = e.message; }
}

// "Schedule all approved": the next 10 Notes in time order, paced, stopping at the first problem.
let cards = []; // [{note, btn, msg}] in time order, filled by render()
async function scheduleAll() {
  const btn = $('allBtn'), msg = $('allMsg');
  const todo = cards.filter((c) => !c.btn.disabled).slice(0, BATCH_MAX);
  if (!todo.length || running) return;
  const first = todo[0].note, last = todo[todo.length - 1].note;
  const idle = btn.textContent;
  if (!arm(btn, `Click again to schedule ${todo.length} Note${todo.length === 1 ? '' : 's'} on @${cfg.expected_handle}`, idle, msg,
    `From ${first.when} to ${last.when} ${first.tz}, ${cfg.seconds_between}s apart. Check the list below first. Not sure? Wait 10 seconds and it resets.`)) return;
  running = true; btn.disabled = true; $('stopBtn').hidden = false; stop = false;
  let done = 0;
  for (const c of todo) {
    if (stop) break;
    const wait = (cfg.seconds_between * 1000) - (Date.now() - lastRun);
    if (wait > 0) await sleep(wait);
    msg.className = 'msg'; msg.textContent = `Scheduling ${done + 1} of ${todo.length}…`;
    c.btn.disabled = true; c.msg.className = 'msg'; c.msg.textContent = 'Scheduling…';
    try { c.msg.className = 'msg ok'; c.msg.textContent = await sendOne(c.note); done++; }
    catch (e) {
      c.btn.disabled = false; c.msg.className = 'msg bad'; c.msg.textContent = e.message;
      msg.className = 'msg bad'; msg.textContent = `Stopped after ${done} of ${todo.length}: ${e.message} The rest were not sent.`;
      break;
    }
  }
  if (msg.className !== 'msg bad') {
    msg.className = 'msg ok';
    msg.textContent = stop ? `Stopped. ${done} of ${todo.length} scheduled; the rest were not sent.`
      : `${done} Note${done === 1 ? '' : 's'} scheduled${cfg.demo ? ' (demo: nothing sent)' : ' and logged'}.`;
  }
  running = false; $('stopBtn').hidden = true; updateAll();
}

function updateAll() {
  const left = cards.filter((c) => !c.btn.disabled).length;
  $('batch').hidden = left < 2;
  $('allBtn').disabled = running || !left;
  $('allBtn').textContent = left > BATCH_MAX ? `Schedule the next ${BATCH_MAX} Notes` : `Schedule all ${left} approved Notes`;
}

async function checkSetup() {
  const out = [];
  try { cfg = await (await fetch(`${HUB}/config`)).json(); out.push(['ok', `Queue is running${cfg.demo ? ' in demo mode' : ''}.`]); }
  catch { $('check').innerHTML = '<p class="msg bad">Queue not running. In a terminal, in the NoteDesk folder: python3 hub/queue_server.py</p>'; return; }
  const tab = await substackTab();
  if (!tab) out.push(['bad', 'No substack.com tab open. Open one and sign in.']);
  else {
    try {
      const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: 'MAIN', func: whoAmI });
      if (result.error) out.push(['bad', `Not signed in to Substack (HTTP ${result.error}).`]);
      else if (result.handle !== cfg.expected_handle) out.push(['bad', `Signed in as @${result.handle}, but config.json says @${cfg.expected_handle}.`]);
      else out.push(['ok', `Signed in as @${result.handle}.`]);
    } catch (e) { out.push(['bad', `Couldn't read the Substack tab: ${e.message}`]); }
  }
  out.push([cfg.image_url ? 'ok' : 'msg', cfg.image_url ? 'Default image is set.' : 'No default image: Notes go out as text only.']);
  $('check').innerHTML = out.map(([c, t]) => `<p class="msg ${c}">${c === 'ok' ? '✓' : c === 'bad' ? '✗' : '·'} ${t.replace(/</g, '&lt;')}</p>`).join('');
}

function render(notes) {
  const list = $('list');
  list.textContent = ''; cards = [];
  notes = [...notes].sort((a, b) => String(a.trigger_at).localeCompare(String(b.trigger_at)));
  if (!notes.length) { list.innerHTML = '<p class="empty">No approved Notes in the queue. Set a Note\'s status to approved after you\'ve said yes to it.</p>'; updateAll(); return; }
  for (const note of notes) {
    const card = document.createElement('div'); card.className = 'note';
    const when = document.createElement('div'); when.className = 'when';
    when.textContent = `${note.when} ${note.tz} · ${localTime(note.trigger_at)} your time`;
    const pre = document.createElement('p'); pre.className = 'preview'; pre.textContent = note.preview.replace(/\*\*/g, '').replace(/^> /gm, '').replace(/^```.*$/gm, '');
    const parts = [when];
    if (note.image_url) {
      const img = document.createElement('img'); img.className = 'thumb'; img.alt = 'Image this Note will carry'; img.src = note.image_url;
      parts.push(img);
    }
    const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'go'; btn.textContent = 'Schedule this Note';
    const msg = document.createElement('div'); msg.className = 'msg';
    if (note.in_past) { btn.disabled = true; msg.textContent = 'This time has passed. Give it a new "when".'; }
    btn.addEventListener('click', () => schedule(note, btn, msg));
    card.append(...parts, pre, btn, msg); list.append(card);
    cards.push({ note, btn, msg });
  }
  updateAll();
}

async function load() {
  $('status').textContent = 'Loading…';
  try {
    cfg = await (await fetch(`${HUB}/config`)).json();
    const res = await fetch(`${HUB}/notes`);
    const notes = await res.json();
    if (!res.ok) throw new Error(notes.error);
    $('demo').hidden = !cfg.demo;
    render(notes);
    $('status').textContent = `${notes.length} approved · @${cfg.expected_handle}`;
  } catch (e) {
    $('list').textContent = '';
    $('status').textContent = e && e.message && !/fetch/i.test(e.message) ? e.message : 'Queue not running. Start it: python3 hub/queue_server.py';
  }
}

$('refresh').addEventListener('click', async () => { await load(); fetchViews(true).catch(() => {}); });
$('allBtn').addEventListener('click', scheduleAll);
$('stopBtn').addEventListener('click', () => { stop = true; $('allMsg').textContent = 'Stopping after this Note…'; });
$('checkBtn').addEventListener('click', checkSetup);
$('dashBtn').addEventListener('click', () => chrome.tabs.create({ url: `${HUB}/dashboard` }));
$('copyBtn').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(brief); $('copyBtn').textContent = 'Copied'; }
  catch { $('copyBtn').textContent = 'Copy failed'; }
  setTimeout(() => { $('copyBtn').textContent = 'Copy for Claude'; }, 1600);
});
chrome.storage.local.get('summary').then(({ summary }) => showWeek(summary)).catch(() => {});
load().then(() => fetchViews(false)).catch(() => {});
