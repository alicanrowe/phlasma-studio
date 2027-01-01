// The page: routes, and the one loop of ask, solve, look, change.
import { api } from './api.js';
import { Files, Versions, Wall, familyOf, versionName } from './dialogs.js';
import { h, mark, s as svg, say } from './dom.js';
import { clockWords, exact, lengthUnit, low, num, plural, regroup, scaleOf, seconds, shown, shownUnit, typed, unit, when, withUnit } from './format.js';
import { Home } from './home.js';
import { partName, stageWords } from './plain.js';
import { Proof, summary, tightest } from './proof.js';
import { Sentence } from './sentence.js';
import { Stage } from './stage.js';
import { createStore } from './store.js';
import { choiceLabel, plainSentence } from './templates.js';

const LIVE = ['queued', 'running'];
/** view: the finished version on screen. live: a run in progress. prev: the version the one on screen is compared with.
 *  pins: held sizes the person has changed but not solved yet ({key: value, or null to let go}). cmp: two versions side by side */
const store = createStore({ catalog: [], runs: [], view: null, prev: null, live: null, sel: null, held: [], job: {}, pins: {}, cmp: null, fixes: null, note: '' });
const get = store.get, set = store.set;

// ---- the pieces
const files = new Files(), wall = new Wall({ onOpen: (id) => go(`/run/${id}`) }), versions = new Versions({ onOpen: (id) => go(`/run/${id}`), onCompare: (id) => compare(id) });
const home = new Home({ onStart: (body) => start(body), onOpen: (id) => go(`/run/${id}`) });
const sentence = new Sentence({ onDraft: drafted, onCommit: () => solve(), onRelease: (k) => pin(k, null), onHeld: (x, el) => sizeBox({ label: x.label, unit: x.unit, value: x.value, pin: x.key }, el) });
const proof = new Proof({ onSelect: (id) => set({ sel: id }) });
const stage = new Stage({ onPick: (d, el) => sizeBox(d, el), onFrame: () => leader() });
const tellIn = h('input', { id: 'tell', type: 'text', autocomplete: 'off', enterkeyhint: 'go', placeholder: 'Say a change, like “20 mm wider”' }), tellSay = h('div', { class: 'tell-say', role: 'status' });
const tell = h('form', { class: 'tell', onsubmit: (e) => { e.preventDefault(); told(); } }, h('label', { class: 'sr', for: 'tell', text: 'Say a change in words' }), tellIn, tellSay); stage.el.lastChild.append(tell); tellIn.addEventListener('input', () => tellSay.replaceChildren());
const panel = h('div', { class: 'panel' }), first = h('div'), last = h('div'), about = h('div', { class: 'about' });
const roll = h('div', { class: 'roll', onscroll: () => { edges(); leader(); } }, first, h('p', { class: 'stale dim-text', hidden: true, text: 'From before your change' }), proof.el, last, about), stale = roll.children[1];
const side = h('aside', { class: 'proof', 'aria-label': 'The checks' }, panel, roll);
const line = svg('svg', { class: 'leader', 'aria-hidden': 'true' }, svg('path', {}), svg('circle', { r: 4.5 }));
const work = h('main', { class: 'work', id: 'main' }, h('div', { class: 'left' }, sentence.el, stage.el), side, line);
const nav = h('header', { class: 'top' }, h('a', { class: 'skip', href: '#main', text: 'Skip to the part', onclick: (e) => { e.preventDefault(); const m = document.getElementById('main'); m.tabIndex = -1; m.focus(); } }), h('a', { class: 'brand', href: '/', text: 'Phlasma', onclick: link }), h('nav', { 'aria-label': 'Main' },
  h('a', { class: 'quiet past', href: '/parts', onclick: link, text: 'Earlier parts' }), h('a', { class: 'quiet new', href: '/', text: 'New part', onclick: link })));
const page = h('div', { class: 'page' });
document.getElementById('app').append(nav, page);
new ResizeObserver(() => { edges(); leader(); }).observe(roll);

function link(e) { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); go(e.currentTarget.getAttribute('href')); }
function go(path, replace) { if (location.pathname !== path || location.hash) history[replace ? 'replaceState' : 'pushState'](null, '', path); route(); }
addEventListener('popstate', route);
addEventListener('hashchange', route);
addEventListener('keydown', (e) => { if (e.key !== 'Escape' || e.defaultPrevented || document.querySelector('dialog[open]') || document.querySelector('.vers:popover-open')) return; if (get().cmp) uncompare(); else if (staged()) discard(); });

// ---- routes
let stop = null, seq = 0;
async function route() {
  const deep = /^#\/runs\/([\w-]+)/.exec(location.hash)?.[1]; if (deep) history.replaceState(null, '', `/run/${deep}`);
  const id = /^\/run\/([\w-]+)/.exec(location.pathname)?.[1], n = ++seq; versions.el.hidePopover?.(); sentence.close();
  if (!id) {
    stop?.(); stop = null; set({ live: null }); if (get().cmp) set({ cmp: null });
    const parts = location.pathname === '/parts'; document.title = parts ? 'Earlier parts | Phlasma' : 'Phlasma'; document.body.dataset.page = parts ? 'parts' : 'home'; scrollTo(0, 0);
    page.replaceChildren(parts ? wall.el : home.el); if (parts) wall.open(get().runs); else home.open(); refresh(); return;
  }
  document.body.dataset.page = 'work';
  if (page.firstChild !== work) page.replaceChildren(work);
  const s = get();
  if (s.live?.id === id || (s.view?.id === id && !s.live)) { scrollTo(0, 0); if (s.cmp) uncompare(); return; }
  stop?.(); stop = null;
  try {
    const v = await api.view(id);
    if (n !== seq) return;
    const near = s.view && (v.parent === s.view.id || s.view.parent === id) ? s.view : null;
    const parent = near || (v.parent ? await api.view(v.parent).catch(() => null) : null);
    if (n !== seq) return;
    const base = parent && parent.verb === v.verb && Array.isArray(parent.checks) ? parent : null;
    if (LIVE.includes(v.status)) { if (!base || base.id !== s.view?.id) { set({ view: base, prev: null }); if (base) stage.show(base); else stage.clear(); } follow(v, v.inputs); } else await land(v, base);
  } catch (e) {
    if (n !== seq) return;
    set({ view: null, live: null, prev: null, cmp: null }); stage.clear();
    stage.message(h('p', { class: 'msg-main', text: e.code === 404 ? 'That part isn’t here any more.' : 'This couldn’t be opened.' }), h('p', { text: e.code === 404 ? 'Its folder may have been deleted or moved.' : e.message }), h('a', { class: 'solid', href: '/', onclick: link, text: 'Start a new part' }));
    sentence.el.hidden = side.hidden = true;
  }
}

/** a finished version comes on screen */
async function land(v, prev) {
  sentence.settle(); sentence.el.hidden = side.hidden = false; clearTimeout(pt); ++ps;
  const worst = (v.checks || []).some((c) => c.status === 'fail') ? tightest(v)?.c.id : null;
  const held = v.held || []; stage.inputs = v.inputs; stage.hold(new Set(held.map((x) => x.key)), {}); tellSay.replaceChildren();
  set({ view: v, prev, live: null, sel: worst || null, fixes: null, job: {}, held, pins: {}, cmp: null, note: '' }); roll.scrollTop = 0;
  document.title = `${v.title}: ${v.headline || ''} | Phlasma`;
  api.job(v.id).then((job) => { if (get().view === v) set({ job }); }).catch(() => {});
  refresh();
  if (v.status === 'failed' || v.status === 'refused') watchFixes(v.id);
  awaitSims(v);
  say(`${v.title}. ${headline(v)}.`);
  await stage.show(v, prev);
  if (!v.parts?.length && get().view === v) blank(v);
}

const clash = (v) => new Set((v.failure?.clash || []).slice(0, 2).map((x) => x.key));

/** what fills the left when there is no part */
function blank(v) {
  const f = v.failure, bad = v.status === 'error';
  const T = { refused: regroup(f?.reason) || 'No part can be made from these numbers.', error: 'This didn’t finish.', cancelled: 'You stopped this one.', done: 'This run has no part to show.' };
  stage.message(h('p', { class: `msg-main ${v.status}${stage.fig ? ' brief' : ''}`, text: T[v.status] || 'The part couldn’t be drawn.' }),
    v.status === 'refused' && !stage.fig ? h('p', { class: 'msg-why', text: 'Change a value in the sentence to try again.' }) : null,
    bad ? h('p', { class: 'msg-why', text: 'Something inside Phlasma broke while designing this. Changing a value or trying again often gets past it.' }) : null,
    !T[v.status] ? h('p', { class: 'msg-why', text: 'Its checks and files are still here.' }) : null,
    bad && (f?.reason || v.error) ? h('details', { class: 'working' }, h('summary', { text: 'What it said' }), h('p', { text: f?.reason || v.error })) : null,
    ['error', 'cancelled'].includes(v.status) ? h('button', { type: 'button', class: 'solid', text: 'Try again', onclick: () => run({}, true) }) : null);
}

// ---- changing a value: nothing runs until the person asks. The shape follows, the old verdict steps aside.
/** every change that is waiting, as the job takes it */
const waiting = () => ({ ...sentence.drafts, ...Object.fromEntries(Object.entries(get().pins).map(([k, v]) => [k, v === null ? null : [v, v]])) });
const staged = () => Object.keys(sentence.drafts).length + Object.keys(get().pins).length;
function pin(k, v) {
  const was = get().held.find((x) => x.key === k)?.value, pins = { ...get().pins };
  if (v === was || (v === null && was === undefined)) delete pins[k]; else pins[k] = v;
  set({ pins }); stage.hold(new Set(get().held.map((x) => x.key)), pins); drafted();
}
function discard() { tellSay.replaceChildren(); set({ pins: {} }); stage.hold(new Set(get().held.map((x) => x.key)), {}); if (Object.keys(sentence.drafts).length) sentence.discard(); else drafted(); say('Your change was put back.'); }
function solve() { if (staged()) run(waiting()); }

let noShape = new Set(), pt, ps = 0;
function drafted() {
  paint(); clearTimeout(pt); const n = ++ps, { view, job, live } = get();
  if (!staged()) { stage.before(false); stage.unsketch(); return; }
  if (view?.parts?.length && noShape.has(view.verb) && !live) stage.before(true);
  if (!view?.parts?.length || noShape.has(view.verb) || live || get().cmp) return;
  pt = setTimeout(async () => {
    const next = { ...job, ...waiting() }; for (const k of Object.keys(next)) if (next[k] === null) delete next[k];
    try { const p = await api.preview({ verb: view.verb, job: next, base: view.id }); if (p.unsupported) { noShape.add(view.verb); if (staged() && get().view === view && !get().live) stage.before(true); return; } if (!p.superseded && p.parts && n === ps && get().view === view && !get().live && staged()) await stage.preview(p); } catch (e) { if (e.code === 404 || e.code === 405) noShape.add(view.verb); }
  }, 140);
}

/** a size on the part, changed where it stands. One the solver chose is held at the new size */
let box;
function sizeBox(d, el) {
  box?.remove(); sentence.close();
  const i = get().view?.inputs.find((x) => x.key === d.input), k = scaleOf(i), u = i ? shownUnit(i) : d.unit, now = i ? sentence.drafts[i.key] ?? i.value : get().pins[d.pin] ?? d.value, lim = i ? [i.min, i.max] : [1e-9, Infinity];
  const put = (v) => (i ? sentence.draft(i.key, v) : pin(d.pin, v)), err = h('p', { id: 'hold-e', class: 'peek-err' });
  const inp = h('input', { type: 'text', inputmode: 'decimal', id: 'hold-v', value: exact(now / k), autocomplete: 'off', 'aria-describedby': 'hold-e' }), slide = i ? h('input', { type: 'range', min: i.min, max: i.max, step: i.step || 1, value: now, 'aria-label': `${i.label} slider` }) : null;
  const track = (v) => { if (slide) { slide.value = v; slide.style.setProperty('--at', `${(100 * (Math.min(i.max, Math.max(i.min, v)) - i.min)) / (i.max - i.min)}%`); } }; track(now);
  const take = (final) => { const v = typed(inp.value) * k; if (v >= lim[0] && v <= lim[1]) { err.textContent = ''; put(v); track(v); return true; } if (final || v > lim[1]) err.textContent = i && isFinite(v) ? sentence.range(i) : 'Type a number above zero.'; return false; };
  const go_ = h('button', { class: 'solid', text: 'Solve' }); let done = false; el.classList.add('editing');
  const b = box = h('form', { class: 'peek size-box', popover: 'auto', onsubmit: (e) => { e.preventDefault(); if (!take(true)) { inp.focus(); return; } done = true; b.hidePopover(); solve(); } },
    h('label', { for: 'hold-v', class: 'peek-name', text: i?.label || d.label }), i ? null : h('p', { class: 'peek-why', text: 'Phlasma chose this size. Change it and it’s held there, with everything else worked out around it.' }),
    h('div', { class: 'size-row' }, inp, h('span', { text: unit(u) }), go_), slide, i ? h('p', { class: 'peek-ends' }, h('span', { text: num(shown(i, i.min)) }), h('span', { text: withUnit(shown(i, i.max), u) })) : null, err);
  inp.addEventListener('input', () => take(false)); slide?.addEventListener('input', () => { inp.value = exact(Number(slide.value) / k); put(Number(slide.value)); track(Number(slide.value)); });
  inp.addEventListener('keydown', (e) => { if (e.key !== 'Escape') return; e.preventDefault(); e.stopPropagation(); done = true; if (i) sentence.drop(i.key); else { const pins = { ...get().pins }; delete pins[d.pin]; set({ pins }); stage.hold(new Set(get().held.map((x) => x.key)), pins); drafted(); } b.hidePopover(); });
  document.body.append(b); b.addEventListener('toggle', (e) => { if (e.newState === 'closed') { b.remove(); el.classList.remove('editing'); if (box === b) box = null; } });
  const r = el.getBoundingClientRect(); b.showPopover(); const w = b.offsetWidth, tall = b.offsetHeight, right = r.right + 14 + w < innerWidth; // beside the label, so the line it measures stays in sight
  Object.assign(b.style, { left: `${right ? r.right + 14 : Math.max(12, r.left - w - 14)}px`, top: `${Math.max(12, Math.min(innerHeight - tall - 12, r.top - 20))}px` }); inp.select(); inp.focus();
}

// ---- a change said in words: it's staged like any other, so the shape shows it before anything runs
function hint(v, n) {
  if (n) { tellIn.placeholder = 'Enter to solve, or say another change'; return; }
  const i = v?.inputs?.find((x) => x.type !== 'choice' && x.source === 'stated' && x.value > 0) || v?.inputs?.find((x) => x.type !== 'choice' && x.value > 0); if (!i) return;
  const st = i.step || 1, x = Math.min(i.max, Math.round((i.value * 1.1) / st) * st); tellIn.placeholder = `Or say the change: “${i.label.toLowerCase()} ${withUnit(shown(i, x), shownUnit(i))}”`;
}
async function told() {
  const text = tellIn.value.trim(), v = get().view; if (!v) return; if (!text) { if (staged()) solve(); return; }
  let p; try { p = await api.parse(text, v.id); } catch (e) { tellSay.textContent = e.message; return; } if (get().view !== v || get().live) return;
  if (!p.edit && p.verb && !p.refused) { tellSay.replaceChildren('That reads as a different part. ', h('button', { type: 'button', class: 'link', text: 'Make it as a new one', onclick: () => { tellIn.value = ''; tellSay.replaceChildren(); go('/'); home.use(text); } })); return; }
  if (p.refused || !p.edit) { tellSay.textContent = regroup(p.refused || 'That didn’t name anything that can change on this part.'); return; }
  for (const [k, x] of Object.entries(p.set)) { const i = v.inputs.find((q) => q.key === k); if (i) sentence.draft(k, x ?? i.default); else pin(k, Array.isArray(x) ? x[0] : x); }
  tellIn.value = ''; tellSay.textContent = p.unread?.length ? `Not used: ${p.unread.join(', ')}.` : ''; say(`${regroup(p.understood)} Press Enter again to solve.`);
}

// ---- solving
async function start(body) {
  const info = await api.start(body);
  const spec = get().catalog.find((c) => c.verb === body.verb), why = body.why || {}, old = new Map((body.parent ? get().view?.inputs || [] : []).map((i) => [i.key, i]));
  const inputs = (spec?.inputs || get().view?.inputs || []).map((i) => ({ ...i, show_unit: old.get(i.key)?.show_unit ?? lengthUnit(spec, body.request), value: body.job[i.key] ?? i.default, source: i.key in why ? 'assumed' : i.key in body.job ? 'stated' : 'default', why: why[i.key] || '' }));
  const base = body.parent ? get().view : null;
  if (!base) { stage.clear(); set({ view: null, prev: null }); }
  follow({ ...info, inputs }, inputs, body);
  go(`/run/${info.id}`);
}

/** the same part with some values changed: ch is {key: value, [v, v] for a held size, null to drop it} */
async function run(ch, again = false) {
  const { view, live, job } = get(), from = live || view;
  if (!from) return;
  const inputs = from.inputs, real = Object.fromEntries(Object.entries(ch).filter(([k, v]) => v !== null && inputs.some((i) => i.key === k)));
  const was = live?.body?.job || (Object.keys(job).length ? job : Object.fromEntries(inputs.filter((i) => i.source !== 'default').map((i) => [i.key, i.value])));
  const next = { ...was, ...ch }; for (const k of Object.keys(next)) if (next[k] === null) delete next[k];
  if (!again && JSON.stringify(next) === JSON.stringify(was)) return discard();
  const stated = [...new Set([...inputs.filter((i) => i.source === 'stated').map((i) => i.key), ...Object.keys(real)])], why = Object.fromEntries(inputs.filter((i) => i.source === 'assumed' && !(i.key in real)).map((i) => [i.key, i.why || 'not in the request']));
  const now = inputs.map((i) => (i.key in real ? { ...i, value: real[i.key] } : i));
  if (live) { stop?.(); stop = null; api.cancel(live.id).catch(() => {}); }
  clearTimeout(pt); ++ps;
  try { await start({ verb: from.verb, job: next, request: plainSentence(from.verb, from.title, now), stated, why, parent: view?.id || undefined }); sentence.settle(); set({ pins: {} }); } catch (e) { set({ note: e.message }); }
}

function follow(info, inputs, body) {
  stop?.();
  const t0 = performance.now() - Math.max(0, Date.now() - info.created * 1000), about_ = /([\d.]+) (s|min)/.exec(info.about || ''); // how long this kind usually takes, from the server
  const live = { ...info, inputs, body, t0, usual: about_ ? about_[1] * (about_[2] === 'min' ? 60 : 1) : null, steps: [], tries: [], pct: null };
  sentence.el.hidden = side.hidden = false; stage.message(); stage.inputs = inputs;
  set({ live, sel: null, fixes: null, note: '', cmp: null }); say('Designing and checking the part.'); roll.scrollTop = 0;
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
    progress: mine((d) => { if (d.current || d.best) trial(d, inputs); const l = get().live, name = stageWords(d.stage); if (name === 'Working') return; const at_ = l.steps.at(-1), now = performance.now(); patch({ pct: d.pct ?? null, detail: d.detail || '', steps: at_?.name === name ? l.steps : [...l.steps.map((x) => (x.end ? x : { ...x, end: now })), { name, at: now }] }); }),
    drape_start: mine((d) => { if (!get().live.watch) patch({ watch: true }); stage.liveStart(d, (p) => api.file(info.id, p)); }), frame: mine((d) => stage.liveFrame(d, (p) => api.file(info.id, p))),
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
  if (base) { sentence.settle(); stage.inputs = base.inputs; set({ live: null, pins: {}, note: 'Stopped. This is the version from before.' }); go(`/run/${base.id}`, true); await stage.show(base, get().prev); } else { const v = await api.view(l.id).catch(() => null); if (v) land({ ...v, status: 'cancelled', checks: [], parts: [], dims: [], headline: 'Stopped' }, null); }
  refresh();
}

/** the clamp's size search, watched: each frame it tries is drawn from the sizes it reports, and marked on a small plot */
function trial(d, inputs) {
  const q = d.current || d.best, v = (k) => inputs.find((i) => i.key === k)?.value, l = get().live; if (!q?.set?.a_mm || !l) return;
  const tries = d.current ? [...l.tries.filter((x) => x.a !== q.set.a_mm || x.t !== q.set.t_mm), { a: q.set.a_mm, t: q.set.t_mm, ok: q.passes !== false, g: q.mass_g }] : l.tries;
  set({ live: { ...l, tries, best: d.best || l.best, watch: l.watch || !get().view } });
  if (!get().view && v('opening_mm') && v('throat_mm')) stage.trial({ O: v('opening_mm'), T: v('throat_mm'), a: q.set.a_mm, t: q.set.t_mm });
}

// ---- two versions against each other
async function compare(id) {
  const now = get().view, other = await api.view(id).catch(() => null); if (!other || !now || get().view !== now) return;
  const l = familyOf(get().runs, now.id), name = (v) => `Version ${l.findIndex((x) => x.id === v.id) + 1}`, says = (v) => versionName(l.find((x) => x.id === v.id) || v), older = other.created < now.created ? [other, now] : [now, other];
  stage.cmpNames = older.map(name); set({ cmp: { a: older[0], b: older[1], names: older.map(name), says: older.map(says), how: get().cmp?.how || 'over' }, sel: null }); roll.scrollTop = 0; await stage.compare(older[0], older[1], get().cmp.how);
}
function how(k) { const c = get().cmp; set({ cmp: { ...c, how: k } }); stage.compare(c.a, c.b, k); }
function uncompare() { const { view, prev } = get(); set({ cmp: null }); stage.show(view, prev); }

let ft;
function watchFixes(id) {
  clearTimeout(ft);
  const look = async () => {
    if (get().view?.id !== id || get().live) return;
    try { const f = await api.fixes(id); if (get().view?.id !== id) return; set({ fixes: f }); if (f.state !== 'done') ft = setTimeout(look, 1500); } catch { if (get().view?.failure?.fixes?.length) set({ fixes: { state: 'done', fixes: get().view.failure.fixes } }); }
  };
  look();
}
const refresh = () => api.runs().then((runs) => { set({ runs }); home.examples(runs); }).catch(() => {});

// ---- drawing the state
store.on((s, was) => { if (s !== was) paint(); });
let queued = false;
function paint() { if (!queued) { queued = true; queueMicrotask(() => { queued = false; draw(); }); } }

function draw() {
  const s = get(), { view, prev, live, cmp } = s, now = live || view;
  if (!now || document.body.dataset.page !== 'work') return;
  const inputs = now.inputs || [], against = live ? view : prev, n = staged();
  const was = against && against.verb === now.verb ? Object.fromEntries(against.inputs.map((i) => [i.key, i.value])) : {};
  const check = !live && !cmp && view?.checks?.find((c) => c.id === s.sel), refused = !live && view?.status === 'refused', bad = check?.status === 'fail';
  const held = live ? [] : s.held.filter((x) => s.pins[x.key] !== null).map((x) => ({ ...x, value: s.pins[x.key] ?? x.value })).concat(Object.entries(s.pins).filter(([k, v]) => v !== null && !s.held.some((x) => x.key === k)).map(([k, v]) => { const d = view?.dims?.find((q) => q.pin === k); return { key: k, label: d?.label || k, value: v, unit: d?.unit || 'mm' }; }));
  const cause = view?.failure?.cause?.key, mine = bad ? held.filter((x) => x.key === cause && (check.inputs || []).includes(x.key)) : []; // a held size behind the failure is named before the values asked for
  const lit = n ? new Set() : new Set(refused ? clash(view) : mine.length ? [] : check?.inputs || []);
  sentence.render({ verb: now.verb, title: now.title, inputs, held, was: cmp ? {} : was, lit, blame: refused || bad, blameHeld: n ? [] : mine.map((x) => x.key), staged: n });
  stage.light(new Set(check?.inputs || [])); stage.el.classList.toggle('busy', !!live && !!view);
  work.classList.toggle('staged', n > 0 && !live); stale.hidden = !(n && !live && !cmp && view?.checks?.length);
  if (live) running(live, view, n); else { clearInterval(tick); tick = 0; if (cmp) compared(cmp); else if (n) notYet(view, n); else finished(s); } hint(view, n); tell.hidden = !!live || !!cmp || !view?.inputs?.length;
  if (view?.checks?.length && !cmp && !live) { proof.el.hidden = false; const k = [view.id, prev?.id, s.sel, !!live, n > 0, held.map((x) => x.key)].join(); if (k !== proof.key) { proof.key = k; proof.render(view, live ? null : prev, live || n ? null : s.sel, { held, tell: (key, isHeld, el) => { if (isHeld) { const x = held.find((q) => q.key === key); sizeBox({ label: x.label, unit: x.unit, value: x.value, pin: key }, el); } else sentence.focus(key); } }); } } else { proof.el.hidden = true; proof.key = ''; }
  requestAnimationFrame(() => { edges(); leader(); });
}

/** the list fades out where there is more to see */
function edges() { const more = roll.scrollHeight - roll.clientHeight - roll.scrollTop; roll.classList.toggle('more-below', more > 6); roll.classList.toggle('more-above', roll.scrollTop > 6); }

/** a line from the open check to the place on the part it is about */
function leader() {
  const s = get(), c = !s.live && !s.cmp && !staged() && s.view?.checks?.find((x) => x.id === s.sel), at = c?.place?.at && stage.spot(c.place.at), row = at && roll.querySelector(`[data-check="${CSS.escape(c.id)}"] .check-name`);
  const r = row?.getBoundingClientRect(), R = roll.getBoundingClientRect(), on = !!r && r.top > R.top && r.bottom < R.bottom && innerWidth > 900; line.style.display = on ? '' : 'none'; if (!on) return;
  const o = work.getBoundingClientRect(), y = r.top + r.height / 2 - o.top, x1 = R.left - o.left - 4, [px, py] = [at[0] - o.left, at[1] - o.top];
  const words = [...stage.el.querySelectorAll('.dim')].filter((q) => q.style.visibility !== 'hidden').map((q) => q.getBoundingClientRect()).map((q) => [q.left - o.left - 5, q.top - o.top - 3, q.right - o.left + 5, q.bottom - o.top + 3]);
  const cross = (ax, ay, bx, by) => { let n = 0; for (let k = 0; k <= 60; k++) { const x = ax + ((bx - ax) * k) / 60, v = ay + ((by - ay) * k) / 60; if (words.some((w) => x > w[0] && x < w[2] && v > w[1] && v < w[3])) n++; } return n; };
  let knee = x1 - 26, least = 1e9; for (let k = 0; k <= 16; k++) { const x = x1 - 26 - (k / 16) * Math.max(0, x1 - 60 - px), n = cross(x1, y, x, y) + cross(x, y, px, py); if (n < least) { least = n; knee = x; } if (!n) break; } // bends where it misses the sizes
  const d = Math.hypot(knee - px, y - py) || 1;
  line.classList.toggle('fail', c.status === 'fail'); line.firstChild.setAttribute('d', `M${x1} ${y}H${knee}L${px + ((knee - px) / d) * 4.5} ${py + ((y - py) / d) * 4.5}`); line.lastChild.setAttribute('cx', px); line.lastChild.setAttribute('cy', py);
}

let tick = 0, clock, bar, runBox;
function running(l, base, n) {
  const key = l.id;
  if (panel.dataset.run !== key) {
    panel.dataset.run = key; clock = h('span', { class: 'clock', 'aria-hidden': 'true' }); bar = h('div', { class: 'run-bar', 'aria-hidden': 'true' }, h('i'));
    runBox = { head: h('h2', {}), steps: h('ol', { class: 'steps' }), usual: h('p', { class: 'dim-text' }), plot: h('div', { class: 'plot' }), again: h('button', { type: 'button', class: 'solid', hidden: true, onclick: () => solve(), text: 'Start again with your change' }) };
    panel.replaceChildren(h('div', { class: 'run' }, h('div', { class: 'run-head' }, runBox.head, clock), bar, runBox.usual, runBox.plot, runBox.steps, h('div', { class: 'acts' }, runBox.again, h('button', { type: 'button', class: 'line', onclick: halt, text: base ? 'Stop and keep the last version' : 'Stop' }))));
    about.replaceChildren(); first.replaceChildren(); last.replaceChildren();
    clearInterval(tick); const beat = () => { const t = (performance.now() - l.t0) / 1000, c = get().live; clock.textContent = clockWords(t); const late_ = t > Math.max(60, (c?.usual || 45) * 1.4); if (late_ !== runBox.late) { runBox.late = late_; paint(); } const q = c?.pct != null ? c.pct / (c.pct > 1 ? 100 : 1) : l.usual ? 0.94 * (1 - Math.exp((-1.9 * t) / l.usual)) : 1 - Math.exp(-t / 30); bar.firstChild.style.transform = `scaleX(${Math.min(1, q)})`; }; beat(); tick = setInterval(beat, 250);
  }
  side.classList.toggle('gone', !!l.gone); runBox.again.hidden = !n;
  const wait = l.status === 'queued', cur = l.steps.at(-1);
  runBox.head.textContent = l.gone ? 'Phlasma isn’t answering' : wait ? 'Waiting for the one before it' : cur ? cur.name : base ? 'Working it out again' : 'Working out the sizes';
  const done = l.steps.slice(0, -1).slice(-5), sig = done.map((x) => x.name).join(); if (runBox.sig !== `${key}${sig}`) { runBox.sig = `${key}${sig}`; runBox.steps.replaceChildren(...done.map((x) => h('li', {}, mark('pass'), x.name))); }
  if (l.tries.length > 1 && runBox.n !== l.tries.length) { runBox.n = l.tries.length; runBox.plot.replaceChildren(plot(l.tries)); }
  runBox.usual.textContent = l.gone ? 'The program on this computer may have been closed. Start it again and this page picks up where it was.' : `${l.detail && !l.tries.length ? `${l.detail.charAt(0).toUpperCase()}${l.detail.slice(1)}${/[.!?]$/.test(l.detail) ? '' : '.'} ` : ''}${runBox.late ? 'This one is taking longer than most, but it’s still going.' : l.usual ? `About ${seconds(l.usual)}.` : 'Most take less than a minute.'}`;
}

/** every size tried so far: a full dot is strong enough, an empty one isn't, the ring is the lightest that is */
function plot(tries) {
  const W = 420, H = 190, L = 44, B = 34, lo = (k) => Math.min(...tries.map((x) => x[k])), hi = (k) => Math.max(...tries.map((x) => x[k])), pad = (a, b) => [a - (b - a || 2) * 0.08, b + (b - a || 2) * 0.08], [a0, a1] = pad(lo('a'), hi('a')), [t0, t1] = pad(lo('t'), hi('t'));
  const X = (a) => L + ((a - a0) / (a1 - a0)) * (W - L - 10), Y = (t) => H - B - ((t - t0) / (t1 - t0)) * (H - B - 10), T = (x, y, text, anchor = 'start') => svg('text', { x, y, 'text-anchor': anchor }, text), best = tries.filter((x) => x.ok && x.g).sort((a, b) => a.g - b.g)[0];
  return h('figure', {}, svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `${tries.length} sizes tried` }, svg('path', { class: 'ax', d: `M${L} 4V${H - B}H${W - 4}` }), ...tries.map((q) => svg('circle', { cx: X(q.a), cy: Y(q.t), r: 3.2, class: q.ok ? 'ok' : 'no' })), best ? svg('circle', { cx: X(best.a), cy: Y(best.t), r: 7.5, class: 'best' }) : null,
    T(L, H - 8, `Frame width, ${num(lo('a'))} to ${num(hi('a'))}\u2009mm`), svg('text', { x: 0, y: 0, transform: `translate(14 ${H - B}) rotate(-90)` }, `Plate, ${num(lo('t'))} to ${num(hi('t'))}\u2009mm`)),
  h('figcaption', { text: `${tries.length} sizes tried. Full dots are strong enough${best ? `; the lightest so far is ${withUnit(best.g, 'g')}.` : '.'}` }));
}

const headline = (v) => {
  const n = v.checks?.length || 0, bad = (v.checks || []).filter((c) => c.status === 'fail').length, open = (v.checks || []).filter((c) => c.status === 'open').length;
  return { verified: open ? `${n - open} of ${n} checks pass, ${open} not settled` : n === 1 ? 'The one check passes' : `All ${n} checks pass`, failed: bad ? `${bad} of ${n} checks ${bad === 1 ? 'fails' : 'fail'}` : 'A check failed', refused: `It can’t be ${v.module === 'garment' ? 'made' : 'built'} as asked`, error: 'It didn’t finish', cancelled: 'Stopped', done: 'Finished' }[v.status] || v.status;
};

/** changes are waiting: what they are, and the one button that runs them */
function notYet(v, n) {
  delete panel.dataset.run; const rows = [...Object.entries(sentence.drafts).map(([k, x]) => { const i = v.inputs.find((q) => q.key === k); return i && pair(i.label, i.type === 'choice' ? choiceLabel(i, i.value) : exact(shown(i, i.value)), i.type === 'choice' ? choiceLabel(i, x) : `${exact(shown(i, x))}\u2009${unit(shownUnit(i))}`); }),
    ...Object.entries(get().pins).map(([k, x]) => { const d = v.dims?.find((q) => q.pin === k), o = get().held.find((q) => q.key === k), name = d?.label || o?.label || k; return pair(name, num(o?.value ?? d?.value), x === null ? 'let go' : `${withUnit(x, d?.unit || 'mm')}, held`); })];
  panel.replaceChildren(h('h2', { class: 'verdict', text: 'Not checked yet' }), h('ul', { class: 'pairs' }, rows), h('div', { class: 'acts' }, h('button', { type: 'button', class: 'solid', onclick: () => solve(), text: n > 1 ? `Solve with ${n} changes` : 'Solve' }), h('button', { type: 'button', class: 'line', onclick: discard, text: 'Put it back' })));
  if (get().note) panel.append(h('p', { class: 'flag', role: 'status', text: get().note })); first.replaceChildren(); last.replaceChildren(); about.replaceChildren();
}
const pair = (label, a, b) => h('li', {}, h('span', { text: label }), h('span', { class: 'chg' }, a ? h('s', { text: a }) : null, h('b', { text: b })));

function finished(s) {
  const { view: v, prev, fixes, note } = s; delete panel.dataset.run;
  const kids = [h('h2', { class: `verdict ${v.status}` }, ['failed', 'refused', 'error'].includes(v.status) ? mark('fail') : v.status === 'verified' ? mark('pass') : null, headline(v))], top = tightest(v);
  const sub = v.status === 'verified' || v.status === 'failed' ? summary(v) : v.status === 'refused' ? 'Nothing was made, so there’s nothing to check yet.' : v.status === 'done' ? 'This kind of part has no checks yet, so nothing here is proven.' : '';
  if (sub) kids.push(top && v.status === 'verified' ? h('p', { class: 'sub' }, h('button', { type: 'button', class: 'tight', onclick: () => { set({ sel: top.c.id }); requestAnimationFrame(() => roll.querySelector(`[data-check="${CSS.escape(top.c.id)}"]`)?.scrollIntoView({ block: 'nearest' })); }, text: sub })) : h('p', { class: 'sub', text: sub }));
  if (note) kids.push(h('p', { class: 'flag', role: 'status', text: note }));
  const acts = []; if (v.files?.length) acts.push(h('button', { type: 'button', class: v.status === 'verified' || v.status === 'done' ? 'solid' : 'line', onclick: () => files.open(v), text: 'Get the files' }));
  const fam = familyOf(s.runs, v.id), at = fam.findIndex((r) => r.id === v.id);
  if (fam.length > 1) acts.push(h('button', { type: 'button', class: 'line vers-open', 'aria-haspopup': 'dialog', onclick: (e) => versions.open(e.currentTarget, fam, v.id) }, `Version ${at + 1} of ${fam.length}`));
  if (acts.length) kids.push(h('div', { class: 'acts' }, acts));
  panel.replaceChildren(...kids);
  const ch = changes(prev, v), fix = ['failed', 'refused'].includes(v.status) ? fixList(v, fixes) : null; first.replaceChildren(...[fix, fix ? null : ch].filter(Boolean)); last.replaceChildren(...[fix ? ch : null].filter(Boolean));

  const mats = new Map(); for (const p of v.parts || []) if (!p.context && p.shown !== 'context' && p.material?.label) mats.set(p.material.label, [...(mats.get(p.material.label) || []), low(partName(p.name))]);
  const busy = mats.size > 1 && [...mats.values()].some((n) => n.length > 2 || n.some((x) => /,/.test(x))), made = busy ? [...mats.keys()].join(', ') : [...mats].map(([m, names]) => (mats.size === 1 ? m.charAt(0).toUpperCase() + m.slice(1) : `${names.slice(0, 3).join(' and ')} in ${m}`)).join(', ');
  const w = when(v.created), norm = (x) => String(x || '').toLowerCase().replace(/(\d),(?=\d{3})/g, '$1').replace(/[^a-z0-9.]+/g, ' ').trim(), own = v.request && !v.parent && norm(v.request) !== norm(plainSentence(v.verb, v.title, v.inputs)) ? v.request : null;
  about.replaceChildren(...[v.context_note ? h('p', { text: regroup(v.context_note) }) : null, own ? h('p', {}, 'Your words: ', h('q', { text: own })) : null, made ? h('p', { text: `${made.charAt(0).toUpperCase()}${made.slice(1)}.${!v.context_note && v.parts.some((p) => p.context) && v.module !== 'garment' ? ' The see-through parts only show where it fits.' : ''}` }) : null, h('p', { text: `${v.origin === 'agent' ? 'Started by an AI agent' : 'Made'} ${w.day === 'Today' ? 'today' : w.day === 'Yesterday' ? 'yesterday' : `on ${w.day}`} at ${w.time}${v.seconds >= 1 ? `, in ${seconds(v.seconds)}` : ''}. ${v.note || ''}` }),
    v.record ? h('details', { class: 'working' }, h('summary', { text: 'What this proof doesn’t cover' }), ...(v.record.limits || []).map((t) => h('p', { text: t })), v.record.skipped?.length ? h('p', { text: `Nothing in this part to look at for: ${v.record.skipped.map((x) => x.charAt(0).toLowerCase() + x.slice(1)).join(', ')}.` }) : null, h('p', {}, 'The results are sealed, so any later change to them shows. Seal: ', h('code', { text: v.record.digest }))) : null].filter(Boolean));
}

/** only what differs, older on the left */
function compared(c) {
  delete panel.dataset.run; const B = (k, t) => h('button', { type: 'button', 'aria-pressed': String(c.how === k), onclick: () => how(k), text: t });
  panel.replaceChildren(h('h2', { class: 'verdict', text: 'Two versions' }), h('ul', { class: 'sub two' }, c.names.map((n, k) => h('li', {}, h('b', { text: n }), ` ${c.says[k]}`))), h('div', { class: 'acts' }, h('div', { class: 'picker' }, B('over', 'One over the other'), B('side', 'Side by side')), h('button', { type: 'button', class: 'line', onclick: uncompare, text: 'Done' })));
  const d = differences(c.a, c.b), was = new Map((c.a.checks || []).map((x) => [x.name, x])), ck = (c.b.checks || []).map((x) => [regroup(x.name), was.get(x.name), x]).filter(([, o, x]) => o && o.short !== x.short);
  const sec = (t, rows) => (rows.length ? h('section', { class: 'changes' }, h('h3', { text: t }), h('ul', { class: 'pairs' }, rows)) : null);
  first.replaceChildren(...[sec('Asked for', d.inputs), sec('What that changed', d.sizes), sec('Distance from the limit', ck.map(([n, o, x]) => pair(n, o.short, x.short))), d.inputs.length + d.sizes.length + ck.length ? null : h('p', { class: 'dim-text', text: 'Nothing differs between these two.' })].filter(Boolean)); last.replaceChildren(); about.replaceChildren();
}
function differences(a, b) {
  const inputs = [], sizes = [], seen = new Set(), g = a.module === 'garment';
  for (const i of b.inputs || []) { const o = (a.inputs || []).find((x) => x.key === i.key); if (o && o.value !== i.value) { seen.add(i.label); inputs.push(pair(i.label, i.type === 'choice' ? choiceLabel(i, o.value) : num(shown(i, o.value)), i.type === 'choice' ? choiceLabel(i, i.value) : withUnit(shown(i, i.value), shownUnit(i)))); } }
  const near = (x, y) => num(x) === num(y);
  for (const d of b.dims || []) { const o = (a.dims || []).find((x) => x.id === d.id); if (o && !d.input && !near(o.value, d.value) && !seen.has(d.label)) { seen.add(d.label); sizes.push(pair(d.label, num(o.value), withUnit(d.value, d.unit))); } }
  for (const r of b.results || []) { const o = (a.results || []).find((x) => x.label === r.label); if (o && !near(o.value, r.value) && !seen.has(r.label)) sizes.push(pair(r.label, num(o.value), withUnit(r.value, r.unit))); }
  return { inputs, sizes, g };
}

function fixList(v, f) {
  const box = h('section', { class: 'fixes', 'aria-label': 'Ways to fix it' }); const name = (k) => v.inputs.find((i) => i.key === k);
  if (!f) { box.append(h('p', { class: 'dim-text', text: 'Change a value in the sentence and it will be worked out again.' })); return box; }
  const searching = f.state !== 'done';
  box.append(h('h3', { text: f.fixes?.length ? (f.fixes.length === 1 ? 'One change that fixes it' : 'Any one of these fixes it') : searching ? 'Looking for a change that fixes it' : 'No single change was found that fixes it' }));
  const tried = (x) => (x.result === 'verified' ? 'Every check passes' : 'It can be built, checks still to run'), mixed = new Set((f.fixes || []).map(tried)).size > 1;
  if (f.fixes?.length && !mixed) box.append(h('p', { class: 'dim-text', text: f.fixes[0].result === 'verified' ? 'Tried already: every check passes.' : 'Tried already: it can be built. The checks run when you apply it.' }));
  if (f.fixes?.length) { const li = f.fixes.map((x) => h('li', {}, h('button', { type: 'button', class: 'fix', onclick: () => run(x.set) }, h('span', { class: 'fix-say', text: (x.text && regroup(x.text).replace(/\bPHLASMA\b/g, 'Phlasma')) || Object.entries(x.set).map(([k, n]) => `Change ${name(k)?.label.toLowerCase() || k} to ${num(n)} ${unit(name(k)?.unit)}`).join(' and ') }), mixed ? h('span', { class: 'fix-how', text: tried(x) }) : null, h('span', { class: 'fix-go', text: 'Apply' })))); box.append(h('ul', {}, li.slice(0, 3))); if (li.length > 3) box.append(h('details', { class: 'working' }, h('summary', { text: li.length === 4 ? 'One other way' : `${li.length - 3} other ways` }), h('ul', {}, li.slice(3)))); }
  if (searching) box.append(h('p', { class: 'dim-text looking', text: 'Trying one change at a time…' })); else if (!f.fixes?.length) box.append(h('p', { class: 'dim-text', text: 'Try changing two values at once, or ask for less.' }));
  return box;
}

function changes(prev, v) {
  if (!prev || prev.verb !== v.verb) return null;
  const d = differences(prev, v), rows = [...d.inputs, ...d.sizes]; if (!rows.length) return null;
  const told_ = v.changed?.from === prev.id ? regroup(v.changed.sentence).split(/(?<=\.) /)[0] : ''; // the rest says again what the line about the limit says
  return h('section', { class: 'changes' }, h('h3', { text: 'What changed' }), h('ul', { class: 'pairs' }, rows.slice(0, 5)), rows.length > 5 ? h('details', { class: 'working' }, h('summary', { text: `${rows.length - 5} more` }), h('ul', { class: 'pairs' }, rows.slice(5))) : null, told_ ? h('p', { class: 'dim-text', text: told_ }) : null);
}

// ---- begin
(async () => {
  try { const [catalog, runs] = await Promise.all([api.catalog(), api.runs()]); set({ catalog, runs }); home.runs = runs; home.catalog(catalog); } catch (e) { home.err.textContent = e.message; }
  api.app?.().then((a) => home.lacks(a.unavailable)).catch(() => {});
  await document.fonts.ready; route();
})();
