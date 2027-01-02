// The object: the 3D part with its dimensions, and the simulations that were run on it, one at a time.
import { api } from './api.js';
import { chart, pattern } from './charts.js';
import { calm, h } from './dom.js';
import { inches, num, plural, regroup, scaleOf, shown, shownUnit, inWriting, lengthIn, sized, own as withUnit } from './format.js';
import { outline } from './outline.js';
import { partName, ratio } from './plain.js';
import { Dims, crosses, cuts, isFor } from './view3d/dims.js';
import { BufferAttribute } from '/vendor/three.module.js';
import { strainSurface, surface } from './view3d/studio.js';
import { snap } from './thumbs.js';
import { Viewer, viewFor, webglWorks } from './view3d/viewer.js';

const NAMES = { part: 'Part', stress: 'Stress', motion: 'Motion', chart: 'Charts', drape: 'Drape', pattern: 'Pattern' };
const fullPaths = (view) => (view.parts || []).map((p) => ({ ...p, glb: api.file(view.id, p.glb), material: p.material?.normal_map ? { ...p.material, normal_map: api.file(view.id, p.material.normal_map) } : p.material }));

/** how many pieces are cut, which is more than are drawn when one is cut twice */
/** the check each stress picture is about.  */
const ABOUT = { 'frame-stress': /^Inside corners/, 'cap-stress': /^End caps hold/, 'shaft-stress': /^Shaft is strong/, 'base-stress': /^Base plate stays flat/, 'tube-stress': /^Wall holds where|flange.*wall|wall.*flange/i, stress: /^Holds the load/ };
/** where the stress is highest in each picture, and why there: said before any number */
const WHERE = {
  'frame-stress': ['The inside corner', 'Squeezing tries to bend the frame open, and that crowds into the corner.'], 'cap-stress': ['The middle of the cap', 'The pressure bends the cap outwards, most of all at its middle.'],
  'tube-stress': ['The wall beside the flange', 'The bolts pull the flange out as the pressure pushes on the caps, and that bends the wall.'], 'shaft-stress': ['The shaft', 'The load bends it while it turns.'],
  'base-stress': ['The base plate', 'It rests on two edges and sags between them under everything it carries.'], stress: ['The hardest-worked spot', 'This is where the load works the part hardest.'],
};
/** the views that show the same thing from a side of one's own choosing */
const SOLID = ['part', 'motion', 'stress'];
/** how much of a limit is used, without rounding a pass up to the limit or a failure down to it */
const share = (r) => { const p = 100 / r; return p >= 200 ? `${num(p / 100)} times` : `${r >= 1 ? Math.min(Math.round(p), r > 1 ? 99 : 100) : Math.max(101, Math.round(p))}% of`; };
/** a picture about how far something sags rather than how hard it is worked: the colours are the sag itself, in mm */
const sags = (s) => s.disp_limit_mm != null;
const bending = (s) => (sags(s) ? { ...s, sag: true, max_mpa: s.max_disp_mm, peak_mpa: null, yield_mpa: null, governs: null } : s);
const toCut = (p) => p.pieces.reduce((n, q) => n + (q.count || 1), 0);
export class Stage {
  /** onPick(dim, label): a size on the part was clicked. onFrame: the picture moved */
  constructor({ onPick, onFrame }) {
    this.onFrame = onFrame;
    this.canvas = h('canvas', { tabindex: 0, role: 'img', 'aria-label': 'The part' });
    this.shade = h('div', { class: 'shade', hidden: true }); // black behind the words at the top left, so nothing bright is ever read through
    this.over = h('div', { class: 'over' });
    this.tags = h('div', { class: 'tags' });
    this.figure = h('div', { class: 'figure', hidden: true });
    this.tabs = h('div', { class: 'tabs', role: 'group', 'aria-label': 'What to look at' });
    this.ctl = h('div', { class: 'ctl' });
    this.say = h('div', { class: 'caption' });
    this.beside = h('section', { class: 'beside', hidden: true, 'aria-label': 'The hand calculation' }); // longer words about a picture stand in the right-hand column (main.js puts it there), never over the part
    this.back = h('button', { type: 'button', class: 'quiet', hidden: true, onclick: () => this.v.home(), text: 'Reset the view' });
    this.cut = h('button', { type: 'button', class: 'switch', hidden: true, role: 'switch', 'aria-checked': 'false', onclick: () => this.slice() });
    this.old = h('button', { type: 'button', class: 'quiet', hidden: true, 'aria-pressed': 'false', onclick: () => this.toggleOld() });
    this.msg = h('div', { class: 'stage-msg', hidden: true }); this.first = h('div', { class: 'first', hidden: true });
    this.el = h('section', { class: 'stage', 'aria-label': 'The part' }, h('div', { class: 'stage-main' }, h('div', { class: 'canvas-box' }, this.canvas, this.first, this.shade, this.over, this.tags), this.figure, this.say, this.msg, h('div', { class: 'stage-top' }, this.back, this.old, this.cut)), h('div', { class: 'stage-foot' }, this.ctl, this.tabs));
    this.main = this.el.firstChild; this.gl = webglWorks(); this.pins = {}; this.held = new Set();
    if (this.gl) {
      this.dims = new Dims(this.over, { onPick, fmt: (d) => ({ value: d.show_unit === 'in' ? inWriting(d, d.value) : shown(d, d.value), unit: shownUnit(d) }) }); this.dims.floor = 22;
      this.v = new Viewer(this.canvas, { onFrame: () => { this.dims.place(this.v, this.keep()); this.placeTags(); this.back.hidden = !this.v.moved || this.figure.hidden === false || this.mode === 'trial'; this.onFrame?.(); }, onRest: () => { if (this.mode === 'stress') this.v.spotPeak(); if (this.v.moved && this.mode === 'part' && (this.view || this.cmp) && !this.figure.hidden === false) this.frame(true, true); }, onFit: () => { if (this.mode === 'trial') this.v.fit([], viewFor(this.kind, this.v.ext), false); else if (this.view || this.cmp) this.frame(false); } });
      this.canvas.addEventListener('pointermove', (e) => this.probe(e)); this.canvas.addEventListener('pointerleave', (e) => { if (!this.over.contains(e.relatedTarget)) this.over.classList.remove('all'); if (this.read) this.read.hidden = true; });
    } else this.canvas.hidden = true;
    new ResizeObserver(() => { this.cover(); if (this.fig) this.drawFigure(); }).observe(this.main);
    let tall = 0; new ResizeObserver(() => { const H = this.figure.clientHeight; if (this.fig && H && Math.abs(H - tall) > 1) { tall = H; this.drawFigure(); } }).observe(this.figure); // a chart under words is as tall as they leave it
    document.addEventListener('visibilitychange', () => { if (document.hidden) this.pause(); });
  }

  /** the whole window is the picture's, with the words over it: cover says how much of each side they take */
  cover(side = this.side) {
    this.side = side; if (!side) return; const V = this.v, full = !!V?.cover && innerWidth > 900 && this.el.isConnected; this.el.classList.toggle('full', full); if (!V?.cover) return;
    const m = this.main.getBoundingClientRect(), to = full ? { left: 0, top: Math.round(m.top), right: Math.round(innerWidth - side.getBoundingClientRect().left), bottom: Math.round(innerHeight - m.bottom) } : { left: 0, top: 0, right: 0, bottom: 0 }, sig = JSON.stringify([full, to, innerWidth, innerHeight]);
    if (sig === this.coverSig) return; this.coverSig = sig; V.cover(to); V.resize(); if ((this.view || this.cmp) && V.size && !V.orbit.moved && V.w && this.mode !== 'trial' && this.canvas.style.visibility !== 'hidden') this.frame(false); V.draw();
  }
  /** the label of one size on the part, to open its box where it stands */
  labelOf(id) { const el = id && this.over.querySelector(`[data-dim="${CSS.escape(id)}"]`); return el && el.style.visibility !== 'hidden' && el.offsetWidth ? el : null; }

  /** the part's outline box on the page */
  partBox() { if (!this.gl || !this.v.size) return null; const r = this.canvas.getBoundingClientRect(), q = this.v.screenBox(); return [q[0] + r.left, q[1] + r.top, q[2] + r.left, q[3] + r.top]; }

  /** the outline of a request gives way to the part itself */
  fade() { const f = this.first; if (f.hidden || f.classList.contains('going')) return; f.classList.add('going'); setTimeout(() => { if (f.classList.contains('going')) { f.hidden = true; f.classList.remove('going'); } }, 480); }
  blank() { this.fade(); this.labels = []; this.notches = null; this.tags.replaceChildren(); this.ctl.replaceChildren(); this.say.replaceChildren(); this.beside.hidden = true; this.beside.replaceChildren(); this.fig = null; this.figure.hidden = true; this.read = null; this.el.classList.remove('has-say'); }
  clear() { this.pause(); this.view = this.cmp = null; this.tab = null; this.blank(); this.first.hidden = true; this.tabs.replaceChildren(); this.list = []; this.back.hidden = this.old.hidden = this.cut.hidden = true; if (this.gl) { this.v.seq++; this.v.clear(); this.v.clearGhost(); this.dims.set([]); this.v.draw(); } this.canvas.style.visibility = 'hidden'; }
  message(...all) { const kids = all.filter(Boolean); this.msg.hidden = !kids.length; this.msg.replaceChildren(...kids); this.el.classList.toggle('lead', !!this.fig && !!kids.length); if (this.fig) this.drawFigure(); }
  /** the words at the top left of a view: one heading, at most one line, the rest folded away */
  caption(title, line, ...more) { this.say.replaceChildren(...[title ? h('h2', { text: title }) : null, line ? h('p', { text: line }) : null, ...more].filter(Boolean)); this.el.classList.toggle('has-say', !!(title || line));
    if (this.mode === 'part' && this.under_ != null && (this.view || this.cmp) && this.v?.w && !this.v.orbit.moved && (this.say.offsetHeight > this.under_ + 4) && (title || line)) this.frame(true); } // words that come after the part was framed: it makes room, so that no line runs through them
  url = (p) => api.file(this.view.id, p);

  /** before: the version the list of changes compares with, when that isn't prev */
  async show(view, prev, before = prev) {
    const same = this.view?.verb === view.verb && this.view?.parts?.length && !this.cmp;
    this.typed_ = null; this.pause(); this.cmp = null; this.fig = null; this.view = view; this.prev = prev; this.before_ = before; this.message(); this.sketching = false; this.oldOn = false; this.old_ = false;
    if (!view.parts?.length && !view.sims?.length) { this.clear(); this.view = view; return; }
    const sims = view.sims || [], list = [], of = (k) => sims.filter((s) => s.kind === k), cloth = view.module === 'garment';
    if (view.parts?.length) list.push({ id: 'part', label: cloth ? 'Garment' : 'Part' });
    for (const k of ['stress', 'motion', 'drape', 'chart']) { const l = of(k); if (l.length) list.push({ id: k, label: k === 'stress' && l.every(sags) ? 'Bending' : NAMES[k], sims: l }); else if (k === 'motion' && view.joints?.length) list.push({ id: k, label: NAMES[k] }); }
    if (view.pattern?.pieces?.length) list.push({ id: 'pattern', label: 'Pattern' });
    this.list = list;
    const first = view.parts?.length ? 'part' : of('drape').length ? 'drape' : list[0]?.id;
    if (!same || this.sliced === undefined) this.sliced = !!view.section?.on;
    await this.pick(same && list.some((t) => t.id === this.tab) ? this.tab : first, view.failure?.chart || null, !!same);
    if (this.gl && view.created && Date.now() / 1000 - view.created - (view.seconds || 0) < 90) setTimeout(() => { if (this.view === view && this.tab === 'part' && !this.v.moved && !this.v.orbit.busy && !this.sketching) snap(view.id, () => this.v.toBlob({ w: 480, h: 360, pad: 0.08 })); }, 1800);
  }

  renderTabs() {
    this.tabs.replaceChildren(...(this.list.length > 1 ? this.list.map((t) => { const wait = t.sims?.every((s) => s.state === 'running'); return h('button', { type: 'button', 'aria-pressed': String(t.id === this.tab), onclick: () => this.pick(t.id), text: t.label, class: wait ? 'waiting' : null, title: wait ? 'Still being worked out' : null }); }) : []));
  }
  /** the stress picture about the check that is closest to its limit, which is the one to open on */
  tightest(sims) { const r = (s) => Math.min(Infinity, ...(this.view.checks || []).filter((q) => ABOUT[s.id.replace(/\d+$/, '')]?.test(q.name)).map((q) => ratio(q) ?? Infinity)); return [...sims].sort((a, b) => (r(a) === r(b) ? 0 : r(a) - r(b)))[0]; }
  /** the choice between several of the same kind */
  picker(t) { return t.sims?.length > 1 ? h('div', { class: 'picker', role: 'group', 'aria-label': t.label }, t.sims.map((s) => h('button', { type: 'button', 'aria-pressed': String(s.id === this.item), onclick: () => this.pick(t.id, s.id), text: s.short || s.title.split(/[:,]/)[0] }))) : null; }
  /** a simulation landed after the verdict */
  arrived(sim) {
    this.view.sims = (this.view.sims || []).map((s) => (s.id === sim.id ? sim : s));
    const t = this.list?.find((x) => x.sims?.some((s) => s.id === sim.id)); if (!t) return;
    t.sims = t.sims.map((s) => (s.id === sim.id ? sim : s)); this.renderTabs(); if (this.tab === t.id && this.item === sim.id) { this.message(); this.pick(t.id, sim.id); }
  }

  async pick(id, item = null, keep = false) {
    const t = this.list.find((x) => x.id === id), view = this.view;
    if (!t || this.sketching) return;
    const was = this.tab, sim = t.sims?.find((s) => s.id === (item || this.item)) || (id === 'stress' ? this.tightest(t.sims) : t.sims?.[0]), o = this.gl && this.v.orbit, turned = !!was && !!o && o.moved && SOLID.includes(was) && SOLID.includes(id) ? { az: o.az, elev: o.elev } : null; // the side a person turned it to is kept from one picture of it to the next
    this.pause(); this.message(); this.tab = this.mode = id; this.el.dataset.tab = id; this.item = sim?.id; this.blank(); this.renderTabs(); this.old.hidden = true; this.cut.hidden = true;
    if (id === 'pattern' && this.gl) return this.cloth(view);
    if (id === 'chart' || id === 'pattern') {
      this.fig = sim || 'pattern'; this.canvas.style.visibility = 'hidden'; this.dims?.hide(true); this.back.hidden = true; this.figure.hidden = false; this.ctl.replaceChildren(...[this.picker(t)].filter(Boolean)); this.drawFigure(); this.onFrame?.(); return;
    }
    if (!this.gl) { this.message(h('p', { class: 'msg-main', text: 'This browser can’t show 3D.' }), h('p', { text: 'The checks, charts and files are all still here. Turning on graphics acceleration in the browser’s settings usually brings the picture back.' })); return; }
    if (sim?.state === 'running' || sim?.state === 'failed') {
      this.canvas.style.visibility = 'hidden'; this.dims.hide(true); this.shown = null; const on = sim.state === 'running'; this.ctl.replaceChildren(...[this.picker(t)].filter(Boolean));
      this.message(h('p', { class: 'msg-main', text: on ? 'Working out where the stress goes' : 'This simulation didn’t finish' }), h('p', { class: 'msg-why', text: on ? 'The checks are already done. This is a second, slower look at the same part, and it appears here when it’s ready.' : sim.note || 'The checks don’t depend on it.' }), on ? h('div', { class: 'run-bar', 'aria-hidden': 'true' }) : null); this.onFrame?.(); return;
    }
    this.canvas.style.visibility = '';
    if (id === 'stress') return this.stress(bending(sim), t, turned);
    if (id === 'drape') return this.drape(sim);
    const solid = was === 'part' || was === 'motion';
    if (!solid || !keep || this.shown !== view.id) {
      const slow = setTimeout(() => { if (this.view === view && this.tab === id) this.message(h('p', { class: 'msg-why', text: 'Opening the part' }), h('div', { class: 'run-bar', 'aria-hidden': 'true' })); }, 700), ok = await this.v.showParts(this.solid(view), view.joints, this.url); clearTimeout(slow);
      if (this.view === view && this.tab === id) this.message();
      if (ok === false || this.view !== view || this.tab !== id) return;
      this.shown = view.id;
    }
    this.v.setting(this.wall(view)); this.glass(); this.setDims(view, this.prev); this.canvas.setAttribute('aria-label', `${view.title}: ${view.parts.filter((p) => !p.context).map((p) => `${partName(p.name)} in ${p.material.label}`).join(', ')}. Arrow keys turn it, plus and minus zoom.`);
    const motion = id === 'motion'; this.dims.hide(motion);
    if (motion) this.motion(view); else if (view.joints?.length) { for (const j of view.joints) this.v.setJoint(j.id, j.value); this.v.measure(); } // measured again where it now stands: framed as Motion left it, a handle would be cut off
    if (turned && !solid) { this.v.orbit.zoom_ = 1; this.v.orbit.slid = [0, 0]; } const same = solid && (keep || was !== id); this.frame(same, !!turned);
    this.v.draw();
    this.cut.hidden = !view.section; if (view.section) { this.cut.textContent = view.section.label; this.cut.setAttribute('aria-checked', String(!!this.sliced)); }
    if (!motion) {
      if (this.v.spread) this.caption('', 'Shown side by side, not put together.');
      this.old.hidden = !(this.before_?.parts?.length && this.before_.verb === view.verb); this.old.textContent = 'Show the old shape'; this.old.setAttribute('aria-pressed', 'false');
    }
  }

  /** a bracket on its own says little about its job: the wall it is screwed to, and the screws, from the sizes the run already has. Nothing here is checked, so it is only hinted at */
  wall(view) {
    const p = view.verb === 'make' && view.parts?.length === 1 && view.parts[0]; if (!p?.bbox) return null; const load = this.push(view), at = view.sims?.flatMap((s) => s.fixed || []).filter((l) => l.label === 'screwed down').map((l) => l.at); if (!at?.length || !at.every((q) => Math.abs(q[0] - p.bbox[0][0]) < 0.05)) return load && { part: p.id, bbox: p.bbox, screws: [], load };
    const of = (k) => view.inputs?.find((i) => i.key === k)?.value, d = Number(/M(\d+(?:\.\d+)?)/.exec(view.dims?.find((x) => x.id === 'mount_d')?.text || '')?.[1]), t = view.dims?.find((x) => x.id === 'held_t_fixed')?.value;
    return { part: p.id, bbox: p.bbox, screws: d && t && of('i0_hole') === 'clearance' && of('i0_head') === 'flat' ? at.map((q) => ({ at: q, d, t })) : [], load };
  }
  /** the load a bracket is made for, and the place on its face where it lands */
  push(view) { const d = view.verb === 'make' && view.dims?.find((x) => /_reach$/.test(x.id)), l = d && view.sims?.flatMap((s) => s.loads || []).find((q) => q.vec?.some(Boolean)), vec = l?.vec || (d && [0, 0, -1]); return d ? (d.hangs && vec[2] < 0 ? { vec, at: d.b, hangs: true } : { vec, at: this.v.touch(d.b, vec) }) : null; } // what hangs under a bench pulls from below: its arrow starts at the part
  /** a load at the very end of what carries it: one line says both */
  one(dims) {
    const r = dims.find((d) => /_reach$/.test(d.id)), s = r && dims.find((d) => /^size_/.test(d.id) && Math.abs(d.value - r.value) < 0.01 && d.a && r.a && [0, 1, 2].every((k) => Math.abs(Math.abs(d.b[k] - d.a[k]) - Math.abs(r.b[k] - r.a[k])) < 0.5)); if (!s) return dims;
    return dims.filter((d) => d !== s).map((d) => (d === r ? { ...(r.keep ? { ...r, id: s.id, input: s.input, pin: s.pin, held: s.held } : s), label: `${s.label} and load` } : d));
  }
  /** how far out the load is: from the wall to its arrow, level with the arrow's middle */
  reach(view, dims) {
    const l = this.push(view); if (!l || l.hangs || Math.abs(l.vec[2]) < 0.9 * Math.hypot(...l.vec)) return dims; const s = -Math.sign(l.vec[2]), S = this.v.size;
    return dims.map((d) => { if (/_reach$/.test(d.id)) return { ...d, label: d.label.replace(/^From/, 'Load, from'), a: [d.a[0], l.at[1], l.at[2]], b: l.at, off: [0, 0, s * S * 0.1], keep: true };
      // the whole depth runs beside it, level with it and clear over the arrow, so the two never cross
      return Math.abs(d.b[0] - d.a[0]) > 1 && Math.abs(d.b[1] - d.a[1]) < 1e-6 && Math.abs(d.b[2] - d.a[2]) < 1e-6 && s * d.off[2] > 0 && d.b[0] >= l.at[0] && /^size_/.test(d.id) ? { ...d, a: [d.a[0], l.at[1], l.at[2]], b: [d.b[0], l.at[1], l.at[2]], off: [0, 0, s * S * 0.215], keep: true } : d; });
  }
  /** a view whose controls stand in the left-hand column beside the part (app.css), so only the tabs are below it */
  column() { return innerWidth > 900 && ['stress', 'drape'].includes(this.tab) && this.ctl.childNodes.length > 0; }

  // ---- sizes on the part
  /** the switches at the top right, which sizes stay clear of */
  keep() { const o = this.canvas.getBoundingClientRect(); const arrow = this.mode === 'part' && this.v.pushed(); return [...[this.back, this.old, this.cut, ...this.say.children, ...(this.column() ? [this.ctl] : [])].filter((b) => !b.hidden).map((b) => b.getBoundingClientRect()).map((r) => [r.left - o.left - 8, r.top - o.top - 4, r.right - o.left + 8, r.bottom - o.top + 4]), ...(arrow ? [arrow] : [])]; }
  /** held sizes marked; sizes only the solver can settle are left off a part that isn't solved */
  local(view, dims, settled = true) {
    const held = (d) => !!d.pin && !!(this.pins[d.pin] || (this.held.has(d.pin) && this.pins[d.pin] !== null));
    return (dims || []).filter((d) => settled || d.input || held(d)).map((d) => ({ ...d, held: held(d) }));
  }
  /** the parts as they are drawn: with the front half cut away when that is asked for */
  solid(view) { return this.sliced && view.section ? view.parts.map((p) => (p.section_glb ? { ...p, glb: p.section_glb, context: false } : p)) : view.parts; }
  async slice() { this.sliced = !this.sliced; const view = this.view; this.cut.setAttribute('aria-checked', String(this.sliced)); await this.v.showParts(this.solid(view), view.joints, this.url); if (this.view === view) { this.v.setting(this.wall(view)); this.v.draw(); } }
  setDims(view, prev) {
    if (this.edit_) prev = null;
    const list = this.v.spread ? sideDims(view, this.v) : this.one(this.reach(view, this.local(view, view.dims))), before = new Map((prev?.verb === view.verb && !this.v.spread ? this.local(prev, prev.dims) : []).map((d) => [d.id, d.value]));
    this.dims.set(list, before); this.over.classList.toggle('few', view.verb === 'stage' && !this.v.spread); this.dims.light(this.lit || new Set()); this.typed();
  }
  hold(keys, pins) { const sig = JSON.stringify([[...keys], pins]); this.held = keys; this.pins = pins; if (sig === this.holdSig) return; this.holdSig = sig; if (this.gl && this.tab === 'part' && this.view?.dims && !this.sketching && this.shown === this.view.id && !this.cmp) { this.setDims(this.view, this.prev); this.v.draw(); } }

  /** a small window opened over the picture (its box on the page; null when it has gone): the part moves and shrinks as much as it must to stay clear of it, and comes back into its room if any of it was cut off */
  makeRoom(q, must = false) {
    const P = this.partBox(); if (!this.gl || this.mode !== 'part' || !P || this.v.orbit.zoom_ < 0.99) return; const c = this.canvas.getBoundingClientRect(), A = this.v.area, was = this.room; this.room = null;
    if (q && (must || Math.min(q[2], P[2]) - Math.max(q[0], P[0]) > 2 && Math.min(q[3], P[3]) - Math.max(q[1], P[1]) > 2)) { const l = q[2] - c.left - A.x0, r = A.x1 - (q[0] - c.left), W = A.x1 - A.x0; if (Math.min(l, r) < Math.max(W * 0.5, W - (P[2] - P[0]) - 180)) this.room = l < r ? { l: l + 14 } : { r: r + 14 }; } else if (q && was) this.room = was;
    const out = P[0] - c.left < A.x0 - 2 || P[1] - c.top < A.y0 - 2 || P[2] - c.left > A.x1 + 2 || P[3] - c.top > A.y1 + 2; if (out || JSON.stringify(was || null) !== JSON.stringify(this.room)) this.frame(true, this.v.orbit.moved);
  }
  /** the whole part in its room, labels and all. keep: from the side it's looked at now, as close as it is now */
  frame(glide, keep = false) {
    if (this.mode === 'pattern') { this.v.pad = { l: 40, r: 40, t: 40, b: 34 }; this.v.fit((this.pieces || []).map((o) => o.at), { az: -Math.PI / 2, elev: 1.5 }, glide); return; }
    if (!this.v.w) { this.v.framed = true; this.v.resize(); return; }
    const w = this.main.clientWidth, H = this.main.clientHeight, wide = w > 860, say = this.el.classList.contains('has-say') && this.say.offsetHeight; this.under_ = say || 0; this.dims.top = say && this.mode === 'part' ? say + 8 : 0;
    this.v.pad = this.mode === 'stress' || this.mode === 'motion' ? { l: say && wide ? Math.min(w * 0.42, this.say.offsetLeft + this.say.offsetWidth + 22) : 60, r: this.mode === 'stress' ? 84 : 60, t: say && !wide ? say + 20 : 26, b: this.mode === 'stress' ? 40 : 30 } : { l: 56, r: 56, t: say ? say + 18 : 18, b: 26 };
    if (w < 700) Object.assign(this.v.pad, { l: 24, r: 24 }); if (H < 420) this.v.pad.b = 20;
    if (this.mode === 'part' && this.room) for (const k of ['l', 'r']) this.v.pad[k] = Math.max(this.v.pad[k], this.room[k] || 0);
    if (this.mode === 'stress' && this.labels?.some((l) => l.load?.kind === 'fixed')) this.v.pad.r = Math.min(132, w * 0.13);
    let pts = this.mode === 'part' ? this.dims.points() : this.mode === 'compare' && this.pair ? this.pair.flat().filter((p) => p.bbox).flatMap((p) => [0, 1, 2, 3, 4, 5, 6, 7].map((n) => { const q = [0, 1, 2].map((k) => p.bbox[(n >> k) & 1][k]); return [0, 1, 2].map((k) => p.pose[4 * k] * q[0] + p.pose[4 * k + 1] * q[1] + p.pose[4 * k + 2] * q[2] + p.pose[4 * k + 3]); })) : [], both = this.mode === 'compare' ? pts : null; let view = this.mode === 'stress' && this.facing_ ? this.facing_ : this.mode === 'drape' ? viewFor('drape', this.v.ext) : this.v.sideOf(this.view || this.cmp); const o = this.v.orbit, go = this.v.trying(), home = view; if (keep && o.home) view = { ...view, az: o.az, elev: o.elev };
    const how = { travel: this.mode === 'motion' }; this.v.fit(pts, view, false, how); if (both) { go(glide, keep, home); return; } if (pts.length && !keep) { this.dims.settle(this.v); pts = this.dims.points(); this.v.fit(pts, view, false, how); }
    if (say && wide && !pts.length && this.v.pad.l > 100) { const beside = this.v.pad, d = o.dist; this.v.pad = { ...beside, l: this.mode === 'stress' ? 96 : 60, t: say + 24 }; this.v.fit(pts, view, false, how); const P = this.partBox(), C = this.column() && this.ctl.getBoundingClientRect(), on = C && P && P[0] < C.right + 16 && P[2] > C.left && P[3] > C.top - 30; if (o.dist > d || on) { this.v.pad = beside; this.v.fit(pts, view, false, how); } } // under the words or beside them, whichever shows the part larger
    const set = (l, r, t, b) => { const p = this.v.pad; this.v.pad = { l: p.l + l, r: p.r + r, t: p.t + t, b: p.b + b }; this.v.fit(pts, view, false, how); };
    for (let k = 0; k < 6 && pts.length; k++) { // labels stay on the stage: step back until each has its first place. Half-way, what was left over goes back to the part
      if (k === 3) { const [x, y] = this.dims.spill(this.v).room.map((q) => Math.max(0, q) / 2); if (Math.max(x, y) < 4) break; set(-x, -x, -y, -y); }
      const s = this.dims.spill(this.v), up = (x) => (x > 0 ? x + 6 : 0);
      if (Math.max(s.l, s.r, s.t, s.b) <= 0) { if (k < 3) { k = 2; continue; } break; }
      set(up(s.l), up(s.r), up(s.t), up(s.b));
    }
    if (pts.length) { const [x, y] = this.dims.spill(this.v).off; if (Math.hypot(x, y) > 3) set(x, -x, y, -y); } // and all of it in the middle of its room
    if (pts.length) { const b = this.v.screenBox(), A = this.v.area, room = Math.max(0, this.dims.spill(this.v).room[0]) / 2, x = Math.max(-room, Math.min(room, (Math.max(A.x0 + 12, w > 900 ? 40 : 12, this.room?.l || 0) + A.x1 - Math.max(12, this.room?.r || 0) - b[0] - b[2]) / 2)); if (b[3] - b[1] > 1.15 * (b[2] - b[0]) && Math.abs(x) > 3) set(x, -x, 0, 0); } // a tall part is centred by its own shape: words on one side don't push it aside
    for (let k = 0; k < 3 && pts.length; k++) { const s = this.dims.spill(this.v), up = (x) => (x > 0 ? x + 6 : 0); if (Math.max(s.t, s.b) <= 1) break; set(0, 0, up(s.t), up(s.b)); } // centring and stepping back can leave a measured line cut off at the top or the foot
    go(glide, keep, home);
  }
  /** the one place of the highest stress in a picture, worked out once for a run: the mark on the stress and the pointer from its check both stand there. Null for a picture of a cut part, or of a sag, which find their own */
  async hottest(sim) {
    const view = this.view, key = `${view.id}|${sim.id}`; if (sim.cut || sim.sag || sags(sim) || sim.state && sim.state !== 'done') return null; this.hots ||= new Map(); if (!this.hots.has(key)) { if (this.v.setUp(this.v.sideOf(view).up || null)) this.v.measure(); this.hots.set(key, await this.v.hottest(sim, this.url, view.parts.find((p) => p.id === (sim.part || 'part'))?.pose, this.v.sideOf(view)).catch(() => null)); }
    return this.hots.get(key);
  }
  /** where a check points: for one about the highest stress, the very place the stress picture marks */
  where(c) {
    const own = c.place?.at, view = this.view; if (!own || !this.gl || this.mode === 'stress' || !view?.sims || this.v.spread || !this.v.size) return own;
    const s = view.sims.filter((q) => q.kind === 'stress' && q.state === 'done' && !q.cut && !sags(q) && ABOUT[q.id.replace(/\d+$/, '')]?.test(c.name)), sim = s.find((q) => (q.title.split(', ')[1] || '') === (c.name.split(', ')[1] || '')) || s[0]; if (!sim) return own;
    const key = `${view.id}|${sim.id}`; if (!this.hots?.has(key)) { if (this.hotting !== key) { this.hotting = key; this.hottest(sim).then(() => { this.hotting = null; if (this.view === view) this.onFrame?.(); }); } return null; }
    const h = this.hots.get(key), P = view.parts.find((p) => p.id === (sim.part || 'part'))?.pose; return !h ? own : P ? [0, 1, 2].map((k) => P[4 * k] * h.at[0] + P[4 * k + 1] * h.at[1] + P[4 * k + 2] * h.at[2] + P[4 * k + 3]) : h.at;
  }
  /** is that place behind metal, or on a face turned away? */
  unseen(at) { return this.v.hidden(at); }
  /** (x, y) on the page -> is the part drawn there? null while it is being turned, when there is no time to work it out */
  metal() { if (this.v.orbit.busy) return null; const on = this.v.shape2(true), r = this.canvas.getBoundingClientRect(); return on && ((x, y) => on(x - r.left, y - r.top)); }
  /** where a place on the part sits on the page, or null while it can't be seen */
  spot(at) {
    if (!this.gl || !at || this.canvas.style.visibility === 'hidden' || !this.v.size || !['part', 'motion'].includes(this.mode) || this.cmp || this.v.spread) return null;
    const p = this.v.project(at), { x, y } = p, r = this.canvas.getBoundingClientRect(); if (!p.visible || x < 0 || y < 0 || x > r.width || y > r.height) return null;
    return [r.left + x, r.top + y];
  }

  // ---- motion: the travel the checks were run over
  motion(view) {
    const jaws = view.verb === 'clamp' && view.inputs?.find((i) => i.key === 'opening_mm')?.value;
    const rows = view.joints.filter((j) => !j.ratio_of).map((j) => {
      const gap = jaws && view.inputs.find((i) => i.key === 'opening_mm'), say = (v) => { const x = Math.round((jaws ? jaws + v : v) * 10) / 10 || 0; return j.kind === 'revolute' ? withUnit(x, '°') : sized({ unit: 'mm', value: x, show_unit: gap ? gap.show_unit : lengthIn(view) }); }, out = h('output', { text: say(j.value) }), name = jaws ? 'Gap in the jaws' : partName(j.name);
      const r = h('input', { type: 'range', min: j.min, max: j.max, step: (j.max - j.min) / 400, value: j.value, 'aria-label': name });
      const set = (v, told) => { r.value = v; r.style.setProperty('--at', `${(100 * (v - j.min)) / (j.max - j.min || 1)}%`); out.textContent = say(Number(v)); if (!told) this.v.setJoint(j.id, Number(v)); };
      r.addEventListener('input', () => { this.pause(); set(Number(r.value)); }); set(j.value);
      return { j, set, el: h('div', { class: 'slide' }, h('span', { text: name }), r, out) };
    });
    // one pass there and back, one slide after another, from where each of them stands
    const go = h('button', { type: 'button', class: 'play', text: 'Play' }), by = new Map(rows.map((q) => [q.j.id, q])), rest = () => { go.textContent = 'Play'; };
    go.onclick = () => { if (this.v.playing) return this.pause(); go.textContent = 'Pause'; this.stopPlay = rest; this.v.play(null, { passes: 1, onvalue: (id, v) => by.get(id)?.set(v, true), onend: () => { this.stopPlay = null; rest(); } }); };
    this.ctl.replaceChildren(go, h('div', { class: 'slides' }, rows.slice(0, 3).map((r) => r.el)));
    if (!calm.matches) go.click();
  }

  /** a play and pause button that drives f(seconds) */
  player(f, label = ['Play', 'Pause'], step = 0.05) {
    let t = 0, last = 0;
    const b = h('button', { type: 'button', class: 'play', text: label[0] });
    const tick = (now) => { if (!this.playing) return; t += Math.max(0, Math.min(step, (now - last) / 1000)); last = now; if (f(t) === false) { t = 0; this.pause(); return; } this.playing = requestAnimationFrame(tick); };
    b.onclick = () => { if (this.playing) return this.pause(); b.textContent = label[1]; last = performance.now(); this.playing = requestAnimationFrame(tick); this.stopPlay = () => { b.textContent = t ? 'Play' : label[0]; }; };
    return b;
  }
  pause() { this.v?.pause(); if (this.playing) cancelAnimationFrame(this.playing); this.playing = 0; this.stopPlay?.(); this.stopPlay = null; }

  // ---- stress
  async stress(sim, t, turned = null) {
    const view = this.view, part = view.parts.find((p) => p.id === sim.part), hot = await this.hottest(sim), ok = await this.v.showStress(sim, this.url, part?.pose, { parts: view.parts, hot });
    if (ok === false || this.view !== view || this.item !== sim.id || this.tab !== 'stress') return;
    if (!ok) { this.canvas.style.visibility = 'hidden'; this.message(h('p', { class: 'msg-main', text: 'The stress map couldn’t be opened.' })); return; }
    this.shown = null; this.dims.set([]); this.dims.hide(true);
    this.labels = this.v.loads.filter((l) => l.text || l.kind === 'peak').filter((l, i) => i < 8 || l.kind === 'peak').map((l) => { const el = h('div', { class: `tag ${l.kind}` }, regroup(l.text && l.text[0].toUpperCase() + l.text.slice(1))); this.tags.append(el); return { load: l, el }; });
    const peak = this.labels.find((l) => l.load.kind === 'peak'); this.read = h('output', { class: 'probe', hidden: true }); this.tags.append(this.read);

    const Y = sim.yield_mpa, U = sim.sag ? 'mm' : 'MPa', c = sim.compare, off = c?.simulated != null && c.formula ? c.simulated / c.formula - 1 : null, sharp = this.v.clipped || sim.peak_mpa > sim.max_mpa * 1.02, cases = sim.cases?.length > 1 ? sim.cases : null;
    const bar = h('div', { class: 'ramp' }), key = h('div', { class: 'ramp-key' }), ends = h('div', { class: 'ramp-ends' }), spot = h('p', { class: 'ramp-say' }), sw = h('button', { type: 'button', class: 'play', 'aria-pressed': 'false', onclick: () => { this.pause(); scale(this.v.scale === 'part' ? 'allowed' : 'part'); set(1); } });
    let at = this.caseFor(cases), k = at?.scale ?? 1, kind = 'allowed'; // the load on show: every number is a straight multiple of the one that was solved
    // one scale everywhere: how many times what's needed. The figure is the check's own, and one line says how the picture and the check come to it
    const about = () => { const l = (view.checks || []).filter((q) => ABOUT[sim.id.replace(/\d+$/, '')]?.test(q.name) && (!at || !q.load?.id || q.load.id === at.id)); return l.sort((x, y) => (view.verb === 'make' && Y ? Math.abs(Y / x.value - sim.max_mpa) - Math.abs(Y / y.value - sim.max_mpa) : ratio(x) - ratio(y)))[0]; };
    /** the figure at the worst spot and the most that's allowed there, as the check counts them: the title, the scale and the colours all use these two */
    const limit = () => { const q = about(), r = q ? ratio(q) : null, top = sim.max_mpa * k, g = sim.governs?.from === 'check' ? sim.governs.mpa * k : null; if (q?.unit === 'mm') return { q, r, own: q.value, most: q.limit }; const own = g || (q?.unit === 'x' && Y && q.value ? Y / q.value : null) || top; const may = r > 0 && isFinite(r) ? own * r : null, exact = may && q.unit === 'x' && Y ? Y / q.limit : null; return { q, r, own, most: exact && Math.abs(exact / may - 1) < 0.02 ? exact : may || sim.design_mpa || Y || null }; /* the check's margin is kept to three figures: where the limit is simply the strength over the factor, it is said as that */ };
    const words = () => {
      const g = sim.governs?.from === 'check' ? sim.governs : null, top = sim.max_mpa * k, move = sim.max_disp_mm * k, sh = sim.disp || sim.shift, bend = this.v.bend > 1 && move ? `, drawn ${num(this.v.bend)} times larger` : '', { q, r, own, most: may } = limit(), apart = Math.abs(own / top - 1) > 0.04;
      const moves = sim.sag ? '' : sh?.value != null ? `${regroup(sh.label)} ${withUnit(sh.value * k, sh.unit || 'mm')}${bend}.` : move ? `It bends ${move < 0.01 ? `less than ${withUnit(0.01, 'mm')}` : withUnit(Number(move.toPrecision(2)), 'mm')}${bend}.` : '';
      const most = `${withUnit(top, U)} at the most${sharp && Y && top > 0.6 * Y ? ', away from sharp corners' : ''}`, tie = !q ? '.' : apart ? `. The check uses ${own > top ? 'the harsher ' : ''}${withUnit(own, U)}, and ${withUnit(may, U)} is allowed.` : `, and ${withUnit(may, U)} is allowed.`;
      const [where, why] = WHERE[sim.id.replace(/\d+$/, '')] || WHERE.stress, title = q && r > 0 && isFinite(r) ? `${where} ${sim.sag ? 'sags' : 'reaches'} ${share(r)} what’s allowed` : may && top ? `${where} reaches ${share(may / top)} what ${sim.design_mpa ? 'is allowed' : sim.breaks ? 'would break it' : 'would bend it for good'}` : `${withUnit(top, U)} at the most`;
      this.caption(title, `${why}${q ? '' : ' No check covers that place.'}${bend ? ` The bending is drawn ${num(this.v.bend)}\u00a0times larger.` : ''}`,
        h('button', { type: 'button', class: 'link', 'aria-expanded': String(!this.beside.hidden), onclick: (e) => { const on = this.beside.hidden; this.beside.hidden = !on; e.currentTarget.setAttribute('aria-expanded', String(on)); if (on) this.beside.scrollIntoView({ block: 'nearest', behavior: calm.matches ? 'auto' : 'smooth' }); this.onFrame?.(); }, text: 'See the figures' }));
      this.beside.replaceChildren(...[h('h3', { text: 'The figures' }), h('p', { text: `${at ? `${regroup(at.label)}: ` : ''}${most}${tie}${Y && Y > (may || 0) * 1.01 ? ` ${STAYS[sim.breaks ? 1 : 0]} ${withUnit(Y, 'MPa')}${top > Y ? ', so this would' : ''}.` : ''} ${moves}` }), off != null ? h('p', { text: `${c.label || 'Stress'}: ${withUnit(c.simulated, c.unit)} simulated, ${withUnit(c.formula, c.unit)} by the formula. ${Math.abs(off) < 0.01 ? 'They agree to within 1%.' : `The simulation is ${Math.round(Math.abs(off) * 100)}% ${off > 0 ? 'higher' : 'lower'}.`}` }) : null,
        g ? h('p', { text: `The check counts a higher figure at the same place: ${withUnit(g.mpa * k, 'MPa')}. ${g.reason.replace(/^This is the check['’]s number, a little harsher than the picture: it/, 'It is the harsher of the two because it')}` }) : null, sim.note ? h('p', { text: regroup(sim.note) }) : null, h('button', { type: 'button', class: 'link', onclick: () => { this.say.querySelector('.link')?.click(); this.say.querySelector('.link')?.focus(); }, text: 'Close' })].filter(Boolean));
    };
    // the same colours on every part, red from the most it's allowed; or spread over what this part sees. The ring on the scale is the ring on the part
    const scale = (x) => {
      const { own, most, q } = limit(); kind = x; this.v.stressScale(x, most, k); const y = this.v.limitAt, top = this.v.scaleTop, mark = (p, text, cls = '') => h('span', { class: cls, style: { left: `${p * 100}%` }, text }), ring = h('i', { class: 'ramp-ring', style: { left: `${Math.min(100, (100 * own) / top)}%` } }); bar.style.setProperty('--ramp', this.v.rampCSS());
      key.textContent = `${sim.sag ? 'How far it sags' : 'Stress'}${x === 'part' ? ' in this part' : most ? `, red past what’s allowed` : ''}`; bar.replaceChildren(...[y ? h('i', { class: 'ramp-at', style: { left: `${y * 100}%` } }) : null, ring].filter(Boolean)); ends.replaceChildren(mark(0, '0'), y ? mark(y, `${withUnit(most, U)}${q || sim.design_mpa ? ' allowed' : ''}`, 'mid') : mark(1, withUnit(top, U), 'end'));
      spot.replaceChildren(h('i', { class: 'ramp-ring' }), `${withUnit(own, U)} at the worst spot`);
      sw.setAttribute('aria-pressed', String(x === 'part')); words(); sw.textContent = x === 'part' ? 'Colour by what’s allowed' : 'Exaggerate the colours';
    };
    const pick = cases && h('div', { class: 'picker', role: 'group', 'aria-label': 'Load' }, cases.map((q) => h('button', { type: 'button', onclick: () => this.setCase(q), text: regroup(q.label), 'aria-pressed': String(q === at) })));
    const set = (x) => this.v.load(x * k), go = this.player((s) => { set(1 - (1 - Math.min(1, s / 1.6)) ** 3); return s < 1.6; }, ['Load it again', 'Pause'], 0.4);
    const loads = () => { for (const l of this.labels) if (l === peak) l.says = sim.sag ? 'Sags most here' : 'The highest stress'; else if (l.load && l.load.kind !== 'fixed') { l.raw ??= l.el.textContent; l.el.textContent = l.raw.replace(/(\d[\d,]*(?:\.\d+)?)(?=[\s\u00a0\u2009](?:N|MPa|lb|kg)\b)/, (n) => num(Number(n.replace(/,/g, '')) * k)); } }; // the arrow says the load on show
    this.setCase = (q) => { if (this.item !== sim.id || this.mode !== 'stress') return; this.pause(); at = q; k = q?.scale ?? 1; pick?.querySelectorAll('button').forEach((b, n) => b.setAttribute('aria-pressed', String(cases[n] === q))); scale(kind); loads(); set(1); this.onFrame?.(); };
    const own = sim.cut ? viewFor('cut', this.v.ext) : this.v.sideOf(view), kept = turned && this.v.facing({ ...own, ...turned }), stays = kept && kept.az === turned.az && kept.elev === turned.elev; const side = this.v.facing(own), away = view.verb === 'make' && (side.az !== own.az || side.elev !== own.elev), turn = away && !(Math.abs(side.az - own.az) < 0.7 && Math.abs(side.elev - own.elev) < 0.3) ? h('button', { type: 'button', class: 'play', onclick: () => { this.pause(); const o = this.v.orbit, home = o.home; o.set(side, true); Object.assign(o, { home, moved: true, fresh: true }); this.v.draw(); }, text: 'Turn to the highest stress' }) : null; const near = Math.abs(side.az - own.az) < 0.7 && Math.abs(side.elev - own.elev) < 0.3; this.facing_ = away && !near ? own : side; scale('allowed'); /* a bracket stays as it stood in the Part view, or turns a little when that shows its worst spot. When that spot is right round the other side, a button turns it */ pick?.querySelectorAll('button').forEach((b, n) => b.setAttribute('aria-pressed', String(cases[n] === at)));
    this.ctl.replaceChildren(...[this.picker(t), pick, h('div', { class: 'legend' }, key, bar, ends, spot), h('div', { class: 'ctl-row' }, this.v.limitAt ? sw : null, turn, go)].filter(Boolean));
    if (stays) { const o = this.v.orbit; Object.assign(o, { ...turned, zoom_: 1, slid: [0, 0], moved: true }); } loads(); this.frame(false, !!stays); if (kept && !stays) this.v.orbit.set(kept, false); set(1); this.v.spotPeak(); if (calm.matches) set(1); else { set(0); go.click(); } this.onFrame?.();
  }
  /** open one stress picture and come close to a place on it */
  async see(sim) {
    await this.pick('stress', sim.id); if (this.item !== sim.id || this.mode !== 'stress' || !sim.look) return; const V = this.v, p = V.project(sim.look.at), A = V.area, left = this.column() ? this.ctl.getBoundingClientRect().right - this.canvas.getBoundingClientRect().left + 40 : A.x0, mid = [(left + A.x1) / 2, (A.y0 + A.y1) / 2];
    V.orbit.zoom(0.55, [p.x - V.w / 2, p.y - V.h / 2]); V.orbit.pan(mid[0] - p.x, mid[1] - p.y);
  }
  /** numbers being typed show on the part at once */
  typed(job = this.typed_) {
    this.typed_ = job; if (!this.gl || this.tab !== 'part' || !this.view?.dims || this.cmp || this.sketching) return; this.dims.untyped();
    for (const [k, v] of Object.entries(job || {})) { const x = Array.isArray(v) ? v[0] : v; if (typeof x === 'number') this.dims.typed(k, x); } this.v.draw();
  }
  /** the size the picture is still drawn at, when it can't be redrawn before the change is solved */
  still(dims = this.view?.dims || [], job = this.typed_ || {}) {
    const on = dims.filter((d) => Object.entries(job).some(([k, v]) => { const x = Array.isArray(v) ? v[0] : v; return isFor(d, k) && typeof x === 'number' && Math.abs(x - d.value) > 1e-3; })), says = [...new Set(on.map((d) => sized(d)))];
    return !on.length ? 'The shape from before your change. It’s drawn again when you solve.' : says.length > 1 ? 'Still drawn at the old sizes. It’s drawn again when you solve.' : `Still drawn at ${says[0]}. It’s drawn again when you solve.`;
  }
  /** the load the open check is about, or the one that was asked for */
  caseFor(cases) { const l = this.check?.load; if (!cases) return null; return (l && (cases.find((c) => c.id === l.id || c.label === l.label) || cases.find((c) => l.value && c.value && Math.abs(c.value - l.value) < 1))) || cases[0]; }
  /** the open check decides which load the stress is shown at */
  follow(check) { if (this.check?.id === check?.id && this.check === check) return; this.check = check; this.glass(); if (this.mode !== 'stress' || !check) return; const s = this.view?.sims?.find((x) => x.id === this.item), q = this.caseFor(s?.cases?.length > 1 ? s.cases : null); if (q) this.setCase?.(q); }
  /** the open check is about a key inside a wheel: the wheel turns to glass while it is open */
  glass() { if (this.gl && this.v.size) this.v.spot(['part', 'motion'].includes(this.mode) && /_key$/.test(this.check?.place?.part || '') ? this.check.place.part : null); }
  /** the stress under the pointer */
  probe(e) {
    if (this.over.classList.contains('few')) { const P = this.partBox(), on = !!P && e.clientX > P[0] && e.clientX < P[2] && e.clientY > P[1] && e.clientY < P[3]; this.over.classList.toggle('all', on); }
    if (!this.read || this.mode !== 'stress' || e.buttons) { if (this.read) this.read.hidden = true; return; }
    const r = this.canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, v = this.v.stressAt(x, y); this.read.hidden = !v; if (v) { this.read.textContent = `${v.clipped ? 'over ' : ''}${withUnit(v.mpa, this.v.sim.sag ? 'mm' : 'MPa')}`; this.read.style.transform = `translate(${x + 14}px,${y - 30}px)`; }
  }

  placeTags() {
    const say = this.el.classList.contains('has-say') && this.v.orbit.zoom_ < 0.99, col = this.column(); this.shade.hidden = !say; if (say) { const o = this.canvas.getBoundingClientRect(), q = [...this.say.children, ...(col ? [this.ctl] : [])].filter((e) => e.offsetWidth).map((e) => e.getBoundingClientRect()), x0 = col ? -60 : Math.min(...q.map((e) => e.left)) - o.left - 4, y0 = Math.min(...q.map((e) => e.top)) - o.top - 2, x1 = Math.max(...q.map((e) => e.right)) - o.left + (col ? 92 : 4), y1 = col ? o.height + 60 : Math.max(...q.map((e) => e.bottom)) - o.top + 2; // close up, the part fades out before the whole left-hand column
      this.shade.classList.toggle('side', col); Object.assign(this.shade.style, { transform: `translate(${x0}px,${y0}px)`, width: `${x1 - x0}px`, height: `${y1 - y0}px` }); }
    if (this.notches && this.tab === 'pattern') this.notches.path.setAttribute('d', this.notches.at.map((q) => `M${q.map((a) => { const p = this.v.project(a); return `${p.x.toFixed(1)} ${p.y.toFixed(1)}`; }).join('L')}`).join(''));
    for (const t of this.notches?.text || []) { const p = this.v.project(t.at), q = this.v.project(t.to); t.el.setAttribute('transform', `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)}) rotate(${(Math.atan2(q.y - p.y, q.x - p.x) * 180 / Math.PI).toFixed(1)})`); }
    const said = new Set(), taken = this.mode === 'stress' ? this.keep() : [], lines = [], arrows = [], solid = this.mode === 'stress' ? this.v.shape2() : null, area = this.v.area, top = area ? area.y0 : 0, L = area ? area.x0 : 0, W = area ? area.x1 : this.v.w, H = area ? area.y1 : this.v.h, put = (el, x, y) => { el.style.transform = `translate(${x}px,${y}px)`; };
    if (solid) for (const [a, b] of this.v.shafts()) { const q = [[a.x, a.y], [b.x, b.y]]; lines.push(q); arrows.push(q); }
    for (const l of this.labels || []) {
      if (l.says) { const a = this.v.hot?.n, w = this.v.sim?.fixed?.find((f) => f.axis)?.axis, t = l.says + (l.load.far ? a && w && a[0] * w[0] + a[1] * w[1] + a[2] * w[2] > 0.7 ? ', on the wall side' : this.v.deep ? ', down inside a hole' : ', out of sight from here' : ''); if (l.el.textContent !== t) l.el.textContent = t; }
      const el = l.el, w = el.offsetWidth, hh = el.offsetHeight;
      if (l.pts) { const q = l.pts.map((p) => this.v.project(p)), xs = q.map((p) => p.x), ys = q.map((p) => p.y); put(el, (Math.min(...xs) + Math.max(...xs) - w) / 2, Math.min(H - 30, Math.max(...ys) + 10)); continue; } // a version's name stands under it
      if (l.under) { const p = this.v.project(l.under), row = this.labels.filter((o) => o.under).map((o) => this.v.project(o.under).y).filter((y) => Math.abs(y - p.y) < 24); put(el, p.x - w / 2, Math.max(...row) - 2); continue; } // the name of a flat piece
      // beside the metal, never on it: the nearest clear place on any side, and a fine line back to the point
      const { x, y } = l.load, round = l.load.kind === 'peak' ? 10 : 0; l.wire ||= this.tags.appendChild(h('i', { class: 'wire' })); let best = null; const twice = l.load.kind === 'fixed' && said.has(l.load.text); /* said once: the other holds carry the same mark */ if (twice || x < L || x > W || y < top || y > H) { el.style.visibility = 'hidden'; l.wire.hidden = true; continue; }
      for (const a of TURNS) { const c = Math.cos(a), n = Math.sin(a), rx = Math.abs(c) * (w / 2) + Math.abs(n) * (hh / 2); for (const k of [12, 22, 36, 54, 76, 102, 132, 168, 210, 260, 320, 390]) {
        const cx = x + c * (k + rx), cy = y + n * (k + rx), q = [cx - w / 2, cy - hh / 2, cx + w / 2, cy + hh / 2]; if (q[0] < L + 8 || q[2] > W - 8 || q[1] < top + 4 || q[3] > H - 4 || taken.some((t) => q[0] < t[2] + 8 && q[2] > t[0] - 8 && q[1] < t[3] + 4 && q[3] > t[1] - 4) || lines.some((t) => crosses(q, t[0], t[1])) || taken.some((t) => crosses(t, [x, y], [cx, cy]))) continue;
        let on = false, across = 0; if (solid) { for (let i = 0; i <= 6 && !on; i++) for (let j = 0; j <= 2 && !on; j++) on = solid(q[0] - 4 + ((q[2] - q[0] + 8) * i) / 6, q[1] - 3 + ((q[3] - q[1] + 6) * j) / 2); const ex = Math.min(q[2], Math.max(q[0], x)), ey = Math.min(q[3], Math.max(q[1], y)), D = Math.hypot(ex - x, ey - y); for (let d = 8; d < D; d += 5) if (solid(x + ((ex - x) * d) / D, y + ((ey - y) * d) / D)) across += 5; }
        if (arrows.some((t) => cuts([x + c * 9, y + n * 9], [cx, cy], t[0], t[1]))) across += 120;
        const cost = k + across * 3.2 + (on ? 900 : 0) + (Math.abs(n) > 0.9 || Math.abs(c) > 0.9 ? 0 : 14) + (l.turn === a ? -26 : 0); if (!best || cost < best.cost) best = { cost, q, a, k }; if (!on && !across) break;
      } }
      el.style.visibility = best && l.load.visible ? '' : 'hidden'; l.wire.hidden = !best || !l.load.visible; if (!best || !l.load.visible) continue; l.turn = best.a; const q = best.q; taken.push(q); put(el, q[0], q[1]); if (l.load.kind === 'fixed') said.add(l.load.text);
      const ex = Math.min(q[2], Math.max(q[0], x)), ey = Math.min(q[3] - 4, Math.max(q[1] + 4, y)), len = Math.hypot(ex - x, ey - y); lines.push([[x, y], [ex, ey]]); l.wire.hidden = len < 16 + round; l.wire.style.width = `${Math.max(0, len - 4 - round)}px`; l.wire.style.transformOrigin = '0 0'; l.wire.style.transform = `translate(${x + ((ex - x) * round) / (len || 1)}px,${y + ((ey - y) * round) / (len || 1)}px) rotate(${Math.atan2(ey - y, ex - x)}rad)`;
    }
  }

  /** the flat pieces as they will be cut, in the real material */
  async cloth(view) {
    this.shown = null; this.canvas.style.visibility = ''; this.dims.set([]); this.dims.hide(true); this.v.pad = { l: 40, r: 40, t: 34, b: 30 };
    const m = (view.sims || []).find((q) => q.kind === 'drape')?.material || view.parts.find((p) => p.material?.double_sided)?.material, out = await this.v.showPattern(view.pattern, { material: m, url: this.url });
    if (this.view !== view || this.tab !== 'pattern') return;
    const of = view.inputs.find((i) => i.show_unit) || {}, tape = of.show_unit === 'in', n = (x) => (tape ? inches(x / 25.4, true) : num(x / scaleOf({ unit: 'mm', show_unit: of.show_unit }))), long = (x) => (tape ? `${n(x)} in` : withUnit(x / scaleOf({ unit: 'mm', show_unit: of.show_unit }), of.show_unit || 'mm')); this.caption('', `${plural(toCut(view.pattern), 'piece')} to cut, all at the same scale.`);
    this.labels = out.map((o) => { const el = h('div', { class: 'tag piece' }, h('b', { text: o.name }), ` ${n(o.size[0])} × ${long(o.size[1])}`); this.tags.append(el); return { under: o.at, el }; });
    // the marks that are matched up when it's sewn, drawn over the picture
    const ns = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), path = document.createElementNS(ns.namespaceURI, 'path'); ns.setAttribute('class', 'notches'); ns.setAttribute('aria-hidden', 'true'); ns.append(path); this.tags.append(ns);
    this.notches = { path, at: view.pattern.pieces.filter((p) => p.outline?.length > 2).flatMap((p, n) => { const o = out[n]?.box; if (!o || !p.notches?.length) return []; const dx = o[0] - Math.min(...p.outline.map((a) => a[0])), dy = o[1] - Math.min(...p.outline.map((a) => a[1])); return p.notches.map((q) => q.map(([x, y]) => [x + dx, y + dy, 2])); }) };
    // two edges sewn together carry the same letter, and how long the seam is
    this.notches.text = view.pattern.pieces.filter((p) => p.outline?.length > 2).flatMap((p, k) => { const o = out[k]?.box; if (!o || !p.marks?.length) return []; const dx = o[0] - Math.min(...p.outline.map((a) => a[0])), dy = o[1] - Math.min(...p.outline.map((a) => a[1])); return p.marks.map((q) => { const el = document.createElementNS(ns.namespaceURI, 'text'), r = q.turn * Math.PI / 180, x = q.at[0] + dx, y = q.at[1] + dy; el.setAttribute('dy', '.35em'); el.textContent = q.text.replace(/[\d.]+ cm$/, (c) => long(parseFloat(c) * 10)); ns.append(el); return { el, at: [x, y, 2], to: [x + 20 * Math.cos(r), y + 20 * Math.sin(r), 2] }; }); });
    this.pieces = out; this.frame(false); this.v.draw(); this.onFrame?.();
  }

  // ---- cloth
  async drape(sim) {
    const view = this.view, ok = await this.v.showDrape(sim, this.url);
    if (ok === false || this.view !== view || this.item !== sim.id) return;
    this.shown = null; this.dims.set([]); this.dims.hide(true); if (!ok) return; this.frame(false);
    const n = sim.frames?.length || 0; if (!n) return;
    const dt = sim.dt || 1 / 24, cache = [], get = (i) => (cache[i] ||= fetch(this.url(sim.frames[i])).then((r) => r.arrayBuffer()));
    const r = h('input', { type: 'range', min: 0, max: n - 1, step: 1, value: n - 1, 'aria-label': 'Time in the drape' }), what = h('span', { style: { minWidth: '8.4em' }, text: 'Falling into place' }); let want = n - 1;
    const set = async (i) => { want = i; r.value = i; r.style.setProperty('--at', `${(100 * i) / Math.max(1, n - 1)}%`); const b = await get(i).catch(() => null); if (b && want === i && this.tab === 'drape' && this.item === sim.id) { this.v.clothFrame(b); const q = this.v.apart; what.textContent = q > 0.03 && i < 2 ? 'Before sewing' : q > 0.03 ? 'Sewing the seams' : 'Falling into place'; } };
    r.addEventListener('input', () => { this.pause(); set(Number(r.value)); });
    const go = this.player((t) => { const i = Math.min(n - 1, Math.max(0, Math.floor(t / Math.max(dt, 2.4 / n)))); if (i !== want) set(i); get(Math.min(n - 1, i + 4)); return i < n - 1; }, ['Drape it again', 'Pause']);
    this.ctl.replaceChildren(...[go, h('div', { class: 'slide' }, what, r), sim.strain?.url ? this.stretched(sim.strain, () => { this.pause(); set(n - 1); }) : null].filter(Boolean)); r.style.setProperty('--at', '100%');
    if (!calm.matches) go.click();
  }
  /** a switch that colours the finished drape by how far each place is stretched */
  stretched(q, still) {
    const cap = q.limit || Math.max(1, Math.ceil(q.p95)), top = q.limit ? cap * 1.3 : cap, mark = `${(100 * cap) / top}%`, css = this.v.rampCSS().replace(/([\d.]+)%(?=[,)])/g, (_, p) => `${((p * cap) / top).toFixed(1)}%`).replace(/#[0-9a-f]{6}/i, '#1d1c1b'), legend = h('div', { class: 'legend', hidden: true }, h('div', { class: 'ramp', style: { '--ramp': css } }, q.limit ? h('i', { class: 'ramp-at', style: { left: mark } }) : null), h('div', { class: 'ramp-ends' }, h('span', { style: { left: 0 }, text: 'no stretch' }), h('span', { class: q.limit ? 'mid' : 'end', style: { left: mark }, text: q.limit ? `${cap}% limit` : `${cap}% or more` })), q.limit && q.typical != null ? h('p', { class: 'ramp-say', text: `95% of the cloth has to stay under ${num(cap)}%, and here 95% of it is under ${num(Number(q.typical.toFixed(1)))}%. The most anywhere is ${num(Number(q.max.toFixed(1)))}%.` }) : q.say ? h('p', { class: 'ramp-say', text: q.say }) : null);
    let on = false, own = null; const view = this.view, b = h('button', { type: 'button', class: 'play', 'aria-pressed': 'false', text: 'Show the stretch' });
    b.onclick = async () => { // the colour is laid over the leather itself, which stays as it is wherever it hangs easy
      on = !on; const V = this.v, cloth = V.cloth || [], each = (f) => cloth.forEach((g, i) => { const m = V.parts.get(`cloth${i}`)?.children[0]; if (m) f(m, g, i); });
      if (on && !own) { const f = await fetch(this.url(q.url)).then((r) => (r.ok ? r.arrayBuffer() : null)).catch(() => null); if (!f || this.view !== view || this.tab !== 'drape') return; const all = new Float32Array(f); let at = 0; own = []; each((m, g, i) => { const c = g.getAttribute('position').count; g.setAttribute('_strain', new BufferAttribute(all.slice(at, at + c), 1)); at += c; own[i] = m.material; }); }
      if (on) { still(); const mat = strainSurface(surface(V.clothOf, true), cap); each((m) => { m.material = mat; }); } else each((m, _, i) => { m.material = own[i]; });
      b.textContent = on ? 'Show the leather' : 'Show the stretch'; if (on && view.sims.find((s) => s.kind === 'drape')?.material?.id === 'cloth') b.textContent = 'Show the cloth'; b.setAttribute('aria-pressed', String(on)); legend.hidden = !on; V.draw();
    };
    return h('div', { class: 'stretch' }, b, legend);
  }
  /** the cloth falling while it is being worked out: each frame is the solver's own */
  async liveStart(d, url) {
    if (!this.gl) return; this.pause(); this.mode = 'drape'; this.tab = 'live'; this.list = []; this.tabs.replaceChildren(); this.blank(); this.back.hidden = true; this.canvas.style.visibility = '';
    this.shown = null; this.dims.set([]); this.dims.hide(true);
    if (await this.v.showDrape({ glb: d.glb, body_glb: d.body, material: d.material }, url)) { this.v.pad = { l: 64, r: 64, t: 24, b: 30 }; this.v.fit([], viewFor('drape', this.v.ext), false); this.caption('', 'Before sewing. The pieces are still apart.'); this.v.draw(); }
  }
  async liveFrame(d, url) {
    this.liveAt = d.i; const b = await fetch(url(d.url)).then((r) => r.arrayBuffer()).catch(() => null);
    if (b && this.tab === 'live' && this.liveAt === d.i && this.v.cloth) { this.v.clothFrame(b); if (d.i > 1) this.caption('', ''); }
  }

  drawFigure() {
    const W = this.figure.clientWidth, H = this.figure.clientHeight; if (!W || !H) return;
    if (this.fig === 'pattern' && !this.view?.pattern?.pieces) return;
    if (this.fig === 'pattern') { this.figure.replaceChildren(h('p', { class: 'fig-note top', text: `${plural(toCut(this.view.pattern), 'piece')} to cut, all at the same scale.` }), pattern(this.view.pattern, W, H, this.view.inputs?.some((i) => i.show_unit === 'cm'))); return; }
    const one = this.el.classList.contains('lead'), note = this.fig.note;
    this.figure.replaceChildren(h('div', { class: 'fig-head' }, h('h2', { class: one ? 'fig-title quiet-title' : 'fig-title', text: regroup(this.fig.title) }), note ? h('p', { class: 'fig-note', text: regroup(note) }) : ''));
    const top = this.figure.firstChild.offsetHeight; this.figure.append(chart(this.fig, Math.min(W - 2 * parseFloat(getComputedStyle(this.figure).paddingLeft), 1200), Math.max(200, Math.min(H - top - 44, 640))));
  }

  // ---- shapes that haven't been checked
  /** a quick rebuild while a number is moving: shape only, over an outline of the one on screen before */
  async preview(p) {
    if (!this.gl || !this.view) return;
    const base = this.view, parts = p.parts.map((q) => ({ ...q, material: q.material || base.parts.find((b) => b.id === q.id)?.material }));
    const thread = (d) => { const b = d.text ? null : base.dims?.find((q) => q.id === d.id && q.text); return b?.value === d.value ? { ...d, text: b.text } : /^M\d/.test(b?.text || '') ? { ...d, text: `M${d.value}` } : d; }; // a screw is called by its thread
    const own = lengthIn(base), dims = (p.dims || []).map(thread).map((d) => (d.show_unit || d.unit !== 'mm' ? d : { ...d, show_unit: base.dims?.find((q) => q.id === d.id)?.show_unit || own })).concat((base.dims || []).flatMap((d) => { // a size that was just fixed is no longer one the drawing lists: it keeps its label, with the new number
      const hit = Object.entries(this.typed_ || {}).find(([k]) => isFor(d, k)), v = hit && (Array.isArray(hit[1]) ? hit[1][0] : hit[1]); if (typeof v !== 'number' || d.path || (p.dims || []).some((q) => q.id === d.id || isFor(q, hit[0]))) return []; return [{ ...d, value: v, b: d.b.map((x, i) => d.a[i] + ((x - d.a[i]) * v) / d.value) }];
    })); // a shape drawn ahead has the sizes in the engine's unit
    if (this.tab !== 'part') { await this.pick('part'); if (this.view !== base) return; }
    this.sketching = true; this.dims.name = this.was(base); const joints = p.joints || base.joints, ok = await this.v.preview(parts, { ghost: true, joints, url: this.url });
    if (!ok || this.view !== base || !this.sketching) return;
    this.shown = null; this.old_ = false; this.old.hidden = true; this.caption('', ''); const now = { ...base, parts, dims }; this.v.setting(this.wall(now)); this.dims.set(this.one(this.reach(now, this.local(base, dims))), new Map(this.local(base, base.dims).map((d) => [d.id, d.value]))); this.dims.light(this.lit || new Set()); this.dims.hide(false);
    const late = Object.entries(this.typed_ || {}).map(([k, v]) => [k, Array.isArray(v) ? v[0] : v]).filter(([k, x]) => typeof x === 'number' && dims.some((d) => isFor(d, k) && Math.abs(x - d.value) > 1e-3)); for (const [k, x] of late) this.dims.typed(k, x); // a size this drawing couldn't follow says so
    if (late.length) this.caption('', this.still(dims));
    this.frame(true, this.v.orbit.moved); this.v.draw();
  }
  /** what the old outline is called while something is changed: the one size that changed, as it was */
  was(base) { const keys = Object.keys(this.typed_ || {}), i = keys.length === 1 && base.inputs?.find((q) => q.key === keys[0]); return i && typeof i.value === 'number' ? `${i.unit === 'mm' ? sized(i) : withUnit(shown(i, i.value), shownUnit(i))}, before` : 'Before'; }
  /** back to the solved part */
  async unsketch() { this.typed_ = null; if (!this.sketching) return; this.sketching = false; this.v?.clearGhost(); this.shown = null; if (this.view?.parts?.length) await this.pick('part', null, true); }

  /** a part whose new shape can't be drawn ahead of its checks keeps the old one, and says so */
  before(on, words = this.still()) { const w = on ? words : ''; if ((this.old_ || '') === w || !this.gl || (this.tab !== 'part' && on)) return; this.old_ = w; if (this.tab === 'part') this.caption('', w); this.v.draw(); }
  /** while something is being changed or worked out, a size is only ever compared with the version on screen */
  editing(on) { if (!!this.edit_ === on) return; this.edit_ = on; if (this.gl && this.tab === 'part' && this.view?.dims && !this.sketching && this.shown === this.view.id && !this.cmp) { this.setDims(this.view, this.prev); this.v.draw(); } }

  async toggleOld() {
    const on = !this.oldOn, view = this.view, prev = this.before_; this.oldOn = on;
    if (on) await this.over_(prev, view); else await this.v.showParts(this.solid(view), view.joints, this.url);
    if (this.view !== view) return; this.v.setting(this.wall(view)); this.setDims(view, this.prev); this.old.textContent = on && !this.v.differs ? 'The shape is the same' : on ? 'Hide the old shape' : 'Show the old shape'; this.old.setAttribute('aria-pressed', String(on)); this.v.draw();
  }
  async over_(a, b) {
    this.dims.name = 'Before'; const url = (x) => x, A = fullPaths(a); if (b.verb === 'clamp') { // a clamp is drawn from its screw: laid over another one, it's the outside corner of the frames that should meet
      const at = (v) => { const p = v.parts.find((q) => q.id === 'frame'); return p?.bbox && [0, 1, 2].map((k) => p.bbox[0][k] + p.pose[4 * k + 3]); }, [p, q] = [at(a), at(b)]; if (p && q) for (const x of A) { x.pose = [...x.pose]; for (const k of [0, 1, 2]) x.pose[4 * k + 3] += q[k] - p[k]; }
    }
    this.pair = [A, b.parts]; await this.v.showParts(A, a.joints, url); return this.v.preview(fullPaths(b), { ghost: true, joints: b.joints, url }); }

  /** two versions, one over the other or next to each other at the same scale */
  async compare(a, b, how) {
    if (!this.gl) return; this.pause(); this.blank(); this.message(); this.cmp = b; this.mode = 'compare'; this.tab = null; this.shown = null; this.sketching = false; this.old.hidden = true; this.canvas.style.visibility = ''; this.tabs.replaceChildren();
    this.cut.hidden = true; this.v.clearGhost(); this.dims.set([]); this.dims.hide(true);
    const names = this.cmpNames || ['before', 'now'];
    this.pair = null; if (how === 'over') { await this.over_(a, b); this.caption('', `Solid: ${names[1]}. Outline: ${names[0]}.`); } else {
      const A = fullPaths(a), B = fullPaths(b), box = (l) => l.reduce((o, p) => { for (let i = 0; i < 2; i++) for (let k = 0; k < 3; k++) { const x = p.pose[4 * k] * p.bbox[i][0] + p.pose[4 * k + 1] * p.bbox[i][1] + p.pose[4 * k + 2] * p.bbox[i][2] + p.pose[4 * k + 3]; o[0][k] = Math.min(o[0][k], x); o[1][k] = Math.max(o[1][k], x); } return o; }, [[1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]]);
      const v0 = viewFor(b.verb, { x: 1, y: 1, z: 1 }), rx = -Math.sin(v0.az), ry = Math.cos(v0.az), ax = Math.abs(rx) > Math.abs(ry) ? 0 : 1, sg = (ax ? ry : rx) > 0 ? 1 : -1, ba = box(A), bb = box(B), gap = 0.18 * Math.max(...[0, 1, 2].map((k) => bb[1][k] - bb[0][k])); // apart along whichever way runs across the screen
      const by = sg > 0 ? ba[1][ax] - bb[0][ax] + gap : ba[0][ax] - bb[1][ax] - gap, move = (p, d) => { const q = [...p.pose]; q[4 * ax + 3] += d; return q; };
      await this.v.showParts([...A.map((p) => ({ ...p, id: `a-${p.id}` })), ...B.map((p) => ({ ...p, id: `b-${p.id}`, pose: move(p, by) }))], [], (x) => x);
      const far = (q, d) => [0, 1, 2, 3, 4, 5, 6, 7].map((n) => [0, 1, 2].map((k) => q[(n >> k) & 1][k] + (k === ax ? d : 0)));
      this.labels = [[far(ba, 0), names[0]], [far(bb, by), names[1]]].map(([pts, text]) => { const el = h('div', { class: 'tag name', text: text.charAt(0).toUpperCase() + text.slice(1) }); this.tags.append(el); return { pts, at: pts[0], el, kind: 'name' }; });
    }
    if (this.cmp === b) { this.frame(false); this.v.draw(); }
  }

  /** the shape a new request will have, drawn while its checks are still running */
  async early(p, base, still, words) {
    if (!this.gl) return;
    const url = (f) => api.file(base.id, f), ok = await this.v.showParts(p.parts.map((q) => ({ ...q, material: q.material || base.parts.find((b) => b.id === q.id)?.material })), p.joints || base.joints, url);
    if (!ok || !still()) return;
    this.fade(); this.misty = false; this.canvas.style.visibility = ''; this.mode = 'part'; this.shown = null; const v = this.view; this.view = { verb: base.verb, module: base.module, inputs: base.inputs };
    const own = lengthIn(base); this.el.dataset.tab = 'part'; this.caption('', words || 'A first shape. Only the sizes you asked for are settled.'); // the words first: the part is framed clear of them
    this.dims.set(this.one(this.local(this.view, (p.dims || []).map((d) => (d.show_unit || !own || d.unit !== 'mm' ? d : { ...d, show_unit: own })), false))); this.dims.hide(false); this.v.resize(); this.frame(false); this.view = v; this.v.framed = true; this.v.draw();
  }
  /** the frame the search is trying, drawn from the sizes it reports */
  trial(sizes) {
    if (!this.gl) return;
    this.first.hidden = true; this.canvas.style.visibility = ''; this.mode = 'trial'; this.kind = 'clamp'; this.dims.hide(true);
    const misty = this.misty; this.misty = false; if (misty) this.caption('', ''); const fresh = this.v.showFrame(sizes), view = viewFor('clamp', this.v.ext); this.v.floor.group.visible = true;
    if (fresh && !misty) { this.v.pad = { l: 80, r: 80, t: 40, b: 40 }; this.v.resize(); this.v.fit([], view, false); } else if (!this.v.framed) this.v.fit([], view, true, { keep: true }); // each size it tries keeps its whole outline in the picture
  }
  /** the first seconds of a part nobody has made before: a faint shape of its kind, at once. near: an earlier one to borrow, when there is one */
  async wait(verb, inputs, near, still) {
    if (!this.gl) return; const val = (k) => inputs.find((i) => i.key === k)?.value, O = val('opening_mm'), T = val('throat_mm'), say = (own) => this.caption('', own ? 'A rough shape for now. Its own sizes are still being worked out.' : 'A part of this kind, not yet yours.'), put = () => { this.canvas.style.visibility = ''; this.mode = 'trial'; this.kind = verb; this.misty = true; this.dims.hide(true); this.v.mist(); this.v.pad = { l: 80, r: 80, t: 40, b: 40 }; this.v.resize(); this.v.fit([], viewFor(verb, this.v.ext), false); };
    if (verb === 'clamp' && O && T) { const a = Math.max(12, Math.sqrt(O * T) * 0.4); this.v.showFrame({ O, T, a, t: a * 0.45 }); put(); say(true); return; }
    if (verb === 'make') { // it can be any kind of part, and a picture of another kind is worse than none: what was asked for is drawn in lines
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); if (!still() || this.mode === 'part') return; this.v.resize(); const A = this.v.area, o = outline(inputs, A.x1 - A.x0, A.y1 - A.y0);
      if (o) { this.first.replaceChildren(o.el); Object.assign(this.first.style, { left: `${(A.x0 + A.x1) / 2}px`, top: `${(A.y0 + A.y1) / 2}px`, width: `${A.x1 - A.x0}px` }); } this.first.classList.add('lines'); this.first.hidden = !o; this.first.classList.remove('going');
      this.caption('', !o ? 'Your part is drawn here as soon as there is a first design to show.' : o.dashed ? 'An outline of what you asked for. The dashed lines are still being worked out.' : 'An outline of what you asked for. The part is being drawn.'); return;
    }
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); if (!still() || this.mode === 'part') return; this.v.resize(); const A = this.v.area, k = Math.min(1, (A.x1 - A.x0) / 760, (A.y1 - A.y0) / 560); this.first.classList.remove('lines'); this.first.replaceChildren(h('img', { src: `/img/${verb}.webp`, alt: '', onerror: () => { this.first.hidden = true; } })); Object.assign(this.first.style, { left: `${(A.x0 + A.x1) / 2}px`, top: `${(A.y0 + A.y1) / 2}px`, width: `${640 * k}px` }); this.first.hidden = false; this.caption('', 'A part of this kind, not yet yours. Its sizes are being worked out.'); // its home picture, faint, until there is a shape
    if (!near) return;
    const w = await api.view(near.id).catch(() => null); if (!w?.parts?.length || !still()) return;
    const ok = await this.v.showParts(w.parts, w.joints, (p) => api.file(w.id, p)); if (!ok) return; if (!still() || this.mode === 'part') return; this.first.hidden = true; put(); say(false);
  }
  light(keys) { this.lit = keys; if (this.gl) this.dims.light(keys); }
}

const STAYS = ['It stays bent from', 'It breaks at'];
const TURNS = Array.from({ length: 16 }, (_, i) => (i * Math.PI) / 8);

/** sizes of each part on its own, for parts shown side by side */
function sideDims(view, v) {
  const out = [];
  view.parts.forEach((p, i) => {
    const o = v.spread[i], lo = [p.bbox[0][0] + o.x, p.bbox[0][1] + o.y, p.bbox[0][2] + o.z], hi = [p.bbox[1][0] + o.x, p.bbox[1][1] + o.y, p.bbox[1][2] + o.z], g = v.size * 0.07, n = partName(p.name);
    const near = lo[1];
    out.push({ id: `${p.id}w`, label: `${n} width`, value: hi[0] - lo[0], unit: 'mm', a: [lo[0], near, lo[2]], b: [hi[0], near, lo[2]], off: [0, -g, 0], kind: 'linear' });
    const last = i === view.parts.length - 1; out.push({ id: `${p.id}h`, label: `${n} height`, value: hi[2] - lo[2], unit: 'mm', a: [last ? hi[0] : lo[0], 0, lo[2]], b: [last ? hi[0] : lo[0], 0, hi[2]], off: [last ? g : -g, 0, 0], kind: 'linear' });
  });
  return out;
}
