'use strict';
// PHLASMA Router phone app. No framework, no build step. Talks to the router's /api.
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* private window */ } },
};

const S = { code: store.get('router-code') || '', state: null, conv: null, forced: null, busy: false, turns: [] };

// ---- api -------------------------------------------------------------------------------------------------------
async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { 'X-Router-Code': S.code, 'Content-Type': 'application/json' },
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (r.status === 401) { askCode(); throw new Error('locked'); }
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
const money = (x) => x == null ? 'unpriced' : (x < 0 ? '-' : '') + '$' + (Math.abs(x) >= 1 ? Math.abs(x).toFixed(2) : Math.abs(x) >= 0.01 ? Math.abs(x).toFixed(3) : Math.abs(x).toFixed(4));
const label = (id) => (S.state?.backends.find((b) => b.id === id) || {}).label || id;

function askCode() {
  if (!$('codeDlg').open) $('codeDlg').showModal();
}
$('codeForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  S.code = $('codeInput').value.trim();
  try { await refresh(); store.set('router-code', S.code); $('codeDlg').close(); $('codeMsg').textContent = ''; }
  catch { $('codeMsg').textContent = 'That code did not work.'; }
});

// ---- state, chips, header ----------------------------------------------------------------------------------------
async function refresh() {
  S.state = await api('/api/state');
  renderChips(); renderStat();
  if (!S.turns.length) renderThread();
}
function renderStat(stats) {
  if (stats) S.state.stats = stats;
  $('statSaved').textContent = money(S.state.stats.saved);
}
function renderChips() {
  const box = $('chips');
  box.replaceChildren();
  const add = (id, text, b) => {
    const c = el('button', 'chip' + (b && !b.ready ? ' off' : ''), text);
    c.type = 'button'; c.setAttribute('role', 'radio'); c.setAttribute('aria-checked', String(S.forced === id));
    if (b && !b.ready) c.title = b.why;
    c.addEventListener('click', () => {
      if (b && !b.ready) { openSettings(`${b.label}: ${b.why}.`); return; }
      S.forced = id; renderChips(); preview();
    });
    box.append(c);
  };
  add(null, 'Auto');
  const bs = [...S.state.backends].sort((a, b) => Number(b.ready) - Number(a.ready));
  for (const b of bs) add(b.id, b.label, b);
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
function whyText(r) {
  const rs = r.reasons.map(([n, w]) => `${n} ${w > 0 ? '+' : ''}${w}`).join(', ') || 'no rule matched';
  return `score ${r.score}: ${rs}`;
}
function metaNode(m) {
  const r = m.route || {};
  const wrap = el('div');
  const meta = el('div', 'meta');
  meta.append(el('span', 'who', label(m.backend)));
  meta.append(el('span', '', `${r.mode || 'auto'} ${r.mode === 'manual' ? '' : r.tier || ''}`.trim()));
  meta.append(el('span', '', `${m.tok_in}>${m.tok_out} tok${m.estimated ? ' est.' : ''}`));
  meta.append(el('span', '', money(m.cost)));
  if (m.superseded) meta.append(el('span', 'lost', 'redone'));
  else if (m.cost != null && m.baseline != null) {
    const s = m.baseline - m.cost;
    meta.append(el('span', s >= 0 ? 'saved' : 'lost', `saved ${money(s)}`));
  }
  meta.append(el('span', '', `${(m.ms / 1000).toFixed(1)}s`));
  if (!m.superseded && m.id) {
    const top = S.state.tiers.hard[0];
    if (m.backend !== top) {
      const up = el('button', '', 'Stronger'); up.type = 'button';
      up.addEventListener('click', () => send({ redo_of: m.id }));
      meta.append(up);
    }
    const cp = el('button', '', 'Copy'); cp.type = 'button';
    cp.addEventListener('click', async () => { try { await navigator.clipboard.writeText(m.content); cp.textContent = 'Copied'; } catch { cp.textContent = 'No access'; } });
    meta.append(cp);
  }
  wrap.append(meta);
  if (r.reasons) {
    const d = el('details', 'why'); d.append(el('summary', '', 'Why this model'));
    d.append(el('div', '', `${m.model}. ${whyText(r)}.`));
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
    if (m.error) { turn.append(el('div', 'err', m.error)); continue; }
    const a = el('div', 'a' + (m.superseded ? ' old' : ''));
    if (m.pending && !m.content) a.append(el('span', 'wait', m.note || 'Routing'));
    else a.innerHTML = md(m.content);
    turn.append(a);
    if (!m.pending) turn.append(metaNode(m));
  }
  box.scrollTop = box.scrollHeight;
}
function emptyNode() {
  const n = el('div', 'empty');
  n.append(el('h1', '', 'One box, every model.'));
  n.append(el('p', '', 'Auto sends each prompt to the cheapest model that can handle it. Pick a model below to force one.'));
  const ul = el('ul', 'ready');
  for (const b of S.state?.backends || []) {
    const li = el('li');
    li.append(el('span', '', b.label), el('span', b.ready ? 'ok' : 'no', b.ready ? `ready, ${b.tier || 'manual only'}` : b.why));
    ul.append(li);
  }
  n.append(ul);
  return n;
}

// ---- send ------------------------------------------------------------------------------------------------------
let raf = 0;
const paint = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; renderThread(); }); };

async function send(extra = {}) {
  if (S.busy) return;
  const prompt = $('prompt').value.trim();
  if (!extra.redo_of && !prompt) return;
  S.busy = true; $('sendBtn').disabled = true;
  const pending = { role: 'assistant', content: '', pending: true };
  if (extra.redo_of) {
    const i = S.turns.findIndex((m) => m.id === extra.redo_of);
    S.turns[i].superseded = 1;
    S.turns.splice(i + 1, 0, pending);
    pending.note = 'Asking a stronger model';
  } else {
    S.turns.push({ role: 'user', content: prompt }, pending);
    $('prompt').value = ''; grow();
  }
  renderThread();
  try {
    const r = await fetch('/api/send', { method: 'POST', headers: { 'X-Router-Code': S.code, 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt, conv: S.conv, backend: extra.redo_of ? null : S.forced, ...extra }) });
    if (r.status === 401) { askCode(); throw new Error('Enter the access code, then send again.'); }
    const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, nl); buf = buf.slice(nl + 1);
        if (line) onEvent(JSON.parse(line), pending);
      }
    }
    if (pending.pending) throw new Error('The connection dropped. If the answer finished it is saved: open History.');
  } catch (e) {
    Object.assign(pending, { pending: false, error: e.message });
  }
  S.busy = false; $('sendBtn').disabled = false; S.forced = null;
  renderChips(); renderThread(); preview();
}
function onEvent(ev, pending) {
  if (ev.t === 'route') { S.conv = ev.conv; pending.note = `${label(ev.route.backend)} is working`; }
  else if (ev.t === 'fallback') pending.note = `${label(ev.from)} failed, trying ${label(ev.to)}`;
  else if (ev.t === 'd') pending.content += ev.v;
  else if (ev.t === 'done') { Object.assign(pending, ev.msg, { pending: false }); renderStat(ev.stats); }
  else if (ev.t === 'err') { Object.assign(pending, { pending: false, error: ev.msg }); if (ev.conv) S.conv = ev.conv; }
  paint();
}

// ---- composer ----------------------------------------------------------------------------------------------------
const ta = $('prompt');
function grow() { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight + 2, innerHeight * 0.38) + 'px'; }
let pt = 0;
function preview() {
  clearTimeout(pt);
  pt = setTimeout(async () => {
    const text = ta.value.trim();
    const box = $('preview');
    if (!text) { box.textContent = S.forced ? `Forced: ${label(S.forced)}` : 'Auto: cheapest model that can handle the prompt'; return; }
    try {
      const r = await api('/api/route', { method: 'POST', body: { prompt: text, conv: S.conv, backend: S.forced } });
      box.replaceChildren();
      if (!r.backend) { box.textContent = 'No model is ready. Open Settings.'; return; }
      const got = (S.state.backends.find((x) => x.id === r.backend) || {}).tier;
      const lower = r.mode === 'auto' && got && ['easy', 'medium', 'hard'].indexOf(got) < ['easy', 'medium', 'hard'].indexOf(r.tier);
      box.append(el('b', '', label(r.backend)), ` ${r.mode}${r.mode === 'manual' ? '' : ' ' + r.tier}${lower ? ` (no ${r.tier} model ready)` : ''}, ${whyText(r)}`);
    } catch { /* keep the last preview */ }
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
      const open = el('button', 'open'); open.type = 'button';
      open.append(c.title, el('small', '', `${new Date(c.updated * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}, ${c.turns} ${c.turns === 1 ? 'prompt' : 'prompts'}`));
      open.addEventListener('click', async () => { S.turns = await api('/api/conv?id=' + c.id); S.conv = c.id; renderThread(); $('menu').close(); });
      const del = el('button', 'del', '×'); del.type = 'button'; del.setAttribute('aria-label', 'Delete ' + c.title);
      del.addEventListener('click', async () => {
        if (del.dataset.sure) { await api('/api/conv?id=' + c.id, { method: 'DELETE' }); row.remove(); if (S.conv === c.id) newPrompt(); refresh(); }
        else { del.dataset.sure = '1'; del.textContent = 'Del?'; }
      });
      row.append(open, del); list.append(row);
    }
  } catch (e) { list.replaceChildren(el('p', 'msg', e.message)); }
});
function newPrompt() { S.conv = null; S.turns = []; renderThread(); }
$('newBtn').addEventListener('click', () => { newPrompt(); $('menu').close(); ta.focus(); });
$('settingsBtn').addEventListener('click', () => { $('menu').close(); openSettings(); });
$('savingsBtn').addEventListener('click', () => { $('menu').close(); openSavings(); });
$('statBtn').addEventListener('click', openSavings);

function openSavings() {
  const s = S.state.stats, box = $('savingsBody');
  box.replaceChildren();
  box.append(el('div', 'big', money(s.saved)));
  const pct = s.baseline > 0 ? Math.round(100 * s.saved / s.baseline) : 0;
  box.append(el('p', '', `Estimate. ${s.answers} answers cost ${money(s.spent)}. The same tokens on ${label(S.state.baseline)} would have cost ${money(s.baseline)}${s.baseline > 0 ? `, so ${pct}% less` : ''}.` +
    (s.redone ? ` ${s.redone} redone on a stronger model, counted as spend.` : '') + (s.unpriced ? ` ${s.unpriced} answers have no price set and count as $0.` : '')));
  const t = el('table'); const head = el('tr');
  for (const h of ['Model', 'Answers', 'Tokens in', 'Tokens out', 'Spent']) head.append(el('th', '', h));
  t.append(head);
  for (const [id, b] of Object.entries(s.by_backend)) {
    const tr = el('tr');
    for (const v of [label(id), b.n, b.tok_in.toLocaleString(), b.tok_out.toLocaleString(), money(b.cost)]) tr.append(el('td', '', String(v)));
    t.append(tr);
  }
  box.append(t);
  $('savings').showModal();
}

// ---- settings --------------------------------------------------------------------------------------------------
let CFG = null;
const say = (text, ok) => { const m = $('settingsMsg'); m.textContent = text; m.className = 'msg' + (ok ? ' ok' : ''); };
async function saveCfg() {
  try { await api('/api/config', { method: 'POST', body: CFG }); say('Saved.', true); await refresh(); await fillSettings(); }
  catch (e) { say(e.message); }
}
async function openSettings(note) {
  $('settings').showModal();
  say(note || '');
  try { await fillSettings(); } catch (e) { say(e.message); }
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
      try { await api('/api/keys', { method: 'POST', body: { [name]: inp.value } }); say(`${name} saved.`, true); await refresh(); await fillSettings(); }
      catch (err) { say(err.message); }
    });
    keys.append(f);
  }
  const eps = $('endpoints'); eps.replaceChildren();
  for (const [id, b] of Object.entries(CFG.backends)) {
    if (b.kind !== 'openai' || !(b.local || !b.model)) continue;
    const st = S.state.backends.find((x) => x.id === id);
    const box = el('form', 'ep');
    const n = el('div', 'field'); const nm = el('div', 'name'); nm.append(b.label, el('b', st.ready ? '' : 'no', st.ready ? 'ready' : st.why)); n.append(nm);
    const url = el('input'); url.type = 'url'; url.value = b.base_url || ''; url.placeholder = 'http://address:port/v1'; url.setAttribute('aria-label', b.label + ' address');
    url.autocapitalize = 'none'; url.spellcheck = false;
    const pair = el('div', 'pair');
    const model = el('input'); model.value = b.model || ''; model.placeholder = 'model name'; model.setAttribute('aria-label', b.label + ' model');
    model.autocapitalize = 'none'; model.spellcheck = false; model.setAttribute('list', 'models-' + id);
    const dl = el('datalist'); dl.id = 'models-' + id;
    const find = el('button', '', 'Find'); find.type = 'button';
    find.addEventListener('click', async () => {
      CFG.backends[id].base_url = url.value.trim();
      try {
        await api('/api/config', { method: 'POST', body: CFG });
        const r = await api('/api/models?backend=' + id);
        dl.replaceChildren(...r.models.map((m) => { const o = el('option'); o.value = m; return o; }));
        say(`${r.models.length} models found. Tap the model box to pick one.`, true);
        if (!model.value && r.models.length === 1) model.value = r.models[0];
      } catch (e) { say(e.message); }
    });
    pair.append(model, find);
    const save = el('button', '', 'Save ' + b.label); save.type = 'submit';
    box.append(n, url, pair, dl, save);
    box.addEventListener('submit', (e) => { e.preventDefault(); Object.assign(CFG.backends[id], { base_url: url.value.trim(), model: model.value.trim() }); saveCfg(); });
    eps.append(box);
  }
  $('thMedium').value = CFG.policy.thresholds.medium; $('thHard').value = CFG.policy.thresholds.hard;
  const sel = $('baseline'); sel.replaceChildren();
  for (const [id, b] of Object.entries(CFG.backends)) { const o = el('option', '', b.label); o.value = id; o.selected = id === CFG.policy.baseline; sel.append(o); }
  $('cfgJson').value = JSON.stringify(CFG, null, 1);
}
$('saveRouting').addEventListener('click', () => {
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
