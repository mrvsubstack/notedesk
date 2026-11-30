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

// Read-only: Substack's "View stats" data for each of your recent Notes.
async function noteStatsInPage(ids) {
  const out = {};
  for (const id of ids) {
    const r = await fetch(`/api/v1/note_stats/c-${id}`, { credentials: 'include' });
    if (r.status === 429) break;  // Substack asked us to slow down: stop here, try next time
    if (r.ok) out[id] = (await r.json()).cards || [];
    await new Promise((res) => setTimeout(res, 800));
  }
  return out;
}

async function fetchViews(force) {
  let last = 0;
  try { last = Number(localStorage.getItem('viewsAt') || 0); } catch {}
  if (!force && Date.now() - last < 3600e3) return;
  if (cfg.demo) return;
  const ids = await (await fetch(`${HUB}/stats/recent`)).json();
  const tab = await substackTab();
  if (!ids.length || !tab) return;
  $('status').textContent = `Fetching views for ${ids.length} Notes…`;
  const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: 'MAIN', func: noteStatsInPage, args: [ids] });
  await fetch(`${HUB}/stats/views`, { method: 'POST', body: JSON.stringify(result || {}) });
  try { localStorage.setItem('viewsAt', String(Date.now())); } catch {}
  $('status').textContent = `Views checked for ${Object.keys(result || {}).length} Notes`;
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
async function schedule(note, button, msg) {
  const wait = (cfg.seconds_between * 1000) - (Date.now() - lastRun);
  if (wait > 0) { msg.className = 'msg'; msg.textContent = `Pacing: wait ${Math.ceil(wait / 1000)}s so Substack doesn't rate-limit you.`; return; }
  // Side panels can't show confirm() pop-ups, so the confirmation is a second click on the same button.
  if (button.dataset.armed !== '1') {
    button.dataset.armed = '1';
    button.textContent = `Click again to schedule: ${note.when} ${note.tz} on @${cfg.expected_handle}`;
    msg.className = 'msg'; msg.textContent = `That is ${localTime(note.trigger_at)} your time. Not sure? Wait 10 seconds and it resets.`;
    setTimeout(() => { if (button.dataset.armed === '1' && !button.disabled) { button.dataset.armed = ''; button.textContent = 'Schedule this Note'; msg.textContent = ''; } }, 10000);
    return;
  }
  button.dataset.armed = '';
  button.textContent = 'Schedule this Note';
  if (cfg.demo) { msg.className = 'msg ok'; msg.textContent = `Demo: this would schedule the Note for ${note.when} ${note.tz}. Nothing was sent.`; return; }
  button.disabled = true; lastRun = Date.now();
  msg.className = 'msg'; msg.textContent = 'Scheduling…';
  try {
    const tab = await substackTab();
    if (!tab) throw new Error('Open substack.com in a tab first (signed in), then click again.');
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, world: 'MAIN', func: scheduleInPage, args: [note, { ...cfg, image_url: note.image_url }] });
    if (!result || result.error) throw new Error(result ? result.error : 'No answer from the Substack tab.');
    const r = await fetch(`${HUB}/notes/${encodeURIComponent(note.id)}/scheduled`, { method: 'POST', body: JSON.stringify({ substack_id: result.id }) });
    msg.className = 'msg ok';
    msg.textContent = r.ok ? `Scheduled for ${note.when} ${note.tz} and logged.` : `Scheduled in Substack (id ${result.id}), but the queue file was not updated: mark it by hand.`;
  } catch (e) {
    button.disabled = false;
    msg.className = 'msg bad'; msg.textContent = e.message;
  }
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
  list.textContent = '';
  if (!notes.length) { list.innerHTML = '<p class="empty">No approved Notes in the queue. Set a Note\'s status to approved after you\'ve said yes to it.</p>'; return; }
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
  }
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
$('checkBtn').addEventListener('click', checkSetup);
$('dashBtn').addEventListener('click', () => chrome.tabs.create({ url: `${HUB}/dashboard` }));
load().then(() => fetchViews(false)).catch(() => {});
