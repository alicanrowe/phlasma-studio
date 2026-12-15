'use strict';
// PHLASMA Router phone app. No framework, no build step. Talks to the router's /api.
// The answer is produced by a job on the host; this page only watches it and can re-attach after a drop.
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const btn = (text, fn, cls) => { const b = el('button', cls || '', text); b.type = 'button'; b.addEventListener('click', fn); return b; };
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private window */ } },
};

const S = { code: store.get('router-code') || '', state: null, conv: null, pick: store.get('router-manual') || 'auto', priv: store.get('router-private') === '1', notes: store.get('router-notes') !== '0', busy: false, turns: [] };
// Auto is the normal way in. A model is only pinned when someone chose it under Advanced on this device; the
// selection the older app remembered ('router-model') is deliberately not read.

// ---- api -------------------------------------------------------------------------------------------------------
const headers = () => ({ 'X-Router-Code': S.code, 'Content-Type': 'application/json' });
async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: headers(), body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (r.status === 401) { askCode(); throw new Error('locked'); }
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
async function readStream(resp, onEvent) {
  const reader = resp.body.getReader(); const dec = new TextDecoder(); let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buf += dec.decode(value, { stream: true });
    let nl;
    while ((nl = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, nl); buf = buf.slice(nl + 1);
      if (line) onEvent(JSON.parse(line));
    }
  }
}
const money = (x) => x == null ? 'n/a' : (x < 0 ? '-' : '') + '$' + (Math.abs(x) >= 1 ? Math.abs(x).toFixed(2) : Math.abs(x) >= 0.01 ? Math.abs(x).toFixed(3) : Math.abs(x).toFixed(4));
const backend = (id) => S.state?.backends.find((b) => b.id === id);
const label = (id) => (backend(id) || {}).label || id || 'none';

function askCode() { if (!$('codeDlg').open) $('codeDlg').showModal(); }
$('codeForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  S.code = $('codeInput').value.trim();
  try { await refresh(); store.set('router-code', S.code); $('codeDlg').close(); $('codeMsg').textContent = ''; }
  catch { $('codeMsg').textContent = 'That code did not work.'; }
});

// ---- state, chips, header ----------------------------------------------------------------------------------------
async function refresh() {
  S.state = await api('/api/state');
  if (S.pick !== 'auto' && !backend(S.pick)?.ready) S.pick = 'auto';
  $('privOn').checked = S.priv || S.state.local_only; $('privOn').disabled = S.state.local_only;
  $('notesRow').hidden = !S.state.notes; $('notesOn').checked = S.notes;
  renderChips(); renderStat();
  if (!S.turns.length) renderThread();
}
function renderStat(ev) {
  if (ev?.stats) S.state.stats = ev.stats;
  if (ev?.spend) S.state.spend = ev.spend;
  $('statSpent').textContent = `${money(S.state.spend.today).replace(/(\.\d\d)\d+$/, '$1')} / $${S.state.spend.daily_usd}`;
}
function renderChips() {
  const box = $('chips');
  box.replaceChildren();
  const add = (id, text, b) => {
    const c = btn(text, () => {
      if (b && !b.ready) { openSettings(`${b.label}: ${b.why}.`); return; }
      S.pick = id; store.set('router-manual', id === 'auto' ? '' : id); renderChips(); preview();
    }, 'chip' + (b && !b.ready ? ' off' : ''));
    c.setAttribute('role', 'radio'); c.setAttribute('aria-checked', String(S.pick === id));
    if (b && !b.ready) c.title = b.why;
    box.append(c);
  };
  add('auto', 'Auto');
  for (const b of [...S.state.backends].sort((a, z) => Number(z.ready) - Number(a.ready))) add(b.id, b.label, b);
}

// ---- thread ----------------------------------------------------------------------------------------------------
function md(text) {
  // Small, safe renderer: everything is escaped first, then code fences, inline code and bold are marked up.
  const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  return text.split(/```/).map((part, i) => {
    if (i % 2) return '<pre><code>' + esc(part.replace(/^[\w+-]*\n/, '')) + '</code></pre>';
    return esc(part).replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>');
  }).join('');
}
const whyText = (r) => `${r.tier}, score ${r.score}: ` + (r.reasons.map(([n, w]) => `${n} ${w > 0 ? '+' : ''}${w}`).join(', ') || 'no rule matched');
const BILL = { free: 'free', plan: 'on plan', metered: 'paid API' };

function metaNode(m) {
  const r = m.route || {};
  const wrap = el('div');
  const meta = el('div', 'meta');
  meta.append(el('span', 'who', label(m.backend)), el('span', 'tag', BILL[m.billing] || ''));
  meta.append(el('span', '', `${m.tok_in ?? 0}>${m.tok_out ?? 0} tok${m.estimated ? ' est.' : ''}`));
  meta.append(el('span', m.cost > 0 ? 'lost' : '', money(m.cost)));
  if (m.ms) meta.append(el('span', '', `${(m.ms / 1000).toFixed(1)}s`));
  if (m.status === 'interrupted') meta.append(el('span', 'lost', 'interrupted'));
  if (m.superseded) meta.append(el('span', 'lost', 'redone'));
  wrap.append(meta);
  if (r.why) wrap.append(el('div', 'why-line', r.why));
  if (r.sources?.length) {
    const src = el('details', 'why'); src.append(el('summary', '', `Notes used (${r.sources.length})`));
    for (const s of r.sources) src.append(el('div', '', `[${s.n}] ${s.path}${s.heading ? ' > ' + s.heading : ''}`));
    wrap.append(src);
  }
  if (!m.superseded && m.id) {
    const row = el('div', 'pick');
    for (const [text, val] of [['Good', 1], ['Bad', 0]]) {
      const b = btn(text, async () => {
        m.ok = m.ok === val ? null : val;
        try { renderStat(await api('/api/rate', { method: 'POST', body: { id: m.id, ok: m.ok } })); } catch { /* keep the tap */ }
        renderThread();
      }, 'rate');
      b.setAttribute('aria-pressed', String(m.ok === val));
      row.append(b);
    }
    row.append(btn('Redo on...', () => { m.redoOpen = !m.redoOpen; renderThread(); }));
    const cp = btn('Copy', async () => { try { await navigator.clipboard.writeText(m.content); cp.textContent = 'Copied'; } catch { cp.textContent = 'No access'; } });
    row.append(cp);
    wrap.append(row);
    if (m.redoOpen) {
      const pick = el('div', 'pick');
      for (const b of S.state.backends) if (b.ready && b.id !== m.backend) pick.append(btn(b.label, () => send({ redo_of: m.id, backend: b.id }), 'chip'));
      if (!pick.children.length) pick.append(el('span', 'hint', 'No other model is ready.'));
      wrap.append(pick);
    }
  }
  if (r.reasons) {
    const d = el('details', 'why'); d.append(el('summary', '', 'Details'));
    d.append(el('div', '', `Model ${m.model || 'unknown'}. Chosen by: ${r.mode === 'auto' ? 'Auto' : 'you'}. ${r.mode === 'auto' ? 'Task read as' : `Auto would pick ${label(r.auto_pick)}; task read as`} ${whyText(r)}.${r.private ? ' Treated as private.' : ''}`));
    if (r.list_cost != null) d.append(el('div', '', `Covered by the plan. At API prices this call would be ${money(r.list_cost)}.`));
    if (r.skipped?.length) d.append(el('div', '', 'Skipped: ' + r.skipped.map(([b, w]) => `${label(b)} (${w})`).join(', ') + '.'));
    wrap.append(d);
  }
  return wrap;
}
function renderThread() {
  const box = $('thread');
  box.replaceChildren();
  if (!S.turns.length) { box.append(emptyNode()); return; }
  let turn;
  for (const m of S.turns) {
    if (m.role === 'user') { turn = el('section', 'turn'); turn.append(el('div', 'q', m.content)); box.append(turn); continue; }
    if (!turn) { turn = el('section', 'turn'); box.append(turn); }
    if (m.confirm) { turn.append(confirmNode(m)); continue; }
    if (m.status === 'error') { turn.append(el('div', 'err', m.content)); continue; }
    const a = el('div', 'a' + (m.superseded ? ' old' : ''));
    if (m.status === 'running' && !m.content) a.append(el('span', 'wait', m.note || 'Working'));
    else a.innerHTML = md(m.content || '');
    turn.append(a);
    if (m.status !== 'running') turn.append(metaNode(m));
  }
  box.scrollTop = box.scrollHeight;
}
function confirmNode(m) {
  const n = el('div', 'confirm');
  n.append(el('div', '', `${label(m.confirm.backend)} is a paid model, billed to API credit and not to your subscription. This prompt could cost up to ${money(m.confirm.worst)}.`));
  const row = el('div', 'row');
  if (m.confirm.plan) {
    n.append(el('div', '', `${label(m.confirm.plan)} is ready and uses your subscription instead.`));
    row.append(btn(`Use ${label(m.confirm.plan)}`, () => { drop(m); send({ ...m.args, backend: m.confirm.plan }, m.prompt); }, 'go'));
  }
  row.append(btn(`${m.confirm.plan ? 'Pay' : 'Send'}, up to ${money(m.confirm.worst)}`, () => { drop(m); send({ ...m.args, confirm: true }, m.prompt); }, m.confirm.plan ? '' : 'go'));
  row.append(btn('Cancel', () => { drop(m); if (!m.args.redo_of) { ta.value = m.prompt; grow(); } renderThread(); }));
  n.append(row);
  return n;
}
function drop(m) {
  const i = S.turns.indexOf(m);
  if (i < 0) return;
  const q = S.turns[i - 1];
  S.turns.splice(q && q.role === 'user' && !q.id && !m.args.redo_of ? i - 1 : i, q && q.role === 'user' && !q.id && !m.args.redo_of ? 2 : 1);
}
function emptyNode() {
  const n = el('div', 'empty');
  n.append(el('h1', '', 'One box, every model.'));
  n.append(el('p', '', 'Type a prompt and send. The route is picked for you: your own machines for routine and private work, your Claude subscription only for harder work, never a paid model.'));
  const ul = el('ul', 'ready');
  for (const b of S.state?.backends || []) {
    const li = el('li');
    li.append(el('span', '', `${b.label} (${BILL[b.billing]})`), el('span', b.ready ? 'ok' : 'no', b.ready ? 'ready' : b.why));
    ul.append(li);
  }
  n.append(ul);
  return n;
}

// ---- send, watch, resume -----------------------------------------------------------------------------------------
let raf = 0;
const paint = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; renderThread(); }); };

function onEvent(ev, pending) {
  if (ev.t === 'job') { S.conv = ev.conv; Object.assign(pending, { id: ev.msg_id, job: ev.id, n: 0, note: `${label(ev.route.backend)} is working` }); }
  else if (ev.t === 'fallback') pending.note = `${label(ev.from)} failed, trying ${label(ev.to)}`;
  else if (ev.t === 'd') pending.content += ev.v;
  else if (ev.t === 'done') { Object.assign(pending, ev.msg); renderStat(ev); }
  else if (ev.t === 'err') Object.assign(pending, { status: 'error', content: ev.msg });
  else if (ev.t === 'confirm') Object.assign(pending, { confirm: ev, status: 'confirm' });
  if (pending.job && ev.t !== 'ping') pending.n = (pending.n || 0) + 1;
  paint();
}
async function send(extra = {}, again) {
  if (S.busy) return;
  const prompt = again ?? ta.value.trim();
  if (!extra.redo_of && !prompt) return;
  S.busy = true; $('sendBtn').disabled = true;
  const args = { backend: S.pick === 'auto' ? null : S.pick, private: S.priv, notes: S.notes, ...extra };
  const pending = { role: 'assistant', content: '', status: 'running', args, prompt };
  if (extra.redo_of) {
    const i = S.turns.findIndex((m) => m.id === extra.redo_of);
    S.turns[i].redoOpen = false;
    S.turns.splice(i + 1, 0, pending);
  } else {
    S.turns.push({ role: 'user', content: prompt }, pending);
    ta.value = ''; grow();
  }
  renderThread();
  try {
    const r = await fetch('/api/send', { method: 'POST', headers: headers(), body: JSON.stringify({ prompt, conv: S.conv, ...args }) });
    if (r.status === 401) { askCode(); throw new Error('Enter the access code, then send again.'); }
    await readStream(r, (ev) => onEvent(ev, pending));
    if (pending.status === 'running') await resume();
    else if (extra.redo_of && pending.status === 'done') S.turns.find((m) => m.id === extra.redo_of).superseded = 1;
  } catch (e) {
    if (pending.job) await resume(); else Object.assign(pending, { status: 'error', content: e.message });
  }
  S.busy = false; $('sendBtn').disabled = false;
  renderThread(); preview();
}
// The job lives on the host. After a dropped connection or a return to the app, reload the conversation as saved
// and, if an answer is still being written, attach to it again.
let resuming = false;
async function resume() {
  if (resuming || !S.conv) return;
  resuming = true;
  try {
    for (let tries = 0; tries < 30; tries++) {
      let rows;
      try { rows = await api('/api/conv?id=' + S.conv); } catch { await new Promise((r) => setTimeout(r, 2000)); continue; }
      S.turns = rows;
      const live = rows.find((m) => m.status === 'running');
      renderThread();
      if (!live) { refresh().catch(() => {}); break; }
      try {
        const r = await fetch(`/api/job?id=${live.job}&from=0`, { headers: headers() });
        if (!r.ok) { await new Promise((res) => setTimeout(res, 1500)); continue; }
        live.content = '';
        await readStream(r, (ev) => { if (ev.t !== 'job') onEvent(ev, live); });
      } catch { await new Promise((r) => setTimeout(r, 2000)); }
    }
  } finally { resuming = false; }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && !S.busy && S.turns.some((m) => m.status === 'running')) resume(); });

// ---- composer ----------------------------------------------------------------------------------------------------
const ta = $('prompt');
function grow() { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight + 2, innerHeight * 0.38) + 'px'; }
let pt = 0;
function preview() {
  clearTimeout(pt);
  pt = setTimeout(async () => {
    const text = ta.value.trim(), box = $('preview'), b = backend(S.pick);
    const mine = S.pick === 'auto' ? 'Auto' : `Manual: ${b.label} (${BILL[b.billing]})`;
    box.replaceChildren(el('b', '', mine + (S.priv || S.state.local_only ? ', local only' : '')));
    if (!text || S.pick !== 'auto') return;
    try {
      const r = await api('/api/route', { method: 'POST', body: { prompt: text, conv: S.conv, private: S.priv } });
      box.append(r.backend ? `  will use ${label(r.backend)}` : '  no route available');
    } catch { /* advice only */ }
  }, 350);
}
ta.addEventListener('input', () => { grow(); preview(); });
ta.addEventListener('keydown', (e) => {
  // Enter sends only with a hardware keyboard and a mouse; on a phone Enter is a new line and Send is the button.
  if (e.key !== 'Enter' || e.shiftKey || e.isComposing || e.keyCode === 229) return;
  if (!matchMedia('(pointer: fine)').matches) return;
  e.preventDefault(); send();
});
$('composer').addEventListener('submit', (e) => { e.preventDefault(); send(); });
$('notesOn').addEventListener('change', () => { S.notes = $('notesOn').checked; store.set('router-notes', S.notes ? '1' : '0'); });
$('privOn').addEventListener('change', () => { S.priv = $('privOn').checked; store.set('router-private', S.priv ? '1' : ''); preview(); });

// ---- sheets ----------------------------------------------------------------------------------------------------
for (const d of document.querySelectorAll('dialog.sheet')) {
  d.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => d.close()));
  // Click-outside for browsers without <dialog closedby>.
  if (!('closedBy' in HTMLDialogElement.prototype) && d.getAttribute('closedby') === 'any') {
    d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
  }
}
$('menuBtn').addEventListener('click', async () => {
  $('menu').showModal();
  const list = $('convs'); list.replaceChildren(el('p', 'hint', 'Loading'));
  try {
    const convs = await api('/api/convs');
    list.replaceChildren();
    if (!convs.length) list.append(el('p', 'hint', 'No prompts yet.'));
    for (const c of convs) {
      const row = el('div', 'conv');
      const open = btn('', async () => { S.conv = c.id; $('menu').close(); await resume(); }, 'open');
      open.append(c.title, el('small', '', `${new Date(c.updated * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}, ${c.turns} ${c.turns === 1 ? 'prompt' : 'prompts'}`));
      const del = btn('×', async () => {
        if (del.dataset.sure) { await api('/api/conv?id=' + c.id, { method: 'DELETE' }); row.remove(); if (S.conv === c.id) newPrompt(); refresh(); }
        else { del.dataset.sure = '1'; del.textContent = 'Del?'; }
      }, 'del');
      del.setAttribute('aria-label', 'Delete ' + c.title);
      row.append(open, del); list.append(row);
    }
  } catch (e) { list.replaceChildren(el('p', 'msg', e.message)); }
});
function newPrompt() { S.conv = null; S.turns = []; renderThread(); }
$('newBtn').addEventListener('click', () => { newPrompt(); $('menu').close(); ta.focus(); });
$('settingsBtn').addEventListener('click', () => { $('menu').close(); openSettings(); });
$('savingsBtn').addEventListener('click', () => { $('menu').close(); openUsage(); });
$('statBtn').addEventListener('click', openUsage);

let usageDays = Number(store.get('router-usage-days')) || 30;
async function openUsage() {
  const box = $('savingsBody');
  if (!$('savings').open) { box.replaceChildren(el('p', 'hint', 'Loading')); $('savings').showModal(); }
  let u;
  try { u = await api('/api/usage?days=' + usageDays); } catch (e) { box.replaceChildren(el('p', 'msg', e.message)); return; }
  const sp = u.spend, s = u.stats, cents = (x) => money(x).replace(/(\.\d\d)\d+$/, '$1');
  box.replaceChildren();
  box.append(el('div', 'big', cents(sp.today)));
  box.append(el('p', '', `spent today of a $${sp.daily_usd} limit. This month ${cents(sp.month)} of $${sp.monthly_usd}. Paid API calls are ${sp.paid_enabled ? 'on' : 'off'}.`));
  // Three kinds of Claude money, never mixed: the subscription, extra usage on top of it, and API credit.
  const pw = u.plan_week.filter((r) => r.backend === 'claude_code'), pn = pw.reduce((t, r) => t + r.n, 0), pt = pw.reduce((t, r) => t + r.tok, 0);
  const planReady = backend('claude_code')?.ready;
  box.append(el('div', 'chart-title', '1. Claude subscription'),
    el('p', '', planReady || pn ? `${pn} answers, about ${pt.toLocaleString()} tokens, through your Claude Code sign-in in the last 7 days.` : 'Not connected. No prompt from the router has used your subscription.'),
    el('p', 'hint', 'How much of the weekly allowance is left is held by Anthropic and the router cannot read it. See Usage in the Claude app settings.'));
  const pu = (u.plan_use || {}).claude_code;
  if (pu) box.append(el('p', 'hint', `Auto may send it ${pu.cap_day ?? 'any number of'} answers a day and ${pu.cap_week ?? 'any number'} a week: ${pu.day} used today, ${pu.week} in the last 7 days.${pu.limited_until ? ' Claude reported its allowance is used up, so Auto is leaving it alone until ' + new Date(pu.limited_until * 1000).toLocaleTimeString([], { timeStyle: 'short' }) + '.' : ''}`));
  box.append(el('div', 'chart-title', '2. Extra usage'),
    el('p', 'hint', 'Extra usage is billed by Anthropic on top of the subscription once its allowance runs out, if it is switched on in your Claude account. The router cannot read it or cap it. Its limit is set in the Claude app settings.'));
  box.append(el('div', 'chart-title', '3. Claude API credit'));
  for (const c of u.credits) {
    const name = c.key === 'ANTHROPIC_API_KEY' ? 'Claude API' : c.key.replace(/_API_KEY$/, '');
    if (c.credit > 0) {
      const m = el('div', 'meter'), f = el('div'); f.style.width = Math.min(100, 100 * c.spent / c.credit) + '%'; m.append(f);
      box.append(m, el('p', 'hint', `${name}: ${cents(c.spent)} of $${c.credit} included credit this month${c.spent > c.credit ? `, ${cents(c.spent - c.credit)} over` : ''}.`));
    } else if (c.key === 'ANTHROPIC_API_KEY') {
      box.append(el('p', 'hint', `${cents(c.spent)} spent this month through the router. Paid API calls are ${sp.paid_enabled ? 'on' : 'off'}. No included credit entered; if the Claude Console shows one, enter it under Settings, Spending.`));
    }
  }
  const range = el('div', 'range');
  for (const d of [7, 30, 90]) {
    const b = btn(`${d} days`, () => { usageDays = d; store.set('router-usage-days', String(d)); openUsage(); });
    b.setAttribute('aria-pressed', String(d === usageDays)); range.append(b);
  }
  box.append(range);
  const CLS = ['free', 'metered', 'plan'], NAME = { free: 'Free', metered: 'Paid API', plan: 'On plan' };
  const day = (d) => new Date(d.date + 'T12:00').toLocaleDateString([], { month: 'short', day: 'numeric' });
  const readout = el('div', 'readout', 'Tap a bar for that day.');
  const show = (d, b) => {
    box.querySelectorAll('.bars button').forEach((x) => x.setAttribute('aria-pressed', 'false'));
    box.querySelectorAll(`.bars button[data-d="${d.date}"]`).forEach((x) => x.setAttribute('aria-pressed', 'true'));
    const models = Object.entries(d.models).map(([id, m]) => `${label(id)} ${m.n}${m.cost > 0 ? ' (' + money(m.cost) + ')' : ''}`).join(', ');
    readout.textContent = `${day(d)}: ${CLS.map((c) => `${NAME[c].toLowerCase()} ${d[c].n}`).join(', ')}. Spent ${money(CLS.reduce((t, c) => t + d[c].cost, 0))}.` + (models ? ` ${models}.` : '');
  };
  const chart = (title, value, parts, fmt) => {
    const max = Math.max(...u.days.map((d) => parts.reduce((t, c) => t + value(d, c), 0)));
    const head = el('div', 'chart-title', title); head.append(el('span', '', max > 0 ? `peak ${fmt(max)}` : ''));
    box.append(head);
    if (!(max > 0)) { box.append(el('p', 'hint', 'Nothing in this period.')); return; }
    const bars = el('div', 'bars');
    for (const d of u.days) {
      const b = btn('', () => show(d)); b.dataset.d = d.date; b.setAttribute('aria-pressed', 'false');
      b.setAttribute('aria-label', `${day(d)}: ${parts.map((c) => `${NAME[c]} ${fmt(value(d, c))}`).join(', ')}`);
      for (const c of parts) if (value(d, c) > 0) { const seg = el('div', 's-' + c); seg.style.height = (100 * value(d, c) / max) + '%'; b.append(seg); }
      bars.append(b);
    }
    const ax = el('div', 'axis'); ax.append(el('span', '', day(u.days[0])), el('span', '', day(u.days[u.days.length - 1])));
    box.append(bars, ax);
  };
  const lg = el('div', 'legend');
  for (const c of CLS) { const item = el('span'); item.append(el('i', 's-' + c), NAME[c]); lg.append(item); }
  box.append(lg);
  chart('Answers per day', (d, c) => d[c].n, CLS, (x) => String(x));
  chart('Paid API spend per day', (d) => d.metered.cost, ['metered'], money);
  box.append(readout);
  box.append(el('div', 'chart-title', 'By model, all time'));
  const wrap = el('div', 'scrollx'), t = el('table'), head = el('tr');
  for (const h of ['Model', 'Answers', 'OK', 'Redone', 'Bad', 'Spent', '$ per OK']) head.append(el('th', '', h));
  t.append(head);
  for (const [id, b] of Object.entries(s.by_backend)) {
    const tr = el('tr');
    for (const v of [label(id), b.n, b.success, b.redone, b.bad, money(b.cost), b.billing === 'metered' ? money(b.cost_per_success) : BILL[b.billing] || '']) tr.append(el('td', '', String(v)));
    t.append(tr);
  }
  wrap.append(t); box.append(wrap);
  box.append(el('p', 'hint', `An answer counts as OK unless it was rated Bad, redone on another model, or failed. "$ per OK" is the figure Auto is judged on. Against sending the OK answers to ${label(S.state.baseline)}, the estimate is ${money(s.saved)} saved.`));
  box.append(el('p', 'hint', 'This screen counts only prompts sent through the router. Usage in the Claude apps and Claude Code is not visible here.'));
}

// ---- settings --------------------------------------------------------------------------------------------------
let CFG = null;
const say = (text, ok) => { const m = $('settingsMsg'); m.textContent = text; m.className = 'msg' + (ok ? ' ok' : ''); };
async function saveCfg() {
  try { await api('/api/config', { method: 'POST', body: CFG }); await refresh(); await fillSettings(); say('Saved.', true); }
  catch (e) { say(e.message); }
}
async function openSettings(note) {
  $('settings').showModal();
  say(note || '');
  try { await fillSettings(); } catch (e) { say(e.message); }
}
function options(sel, current) {
  sel.replaceChildren();
  for (const [id, b] of Object.entries(CFG.backends)) { const o = el('option', '', b.label); o.value = id; o.selected = id === current; sel.append(o); }
}
async function fillSettings() {
  CFG = await api('/api/config');
  const keys = $('keys'); keys.replaceChildren();
  for (const [name, set] of Object.entries(S.state.keys)) {
    const f = el('form', 'field');
    const n = el('div', 'name'); n.append(name, el('b', set ? '' : 'no', set ? 'set' : 'not set'));
    const inp = el('input'); inp.type = 'password'; inp.placeholder = set ? 'Paste to replace' : 'Paste key'; inp.autocomplete = 'off';
    inp.setAttribute('aria-label', name);
    const b = el('button', '', 'Save'); b.type = 'submit';
    f.append(n, inp, b);
    f.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!inp.value.trim()) return;
      try { await api('/api/keys', { method: 'POST', body: { [name]: inp.value } }); await refresh(); await fillSettings(); say(`${name} saved.`, true); }
      catch (err) { say(err.message); }
    });
    keys.append(f);
  }
  const eps = $('endpoints'); eps.replaceChildren();
  for (const [id, b] of Object.entries(CFG.backends)) {
    if (b.kind !== 'openai' || !(b.local || !b.model)) continue;
    const st = backend(id);
    const box = el('form', 'ep');
    const n = el('div', 'field'); const nm = el('div', 'name'); nm.append(b.label, el('b', st.ready ? '' : 'no', st.ready ? 'ready' : st.why)); n.append(nm);
    const url = el('input'); url.type = 'url'; url.value = b.base_url || ''; url.placeholder = 'http://address:port/v1'; url.setAttribute('aria-label', b.label + ' address');
    url.autocapitalize = 'none'; url.spellcheck = false;
    const pair = el('div', 'pair');
    const model = el('input'); model.value = b.model || ''; model.placeholder = 'model name'; model.setAttribute('aria-label', b.label + ' model');
    model.autocapitalize = 'none'; model.spellcheck = false; model.setAttribute('list', 'models-' + id);
    const dl = el('datalist'); dl.id = 'models-' + id;
    pair.append(model, btn('Find', async () => {
      CFG.backends[id].base_url = url.value.trim();
      try {
        await api('/api/config', { method: 'POST', body: CFG });
        const r = await api('/api/models?backend=' + id);
        dl.replaceChildren(...r.models.map((m) => { const o = el('option'); o.value = m; return o; }));
        say(`${r.models.length} models found. Tap the model box to pick one.`, true);
        if (!model.value && r.models.length === 1) model.value = r.models[0];
      } catch (e) { say(e.message); }
    }));
    const save = el('button', '', 'Save ' + b.label); save.type = 'submit';
    box.append(n, url, pair, dl, save);
    box.addEventListener('submit', (e) => { e.preventDefault(); Object.assign(CFG.backends[id], { base_url: url.value.trim(), model: model.value.trim() }); saveCfg(); });
    eps.append(box);
  }
  fillNotes();
  $('paidOn').checked = !!CFG.spend.paid_enabled;
  $('capCredit').value = (CFG.spend.included_credit_usd || {}).ANTHROPIC_API_KEY || 0;
  $('capDay').value = CFG.spend.daily_usd; $('capMonth').value = CFG.spend.monthly_usd; $('capAsk').value = CFG.spend.confirm_over_usd;
  const cap = (CFG.auto.plan_caps || {}).claude_code || {};
  $('localOnly').checked = !!CFG.auto.local_only; $('capPlanDay').value = cap.day ?? ''; $('capPlanWeek').value = cap.week ?? '';
  $('thMedium').value = CFG.policy.thresholds.medium; $('thHard').value = CFG.policy.thresholds.hard;
  options($('baseline'), CFG.policy.baseline);
  $('cfgJson').value = JSON.stringify(CFG, null, 1);
}
async function fillNotes(n) {
  try { n = n || await api('/api/notes'); } catch { return; }
  $('notesStat').textContent = !n.enabled ? 'Notes are off. Switch them on from the host.'
    : `${n.files} notes in ${n.folders.join(', ') || 'no folder'}, ${n.passages} passages, ranked by ${n.ranking}. Left out: ${n.left_out_files} files and ${n.left_out_passages} passages that looked like secrets or money paperwork.${n.indexed_at ? ' Last read ' + new Date(n.indexed_at * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }) + '.' : ''}${n.embed_refused ? ' The embeddings address is not local, so it is not used.' : ''}`;
  $('notesReindex').hidden = !n.enabled;
}
$('notesReindex').addEventListener('click', async () => {
  say('Reading the notes');
  try { await fillNotes(await api('/api/notes/reindex', { method: 'POST', body: {} })); say('Notes read.', true); } catch (e) { say(e.message); }
});
$('saveSpend').addEventListener('click', () => {
  CFG.spend = { included_credit_usd: { ...(CFG.spend.included_credit_usd || {}), ANTHROPIC_API_KEY: Number($('capCredit').value) }, paid_enabled: $('paidOn').checked, daily_usd: Number($('capDay').value), monthly_usd: Number($('capMonth').value), confirm_over_usd: Number($('capAsk').value) };
  saveCfg();
});
$('saveRouting').addEventListener('click', () => {
  CFG.auto.local_only = $('localOnly').checked;
  CFG.auto.plan_caps = { ...(CFG.auto.plan_caps || {}), claude_code: { day: Number($('capPlanDay').value), week: Number($('capPlanWeek').value) } };
  CFG.policy.thresholds = { medium: Number($('thMedium').value), hard: Number($('thHard').value) };
  CFG.policy.baseline = $('baseline').value;
  saveCfg();
});
$('saveJson').addEventListener('click', () => {
  try { CFG = JSON.parse($('cfgJson').value); } catch (e) { say('Not valid JSON: ' + e.message); return; }
  saveCfg();
});

// ---- start -----------------------------------------------------------------------------------------------------
const hashCode = new URLSearchParams(location.hash.slice(1)).get('code');
if (hashCode) { S.code = hashCode; store.set('router-code', hashCode); history.replaceState(null, '', location.pathname); }
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
refresh().then(preview).catch(() => {});
