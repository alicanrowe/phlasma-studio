// The page: routes, and the one loop of ask, solve, look, change.
import { api } from './api.js';
import { Files, History, family } from './dialogs.js';
import { h, mark, say } from './dom.js';
import { clockWords, exact, low, num, plural, seconds, unit, when } from './format.js';
import { Home } from './home.js';
import { checkWords, namedIn, partName, reason, stageWords } from './plain.js';
import { Proof, summary } from './proof.js';
import { Sentence } from './sentence.js';
import { Stage } from './stage.js';
import { createStore } from './store.js';
import { choiceLabel, plainSentence } from './templates.js';

const LIVE = ['queued', 'running'];
/** view: the finished version on screen. live: a run in progress. prev: the version the one on screen is compared with. */
const store = createStore({ catalog: [], runs: [], view: null, prev: null, live: null, sel: null, held: [], job: {}, fixes: null, note: '' });
const get = store.get, set = store.set;

// ---- the pieces
const files = new Files(), history_ = new History({ onOpen: (id) => go(`/run/${id}`) });
const home = new Home({ onStart: (body) => start(body) });
const sentence = new Sentence({ onDraft: draft, onCommit: (ch) => edit(ch), onRelease: (k) => edit({}, [k]) });
const proof = new Proof({ onSelect: (id) => set({ sel: id }) });
const stage = new Stage({ onPick: (d, el) => (d.input ? sentence.focus(d.input) : holdBox(d, el)) });
const panel = h('div', { class: 'panel' }), foot = h('div'), side = h('aside', { class: 'proof', 'aria-label': 'The proof' }, panel, proof.el, foot, h('div', { class: 'about' }));
const about = side.lastChild;
const work = h('main', { class: 'work', id: 'main' }, sentence.el, h('div', { class: 'split' }, stage.el, side));
const nav = h('header', { class: 'top' }, h('a', { class: 'skip', href: '#main', text: 'Skip to the part' }), h('a', { class: 'brand', href: '/', text: 'Phlasma', onclick: link }), h('nav', { 'aria-label': 'Main' },
  h('button', { type: 'button', class: 'quiet', onclick: () => history_.open(get().live?.id || get().view?.id), text: 'Earlier parts' }), h('a', { class: 'quiet new', href: '/', text: 'New part', onclick: link })));
const page = h('div', { class: 'page' });
document.getElementById('app').append(nav, page);

function link(e) { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); go(e.currentTarget.getAttribute('href')); }
function go(path, replace) { if (location.pathname !== path) history[replace ? 'replaceState' : 'pushState'](null, '', path); route(); }
addEventListener('popstate', route);

// ---- routes
let stop = null, seq = 0;
async function route() {
  const id = /^\/run\/([\w-]+)/.exec(location.pathname)?.[1], n = ++seq;
  if (!id) {
    stop?.(); stop = null; set({ live: null }); document.title = 'Phlasma'; document.body.dataset.page = 'home';
    page.replaceChildren(home.el); home.open(); return;
  }
  document.body.dataset.page = 'work';
  if (page.firstChild !== work) page.replaceChildren(work);
  const s = get();
  if (s.live?.id === id || (s.view?.id === id && !s.live)) { scrollTo(0, 0); return; }
  stop?.(); stop = null;
  try {
    const v = await api.view(id);
    if (n !== seq) return;
    const near = s.view && (v.parent === s.view.id || s.view.parent === id) ? s.view : null;
    const parent = near || (v.parent ? await api.view(v.parent).catch(() => null) : null);
    if (n !== seq) return;
    const base = parent && parent.verb === v.verb && Array.isArray(parent.checks) ? parent : null;
    if (LIVE.includes(v.status)) { if (base?.id !== s.view?.id) { set({ view: base, prev: null }); if (base) stage.show(base); else stage.clear(); } follow(v, v.inputs); } else await land(v, base);
  } catch (e) {
    if (n !== seq) return;
    set({ view: null, live: null, prev: null }); stage.clear();
    stage.message(h('p', { class: 'msg-main', text: e.code === 404 ? 'That part isn’t here any more.' : 'This couldn’t be opened.' }), h('p', { text: e.code === 404 ? 'Its folder may have been deleted or moved.' : e.message }), h('a', { class: 'solid', href: '/', onclick: link, text: 'Start a new part' }));
    sentence.el.hidden = side.hidden = true;
  }
}

/** a finished version comes on screen */
async function land(v, prev) {
  sentence.settle(); sentence.el.hidden = side.hidden = false;
  const fails = (v.checks || []).filter((c) => c.status === 'fail');
  set({ view: v, prev, live: null, sel: fails[0]?.id || null, fixes: null, job: {}, held: [], note: '', sketch: false });
  document.title = `${v.title}: ${v.headline || ''} | Phlasma`;
  api.job(v.id).then((job) => { if (get().view === v) set({ job, held: heldIn(job, v) }); }).catch(() => {});
  refresh();
  if (v.status === 'failed' || v.status === 'refused') watchFixes(v.id);
  awaitSims(v);
  say(`${v.headline || v.status}. ${v.title}.`);
  await stage.show(v, prev);
  if (!v.parts?.length) blank(v);
}

const heldIn = (job, v) => Object.entries(job).filter(([k, x]) => Array.isArray(x) && x.length === 2 && x[0] === x[1] && !v.inputs.some((i) => i.key === k)).map(([k, x]) => { const d = v.dims?.find((q) => q.pin === k); return { key: k, label: d?.label || k.replace(/_mm$/, '').replace(/_/g, ' '), value: x[0], unit: d?.unit || 'mm' }; });

/** what fills the left when there is no part */
function blank(v) {
  const f = v.failure, bad = v.status === 'error';
  const T = { refused: reason(f?.reason) || 'No part can be made from these numbers.', error: 'This didn’t finish.', cancelled: 'You stopped this one.', done: 'This run has no part to show.' };
  stage.message(h('p', { class: `msg-main ${v.status}${stage.fig ? ' brief' : ''}`, text: T[v.status] || 'The part couldn’t be drawn.' }),
    v.status === 'refused' ? h('p', { class: 'msg-why', text: lit_(v) ? 'The values that clash are marked in the sentence. Change either one, or pick a fix on the right.' : 'Change a value in the sentence to try again.' }) : null,
    bad ? h('p', { class: 'msg-why', text: 'Something inside Phlasma broke while designing this. Changing a value or trying again often gets past it.' }) : null,
    !T[v.status] ? h('p', { class: 'msg-why', text: 'Its checks and files are still here.' }) : null,
    bad && (f?.reason || v.error) ? h('details', { class: 'working' }, h('summary', { text: 'What it said' }), h('p', { text: f?.reason || v.error })) : null,
    ['error', 'cancelled'].includes(v.status) ? h('button', { type: 'button', class: 'solid', text: 'Try again', onclick: () => edit({}, [], true) }) : null);
}
const lit_ = (v) => namedIn(v.failure?.reason, v.inputs).length > 1;

// ---- solving
async function start(body) {
  const info = await api.start(body);
  const spec = get().catalog.find((c) => c.verb === body.verb), why = body.why || {};
  const inputs = spec.inputs.map((i) => ({ ...i, value: body.job[i.key] ?? i.default, source: i.key in why ? 'assumed' : i.key in body.job ? 'stated' : 'default', why: why[i.key] || '' }));
  const base = body.parent ? get().view : null;
  if (!base) { stage.clear(); set({ view: null, prev: null }); }
  follow({ ...info, inputs }, inputs, body);
  go(`/run/${info.id}`);
}

/** a number in the sentence settled: same part, new number */
async function edit(ch, release = [], again = false) {
  const { view, live, job } = get(), from = live || view;
  if (!from) return;
  const inputs = from.inputs, real = Object.fromEntries(Object.entries(ch).filter(([k, v]) => v !== null && inputs.some((i) => i.key === k && i.value !== v)));
  const pins = Object.keys(ch).some((k) => !inputs.some((i) => i.key === k));
  if (!Object.keys(real).length && !pins && !release.length && !again) { sentence.settle(); paint(); return; }
  const was = live?.body?.job || (Object.keys(job).length ? job : Object.fromEntries(inputs.filter((i) => i.source !== 'default').map((i) => [i.key, i.value])));
  const next = { ...was, ...ch }; for (const k of [...release, ...Object.keys(ch).filter((k) => ch[k] === null)]) delete next[k];
  const stated = [...new Set([...inputs.filter((i) => i.source === 'stated').map((i) => i.key), ...Object.keys(real)])], why = Object.fromEntries(inputs.filter((i) => i.source === 'assumed' && !(i.key in real)).map((i) => [i.key, i.why || 'not in the request']));
  const now = inputs.map((i) => (i.key in real ? { ...i, value: real[i.key] } : i));
  if (live) { stop?.(); stop = null; api.cancel(live.id).catch(() => {}); }
  try { await start({ verb: from.verb, job: next, request: plainSentence(from.verb, from.title, now), stated, why, parent: view?.id || undefined }); sentence.settle(); paint(); } catch (e) { sentence.sent = ''; set({ note: e.message }); }
}

function follow(info, inputs, body) {
  stop?.();
  const t0 = performance.now() - Math.max(0, Date.now() - info.created * 1000), same = get().runs.filter((r) => r.verb === info.verb && r.seconds > 1 && ['verified', 'failed'].includes(r.status)).slice(0, 5).map((r) => r.seconds).sort((a, b) => a - b);
  const live = { ...info, inputs, body, t0, usual: same[Math.floor(same.length / 2)] || null, steps: [], pct: null };
  sentence.el.hidden = side.hidden = false; stage.message();
  set({ live, sel: null, fixes: null, note: '' }); say('Designing and checking the part.');
  document.title = `Working: ${info.title} | Phlasma`;
  const mine = (f) => (d) => { if (get().live?.id === info.id) f(d); };
  const patch = (p) => set({ live: { ...get().live, ...p } });
  const finish = mine(async () => {
    const base = get().view;
    for (let k = 0; k < 20; k++) {
      const v = await api.view(info.id).catch(() => null);
      if (get().live?.id !== info.id) return;
      if (v && !LIVE.includes(v.status)) return land(v, base?.verb === v.verb ? base : null);
      await new Promise((r) => setTimeout(r, 400));
    }
    set({ note: 'This run stopped answering. Reload the page to see where it got to.' });
  });
  if (!get().view) shapeFirst(info, body);
  stop = api.events(info.id, {
    state: mine((d) => patch({ status: d.status })),
    progress: mine((d) => { const l = get().live, name = stageWords(d.stage); if (name === 'Working') return; const last = l.steps.at(-1), now = performance.now(); if (d.current || d.best) trial(d, inputs); patch({ pct: d.pct ?? null, detail: d.detail || '', steps: last?.name === name ? l.steps : [...l.steps.map((x) => (x.end ? x : { ...x, end: now })), { name, at: now }] }); }),
    drape_start: mine((d) => { if (!get().live.watch) set({ live: { ...get().live, watch: true } }); stage.liveStart(d, (p) => api.file(info.id, p)); }), frame: mine((d) => stage.liveFrame(d, (p) => api.file(info.id, p))),
    done: finish, sim: late(info.id), lost: () => setTimeout(finish, 800), gone: mine(() => patch({ gone: true })), back: mine(() => get().live.gone && patch({ gone: false })),
  });
}

/** with an earlier part of the same kind to build from, the new shape can be seen long before it is checked */
async function shapeFirst(info, body) {
  const base = get().runs.find((r) => r.verb === info.verb && r.id !== info.id && ['verified', 'failed'].includes(r.status)), still = () => get().live?.id === info.id && !get().view && (!get().live.watch || get().live.early);
  if (!base || !body || info.verb === 'clamp') return; // a clamp's own size search is shown instead
  try {
    const [v, p] = await Promise.all([api.view(base.id), api.preview({ verb: info.verb, job: body.job, base: base.id })]);
    if (!p.parts?.length || !v.parts?.length || !still()) return;
    set({ live: { ...get().live, watch: true, early: true } }); await stage.early(p, v, still);
  } catch { /* the progress is shown on its own */ }
}

/** simulations that land after the verdict go straight into the page */
const late = (id) => (sim) => { const v = get().view; if (v?.id !== id) { early.set(id, [...(early.get(id) || []), sim]); return; } stage.arrived(sim); };
const early = new Map();
function awaitSims(v) {
  for (const s of early.get(v.id) || []) v.sims = v.sims.map((x) => (x.id === s.id ? s : x));
  early.delete(v.id);
  if (!stop && v.sims?.some((s) => s.state === 'running')) stop = api.events(v.id, { sim: late(v.id) });
}

async function halt() {
  const l = get().live; if (!l) return;
  stop?.(); stop = null;
  try { await api.cancel(l.id); } catch (e) { set({ note: e.message }); }
  const base = get().view;
  if (base) { sentence.settle(); set({ live: null, note: 'Stopped. This is the version from before.' }); go(`/run/${base.id}`, true); paint(); } else { const v = await api.view(l.id).catch(() => null); if (v) land({ ...v, status: 'cancelled', checks: [], parts: [], dims: [], headline: 'Stopped' }, null); }
  refresh();
}

/** the clamp's size search, watched: each frame it tries is drawn from the sizes it reports */
function trial(d, inputs) {
  if (get().view) return;
  const q = d.current || d.best, v = (k) => inputs.find((i) => i.key === k)?.value; if (!q?.set?.a_mm || !v('opening_mm') || !v('throat_mm')) return;
  if (!get().live?.watch) set({ live: { ...get().live, watch: true } });
  stage.trial({ O: v('opening_mm'), T: v('throat_mm'), a: q.set.a_mm, t: q.set.t_mm }, `Trying a frame ${num(q.set.a_mm)} mm wide and ${num(q.set.t_mm)} mm thick, ${num(q.mass_g)} g. ${q.passes === false ? 'Not strong enough.' : 'Strong enough.'}`);
}

let previewOff = new Set(), pt;
function draft() {
  paint(); clearTimeout(pt);
  if (!Object.keys(sentence.drafts).length && get().sketch) { const v = get().view; set({ sketch: false }); stage.shown = null; stage.show(v, get().prev); }
  const { view, job } = get();
  if (!view?.parts?.length || previewOff.has(view.verb) || get().live) return;
  pt = setTimeout(async () => {
    if (!Object.keys(sentence.drafts).length) return;
    try { const p = await api.preview({ verb: view.verb, job: { ...job, ...sentence.drafts }, base: view.id }); if (p.unsupported || p.superseded) return; if (p.parts && get().view === view && !get().live && Object.keys(sentence.drafts).length) { set({ sketch: true }); stage.preview(p); } } catch (e) { if (e.code === 404 || e.code === 405) previewOff.add(view.verb); }
  }, 160);
}

/** hold a size the solver chose */
function holdBox(d, el) {
  const inp = h('input', { type: 'text', inputmode: 'decimal', id: 'hold-v', value: exact(d.value), autocomplete: 'off', 'aria-describedby': 'hold-e' }), err = h('p', { id: 'hold-e', class: 'peek-err' });
  const box = h('form', { class: 'peek hold-box', popover: 'auto', onsubmit: (e) => { e.preventDefault(); const v = Number(inp.value.replace(',', '.')); if (!(v > 0)) { err.textContent = 'Type a number above zero.'; inp.focus(); return; } box.hidePopover(); edit({ [d.pin]: [v, v] }); } },
    h('label', { for: 'hold-v', class: 'peek-name', text: `${d.label}, in ${d.unit}` }), h('p', { class: 'peek-why', text: 'Phlasma chose this size. Hold it at a size of your own, and everything else is worked out around it.' }), h('div', { class: 'hold-row' }, inp, h('button', { class: 'solid', text: 'Hold it' })), err);
  document.body.append(box); box.addEventListener('toggle', (e) => { if (e.newState === 'closed') { box.remove(); } });
  box.showPopover({ source: el }); const r = el.getBoundingClientRect();
  Object.assign(box.style, { left: `${Math.max(12, Math.min(innerWidth - box.offsetWidth - 12, r.left))}px`, top: `${Math.min(innerHeight - box.offsetHeight - 12, r.bottom + 10)}px` }); inp.select(); inp.focus();
}

let ft;
function watchFixes(id) {
  clearTimeout(ft);
  const look = async () => {
    if (get().view?.id !== id || get().live) return;
    try { const f = await api.fixes(id); if (get().view?.id !== id) return; set({ fixes: f }); if (f.state !== 'done') ft = setTimeout(look, 1500); } catch { if (get().view?.failure?.fixes?.length) set({ fixes: { state: 'done', fixes: get().view.failure.fixes } }); }
  };
  look();
}
async function applyFix(f) {
  edit(f.set);
}
const refresh = () => api.runs().then((runs) => set({ runs })).catch(() => {});

// ---- drawing the state
store.on((s, was) => { if (s !== was) paint(s, was); });
let queued = false;
function paint() { if (!queued) { queued = true; queueMicrotask(() => { queued = false; draw(); }); } }

function draw() {
  const s = get(), { view, prev, live } = s, now = live || view;
  if (!now) return;
  const inputs = now.inputs || [], against = live ? view : prev;
  const was = against && against.verb === now.verb ? Object.fromEntries(against.inputs.map((i) => [i.key, i.value])) : {};
  const check = !live && view?.checks?.find((c) => c.id === s.sel), blame = !live && view?.status === 'refused';
  const lit = new Set(blame ? namedIn(view.failure?.reason, inputs) : check?.inputs || []);
  sentence.render({ verb: now.verb, title: now.title, inputs, held: live ? [] : s.held, was, lit, blame: blame || check?.status === 'fail' });
  stage.light(lit); stage.el.classList.toggle('busy', !!live && !!view); stage.el.classList.toggle('wait', !!live && !view);
  side.classList.toggle('busy', !!live); side.classList.toggle('sketch', !!s.sketch && !live);
  if (live) running(live, view); else { clearInterval(tick); tick = 0; finished(s); }
  if (view && (!live || view.checks?.length)) { proof.el.hidden = false; const k = [view.id, prev?.id, s.sel, !!live].join(); if (k !== proof.key) { proof.key = k; proof.render(view, live ? null : prev, live ? null : s.sel, { tell: (key) => sentence.focus(key) }); } } else { proof.el.hidden = true; proof.key = ''; }
}

let tick = 0, clock, bar, runBox;
function running(l, base) {
  const beside = !!base || !!l.watch, key = `${l.id}${beside ? '' : ' alone'}`; // once there's something to look at, the progress moves to the side
  if (panel.dataset.run !== key) {
    panel.dataset.run = key; clock = h('span', { class: 'clock', 'aria-hidden': 'true' }); bar = h('div', { class: 'run-bar', 'aria-hidden': 'true' }, h('i'));
    runBox = { head: h('h2', {}), steps: h('ol', { class: 'steps' }), usual: h('p', { class: 'dim-text' }) };
    const box = h('div', { class: 'run' }, h('div', { class: 'run-head' }, runBox.head, clock), bar, runBox.steps, runBox.usual, h('button', { type: 'button', class: 'line', onclick: halt, text: base ? 'Stop and keep the last version' : 'Stop' }));
    if (beside) { panel.replaceChildren(box); stage.message(); } else { panel.replaceChildren(); stage.message(box); } about.replaceChildren(); foot.replaceChildren();
    clearInterval(tick); const beat = () => { const t = (performance.now() - l.t0) / 1000, c = get().live; clock.textContent = clockWords(t); const late_ = t > Math.max(60, (c?.usual || 45) * 1.4); if (late_ !== runBox.late) { runBox.late = late_; set({}); } const q = c?.pct != null ? c.pct / (c.pct > 1 ? 100 : 1) : l.usual ? 0.94 * (1 - Math.exp((-1.9 * t) / l.usual)) : 1 - Math.exp(-t / 30); bar.firstChild.style.transform = `scaleX(${Math.min(1, q)})`; }; beat(); tick = setInterval(beat, 250);
  }
  side.classList.toggle('gone', !!l.gone);
  const wait = l.status === 'queued', cur = l.steps.at(-1);
  runBox.head.textContent = l.gone ? 'Phlasma isn’t answering' : wait ? 'Waiting for the one before it' : cur ? cur.name : base ? 'Working it out again' : 'Designing it and checking it';
  runBox.steps.replaceChildren(...l.steps.slice(0, -1).slice(-5).map((x) => h('li', {}, mark('pass'), x.name, h('span', { text: seconds(Math.max(1, (x.end - x.at) / 1000)) }))));
  const d = l.detail ? `${l.detail.charAt(0).toUpperCase()}${l.detail.slice(1)}${/[.!?]$/.test(l.detail) ? '' : '.'} ` : '';
  runBox.usual.textContent = l.gone ? 'The program on this computer may have been closed. Start it again and this page picks up where it was.' : `${d}${runBox.late ? 'This one is taking longer than most, but it’s still going.' : l.usual ? `Ones like this usually take about ${seconds(l.usual)}.` : 'Most take less than a minute.'}`;
}

function finished(s) {
  const { view: v, prev, fixes, note } = s; delete panel.dataset.run;
  if (s.sketch) { panel.replaceChildren(h('h2', { class: 'verdict', text: 'Not checked yet' }), h('p', { class: 'sub', text: 'This is only the shape the new value would give. Let go, or press Enter, to work it out and check it.' })); foot.replaceChildren(); return; }
  const n = v.checks?.length || 0, bad = (v.checks || []).filter((c) => c.status === 'fail').length, openN = (v.checks || []).filter((c) => c.status === 'open').length;
  const head = { verified: openN ? `${n - openN} of ${n} checks pass, ${openN} not settled` : n === 1 ? 'The one check passes' : `All ${n} checks pass`, failed: bad ? `${bad} of ${n} checks fail${bad === 1 ? 's' : ''}` : 'A check failed', refused: `It can’t be ${v.module === 'garment' ? 'made' : 'built'} as asked`, error: 'Something broke', cancelled: 'Stopped', done: 'Finished' }[v.status];
  const kids = [h('h2', { class: `verdict ${v.status}` }, ['failed', 'refused', 'error'].includes(v.status) ? mark('fail') : v.status === 'verified' ? mark('pass') : null, head)];
  const sub = v.status === 'verified' || v.status === 'failed' ? summary(v) : v.status === 'refused' ? 'Nothing was made, so there is nothing to check yet.' : v.status === 'done' ? 'This kind of part has no checks yet, so nothing here is proven.' : '';
  if (sub) kids.push(h('p', { class: 'sub', text: sub }));
  if (note) kids.push(h('p', { class: 'flag', role: 'status', text: note }));
  if (['failed', 'refused'].includes(v.status)) kids.push(fixList(v, fixes));
  const ch = changes(prev, v); if (ch) kids.push(ch);
  const acts = []; if (v.files?.length) acts.push(h('button', { type: 'button', class: v.status === 'verified' || v.status === 'done' ? 'solid' : 'line', onclick: () => files.open(v), text: 'Get the files' }));
  const fam = [...family(s.runs).values()].find((l) => l.some((r) => r.id === v.id)) || [], at = fam.findIndex((r) => r.id === v.id);
  if (fam.length > 1) { const b = (k, t, lab) => h('button', { type: 'button', class: 'step', disabled: !fam[k], 'aria-label': lab, onclick: () => go(`/run/${fam[k].id}`), text: t }); acts.push(h('div', { class: 'versions' }, b(at - 1, '←', 'Earlier version'), h('span', { text: `Version ${at + 1} of ${fam.length}` }), b(at + 1, '→', 'Later version'))); }
  const row = acts.length ? h('div', { class: 'acts' }, acts) : null, late = v.status === 'failed'; // a part that fails shows why first, its files last
  if (row && !late) kids.push(row);
  panel.replaceChildren(...kids); foot.replaceChildren(...(row && late ? [row] : []));

  const mats = new Map(); for (const p of v.parts || []) if (!p.context && p.material?.label) mats.set(p.material.label, [...(mats.get(p.material.label) || []), low(partName(p.name))]);
  const busy = mats.size > 1 && [...mats.values()].some((n) => n.length > 2 || n.some((x) => /,/.test(x))), made = busy ? [...mats.keys()].join(', ') : [...mats].map(([m, names]) => (mats.size === 1 ? m.charAt(0).toUpperCase() + m.slice(1) : `${names.slice(0, 3).join(' and ')} in ${m}`)).join(', ');
  const w = when(v.created), norm = (x) => String(x || '').toLowerCase().replace(/[^a-z0-9.]+/g, ' ').trim(), own = v.request && !v.parent && norm(v.request) !== norm(plainSentence(v.verb, v.title, v.inputs)) ? v.request : null;
  about.replaceChildren(own ? h('p', {}, 'Your words: ', h('q', { text: own })) : '', made ? h('p', { text: `${made.charAt(0).toUpperCase()}${made.slice(1)}.${v.parts.some((p) => p.context) ? ' The see-through parts only show where it fits.' : ''}` }) : '', h('p', { text: `${v.origin === 'agent' ? 'Started by an AI agent' : 'Started'} ${w.day === 'Today' ? 'today' : w.day === 'Yesterday' ? 'yesterday' : `on ${w.day}`} at ${w.time}${v.seconds >= 1 ? `. It took ${seconds(v.seconds)}` : ''}. ${v.note || ''}` }),
    v.record ? h('details', { class: 'working' }, h('summary', { text: 'What this proof doesn’t cover' }), ...(v.record.limits || []).map((t) => h('p', { text: t })), v.record.skipped?.length ? h('p', { text: `Nothing in this part to look at for: ${v.record.skipped.map((x) => x.charAt(0).toLowerCase() + x.slice(1)).join(', ')}.` }) : '', h('p', {}, 'The results are sealed, so any later change to them shows. Seal: ', h('code', { text: v.record.digest }))) : '');
}

function fixList(v, f) {
  const box = h('section', { class: 'fixes', 'aria-label': 'Ways to fix it' }); const name = (k) => v.inputs.find((i) => i.key === k);
  if (!f) { box.append(h('p', { class: 'dim-text', text: 'Change a value in the sentence and it will be worked out again.' })); return box; }
  const searching = f.state !== 'done';
  box.append(h('h3', { text: f.fixes?.length ? (f.fixes.length === 1 ? 'One change that fixes it' : 'Any one of these fixes it') : searching ? 'Looking for a change that fixes it' : 'No single change was found that fixes it' }));
  const tried = (x) => (x.result === 'verified' ? 'Every check passes' : 'It can be built, checks still to run'), mixed = new Set((f.fixes || []).map(tried)).size > 1;
  if (f.fixes?.length && !mixed) box.append(h('p', { class: 'dim-text', text: f.fixes[0].result === 'verified' ? 'Tried already: every check passes.' : 'Tried already: it can be built. The checks run when you apply it.' }));
  if (f.fixes?.length) { const li = f.fixes.map((x) => h('li', {}, h('button', { type: 'button', class: 'fix', onclick: () => applyFix(x) }, h('span', { class: 'fix-say', text: x.text?.replace(/\bPHLASMA\b/g, 'Phlasma') || Object.entries(x.set).map(([k, n]) => `Change ${name(k)?.label.toLowerCase() || k} to ${num(n)} ${unit(name(k)?.unit)}`).join(' and ') }), mixed ? h('span', { class: 'fix-how', text: tried(x) }) : null, h('span', { class: 'fix-go', text: 'Apply' })))); box.append(h('ul', {}, li.slice(0, 3))); if (li.length > 3) box.append(h('details', { class: 'working' }, h('summary', { text: li.length === 4 ? 'One other way' : `${li.length - 3} other ways` }), h('ul', {}, li.slice(3)))); }
  if (searching) box.append(h('p', { class: 'dim-text looking', text: 'Trying one change at a time…' })); else if (!f.fixes?.length) box.append(h('p', { class: 'dim-text', text: 'Try changing two values at once, or ask for less.' }));
  return box;
}

function changes(prev, v) {
  if (!prev || prev.verb !== v.verb) return null;
  const rows = [], row = (label, a, b) => rows.push(h('li', {}, h('span', { text: label }), h('span', { class: 'chg' }, h('s', { text: a }), ' ', h('b', { text: b })))), seen = new Set();
  for (const i of v.inputs) { const o = prev.inputs.find((x) => x.key === i.key); if (o && o.value !== i.value) { seen.add(i.label); row(i.label, i.type === 'choice' ? choiceLabel(i, o.value) : num(o.value), i.type === 'choice' ? choiceLabel(i, i.value) : `${num(i.value)} ${unit(i.unit)}`); } }
  const first = rows.length;
  for (const d of v.dims || []) { const o = (prev.dims || []).find((x) => x.id === d.id); if (o && !d.input && Math.abs(o.value - d.value) > 0.005 && !seen.has(d.label)) { seen.add(d.label); row(d.label, num(o.value), `${num(d.value)} ${d.unit}`); } }
  for (const r of v.results || []) { const o = (prev.results || []).find((x) => x.label === r.label); if (o && o.value !== r.value && !seen.has(r.label)) row(r.label, num(o.value), `${num(r.value)} ${unit(r.unit)}`); }
  const P = (x) => (x.checks || []).filter((c) => c.status === 'pass').map((c) => checkWords(c).name), fixed = P(v).filter((x) => prev.checks?.some((c) => c.status === 'fail' && checkWords(c).name === x)).length;
  if (!rows.length) return null;
  return h('section', { class: 'changes' }, h('h3', { text: first === rows.length && prev.parts?.length && v.parts?.length ? 'You changed this. Nothing else had to move' : 'What changed from the version before' }), h('ul', {}, rows.slice(0, 7)), fixed ? h('p', { class: 'dim-text', text: `${plural(fixed, 'check')} that failed before now ${fixed === 1 ? 'passes' : 'pass'}.` }) : null);
}

// ---- begin
(async () => {
  try { const [catalog, runs] = await Promise.all([api.catalog(), api.runs()]); set({ catalog, runs }); home.catalog(catalog); } catch (e) { home.err.textContent = e.message; }
  await document.fonts.ready; route();
})();
