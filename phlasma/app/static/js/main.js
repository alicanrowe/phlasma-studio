// The page: routes, and the one loop of ask, solve, look, change.
import { api } from './api.js';
import { Files, Versions, Wall, familyOf, versionName } from './dialogs.js';
import { calm, fold, h, hides, mark, perch, rectOf, s as svg, say, hints } from './dom.js';
import { before, clockWords, ends, exact, larger, lengthIn, lengthUnit, low, mass, masses, num, plural, regroup, scaleOf, seconds, setSystem, shown, shownUnit, sized, stepOf, inWriting, unit, when, withUnit } from './format.js';
import { Home } from './home.js';
import { Howto } from './howto.js';
import { brief, partName, stageWords, uncovered } from './plain.js';
import { Proof, figure, leading, nearest, summary, tightest } from './proof.js';
import { Sentence, judge } from './sentence.js';
import { Stage } from './stage.js';
import { createStore } from './store.js';
import { choiceLabel, means, plainSentence } from './templates.js';
import { isFor } from './view3d/dims.js';

const LIVE = ['queued', 'running'];
/** view: the finished version on screen. live: a run in progress. prev: the version the one on screen is compared with.
 *  pins: held sizes the person has changed but not solved yet ({key: value, or null to let go}). cmp: two versions side by side. guess: {key: why}, values a change in words left open */
const store = createStore({ catalog: [], runs: [], view: null, prev: null, live: null, sel: null, held: [], job: {}, pins: {}, cmp: null, fixes: null, note: '', guess: {}, from: null });
const get = store.get, set = store.set;

// ---- the pieces
const files = new Files((v) => (howto.of(v) ? howto : null)), wall = new Wall({ onOpen: (id) => go(`/run/${id}`) }), versions = new Versions({ onOpen: (id) => go(`/run/${id}`), onCompare: (id) => compare(id) });
const home = new Home({ onStart: (body, inputs) => start(body, inputs), onOpen: (id) => go(`/run/${id}`) });
const sentence = new Sentence({ onDraft: drafted, onCommit: () => solve(), onRelease: (k) => pin(k, null), onHeld: (x, el) => sizeBox({ label: x.label, unit: x.unit, show_unit: x.show_unit, value: x.value, pin: x.key }, el), onPeek: () => { if (!sentence.peekAt && !box) stage.makeRoom(null); leader(); }, perch: (el, from) => under(el, from) });
const proof = new Proof({ onSelect: (id) => { howto.unmark(); set({ sel: id }); } });
const howto = new Howto({ onMark: async (on) => { if (on && stage.tab !== 'part') await stage.pick('part'); requestAnimationFrame(() => { edges(); leader(); }); } });
const stage = new Stage({ onPick: (d, el) => sizeBox(d, el), onFrame: () => { leader(); clear_(); } });
const tellIn = h('input', { id: 'tell', type: 'text', autocomplete: 'off', enterkeyhint: 'go', placeholder: 'Say a change, like “20 mm wider”' }), tellSay = h('div', { class: 'tell-say', role: 'status' }), tellGo = h('button', { class: 'line enter', type: 'submit', hidden: true, 'aria-label': 'Read this change' }, svg('svg', { viewBox: '0 0 20 16', width: 20, height: 16, 'aria-hidden': 'true' }, svg('path', { d: 'M17 2v6H4M8.5 3.5L4 8l4.5 4.5' })));
const tell = h('form', { class: 'tell', onsubmit: (e) => { e.preventDefault(); told(); } }, tellSay, h('label', { class: 'sr', for: 'tell', text: 'Say a change in words' }), tellIn, tellGo); stage.el.lastChild.append(tell); tellIn.addEventListener('input', () => { tellSay.replaceChildren(); tellIn.removeAttribute('aria-invalid'); ready(); }); for (const k of ['focus', 'blur']) tellIn.addEventListener(k, () => leader());
const ready = () => { tellGo.hidden = !tellIn.value.trim(); }; // there is one button that solves, and it stands beside the list of changes
const panel = h('div', { class: 'panel' }), first = h('div'), last = h('div'), about = h('div', { class: 'about' });
const roll = h('div', { class: 'roll', onscroll: () => { edges(); leader(); } }, first, h('p', { class: 'stale dim-text', hidden: true, text: 'From before your change' }), stage.beside, proof.el, last, about), stale = roll.children[1];
const side = h('aside', { class: 'proof', 'aria-label': 'The checks' }, panel, roll);
const line = svg('svg', { class: 'leader', 'aria-hidden': 'true' }, svg('path', {}), svg('circle', { r: 4.5 }));
const work = h('main', { class: 'work', id: 'main' }, h('div', { class: 'left' }, sentence.el, stage.el), side, line);
const nav = h('header', { class: 'top' }, h('a', { class: 'skip', href: '#main', text: 'Skip to the part', onclick: (e) => { e.preventDefault(); const m = document.getElementById('main'); m.tabIndex = -1; m.focus(); } }), h('a', { class: 'brand', href: '/', text: 'Phlasma', onclick: link }), h('nav', { 'aria-label': 'Main' },
  h('a', { class: 'quiet past', href: '/parts', onclick: link, text: 'Earlier parts' }), h('a', { class: 'quiet new', href: '/', text: 'New part', onclick: link })));
const page = h('div', { class: 'page' });
document.getElementById('app').append(nav, page);
new ResizeObserver(() => { edges(); leader(); }).observe(roll);
roll.addEventListener('toggle', () => { edges(); leader(); }, true);
/** what is opened at the foot of the list comes into view: at the top of the column when it is long, or just far enough */
about.addEventListener('click', (e) => { const d = e.target.closest?.('summary')?.parentElement; if (d) requestAnimationFrame(() => { if (!d.open) return; const r = d.getBoundingClientRect(), R = roll.getBoundingClientRect(), by = Math.min(r.top - R.top - 14, r.bottom - R.bottom + 30); if (by > 0) (getComputedStyle(roll).overflowY === 'auto' ? roll : window).scrollBy({ top: by, behavior: calm.matches ? 'auto' : 'smooth' }); }); });

function link(e) { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); go(e.currentTarget.getAttribute('href')); }
function go(path, replace) { if (location.pathname !== path || location.hash) history[replace ? 'replaceState' : 'pushState'](null, '', path); route(); }
addEventListener('popstate', route);
addEventListener('hashchange', route);
addEventListener('keydown', (e) => { if (e.key !== 'Escape' || e.defaultPrevented || document.querySelector('dialog[open]') || document.querySelector('.vers:popover-open')) return; if (get().cmp) uncompare(); else if (staged() || stuck()) discard(); else if (howto.spot) howto.unmark(); else if (get().sel && !get().live) set({ sel: null }); });
/** undo after a solve goes back a version, and redo goes forward again. In a field that is being typed in, the browser's own undo stands */
const undone = [];
addEventListener('keydown', (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || !/^[zy]$/i.test(e.key) || document.body.dataset.page !== 'work' || document.querySelector('dialog[open]')) return;
  const redo = e.key.toLowerCase() === 'y' || e.shiftKey, a = document.activeElement, { view: v, live, cmp } = get(), fresh = a?.matches?.('input[type=text],textarea') && (a === tellIn ? a.value : box || sentence.boxes.get(sentence.peekAt)?.typing); if (fresh || live || cmp || !v) return;
  e.preventDefault(); if (!redo && (staged() || stuck())) return discard();
  const l = familyOf(get().runs, v.id), to = redo ? undone.pop() : v.parent && l.find((r) => r.id === v.parent)?.id; if (!to) { say(redo ? 'There is nothing to do again.' : 'This is the first version.'); return; }
  if (!redo) undone.push(v.id); sentence.close(); go(`/run/${to}`);
});
hints();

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
    if (LIVE.includes(v.status)) { if (!base || base.id !== s.view?.id) { set({ view: base, prev: null }); if (base) stage.show(base).then(() => ahead(v, base)); else stage.clear(); } else ahead(v, base); follow(v, v.inputs); } else await land(v, base);
  } catch (e) {
    if (n !== seq) return;
    set({ view: null, live: null, prev: null, cmp: null }); stage.clear();
    stage.message(h('p', { class: 'msg-main', text: e.code === 404 ? 'That part isn’t here any more.' : 'This couldn’t be opened.' }), h('p', { text: e.code === 404 ? 'Its folder may have been deleted or moved.' : e.message }), h('a', { class: 'solid', href: '/', onclick: link, text: 'Start a new part' }));
    sentence.el.hidden = side.hidden = true;
  }
}

let known = null; // what to say when an answer that was already there is opened
/** a finished version comes on screen */
async function land(v, prev) {
  setSystem(v.system); sentence.settle(); sentence.el.hidden = side.hidden = false; clearTimeout(pt); ++ps; howto.take(v);
  const worst = (v.checks || []).some((c) => c.status === 'fail') ? tightest(v)?.c.id : null;
  const held = v.held || []; stage.inputs = v.inputs; stage.hold(new Set(held.map((x) => x.key)), {}); tellSay.replaceChildren();
  const from = prev; if (get().view && get().view.root !== v.root) fold(); const newest = familyOf(get().runs, v.id).at(-1); if (newest && newest.id !== v.id && newest.created > v.created) prev = null; // an older version is shown as it was, with nothing struck out
  set({ view: v, prev, live: null, sel: worst || null, fixes: null, job: {}, held, pins: {}, cmp: null, note: known?.id === v.id ? known.say : '', guess: {}, from }); known = null; roll.scrollTop = 0;
  document.title = `${v.title}: ${v.headline || ''} | Phlasma`;
  api.job(v.id).then((job) => { if (get().view === v) set({ job }); }).catch(() => {});
  refresh();
  if (v.status === 'failed' || v.status === 'refused') watchFixes(v.id);
  awaitSims(v);
  say(`${v.title}. ${headline(v)}.`);
  await stage.show(v, prev, from);
  if (!v.parts?.length && get().view === v) blank(v);
}

const clash = (v) => new Set((v.failure?.clash || []).slice(0, 2).map((x) => x.key));

/** what fills the left when there is no part */
function blank(v) {
  const f = v.failure, bad = v.status === 'error';
  const T = { refused: regroup(f?.reason) || 'No part can be made from these numbers.', error: 'This didn’t finish.', cancelled: 'You stopped this one.', done: 'This run has no part to show.' };
  stage.message(h('p', { class: `msg-main ${v.status}${stage.fig ? ' brief' : ''}`, text: T[v.status] || 'The part couldn’t be drawn.' }),
    v.status === 'refused' && !stage.fig ? h('p', { class: 'msg-why', text: 'Change a value in the sentence to try again.' }) : null,
    v.status === 'refused' && !stage.fig && v.verb !== 'make' ? h('figure', { class: 'like' }, h('img', { src: `/img/${v.verb}.webp`, alt: '', onerror: (e) => e.target.parentNode.remove() }), h('figcaption', { text: 'The kind of part you asked for, as an example. Yours can’t be drawn from these numbers.' })) : null,
    bad ? h('p', { class: 'msg-why', text: 'Something inside Phlasma broke while designing this. Changing a value or trying again often gets past it.' }) : null,
    !T[v.status] ? h('p', { class: 'msg-why', text: 'Its checks and files are still here.' }) : null,
    bad && (f?.reason || v.error) ? h('details', { class: 'working' }, h('summary', { text: 'What it said' }), h('p', { text: f?.reason || v.error })) : null,
    ['error', 'cancelled'].includes(v.status) ? h('button', { type: 'button', class: 'solid', text: 'Try again', onclick: () => run({}, true) }) : null);
}

/** the same part in the other units: nothing is worked out again */
const UNITS = h('span', { class: 'picker units', role: 'group', 'aria-label': 'Read it in' }); sentence.after = UNITS;
function unitsOf(v) {
  UNITS.hidden = !v?.checks?.length || !!get().live || !!get().cmp || staged() > 0 || stuck(); if (UNITS.hidden) return;
  UNITS.replaceChildren(...[['mm', v.module === 'garment' ? 'cm' : 'mm'], ['in', 'in']].map(([k, text]) => h('button', { type: 'button', 'aria-pressed': String(k === v.system), 'aria-label': `Read it in ${{ mm: 'millimetres', cm: 'centimetres', in: 'inches' }[text]}`, onclick: () => k !== v.system && reread(v, k), text })));
}
async function reread(v, k) {
  const top = roll.scrollTop; try { await api.units(v.id, k); const now = await api.view(v.id), s = get(); if (s.view !== v) return; const old = async (x) => (x ? { ...x, ...(await api.view(x.id)) } : x), prev = await old(s.prev), from = s.from === s.prev ? prev : await old(s.from); if (get().view !== v) return;
    setSystem(now.system); now.created = v.created; stage.inputs = now.inputs; proof.key = ''; set({ view: now, prev, from, held: now.held || [] }); document.title = `${now.title}: ${now.headline || ''} | Phlasma`; await stage.show(now, prev, from); refresh(); roll.scrollTop = top; UNITS.querySelector('[aria-pressed=true]')?.focus({ preventScroll: true }); say(`Now in ${k === 'in' ? 'inches' : v.module === 'garment' ? 'centimetres' : 'millimetres'}.`); } catch (e) { set({ note: e.message }); }
}

// ---- changing a value: nothing runs until the person asks. The shape follows, the old verdict steps aside.
/** every change that is waiting, as the job takes it */
/** sizes of a bracket or hook that nobody gave, and that can be named later */
const dimOf = (v, k) => v?.dims?.find((d) => isFor(d, k));
const OPEN = { lip: 'Lip height', thick: 'Thickness', size_x: 'Depth', size_y: 'Width', size_z: 'Height' };
const waiting = () => ({ ...sentence.drafts, ...Object.fromEntries(Object.entries(get().pins).map(([k, v]) => [k, v === null ? null : [v, v]])) });
/** an entry that can't be used is waiting to be put right, and nothing is solved until it is */
const stuck = () => Object.keys(sentence.wrong).length > 0;
const staged = () => Object.keys(sentence.drafts).length + Object.keys(get().pins).length;
function pin(k, v) {
  const was = get().held.find((x) => x.key === k)?.value, pins = { ...get().pins };
  if (v === was || (v === null && was === undefined)) delete pins[k]; else pins[k] = v;
  set({ pins }); stage.hold(new Set(get().held.map((x) => x.key)), pins); drafted();
}
function discard() { tellSay.replaceChildren(); set({ pins: {}, guess: {}, note: '' }); stage.hold(new Set(get().held.map((x) => x.key)), {}); if (Object.keys(sentence.drafts).length || stuck()) sentence.discard(); else drafted(); say('Your change was put back.'); }
function solve() { if (stuck()) { const k = Object.keys(sentence.wrong)[0]; sentence.focus(k); say(sentence.wrong[k].msg); return; } if (staged()) run(waiting()); }

let noShape = new Set(), pt, ps = 0, sketched = null; // sketched: the sizes of the shape drawn ahead of its checks
function drafted() {
  if (staged() && get().note === STOPPED) set({ note: '' });
  paint(); clearTimeout(pt); const n = ++ps, { view, job, live } = get();
  if (!staged()) { sketched = null; stage.typed(null); stage.before(false); stage.unsketch(); return; }
  if (view?.parts?.length && !live) { stage.typed(waiting()); if (noShape.has(view.verb)) stage.before(true); }
  if (!view?.parts?.length || noShape.has(view.verb) || live || get().cmp) return;
  pt = setTimeout(async () => {
    const next = { ...job, ...waiting() }; for (const k of Object.keys(next)) if (next[k] === null) delete next[k];
    try { const p = await api.preview({ verb: view.verb, job: next, base: view.id }); if (p.unsupported) { noShape.add(view.verb); if (staged() && get().view === view && !get().live) { await stage.unsketch(); stage.typed(waiting()); stage.before(true); } return; } if (!p.superseded && p.parts && n === ps && get().view === view && !get().live && staged()) { sketched = { id: view.id, dims: p.dims || [] }; paint(); await stage.preview(p); } } catch (e) { if (e.code === 404 || e.code === 405) noShape.add(view.verb); }
  }, 60);
}

/** everything on the picture that has to stay readable: the sizes with their lines, and the words over it */
const written = () => [...[...stage.el.querySelectorAll('.dim,.caption>*,.stage-top>*,.tag')].filter((q) => !q.hidden && q.style.visibility !== 'hidden' && q.offsetWidth).map((q) => rectOf(q, 6)), ...[...stage.el.querySelectorAll('.dim-lines g .run')].filter((q) => q.parentNode.style.visibility !== 'hidden' && q.getAttribute('d')).map((q) => rectOf(q, 3))];
/** a small window takes the clearest place on the picture, near what it is about */
function stand(el, from, under) {
  if (innerWidth <= 900) { const r = from.getBoundingClientRect(); Object.assign(el.style, { left: `${Math.max(12, Math.min(innerWidth - el.offsetWidth - 12, r.left))}px`, top: `${Math.max(8, Math.min(innerHeight - el.offsetHeight - 12, r.bottom + 12))}px` }); return; }
  const S = stage.main.getBoundingClientRect(), top = Math.max(S.top + 4, under ? under.getBoundingClientRect().bottom - 2 : 0), P = stage.partBox(), walls = [S.left + 14, top, Math.min(innerWidth, side.getBoundingClientRect().left) - 14, S.bottom - 2];
  const [x, y] = perch(el, rectOf(from), { walls, solid: written(), soft: P ? [P] : [], pull: 4 }); el.style.left = `${Math.round(x)}px`; el.style.top = `${Math.round(y)}px`;
}
/** the note of a number in the sentence opens right below that number, clear of the sentence, and the part makes room for it */
function under(el, from) {
  const r = from.getBoundingClientRect(), S = side.getBoundingClientRect(), y = sentence.el.getBoundingClientRect().bottom - 4; if (innerWidth <= 900) return stand(el, from);
  const x = r.left + r.right < S.left ? r.right + 18 - el.offsetWidth : r.left - 18; // it spreads towards the nearer side, which leaves the part the larger one
  Object.assign(el.style, { left: `${Math.round(Math.max(14, Math.min(S.left - 14 - el.offsetWidth, x)))}px`, top: `${Math.round(Math.min(innerHeight - el.offsetHeight - 12, y))}px` }); stage.makeRoom(rectOf(el), hides(el, rectOf(el), written()) > 40);
}
/** the picture moved under an open window: it steps aside once things are still, unless a slider is being dragged */
let ct, held_ = false; addEventListener('pointerdown', () => { held_ = true; }, true); for (const k of ['pointerup', 'pointercancel']) addEventListener(k, () => { held_ = false; clear_(); }, true);
function clear_() {
  clearTimeout(ct); const el = box || (sentence.peekAt && sentence.help); if (!el) return;
  ct = setTimeout(() => { const w = box || (sentence.peekAt && sentence.help); if (!w?.isConnected || held_) return; const r = rectOf(w), S = stage.main.getBoundingClientRect(); if (hides(w, r, written()) < 40 && r[3] <= S.bottom + 1) return; if (box) { if (!box.from.isConnected) box.from = (box.size.id && stage.labelOf(box.size.id)) || box.from; if (box.from.isConnected) stand(box, box.from); } else sentence.position(); }, 220);
}

/** a size on the part, changed where it stands. One the solver chose is held at the new size */
let box;
function sizeBox(d, el) {
  box?.remove(); sentence.close();
  const i = sentence.by?.get(d.input) || get().view?.inputs.find((x) => x.key === d.input), q = i || { label: d.label, unit: d.unit, min: 1e-9, max: 1e6, free: true, value: d.value, default: d.value, show_unit: d.show_unit }, k = scaleOf(i ? sentence.by.get(i.key) || i : q), u = i ? shownUnit(sentence.by.get(i.key) || i) : shownUnit(q), old = i && sentence.wrong[i.key], now = i ? sentence.drafts[i.key] ?? i.value : get().pins[d.pin] ?? d.value;
  const unpin = () => { if (!(d.pin in get().pins)) return; const pins = { ...get().pins }; delete pins[d.pin]; set({ pins }); stage.hold(new Set(get().held.map((x) => x.key)), pins); drafted(); };
  const put = (v, as) => (i ? sentence.draft(i.key, v, as) : pin(d.pin, v)), clear = () => (i ? sentence.stand(i.key) : unpin()), err = h('p', { id: 'hold-e', class: 'peek-err', text: old?.msg || '' }), reads = h('p', { class: 'peek-reads', hidden: true });
  const inp = h('input', { type: 'text', id: 'hold-v', value: old?.text ?? inWriting(i || q, now), autocomplete: 'off', spellcheck: 'false', 'aria-describedby': 'hold-e' }), slide = i ? h('input', { type: 'range', min: i.min, max: i.max, step: k === 1 ? i.step || 1 : 'any', value: now, 'aria-label': `${i.label} slider` }) : null;
  const track = (v) => { if (slide) { slide.value = v; slide.style.setProperty('--at', `${(100 * (Math.min(i.max, Math.max(i.min, v)) - i.min)) / (i.max - i.min)}%`); } }; track(now);
  // an entry that can't be used un-stages whatever was there and says why; it's kept as typed
  const take = (final) => { const j = judge(q, inp.value); reads.textContent = j.reads || ''; reads.hidden = !j.reads; if (!j.msg) { err.textContent = ''; inp.removeAttribute('aria-invalid'); put(j.v, j.as); track(j.v); return true; } clear(); err.textContent = final || !(j.more || j.empty) ? j.msg : ''; if (err.textContent) { inp.setAttribute('aria-invalid', 'true'); say(j.msg); } return false; };
  let typing = !!old, done = false; el.classList.add('editing');
  const b = box = h('form', { class: 'peek size-box', popover: 'auto', onsubmit: (e) => { e.preventDefault(); if (typing && !take(true)) { inp.focus(); return; } done = true; b.hidePopover(); solve(); } },
    h('label', { for: 'hold-v', class: 'peek-name', text: i?.label || d.label }), h('p', { class: 'peek-what', text: i ? means(i, now) : 'Phlasma chose this size. Change it and it’s locked there, with everything else worked out around it.' }),
    h('div', { class: 'size-row' }, inp, h('span', { text: unit(u) })), reads, slide, i ? h('p', { class: 'peek-ends' }, ends(i).map((text) => h('span', { text }))) : null, err, h('p', { class: 'peek-go', text: 'Enter solves it. Esc puts it back.' }));
  inp.addEventListener('input', () => { typing = true; take(false); }); slide?.addEventListener('input', () => { typing = false; const v = k === 1 ? Number(slide.value) : Math.min(i.max, Math.max(i.min, Math.round(Number(slide.value) / stepOf(i)) * stepOf(i))); inp.value = inWriting(i, v); err.textContent = ''; inp.removeAttribute('aria-invalid'); reads.hidden = true; put(v); track(v); });
  inp.addEventListener('keydown', (e) => { if (e.key !== 'Escape') return; e.preventDefault(); e.stopPropagation(); done = true; if (i) sentence.drop(i.key); else unpin(); b.hidePopover(); });
  document.body.append(b); b.addEventListener('toggle', (e) => {
    if (e.newState !== 'closed') return; b.remove(); el.classList.remove('editing'); if (box === b) { box = null; stage.makeRoom(null); }
    if (!done && typing) { const j = judge(q, inp.value); if (j.msg && !j.empty) { if (i) sentence.reject(i.key, inp.value, j.msg); else set({ note: `${d.label} is still ${sized(d)}. ${j.msg}` }); } } leader();
  });
  b.showPopover(); leader(); b.from = el; b.size = d; stand(b, el); stage.makeRoom(rectOf(b)); new ResizeObserver(() => clear_()).observe(b); inp.select(); inp.focus();
}

// ---- a change said in words: it's staged like any other, so the shape shows it before anything runs
function hint(v, n) {
  if (n) { tellIn.placeholder = 'Say another change, or press Enter to solve'; return; }
  const may = (v?.inputs || []).filter((x) => x.type !== 'choice' && x.value > 0 && x.unit), i = may.find((x) => x.source === 'stated') || may[0]; if (!i) return; // a count has no unit, and "number of holes 3" is nobody's sentence
  const k = scaleOf(i), now = i.value / k, p = 10 ** Math.floor(Math.log10(now)), r = (shownUnit(i) === 'in' ? [5, 1, 1 / 2, 1 / 4, 1 / 8, 1 / 16] : [p * 0.5, p, p * 0.1, p * 0.05]).find((q) => q <= now * 0.3 && q * k >= (i.step || 0) * 0.999) || stepOf(i) / k, x = Math.min((i.max ?? Infinity) / k, Number(((Math.floor(now / r + 1e-6) + 1) * r).toPrecision(6))); // the next round number up: 80 mm gives 85, 2,000 N gives 2,500
  tellIn.placeholder = `Say a change, like “${i.label.split(',')[0].toLowerCase()} ${withUnit(x, shownUnit(i))}”`;
}
async function told() {
  const text = tellIn.value.trim(), v = get().view; if (!v) return; if (!text) { if (staged() || stuck()) solve(); return; }
  const no = (msg, ...more) => { tellSay.replaceChildren(msg, ...more); tellIn.setAttribute('aria-invalid', 'true'); tellIn.focus(); }; // nothing changed: the words stay, to be put right
  let p; try { p = await api.parse(text, v.id); } catch (e) { no(e.message); return; } if (get().view !== v || get().live) return;
  if (!p.edit && p.verb && !p.refused) { no('That reads as a different part. ', h('button', { type: 'button', class: 'link', text: 'Make it as a new one', onclick: () => { tellIn.value = ''; tellSay.replaceChildren(); go('/'); home.use(text); } })); return; }
  const list = (l) => l.map((x) => `“${String(x).replace(/^["“']|["”']$/g, '')}”`).join(' or '), lost = p.unread?.length ? `I didn’t understand ${list(p.unread)}` : '';
  const out = Object.entries(p.set || {}).map(([k, x]) => [v.inputs.find((q) => q.key === k), x]).find(([i, x]) => i && typeof x === 'number' && (x < i.min || x > i.max)), some = Object.keys(p.set || {}).length > 0, open = p.missing?.[0]?.question, ask = out ? (open || judge(out[0], exact(shown(out[0], out[1]))).msg) : some || p.start ? '' : open;
  if (p.refused && p.offers?.length) { no(`${regroup(p.refused)} `, h('span', { class: 'offers' }, p.offers.map((o) => h('button', { type: 'button', class: 'line', onclick: () => { tellIn.value = ''; tellSay.replaceChildren(); tellIn.removeAttribute('aria-invalid'); ready(); for (const [q, x] of Object.entries(o.set)) sentence.draft(q, x); }, text: regroup(o.text) })))); tellIn.removeAttribute('aria-invalid'); return; } // a question, not a mistake
  if (p.start && !p.refused && !ask) { // the part is read again as a whole, so it is solved at once
    tellIn.removeAttribute('aria-invalid'); const note = [p.start.say, p.unread_say || (lost && `${lost}, so that part was left out.`), open].filter(Boolean).map(regroup).join(' ');
    try { const info = await start({ verb: p.verb || v.verb, job: p.job, request: p.start.request, stated: [], why: {}, units: p.units || {}, parent: v.id }); tellIn.value = ''; tellSay.replaceChildren(); if (info && !known) known = { id: info.id, say: note }; say(note); } catch (e) { no(e.message); } return;
  }
  if (p.edit && !p.refused && !ask && some && p.changes && !p.changes.length && !Object.keys(p.set).some((k) => k in sentence.drafts || k in get().pins)) { no(regroup([p.understood, p.unread_say].filter(Boolean).join(' '))); return; } // what it already is
  if (p.refused || !p.edit || ask || !Object.keys(p.set || {}).length) { no(regroup(ask || p.refused || regroup(p.unread_say) || (lost && `${lost}. Nothing was changed.`) || 'I don’t see a change to this part in that. Name a size and its new value.')); return; }
  set({ guess: Object.fromEntries((p.assumed || []).filter((a) => a.key in p.set && a.why).map((a) => [a.key, a.why])), note: [regroup(p.unread_say) || (lost ? `${lost}, so that part was left out.` : ''), regroup(open || '')].filter(Boolean).join(' ') });
  for (const [k, x] of Object.entries(p.set)) { const i = v.inputs.find((q) => q.key === k); if (i) sentence.draft(k, x ?? i.default, p.units?.[k]); else pin(k, Array.isArray(x) ? x[0] : x); }
  tellIn.value = ''; tellIn.removeAttribute('aria-invalid'); ready(); say(`${regroup(p.understood)} Press Enter again to solve.`); // the changes, and what was guessed, are listed beside the part
}

// ---- solving
async function start(body, own, now) {
  const info = await api.start(body); if (info.job) body = { ...body, job: info.job, why: info.why }; // a garment's assumed sizes follow the one that changed
  if (!LIVE.includes(info.status)) { // these numbers have been worked out before: that version is the answer
    if (info.id === get().view?.id) { discard(); set({ live: null }); return go(`/run/${info.id}`); }
    known = info.reused ? { id: info.id, say: body.parent ? `You’ve solved this before. It’s version ${familyOf(get().runs, info.id).findIndex((r) => r.id === info.id) + 1 || info.version}.` : 'You’ve asked for this before, so here is the same part.' } : null; if (get().live) { stop?.(); stop = null; set({ live: null }); } return go(`/run/${info.id}`);
  }
  const spec = get().catalog.find((c) => c.verb === body.verb), why = body.why || {}, old = new Map((now || (body.parent ? get().view?.inputs || [] : [])).map((i) => [i.key, i]));
  const inputs = own || (spec?.inputs || get().view?.inputs || []).map((i) => ({ ...i, show_unit: old.get(i.key)?.show_unit ?? body.show?.[i.key]?.show_unit ?? lengthUnit(spec, body.request), typed: old.get(i.key)?.typed ?? body.show?.[i.key]?.typed, value: body.job[i.key] ?? i.default, source: i.key in why ? 'assumed' : i.key in body.job ? 'stated' : 'default', why: why[i.key] || '' }));
  const base = body.parent ? get().view : null;
  if (!base) { stage.clear(); set({ view: null, prev: null }); }
  follow({ ...info, inputs }, inputs, body); if (base) ahead(info, base, body.job);
  go(`/run/${info.id}`); return info;
}

/** the same part with some values changed: ch is {key: value, [v, v] for a held size, null to drop it} */
async function run(ch, again = false) {
  const { view, live, job } = get(), from = live || view;
  if (!from) return;
  if (from.verb === 'make' && !live && !job.spec) { const j = await api.job(from.id).catch(() => null); if (!j || get().view !== view) return; set({ job: j }); return run(ch, again); }
  const inputs = from.inputs, typed = Object.fromEntries(inputs.filter((i) => i.key in ch && i.type !== 'choice' && i.unit).map((i) => [i.key, sentence.units[i.key] || shownUnit(i)])), real = Object.fromEntries(Object.entries(ch).filter(([k, v]) => v !== null && inputs.some((i) => i.key === k)));
  const was = live?.body?.job || (Object.keys(job).length ? job : Object.fromEntries(inputs.filter((i) => i.source !== 'default').map((i) => [i.key, i.value])));
  const next = { ...was, ...ch }; for (const k of Object.keys(next)) if (next[k] === null) delete next[k];
  if (!again && JSON.stringify(next) === JSON.stringify(was)) return discard();
  const stated = [...new Set([...inputs.filter((i) => i.source === 'stated').map((i) => i.key), ...Object.keys(real)])], why = Object.fromEntries(inputs.filter((i) => i.source === 'assumed' && !(i.key in real)).map((i) => [i.key, i.why || 'not in the request']));
  const now = inputs.map((i) => (i.key in real ? { ...(sentence.by?.get(i.key) || i), value: real[i.key], ...(from.verb === 'make' ? { source: 'stated' } : {}) } : i));
  if (live) { stop?.(); stop = null; api.cancel(live.id).catch(() => {}); }
  clearTimeout(pt); ++ps;
  try { await start({ verb: from.verb, job: next, request: plainSentence(from.verb, from.title, now), stated, why, units: typed, parent: view?.id || undefined, ...(again ? { again: true } : {}) }, from.verb === 'make' ? now : undefined, now); sentence.settle(); set({ pins: {} }); } catch (e) { set({ note: e.message }); }
}

function follow(info, inputs, body) {
  stop?.();
  const since = (at) => performance.now() - Math.max(0, Date.now() - at * 1000), t0 = since(info.started || info.created), about_ = /([\d.]+) (s|min)/.exec(info.about || ''); // how long this kind usually takes, from the server
  setSystem(info.system); const live = { ...info, inputs, body, t0, usual: info.verb === 'make' ? null : about_ ? about_[1] * (about_[2] === 'min' ? 60 : 1) : null, steps: [], tries: [], pct: null, plan: info.plan?.length > 1 ? info.plan : null };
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
  if (!get().view) { stage.wait(info.verb, inputs, get().runs.find((r) => r.verb === info.verb && r.id !== info.id && r.status === 'verified' && (info.verb !== 'make' || r.title === info.title)), () => get().live?.id === info.id && !get().view && !get().live.early && !get().live.watch); shapeFirst(info, body); }
  stop = api.events(info.id, {
    state: mine((d) => patch({ status: d.status, after: d.after, ...(d.started ? { t0: since(d.started) } : {}) })), // the time in the queue isn't its own
    progress: mine((d) => { if (d.current || d.best) trial(d, inputs); if (d.trial) weighed(d.trial); const l = get().live, name = stageWords(d.stage); if (name === 'Working') return; const at_ = l.steps.at(-1), now = performance.now(); patch({ pct: d.pct ?? null, detail: d.detail || '', steps: at_?.name === name ? l.steps : [...l.steps.map((x) => (x.end ? x : { ...x, end: now })), { name, at: now }] }); }),
    shape: mine((d) => soFar(d, info, inputs)),
    drape_start: mine((d) => { if (!get().live.watch) patch({ watch: true }); stage.liveStart(d, (p) => api.file(info.id, p)); }), frame: mine((d) => stage.liveFrame(d, (p) => api.file(info.id, p))),
    done: finish, sim: late(info.id), lost: () => setTimeout(finish, 800), gone: mine(() => patch({ gone: true })), back: mine(() => get().live.gone && patch({ gone: false })),
  });
}

/** while a change is worked out, the new shape stands on screen, or the old one with its version said: never one shape under another one's numbers */
async function ahead(info, base, job) {
  const ours = () => get().live?.id === info.id && get().view === base, old = async () => { if (!ours()) return; if (stage.tab !== 'part') await stage.pick('part'); if (ours()) stage.before(true, `${nameOf(base)}, from before your change. The new shape is drawn when it’s solved.`); };
  if (!base?.parts?.length) return; if (!stage.sketching) await old();
  const want = job || await api.job(info.id).catch(() => null); if (!want || !ours() || noShape.has(base.verb)) return;
  try { const p = await api.preview({ verb: base.verb, job: want, base: base.id }); if (p.unsupported) noShape.add(base.verb); if (!p.parts || p.superseded || !ours()) return; await stage.preview(p); if (ours() && stage.sketching) stage.caption('', 'The new shape. It isn’t checked yet.'); } catch { await old(); }
}
const nameOf = (v) => `Version ${familyOf(get().runs, v.id).findIndex((r) => r.id === v.id) + 1 || v.version || 1}`;

/** a made part's search draws its best design so far; a heavier or failing one never comes after a lighter one that holds */
async function soFar(d, info, inputs) {
  const still = () => get().live?.id === info.id && !get().view; if (!d.parts?.length || !still()) return;
  set({ live: { ...get().live, watch: true, early: true, drawn: { g: d.mass_g, ok: d.passes } } });
  await stage.early(d, { id: info.id, verb: info.verb, module: info.module, inputs, parts: d.parts }, still, drawnSay(get().live));
}

/** with an earlier part of the same kind to build from, the new shape can be seen long before it is checked */
async function shapeFirst(info, body) {
  const base = get().runs.find((r) => r.verb === info.verb && r.id !== info.id && ['verified', 'failed'].includes(r.status)), still = () => get().live?.id === info.id && !get().view && (!get().live.watch || get().live.early);
  if (!base || !body || ['clamp', 'make'].includes(info.verb)) return; // a clamp's own size search is shown instead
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

const STOPPED = 'Stopped. This is the version from before.';
async function halt() {
  const l = get().live; if (!l) return;
  stop?.(); stop = null;
  try { await api.cancel(l.id); } catch (e) { set({ note: e.message }); }
  const base = get().view;
  if (base) { sentence.settle(); stage.inputs = base.inputs; set({ live: null, pins: {}, note: STOPPED }); go(`/run/${base.id}`, true); await stage.show(base, get().prev); } else { const v = await api.view(l.id).catch(() => null); if (v) land({ ...v, status: 'cancelled', checks: [], parts: [], dims: [], headline: 'Stopped' }, null); }
  refresh();
}

/** a made part's search: each design tried, by what it weighs and how much of the load it holds. The finer check of a design takes the place of the quick one */
function weighed(q) {
  const l = get().live; if (!l) return; const same = (x) => (x.id && q.design ? x.id === q.design : x.s === q.shape && Math.abs(x.g - q.mass_g) < 0.005);
  if (!q.final && l.tries.some((x) => same(x) && x.fine)) return;
  set({ live: { ...l, tries: [...l.tries.filter((x) => !same(x)), { id: q.design, s: q.shape, g: q.mass_g, r: q.room, ok: q.passes, fine: q.final }] } });
  if (get().live.drawn && !get().view) stage.caption('', drawnSay(get().live));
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
  const l = familyOf(get().runs, now.id), name = (v) => `Version ${l.findIndex((x) => x.id === v.id) + 1}`, older = other.created < now.created ? [other, now] : [now, other], says = apart(...older);
  stage.cmpNames = older.map((v, k) => (says[k] ? says[k].charAt(0).toLowerCase() + says[k].slice(1) : name(v).toLowerCase())); set({ cmp: { a: older[0], b: older[1], names: older.map(name), says, how: get().cmp?.how || 'over' }, sel: null }); roll.scrollTop = 0; await stage.compare(older[0], older[1], get().cmp.how);
}
/** what sets two versions apart, each said by its own value: "opening 80 mm" and "opening 95 mm". Up to two of the values asked for, else the sizes that came out different */
function apart(a, b) {
  const d = differences(a, b), rows = (d.inputs.length ? d.inputs : d.sizes).slice(0, 2).map((li) => [...li.children].map((x) => x.textContent)), tail = (o, n) => (/[a-z%°]\s*$/i.test(o) ? '' : /[^\d.,/ ].*$/.exec(n)?.[0] || ''); if (!rows.length) return ['', ''];
  return [rows.map(([k, o, n]) => `${low(k)} ${o}${tail(o, n)}`), rows.map(([k, , n]) => `${low(k)} ${n}`)].map((x) => { const t = x.join(', '); return t.charAt(0).toUpperCase() + t.slice(1); });
}
function how(k) { const c = get().cmp; set({ cmp: { ...c, how: k } }); stage.compare(c.a, c.b, k); }
function uncompare() { const { view, prev } = get(); set({ cmp: null }); stage.show(view, prev, get().from || prev); }

let ft;
function watchFixes(id) {
  clearTimeout(ft);
  const look = async () => {
    if (get().view?.id !== id || get().live) return;
    try { const f = await api.fixes(id); if (get().view?.id !== id) return; set({ fixes: f }); if (f.state !== 'done') ft = setTimeout(look, 1500); else if (f.fixes?.some((x) => x.set?.hand_torque_nm) && get().view.sims?.some((s) => s.id === 'hand-force' && !s.fix)) { const s = (await api.view(id)).sims.find((x) => x.id === 'hand-force'); if (s?.fix && get().view?.id === id) stage.arrived(s); } } catch { if (get().view?.failure?.fixes?.length) set({ fixes: { state: 'done', fixes: get().view.failure.fixes } }); }
  };
  look();
}
const refresh = () => api.runs().then((runs) => { set({ runs }); home.examples(runs); }).catch(() => {});

// ---- drawing the state
store.on((s, was) => { if (s !== was) paint(); });
let queued = false;
function paint() { if (!queued) { queued = true; queueMicrotask(() => { queued = false; draw(); }); } }

function draw() {
  const s = get(), { view, prev, live, cmp } = s, now = live || cmp?.b || view;
  if (!now || document.body.dataset.page !== 'work') return;
  const inputs = now.inputs || [], n = staged(), against = cmp ? cmp.a : live || n || stuck() ? view : prev; // one thing to compare with everywhere: the version on screen
 
  const was = against && against.verb === now.verb ? Object.fromEntries(against.inputs.map((i) => [i.key, i.value])) : {};
  const check = !live && !cmp && view?.checks?.find((c) => c.id === s.sel), refused = !live && view?.status === 'refused', bad = check?.status === 'fail';
  const held = live ? [] : cmp ? cmp.b.held || [] : s.held.filter((x) => s.pins[x.key] !== null).map((x) => ({ ...x, value: s.pins[x.key] ?? x.value })).concat(Object.entries(s.pins).filter(([k, v]) => v !== null && !s.held.some((x) => x.key === k)).map(([k, v]) => { const d = dimOf(view, k); return { key: k, label: d?.label || OPEN[k] || k, value: v, unit: d?.unit || 'mm', show_unit: d?.show_unit || lengthIn(view) }; }));
  const cause = view?.failure?.cause?.key, mine = bad ? held.filter((x) => x.key === cause && (check.inputs || []).includes(x.key)) : []; // a held size behind the failure is named before the values asked for
  const lit = n ? new Set() : new Set(refused ? clash(view) : mine.length ? [] : check?.inputs || []);
  unitsOf(view); sentence.render({ verb: now.verb, title: now.title, inputs, held, was, from: against?.inputs, lit, blame: refused || bad, blameHeld: n ? [] : mine.length ? held.filter((x) => (view.failure.cause.keys || [cause]).includes(x.key)).map((x) => x.key) : [], staged: n });
  sentence.el.inert = !!cmp; // two versions are looked at, not edited
  stage.light(new Set(check?.inputs || [])); stage.follow(check || null); stage.el.classList.toggle('busy', !!live && !!view); stage.editing(!!live || n > 0 || stuck()); stage.tabs.inert = !!live || n > 0 || stuck();
  work.classList.toggle('staged', (n > 0 || stuck()) && !live); stale.hidden = !((n || stuck()) && !live && !cmp && view?.checks?.length);
  if (live) running(live, view, n); else { clearInterval(tick); tick = 0; if (cmp) compared(cmp); else if (n || stuck()) notYet(view, n); else finished(s); } hint(view, n); ready(); tell.hidden = !!live || !!cmp || !view?.inputs?.length;
  if (view?.checks?.length && !cmp && !live) { proof.el.hidden = false; const k = [view.id, prev?.id, s.sel, !!live, n > 0 || stuck(), held.map((x) => x.key)].join(); if (k !== proof.key) { proof.key = k; proof.render(view, live || n || stuck() ? null : prev, live || n || stuck() ? null : s.sel, { held, sizes: view.dims?.filter((d) => d.pin && !held.some((x) => x.key === d.pin)) || [], tell: (key, isHeld, el) => { const x = isHeld && held.find((q) => q.key === key), d = !x && view.dims?.find((q) => q.pin === key); if (x || d) sizeBox({ label: (x || d).label, unit: (x || d).unit || 'mm', show_unit: (x || d).show_unit, value: (x || d).value, pin: key }, stage.labelOf(d?.id) || el); else sentence.focus(key); } }); } } else { proof.el.hidden = true; proof.key = ''; }
  requestAnimationFrame(() => { edges(); stage.cover(side); leader(); });
}

/** the list fades out where there is more to see */
function edges() { const more = roll.scrollHeight - roll.clientHeight - roll.scrollTop; roll.classList.toggle('more-below', more > 6); roll.classList.toggle('more-above', roll.scrollTop > 6); }

/** a line from the open check to the place on the part it is about: along the gutter between them, then straight across, round anything written. Gone while something is being changed */
function leader() {
  const s = get(), editing = box || sentence.peekAt || stuck() || document.activeElement === tellIn, clear = !s.live && !s.cmp && !staged() && !editing, made = clear && howto.of(s.view) && howto.spot, c = clear && (made ? { place: made } : s.view?.checks?.find((x) => x.id === s.sel)), spot_ = c?.place?.at && (made ? made.at : stage.where(c)), at = spot_ && stage.spot(spot_), named = made ? null : at && roll.querySelector(`[data-check="${CSS.escape(c.id)}"] .check-name`), row = named?.closest('details:not([open])') ? roll.querySelector('.cause .check-name') : made ? at && howto.says : named; // a check folded under its cause is pointed at from the cause
  const r = row?.getBoundingClientRect(), R = roll.getBoundingClientRect(), on = !!r && (made || (r.top > R.top && r.bottom < R.bottom)) && innerWidth > 900; line.style.display = on ? '' : 'none'; if (!on) return;
  const o = work.getBoundingClientRect(), y = Math.round(r.top + r.height / 2 - o.top) + 0.5, x1 = R.left - o.left - 6, gx = Math.round(x1 - 16) + 0.5, px = at[0] - o.left, py = at[1] - o.top, S = stage.main.getBoundingClientRect(), top = S.top - o.top + 6, low = S.bottom - o.top - 10;
  const words = [...stage.el.querySelectorAll('.dim,.caption>*,.stage-top>*')].filter((q) => q.style.visibility !== 'hidden' && q.offsetWidth).map((q) => q.getBoundingClientRect()).map((q) => [q.left - o.left - 7, q.top - o.top - 5, q.right - o.left + 7, q.bottom - o.top + 5]);
  const hits = (p) => p.slice(1).reduce((n, b, k) => { const a = p[k]; return n + words.filter((w) => Math.max(a[0], b[0]) > w[0] && Math.min(a[0], b[0]) < w[2] && Math.max(a[1], b[1]) > w[1] && Math.min(a[1], b[1]) < w[3]).length; }, 0);
  const on_ = stage.metal(), over = (p) => !on_ ? 0 : p.slice(1).reduce((n, b, k) => { const a = p[k], L = Math.hypot(b[0] - a[0], b[1] - a[1]); for (let t = 3; t < L; t += 6) if (on_(o.left + a[0] + ((b[0] - a[0]) * t) / L, o.top + a[1] + ((b[1] - a[1]) * t) / L)) n += 6; return n; }, 0);
  const way = (l) => [[x1, y], [gx, y], [gx, l], [px, l], [px, py]], cost = (p, l) => 1000 * hits(p) + 4 * over(p) + Math.abs(l - py) + (l === py || l === y ? 0 : 40) + (l !== y && Math.abs(l - y) < 26 ? 300 : 0); // straight out from the check if it can be: a small step just before the words looks like a mistake
  const first_ = on_ ? (cost(way(y), y) <= cost(way(py), py) ? y : py) : leader.flat ? y : py + (leader.off || 0);
  let best = first_ >= top && first_ <= low ? way(first_) : way(py), least = cost(best, best[2][1]); if (least && on_) for (let k = 1; k * 9 < S.height; k++) for (const l of [py - k * 9, py + k * 9]) { if (l < top || l > low || k * 9 + 40 >= least) continue; const p = way(l), n = cost(p, l); if (n < least) { least = n; best = p; } }
  if (on_) { leader.off = best[2][1] - py; leader.flat = best[2][1] === y; } // while the part turns the line keeps to the lane it had
  const pts = best.filter((p, k) => !k || Math.hypot(p[0] - best[k - 1][0], p[1] - best[k - 1][1]) > 0.5), e = pts.at(-1), b = pts.at(-2), d = Math.hypot(e[0] - b[0], e[1] - b[1]) || 1; pts[pts.length - 1] = [e[0] + ((b[0] - e[0]) / d) * 4.5, e[1] + ((b[1] - e[1]) / d) * 4.5];
  line.classList.toggle('fail', c.status === 'fail'); line.classList.toggle('hid', stage.unseen(spot_)); line.firstChild.setAttribute('d', `M${pts.map((p) => p.map((v) => v.toFixed(1)).join(' ')).join('L')}`); line.lastChild.setAttribute('cx', px); line.lastChild.setAttribute('cy', py);
}

const info_ = (l) => (l.verb === 'make' ? (l.inputs.some((i) => /^load\d/.test(i.key)) ? /oak|^ash|walnut|maple|cherry|beech|pine|poplar|fir$|cedar|birch|hickory|basswood|mahogany|teak|spruce|hemlock|locust/.test(l.inputs.find((i) => i.key === 'material')?.value || '') ? 'A wooden part that carries a load takes one to five minutes. Every size that’s tried is worked out along and across the grain.' : 'A part that carries a load takes half a minute to a few minutes, because its strength is worked out for every size that’s tried.' : 'This takes about ten seconds.') : 'Most take less than a minute.');
let tick = 0, clock, bar, runBox;
function running(l, base, n) {
  const key = l.id;
  if (panel.dataset.run !== key) {
    panel.dataset.run = key; clock = h('span', { class: 'clock', 'aria-hidden': 'true' }); bar = h('div', { class: 'run-bar', 'aria-hidden': 'true' }, h('i'));
    runBox = { head: h('h2', {}), steps: h('ol', { class: 'steps' }), usual: h('p', { class: 'dim-text' }), plot: h('div', { class: 'plot' }), again: h('button', { type: 'button', class: 'solid', hidden: true, onclick: () => solve(), text: 'Solve with your change instead' }) };
    panel.replaceChildren(h('div', { class: 'run' }, h('div', { class: 'run-head' }, runBox.head, clock), bar, runBox.usual, runBox.plot, runBox.steps, h('div', { class: 'acts' }, runBox.again, h('button', { type: 'button', class: 'line', onclick: halt, text: base ? 'Stop and keep the last version' : 'Stop' }))));
    about.replaceChildren(); first.replaceChildren(); last.replaceChildren();
    clearInterval(tick); const beat = () => { const c = get().live, idle = c?.status === 'queued', t = idle ? 0 : (performance.now() - (c?.t0 ?? l.t0)) / 1000; clock.textContent = idle ? '' : clockWords(t); const late_ = t > Math.max(60, (c?.usual || runBox.kind || 45) * 1.4); if (late_ !== runBox.late) { runBox.late = late_; paint(); } const u = l.usual || 30, byTime = t < u ? (0.86 * t) / u : 0.86 + 0.12 * (1 - Math.exp((u - t) / u)), q = runBox.q = Math.max(runBox.q || 0, c?.plan ? along(c, performance.now()) : byTime); bar.firstChild.style.transform = `scaleX(${q})`; if (c?.id === l.id) { c.left = togo(c, t); spell(c); } }; // time against how long these take, so it only ever goes forward, also after a reload
    beat(); tick = setInterval(beat, 250);
  }
  side.classList.toggle('gone', !!l.gone); runBox.again.hidden = !n;
  const wait = l.status === 'queued', cur = l.steps.at(-1);
  runBox.head.textContent = l.gone ? 'Phlasma isn’t answering' : wait ? 'Waiting for its turn' : cur ? cur.name : base ? 'Working it out again' : 'Working out the sizes';
  const done = l.steps.slice(0, -1).slice(-5), seen = new Set(l.steps.map((x) => x.name)), next = (l.plan || []).filter((x) => !seen.has(x.name) && x.share > 0.02 && !wait), rows = [...done.map((x) => ['pass', x.name]), ...(cur && !wait ? [['now', cur.name]] : []), ...next.map((x) => ['next', x.name])], sig = rows.map((x) => x.join()).join(';'); if (runBox.sig !== `${key}${sig}`) { runBox.sig = `${key}${sig}`; runBox.steps.replaceChildren(...rows.map(([k, x]) => h('li', { class: k }, k === 'pass' ? mark('pass') : h('i', { 'aria-hidden': 'true' }), x))); }
  if (l.tries.length > 1 && runBox.n !== l.tries) { runBox.n = l.tries; runBox.plot.replaceChildren(l.tries[0].g && l.tries[0].r != null ? weights(l.tries) : plot(l.tries)); }
  spell(l);
}

/** the line under the bar: what it is on, and how long is left */
function spell(l) {
  if (l.status === 'queued' && !l.gone) { const text = turn(l); if (runBox.usual.textContent !== text) runBox.usual.textContent = text; return; }
  const text = l.gone ? 'The program on this computer may have been closed. Start it again and this page picks up where it was.' : `${l.detail && !l.tries.length ? `${l.detail.charAt(0).toUpperCase()}${l.detail.slice(1)}${/[.!?]$/.test(l.detail) ? '' : '.'} ` : ''}${runBox.late && l.tries.length > 1 && l.tries[0].r != null && !l.tries.some((x) => x.ok) ? `None of the ${l.tries.length} designs tried so far holds the load. It keeps looking, and if none does it says what would help.` : runBox.late ? `This one is taking longer than most, but it’s still going.${l.left ? ` ${l.left}` : ''}` : l.left || l.usual ? l.left || `About ${seconds(l.usual)}.` : info_(l)}`;
  if (runBox.usual.textContent !== text) runBox.usual.textContent = text;
}

/** what a run in the queue waits for, and how long it takes once it's on */
function turn(l) {
  const kin = kinOf(l), t = l.usual || kin || (/([\d.]+) (s|min)/.exec(l.about || '') || []).slice(1, 3).reduce((a, x) => (a == null ? Number(x) : x === 'min' ? a * 60 : a), null), n = l.after?.more || 0, then = t ? `, then takes about ${t < 55 ? `${Math.max(5, Math.ceil(t / 5) * 5)} seconds` : t < 90 ? 'a minute' : `${Math.round(t / 60)} minutes`}` : '';
  return `${!l.after ? 'Starts in a moment' : n ? `Starts when ${l.after.say} and ${n === 1 ? 'one other' : `${count(n)} others`} finish` : `Starts when ${l.after.say} finishes`}${then}.`;
}
/** the usual time of the last few made here of the same name */
const kinOf = (l) => { const k = get().runs.filter((r) => r.id !== l.id && r.verb === l.verb && r.title === l.title && r.status === 'verified' && r.seconds).slice(0, 3).map((r) => r.seconds).sort((a, b) => a - b); return k.length ? k[k.length >> 1] : null; };

/** how long is left, in words, worked out again as it runs: from how long this kind takes, and more and more from how far this one has got. Nothing until there is something to go by */
function togo(l, t) {
  if (l.gone || l.status === 'queued' || t < 3) return '';
  const kind = l.usual || kinOf(l); runBox.kind = kind; // a made part goes by the last ones of its kind made here
  if (l.verb === 'make' && l.pct >= 62 && !l.half) l.half = t; // the search is over and the finer check starts: on parts timed here that is about half-way
  const f = l.plan ? along(l, performance.now()) : 0, byKind = kind ? kind - t : null, byRun = l.verb === 'make' ? (l.pct >= 90 ? 0.08 * t : l.half ? Math.max(2 * l.half - t, 0.15 * t) : null) : f > 0.08 ? (t * (1 - f)) / f : null, w = l.verb === 'make' ? 0.7 : f, best = byKind > 0 && byRun != null && !(l.pct >= 90) ? byKind * (1 - w) + byRun * w : byRun ?? (byKind > 0 ? byKind : null); if (best == null) return '';
  const end = runBox.end = runBox.end == null || l.pct >= 90 ? t + best : runBox.end + (t + best - runBox.end) * 0.04, s = end - t; // eased, so one slow step doesn't make it jump
  return s < 6 ? 'A few seconds to go.' : s < 57 ? `About ${Math.ceil(s / 5) * 5} seconds to go.` : s < 90 ? 'About a minute to go.' : `About ${Math.round(s / 60)} minutes to go.`;
}

/** how far along a run is, by where its steps usually fall in time: the last one of this kind says how long each took */
function along(l, now) {
  const cur = l.steps.at(-1), k = cur ? l.plan.findIndex((x) => x.name === cur.name) : 0, was = l.plan.slice(0, Math.max(0, k)).reduce((a, x) => a + x.share, 0), me = l.plan[Math.max(0, k)], dt = cur ? (now - cur.at) / 1000 : 0, u = Math.max(0.5, me.share * (l.usual || 30)), part = l.pct != null ? l.pct / 100 : 1 - Math.exp(-1.6 * dt / u);
  return k < 0 && cur ? 0 : Math.min(0.97, was + me.share * Math.min(0.95, part));
}

/** the one design that is called the best, wherever it is named: the last that passed the detailed check, else the lightest that passed the quick one and isn't lighter than one of its shape that the detailed check turned down. `down` are those, lightest first */
const bestOf = (tries) => { const sure = tries.filter((x) => x.ok && x.fine).at(-1), down = tries.filter((x) => x.fine && !x.ok).sort((a, b) => a.g - b.g); return { sure, down, best: sure || tries.filter((x) => x.ok && !down.some((y) => y.s === x.s && y.g >= x.g)).sort((a, b) => a.g - b.g)[0] }; };
const grams = mass;
/** the words under the design that is drawn while the search runs. The picture can be a little behind, so the best is always the chart's own */
function drawnSay(l) {
  const d = l.drawn, { best } = bestOf(l.tries), w = grams(d.g), me = l.tries.find((x) => Math.abs(x.g - d.g) < 0.005 * Math.max(1, d.g));
  if (best && grams(best.g) === w) return best.fine ? `This one, ${w}, passed the detailed check too.` : `The lightest that passed the quick check, ${w}. The detailed check can still turn it down.`;
  if (me?.fine && !me.ok) return `One of the designs tried, ${w}. The detailed check turned it down.`;
  if (best) return `One of the designs tried, ${w}. ${best.fine ? `The one that passed the detailed check weighs ${grams(best.g)}` : `The lightest that passed the quick check weighs ${grams(best.g)}`}.`;
  return d.ok ? `This one, ${w}, passed the quick check. The detailed check can still turn it down.` : `One of the shapes tried, ${w}. It doesn’t hold yet.`;
}

/** every design of a made part tried so far, against the line it has to reach */
function weights(tries) {
  const W = 420, H = 190, L = 44, B = 34, g = tries.map((x) => x.g), lo = Math.min(...g), hi = Math.max(...g), pad = (hi - lo || hi * 0.2) * 0.1, g0 = lo - pad, g1 = hi + pad, top = Math.max(1.5, Math.min(3, Math.max(...tries.map((x) => x.r)) * 1.1));
  const X = (v) => L + ((v - g0) / (g1 - g0)) * (W - L - 12), Y = (r) => H - B - (Math.min(r, top) / top) * (H - B - 12), T = (x, y, text, anchor = 'start') => svg('text', { x, y, 'text-anchor': anchor }, text), { sure, down, best } = bestOf(tries), n = new Set(tries.map((x) => x.s)).size, w = mass;
  return h('figure', {}, svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `${tries.length} designs tried` }, svg('path', { class: 'ax', d: `M${L} 4V${H - B}H${W - 4}` }), svg('path', { class: 'ax need', d: `M${L} ${Y(1)}H${W - 4}` }), T(L + 8, Y(1) - 8, 'what’s needed'),
    ...[...tries.filter((q) => q !== best), ...(best ? [best] : [])].map((q) => svg('circle', { cx: X(q.g), cy: Y(q.r), r: 3.6, class: q.ok ? 'ok' : 'no' })), best ? svg('circle', { cx: X(best.g), cy: Y(best.r), r: 7.5, class: 'best' }) : null,
    T(L, H - 8, `Weight, ${w(lo)} to ${w(hi)}`), svg('text', { x: 0, y: 0, transform: `translate(14 ${H - B}) rotate(-90)` }, 'Strength')),
  h('figcaption', { text: `${tries.length} designs tried in ${n} shape${n === 1 ? '' : 's'}. ${tries.some((x) => x.ok) ? 'Full dots passed the quick check' : 'None has passed the quick check yet'}${best && !sure ? `; the lightest still in the running is ${w(best.g)}` : ''}.${down.length ? ` The detailed check turned down ${down.length === 1 ? `the one of ${w(down[0].g)}` : `${down.length} of them, up to ${w(down.at(-1).g)}`}.` : ''}${sure ? ` The one in the ring, ${w(best.g)}, passed the detailed check too.` : ''}` }));
}

/** every size tried so far: a full dot is strong enough, an empty one isn't, the ring is the lightest that is */
/** the ends of an axis of sizes, in the unit the opening was typed in */
const span = (name, lo, hi) => { const q = { unit: 'mm', show_unit: (get().live || get().view)?.inputs?.find((i) => i.key === 'opening_mm')?.show_unit }; return `${name}, ${inWriting(q, lo)} to ${sized({ ...q, value: hi })}`; };
function plot(tries) {
  const ends = (k) => [Math.min(...tries.map((x) => x[k])), Math.max(...tries.map((x) => x[k]))], [a0, a1] = ends('a'), [t0, t1] = ends('t'), wideA = a1 - a0 > 1e-6, wideT = t1 - t0 > 1e-6; // a size that is fixed has no axis of its own
  const both = wideA && wideT, W = 420, H = both ? 190 : 84, L = both ? 44 : 10, B = 34, T = (x, y, text) => svg('text', { x, y }, text), best = tries.filter((x) => x.ok && x.g).sort((a, b) => a.g - b.g)[0];
  const on = (v, lo, hi, p0, p1) => p0 + ((v - lo) / (hi - lo || 1)) * (p1 - p0), X = (q) => (wideA ? on(q.a, a0, a1, L + 14, W - 24) : wideT ? on(q.t, t0, t1, L + 14, W - 24) : W / 2), Y = (q) => (both ? on(q.t, t0, t1, H - B - 12, 22) : (H - B) / 2);
  return h('figure', {}, svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `${tries.length} sizes tried` }, svg('path', { class: 'ax', d: both ? `M${L} 4V${H - B}H${W - 4}` : `M${L} ${H - B}H${W - 4}` }), ...tries.map((q) => svg('circle', { cx: X(q), cy: Y(q), r: 3.2, class: q.ok ? 'ok' : 'no' })), best ? svg('circle', { cx: X(best), cy: Y(best), r: 7.5, class: 'best' }) : null,
    wideA || wideT ? T(L, H - 8, wideA ? span('Frame width', a0, a1) : span('Plate', t0, t1)) : null, both ? svg('text', { x: 0, y: 0, transform: `translate(14 ${H - B}) rotate(-90)` }, span('Plate', t0, t1)) : null),
  h('figcaption', { text: `${tries.length} sizes tried. Full dots are strong enough${best ? `. The lightest of them is ${mass(best.g)} as a plain outline. Rounding, drilling and the last check come after this, so the finished frame weighs something else.` : '.'}` }));
}

const headline = (v) => {
  const n = (v.checks || []).filter((c) => !c.self || c.status !== 'pass').length, bad = (v.checks || []).filter((c) => c.status === 'fail').length, open = (v.checks || []).filter((c) => c.status === 'open').length;
  return { verified: (open ? `${n - open} of ${n} checks pass, ${open} not settled` : n === 1 ? 'The one check passes' : `All ${n} checks pass`) + (v.unchecked ? `, ${v.unchecked} not checked` : ''), failed: bad ? `${bad === 1 ? '1 check fails' : `${bad} checks fail`}${n > bad + open ? `, ${n - bad - open} pass${n - bad - open === 1 ? 'es' : ''}` : ''}${open ? `, ${open} not worked out yet` : ''}` : regroup(v.failure?.title || 'No shape passes'), refused: `It can’t be ${v.module === 'garment' ? 'made' : 'built'} as asked`, error: 'It didn’t finish', cancelled: 'Stopped', done: 'Finished' }[v.status] || v.status;
};

/** changes are waiting: what they are, and the one button that runs them */
function notYet(v, n) {
  delete panel.dataset.run; const rows = [...Object.entries(sentence.drafts).map(([k, x]) => { const i = sentence.by.get(k); return i && pair(i.label, i.type === 'choice' ? choiceLabel(i, i.value) : before(i, i.value, (v.inputs || []).find((q) => q.key === k)), i.type === 'choice' ? choiceLabel(i, x) : `${inWriting(i, x)}\u2009${unit(shownUnit(i))}${i.typed ? ` (${i.typed})` : ''}`); }),
    ...Object.entries(get().pins).map(([k, x]) => { const d = dimOf(v, k), o = get().held.find((q) => q.key === k), name = d?.label || o?.label || OPEN[k] || (/_fit$/.test(k) ? 'Fit' : k); const of = { unit: d?.unit || 'mm', show_unit: d?.show_unit || o?.show_unit || lengthIn(v) }; return pair(name, o || d ? inWriting(of, Number((o?.value ?? d.value).toPrecision(4))) : '', typeof x === 'string' ? (v.inputs.find((q) => q.key === k)?.choices?.find((c) => c.value === x)?.label || x) : x === null ? 'unlocked' : `${sized({ ...of, value: x })}, locked`); })], guesses = Object.keys(get().guess).filter((k) => k in sentence.drafts).map((k) => low(v.inputs.find((q) => q.key === k)?.label || ''));
  // sizes nobody touched that move with the change: the picture shows them, so the list does too
  if (sketched?.id === v.id) for (const d of sketched.dims) { const o = (v.dims || []).find((x) => x.id === d.id); if (o && typeof o.value === 'number' && typeof d.value === 'number' && !(d.input in sentence.drafts) && !Object.keys(get().pins).some((k) => isFor(d, k)) && inWriting(d, o.value) !== inWriting(d, d.value)) rows.push(pair(d.label, inWriting(d, o.value), sized(d))); }
  const no = Object.entries(sentence.wrong).map(([k, x]) => h('p', { class: 'flag bad', role: 'alert' }, regroup(x.msg), ' ', h('button', { type: 'button', class: 'link', onclick: () => sentence.focus(k), text: 'Fix it' })));
  panel.replaceChildren(h('h2', { class: 'verdict', text: n ? 'Not checked yet' : 'That can’t be used' }), ...no, n ? h('ul', { class: 'pairs' }, rows) : '', guesses.length ? h('p', { class: 'dim-text', text: `You gave no number for the ${guesses.join(' or the ')}, so this is a guess. Change it in the sentence.` }) : '', h('div', { class: 'acts go' }, h('button', { type: 'button', class: 'solid', disabled: no.length > 0, onclick: () => solve(), text: 'Solve' }), h('button', { type: 'button', class: 'line', onclick: discard, text: 'Put it back' })));
  if (get().note) panel.append(h('p', { class: 'flag', role: 'status', text: get().note })); first.replaceChildren(); last.replaceChildren(); about.replaceChildren();
}
const pair = (label, a, b) => h('li', { class: `${a || ''}${b}`.length > 24 ? 'long' : null }, h('span', { text: label }), h('s', { text: a || '' }), h('b', { text: b }));

/** a way to give the tightest check more room, staged for the person to look at before it's solved */
function roomier(v, c) {
  const i = ['n_frame', 'safety_margin', 'design_factor', 'yield_factor', 'safety_factor', 'strength_factor', 'required_margin', 'margin'].map((k) => v.inputs.find((x) => x.key === k)).find((x) => x && (c.inputs || []).includes(x.key)), d = v.dims?.find((x) => x.pin);
  if (i && i.value < i.max) return () => { const st = i.step || 0.1; sentence.draft(i.key, Math.min(i.max, Number((Math.ceil((i.value * 1.2) / st - 1e-9) * st).toPrecision(8)))); };
  return d ? () => pin(d.pin, larger(d.value, d)) : null;
}

let aboutOpen = null; // the run whose fold is open: a redraw doesn't close it
function finished(s) {
  const { view: v, prev, fixes, note } = s; delete panel.dataset.run; const broken = ['failed', 'refused', 'error'].includes(v.status);
  const kids = [h('h2', { class: `verdict ${v.status}` }, broken ? mark('fail') : v.status === 'verified' ? mark('pass') : null, headline(v))], top = tightest(v);
  const thin = v.status === 'verified' && top && !top.c.yes_no && top.c.kind !== 'match' && top.r < 1.1, easy = v.closest?.more, pinned = v.dims?.find((x) => x.pin && (top?.c.inputs || []).includes(x.pin) && !v.held?.length), more = easy?.run ? () => run(easy.set) : thin && (pinned ? () => pin(pinned.pin, larger(pinned.value, pinned)) : easy?.set ? () => { for (const [k, x] of Object.entries(easy.set)) { if (v.inputs.some((i) => i.key === k)) sentence.draft(k, x); else pin(k, Array.isArray(x) ? x[0] : x); } } : roomier(v, top.c));
  const sub = v.status === 'verified' || v.status === 'failed' ? summary(v) : v.status === 'refused' ? 'Nothing was made, so there’s nothing to check yet.' : v.status === 'done' ? 'This kind of part has no checks yet, so nothing here is checked.' : '', spot = top && v.status === 'verified' && nearest(v);
  if (sub) kids.push(top && v.status === 'verified' ? h('p', { class: 'sub' }, h('button', { type: 'button', class: 'tight', onclick: () => { const id = leading(v).id; set({ sel: id }); requestAnimationFrame(() => roll.querySelector(`[data-check="${CSS.escape(id)}"]`)?.scrollIntoView({ block: 'nearest' })); }, text: spot || sub })) : h('p', { class: 'sub', text: sub }));
  const kg = v.status === 'verified' && weighs(v), kg0 = kg && prev?.verb === v.verb && weighs(prev), gives = /([\d./ ]+ (?:mm|in)) under/.exec(kg?.sag || '')?.[1].trim(); if (kg) kids.push(h('p', { class: 'weighs' }, `${kg.say} `, h('b', { text: kg.text }), kg0 && kg0.text !== kg.text && kg0.say === kg.say ? `, was ${inUnit(kg0.text, kg.text)}` : '', gives ? `. Gives ${regroup(gives)} under the load.` : '.', kg.sag && !gives ? ` ${regroup(kg.sag)}` : ''));
  if (note) kids.push(h('p', { class: 'flag', role: 'status', text: note }));
  const acts = [], report = broken && v.files?.find((f) => /report\.html$/.test(f.path));
  if (report) acts.push(h('a', { class: 'line', href: api.file(v.id, report.path), target: '_blank', rel: 'noopener', text: 'Report' }));
  else if (v.files?.length) acts.push(h('button', { type: 'button', class: broken ? 'line' : 'solid', onclick: () => files.open(v, get().runs.find((r) => r.id === v.id)?.thumb, howto.of(v) ? (howto.a.files || []).length - (v.howto?.files || []).length : 0), text: v.files_say || 'Get the files' }));
  const fam = familyOf(s.runs, v.id), at = Math.max(fam.findIndex((r) => r.id === v.id), 0) || Math.max(0, fam.findIndex((r) => r.version === v.version));
  if (report) acts.push(h('button', { type: 'button', class: 'line', onclick: () => files.open(v, get().runs.find((r) => r.id === v.id)?.thumb, howto.of(v) ? (howto.a.files || []).length - (v.howto?.files || []).length : 0), text: 'Files' }));
  if (howto.of(v)) acts.push(howto.ask);
  if (fam.length > 1) acts.push(h('button', { type: 'button', class: `quiet vers-open${at < fam.length - 1 ? ' old' : ''}`, title: at < fam.length - 1 ? `Version ${fam.length} is the newest` : null, 'aria-haspopup': 'dialog', onclick: (e) => versions.open(e.currentTarget, fam, fam[at].id) }, `Version ${v.version || at + 1} of ${fam.length}`));
  const row = acts.length ? h('div', { class: 'acts' }, acts) : null; if (row && !broken) kids.push(row);
  if (howto.of(v)) kids.push(howto.el);
  panel.replaceChildren(...kids);
  const { must, open, rest } = brief(v), ways = [...(more ? [h('button', { type: 'button', class: 'link', onclick: more, text: easy?.run ? regroup(easy.text) : 'Give it more room' })] : []), ...[v.lighter, v.taller].filter(Boolean).map((q) => h('button', { type: 'button', class: 'link', onclick: () => run(q.set), text: regroup(q.text) })), ...(v.sims || []).filter((q) => q.look && q.state === 'done').slice(0, 1).map((q) => h('button', { type: 'button', class: 'link', onclick: () => stage.see(q), text: q.look.label }))];
  const ch = changes(s.from || prev, v), fix = ['failed', 'refused'].includes(v.status) ? fixList(v, fixes) : null; if (row && broken) row.classList.add('after'); first.replaceChildren(...[fix, broken ? row : null, fix ? null : ch].filter(Boolean)); last.replaceChildren(...[fix ? ch : null, ways.length ? h('p', { class: 'ways' }, ways) : null, must ? h('p', { class: 'caveat', text: must }) : null].filter(Boolean));

  const mats = new Map(); for (const p of v.parts || []) if (!p.context && p.shown !== 'context' && p.material?.label && p.material.id !== 'motor' && !/\bmotor\b/i.test(p.name)) mats.set(p.material.label, [...(mats.get(p.material.label) || []), low(partName(p.name))]);
  const busy = mats.size > 1 && [...mats.values()].some((n) => n.length > 2 || n.some((x) => /,/.test(x))), made = busy ? `Materials: ${[...mats.keys()].join(', ')}` : [...mats].map(([m, names]) => (mats.size === 1 ? `Made of ${m}` : `${names.slice(0, 3).join(' and ')} in ${m}`)).join(', ');
  const w = when(v.created), norm = (x) => String(x || '').toLowerCase().replace(/(\d),(?=\d{3})/g, '$1').replace(/[^a-z0-9.]+/g, ' ').trim(), own = v.request && !v.parent && norm(v.request) !== norm(plainSentence(v.verb, v.title, v.inputs)) ? v.request : null;
  const said = (t, l, key = regroup) => (l?.length ? [h('h3', { text: t }), h('ul', { class: 'notes' }, l.map((x) => h('li', { text: key(x) })))] : []), loud = (v.notes || []).filter((q) => q.id === 'unmeasured'), soft = (v.notes || []).filter((q) => q.id !== 'unmeasured');
  // one link for everything that is good to know and isn't a verdict
  about.replaceChildren(...loud.map((q) => h('details', { class: 'working', open: '' }, h('summary', { text: q.title }), h('ul', { class: 'notes' }, q.items.map((x) => h('li', { text: regroup(x) }))))), h('details', { class: 'working about-more', open: aboutOpen === v.id, ontoggle: (e) => { aboutOpen = e.currentTarget.open ? v.id : aboutOpen === v.id ? null : aboutOpen; } }, h('summary', { text: v.checks?.length ? open : 'About this part' }), ...[
    ...rest.map((x) => h('p', { class: 'lead', text: x })), ...(v.asides || []).map((x) => h('p', { text: regroup(x) })),
    v.context_note ? h('p', { text: regroup(v.context_note) }) : null, own ? h('p', {}, 'Your words: ', h('q', { text: regroup(own) })) : null, v.reader ? h('p', { text: v.reader }) : null, made ? h('p', { text: `${made.charAt(0).toUpperCase()}${made.slice(1)}.${!v.context_note && v.parts.some((p) => p.context) && v.module !== 'garment' ? ' The see-through parts only show where it fits.' : ''}` }) : null,
    ...soft.flatMap((q) => said(q.title, q.items)), ...said('What these checks don’t cover', v.uncovered || v.record?.limits, uncovered),
    h('p', { text: `${v.origin === 'agent' ? 'Started by an AI agent' : 'Designed'} ${w.day === 'Today' ? 'today' : w.day === 'Yesterday' ? 'yesterday' : `on ${w.day}`} at ${w.time}${v.seconds >= 1 ? `, in ${seconds(v.seconds)}` : ''}.` })].filter(Boolean)), h('p', { class: 'made', text: regroup(v.note || '') }));
}

/** a weight said in the unit of the one beside it: "7.71 oz" beside "1.09 lb" is 0.482 lb */
const inUnit = (a, b) => { const G = { g: 1, kg: 1000, oz: 28.349523125, lb: 453.59237 }, [x, y] = [a, b].map((t) => /^([\d.,]+)\s*(\w+)$/.exec(t)); return x && y && x[2] !== y[2] && G[x[2]] && G[y[2]] ? withUnit(Number((Number(x[1].replace(/,/g, '')) * G[x[2]] / G[y[2]]).toPrecision(3)), y[2]) : a; };
/** what the finished part weighs, in the words the generator gave it */
const weighs = (v) => v.weighs;

/** only what differs, older on the left */
function compared(c) {
  delete panel.dataset.run; const B = (k, t) => h('button', { type: 'button', 'aria-pressed': String(c.how === k), onclick: () => how(k), text: t });
  panel.replaceChildren(h('h2', { class: 'verdict', text: 'Two versions' }), h('ul', { class: 'sub two' }, c.names.map((n, k) => h('li', {}, h('b', { text: n }), ` ${c.says[k]}`))), h('div', { class: 'acts' }, h('div', { class: 'picker' }, B('over', 'One over the other'), B('side', 'Side by side')), h('button', { type: 'button', class: 'line', onclick: uncompare, text: 'Done' })));
  const d = differences(c.a, c.b), was = new Map((c.a.checks || []).map((x) => [x.name, x])), ck = (c.b.checks || []).map((x) => [regroup(x.name), was.get(x.name), x]).filter(([, o, x]) => o && figure(o) !== figure(x));
  const sec = (t, rows) => (rows.length ? h('section', { class: 'changes' }, h('h3', { text: t }), h('ul', { class: 'pairs' }, rows)) : null);
  first.replaceChildren(...[sec('Asked for', d.inputs), sec('What that changed', d.sizes), sec('Against what’s needed', ck.map(([n, o, x]) => pair(n, ...[o, x].map((q) => figure(q).replace(/× the rule$/, '×'))))), d.inputs.length + d.sizes.length + ck.length ? null : h('p', { class: 'dim-text', text: 'Nothing differs between these two.' })].filter(Boolean)); last.replaceChildren(); about.replaceChildren();
}
function differences(a, b) {
  const inputs = [], sizes = [], seen = new Set(), g = a.module === 'garment';
  for (const i of b.inputs || []) { const o = (a.inputs || []).find((x) => x.key === i.key); if (o && o.value !== i.value) { seen.add(i.label); inputs.push(pair(i.label, i.type === 'choice' ? choiceLabel(i, o.value) : before(i, o.value, o), i.type === 'choice' ? choiceLabel(i, i.value) : sized(i))); } }
  const near = (x, y) => num(x) === num(y);
  for (const d of b.dims || []) { const o = (a.dims || []).find((x) => x.id === d.id); if (o && !d.input && !near(o.value, d.value) && !seen.has(d.label)) { seen.add(d.label); sizes.push(pair(d.label, (d.show_unit === 'in' ? inWriting(d, o.value) : num(shown(d, o.value))), sized(d))); } }
  for (const r of b.results || []) { const o = (a.results || []).find((x) => x.label === r.label), G = { g: 1, kg: 1000 }; if (G[r.unit] && G[o?.unit] && typeof r.value === 'number' && typeof o.value === 'number') { const [x, y] = [o.value * G[o.unit], r.value * G[r.unit]]; if (mass(x) !== mass(y)) sizes.push(pair(r.label, ...masses(x, y))); continue; } if (o && !near(o.value, r.value) && !seen.has(r.label)) sizes.push(pair(r.label, r.show_unit ? inWriting(r, o.value) : num(o.value), sized(r))); }
  return { inputs, sizes, g };
}

function fixList(v, f) {
  const box = h('section', { class: 'fixes', 'aria-label': 'Ways to fix it' }); const name = (k) => v.inputs.find((i) => i.key === k);
  if (!f) { box.append(h('p', { class: 'dim-text', text: 'Change a value in the sentence and it will be worked out again.' })); return box; }
  const searching = f.state !== 'done', sure = (f.fixes || []).every((x) => x.result === 'verified');
  box.append(h('h3', { text: f.fixes?.length && f.title ? f.title : f.fixes?.length ? (sure ? (f.fixes.length === 1 ? 'One change that fixes it' : 'Any one of these fixes it') : f.fixes.length === 1 ? 'This should fix it' : 'Any one of these should fix it') : searching ? 'Looking for a change that fixes it' : /no search/.test(f.note || '') ? 'Change a value and try again' : 'No single change was found that fixes it' }));
  const tried = (x) => (x.says ? regroup(x.says) : x.result === 'verified' ? 'Every check passes' : 'It can be built. Its checks run when you choose it.'), mixed = new Set((f.fixes || []).map(tried)).size > 1;
  if (f.fixes?.length && !mixed) box.append(h('p', { class: 'dim-text', text: f.fixes[0].result === 'verified' ? (f.fixes.length === 1 ? 'It was run in full, and every check passes.' : 'Each was run in full, and every check passes.') : 'It can be built this way. Its checks run when you choose it.' }));
  if (f.fixes?.length) { const li = f.fixes.map((x) => h('li', {}, h('button', { type: 'button', class: 'fix', onclick: () => run(x.set) }, h('span', { class: 'fix-say', text: (x.text && regroup(x.text).replace(/\bPHLASMA\b/g, 'Phlasma')) || Object.entries(x.set).map(([k, n]) => `Change ${name(k)?.label.toLowerCase() || k} to ${num(n)} ${unit(name(k)?.unit)}`).join(' and ') }), mixed ? h('span', { class: 'fix-how', text: tried(x) }) : null, h('span', { class: 'fix-go', text: 'Fix it' })))); box.append(h('ul', {}, li.slice(0, 3))); if (li.length > 3) box.append(h('details', { class: 'working' }, h('summary', { text: li.length === 4 ? 'One other way' : `${li.length - 3} other ways` }), h('ul', {}, li.slice(3)))); }
  if (searching) box.append(h('p', { class: 'dim-text looking', text: 'Trying one change at a time…' })); else if (!f.fixes?.length) box.append(h('p', { class: 'dim-text', text: /no search/.test(f.note || '') ? 'The ones marked in the sentence move this check.' : 'Try changing two values at once, or ask for less.' }));
  if (f.note && !/no search/.test(f.note)) box.append(h('p', { class: 'dim-text', text: regroup(f.note) }));
  return box;
}

let changesOpen = false;
function changes(prev, v) {
  if (!prev || prev.verb !== v.verb) return null;
  const d = differences(prev, v), rows = [...d.inputs, ...d.sizes]; if (!rows.length) return null;
  const fam = familyOf(get().runs, v.id), at_ = fam.findIndex((r) => r.id === prev.id), told_ = v.changed?.from === prev.id ? regroup(v.changed.sentence).split(/(?<=\.) /)[0] : ''; // the rest says again what the line about the limit says
  // the new values stand in the sentence, on the part and beside each check with the old ones, so the whole list is one line until it's asked for
  const d_ = h('details', { class: 'working changed', open: changesOpen, ontoggle: () => { changesOpen = d_.open; } }, h('summary', { text: v.parent === prev.id || at_ < 0 ? 'What changed' : `Compared with version ${at_ + 1}` }), h('ul', { class: 'pairs' }, rows), told_ ? h('p', { class: 'dim-text', text: told_ }) : null);
  return d_;
}

// ---- begin
(async () => {
  try { const [catalog, runs] = await Promise.all([api.catalog(), api.runs()]); set({ catalog, runs }); home.runs = runs; home.catalog(catalog); } catch (e) { home.err.textContent = e.message; }
  api.app?.().then((a) => home.lacks(a.unavailable)).catch(() => {});
  await document.fonts.ready; route();
})();
