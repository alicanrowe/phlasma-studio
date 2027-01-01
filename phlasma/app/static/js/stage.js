// The object: the 3D part with its dimensions, and the simulations that were run on it, one at a time.
import { api } from './api.js';
import { chart, pattern } from './charts.js';
import { calm, h } from './dom.js';
import { num, plural, regroup, scaleOf, shown, shownUnit, withUnit } from './format.js';
import { partName } from './plain.js';
import { Dims } from './view3d/dims.js';
import { Color, MeshStandardMaterial } from '/vendor/three.module.js';
import { Viewer, viewFor, webglWorks } from './view3d/viewer.js';

const NAMES = { part: 'Part', stress: 'Stress', motion: 'Motion', chart: 'Charts', drape: 'Drape', pattern: 'Pattern' };
const fullPaths = (view) => (view.parts || []).map((p) => ({ ...p, glb: api.file(view.id, p.glb), material: p.material?.normal_map ? { ...p.material, normal_map: api.file(view.id, p.material.normal_map) } : p.material }));

export class Stage {
  /** onPick(dim, label): a size on the part was clicked. onFrame: the picture moved */
  constructor({ onPick, onFrame }) {
    this.onFrame = onFrame;
    this.canvas = h('canvas', { tabindex: 0, role: 'img', 'aria-label': 'The part' });
    this.over = h('div', { class: 'over' });
    this.tags = h('div', { class: 'tags' });
    this.figure = h('div', { class: 'figure', hidden: true });
    this.tabs = h('div', { class: 'tabs', role: 'group', 'aria-label': 'What to look at' });
    this.ctl = h('div', { class: 'ctl' });
    this.say = h('div', { class: 'caption' });
    this.back = h('button', { type: 'button', class: 'quiet', hidden: true, onclick: () => this.v.home(), text: 'Reset the view' });
    this.cut = h('button', { type: 'button', class: 'switch', hidden: true, role: 'switch', 'aria-checked': 'false', onclick: () => this.slice() });
    this.old = h('button', { type: 'button', class: 'quiet', hidden: true, 'aria-pressed': 'false', onclick: () => this.toggleOld() });
    this.msg = h('div', { class: 'stage-msg', hidden: true });
    this.el = h('section', { class: 'stage', 'aria-label': 'The part' }, h('div', { class: 'stage-main' }, h('div', { class: 'canvas-box' }, this.canvas, this.over, this.tags), this.figure, this.say, this.msg, h('div', { class: 'stage-top' }, this.back, this.old, this.cut)), h('div', { class: 'stage-foot' }, this.ctl, this.tabs));
    this.main = this.el.firstChild; this.gl = webglWorks(); this.pins = {}; this.held = new Set();
    if (this.gl) {
      this.dims = new Dims(this.over, { onPick, fmt: (d) => ({ value: shown(d, d.value), unit: shownUnit(d) }) }); this.dims.floor = 22;
      this.v = new Viewer(this.canvas, { onFrame: () => { this.dims.place(this.v, this.keep()); this.placeTags(); this.back.hidden = !this.v.moved || this.figure.hidden === false || this.mode === 'trial'; this.onFrame?.(); }, onFit: () => this.mode !== 'trial' && (this.view || this.cmp) && this.frame(false) });
      this.canvas.addEventListener('pointermove', (e) => this.probe(e)); this.canvas.addEventListener('pointerleave', () => { if (this.read) this.read.hidden = true; });
    } else this.canvas.hidden = true;
    new ResizeObserver(() => { this.cover(); if (this.fig) this.drawFigure(); }).observe(this.main);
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

  blank() { this.labels = []; this.notches = null; this.tags.replaceChildren(); this.ctl.replaceChildren(); this.say.replaceChildren(); this.fig = null; this.figure.hidden = true; this.read = null; this.el.classList.remove('has-say'); }
  clear() { this.pause(); this.view = this.cmp = null; this.tab = null; this.blank(); this.tabs.replaceChildren(); this.list = []; this.back.hidden = this.old.hidden = this.cut.hidden = true; if (this.gl) { this.v.seq++; this.v.clear(); this.v.clearGhost(); this.dims.set([]); this.v.draw(); } this.canvas.style.visibility = 'hidden'; }
  message(...all) { const kids = all.filter(Boolean); this.msg.hidden = !kids.length; this.msg.replaceChildren(...kids); this.el.classList.toggle('lead', !!this.fig && !!kids.length); if (this.fig) this.drawFigure(); }
  /** the words at the top left of a view: one heading, at most one line, the rest folded away */
  caption(title, line, ...more) { this.say.replaceChildren(...[title ? h('h2', { text: title }) : null, line ? h('p', { text: line }) : null, ...more].filter(Boolean)); this.el.classList.toggle('has-say', !!(title || line)); }
  url = (p) => api.file(this.view.id, p);

  async show(view, prev) {
    const same = this.view?.verb === view.verb && this.view?.parts?.length && !this.cmp;
    this.pause(); this.cmp = null; this.fig = null; this.view = view; this.prev = prev; this.message(); this.sketching = false; this.oldOn = false; this.old_ = false;
    if (!view.parts?.length && !view.sims?.length) { this.clear(); this.view = view; return; }
    const sims = view.sims || [], list = [], of = (k) => sims.filter((s) => s.kind === k), cloth = view.module === 'garment';
    if (view.parts?.length) list.push({ id: 'part', label: cloth ? 'Garment' : 'Part' });
    for (const k of ['stress', 'motion', 'drape', 'chart']) { const l = of(k); if (l.length) list.push({ id: k, label: NAMES[k], sims: l }); else if (k === 'motion' && view.joints?.length) list.push({ id: k, label: NAMES[k] }); }
    if (view.pattern?.pieces?.length) list.push({ id: 'pattern', label: 'Pattern' });
    this.list = list;
    const first = view.parts?.length ? 'part' : of('drape').length ? 'drape' : list[0]?.id;
    if (!same || this.sliced === undefined) this.sliced = !!view.section?.on;
    await this.pick(same && list.some((t) => t.id === this.tab) ? this.tab : first, view.failure?.chart || null, !!same);
  }

  renderTabs() {
    this.tabs.replaceChildren(...(this.list.length > 1 ? this.list.map((t) => { const wait = t.sims?.every((s) => s.state === 'running'); return h('button', { type: 'button', 'aria-pressed': String(t.id === this.tab), onclick: () => this.pick(t.id), text: t.label, class: wait ? 'waiting' : null, title: wait ? 'Still being worked out' : null }); }) : []));
  }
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
    const was = this.tab, sim = t.sims?.find((s) => s.id === (item || this.item)) || t.sims?.[0];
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
    if (id === 'stress') return this.stress(sim, t);
    if (id === 'drape') return this.drape(sim);
    const solid = was === 'part' || was === 'motion';
    if (!solid || !keep || this.shown !== view.id) {
      const slow = setTimeout(() => { if (this.view === view && this.tab === id) this.message(h('p', { class: 'msg-why', text: 'Opening the part' }), h('div', { class: 'run-bar', 'aria-hidden': 'true' })); }, 700), ok = await this.v.showParts(this.solid(view), view.joints, this.url); clearTimeout(slow);
      if (this.view === view && this.tab === id) this.message();
      if (ok === false || this.view !== view || this.tab !== id) return;
      this.shown = view.id;
    }
    this.setDims(view, this.prev); this.canvas.setAttribute('aria-label', `${view.title}: ${view.parts.filter((p) => !p.context).map((p) => `${partName(p.name)} in ${p.material.label}`).join(', ')}. Arrow keys turn it, plus and minus zoom.`);
    const motion = id === 'motion'; this.dims.hide(motion);
    if (motion) this.motion(view); else for (const j of view.joints || []) this.v.setJoint(j.id, j.value);
    if (!(keep && solid) || !this.v.orbit.moved) this.frame(keep || (solid && was !== id));
    this.v.draw();
    this.cut.hidden = !view.section; if (view.section) { this.cut.textContent = view.section.label; this.cut.setAttribute('aria-checked', String(!!this.sliced)); }
    if (!motion) {
      if (this.v.spread) this.caption('', 'Shown side by side, not put together.');
      this.old.hidden = !(this.prev?.parts?.length && this.prev.verb === view.verb); this.old.textContent = 'Show the old shape'; this.old.setAttribute('aria-pressed', 'false');
    }
  }

  // ---- sizes on the part
  /** the switches at the top right, which sizes stay clear of */
  keep() { const o = this.canvas.getBoundingClientRect(); return [this.back, this.old, this.cut, ...this.say.children].filter((b) => !b.hidden).map((b) => b.getBoundingClientRect()).map((r) => [r.left - o.left - 8, r.top - o.top - 4, r.right - o.left + 8, r.bottom - o.top + 4]); }
  /** held sizes marked; sizes only the solver can settle are left off a part that isn't solved */
  local(view, dims, settled = true) {
    const held = (d) => !!d.pin && !!(this.pins[d.pin] || (this.held.has(d.pin) && this.pins[d.pin] !== null));
    return (dims || []).filter((d) => settled || d.input || held(d)).map((d) => ({ ...d, held: held(d) }));
  }
  /** the parts as they are drawn: with the front half cut away when that is asked for */
  solid(view) { return this.sliced && view.section ? view.parts.map((p) => (p.section_glb ? { ...p, glb: p.section_glb, context: false } : p)) : view.parts; }
  async slice() { this.sliced = !this.sliced; const view = this.view; this.cut.setAttribute('aria-checked', String(this.sliced)); await this.v.showParts(this.solid(view), view.joints, this.url); if (this.view === view) this.v.draw(); }
  setDims(view, prev) {
    const list = this.v.spread ? sideDims(view, this.v) : this.local(view, view.dims), before = new Map((prev?.verb === view.verb && !this.v.spread ? this.local(prev, prev.dims) : []).map((d) => [d.id, d.value]));
    this.dims.set(list, before); this.dims.light(this.lit || new Set());
  }
  hold(keys, pins) { const sig = JSON.stringify([[...keys], pins]); this.held = keys; this.pins = pins; if (sig === this.holdSig) return; this.holdSig = sig; if (this.gl && this.tab === 'part' && this.view?.dims && !this.sketching && this.shown === this.view.id && !this.cmp) { this.setDims(this.view, this.prev); this.v.draw(); } }

  frame(glide) {
    if (this.mode === 'pattern') { this.v.pad = { l: 40, r: 40, t: 40, b: 34 }; this.v.fit((this.pieces || []).map((o) => o.at), { az: -Math.PI / 2, elev: 1.5 }, glide); return; }
    if (!this.v.w) { this.v.framed = true; this.v.resize(); return; }
    const w = this.main.clientWidth, H = this.main.clientHeight, wide = w > 860, say = this.el.classList.contains('has-say') && this.say.offsetHeight;
    this.v.pad = this.mode === 'stress' || this.mode === 'motion' ? { l: say && wide ? Math.min(380, w * 0.36) : 60, r: this.mode === 'stress' ? 120 : 60, t: say && !wide ? say + 20 : 26, b: this.mode === 'stress' ? 40 : 30 } : { l: 56, r: 56, t: say ? say + 18 : 18, b: 26 };
    if (w < 700) Object.assign(this.v.pad, { l: 24, r: 24 }); if (H < 420) this.v.pad.b = 20;
    if (this.mode === 'stress' && this.labels?.some((l) => l.load?.kind === 'fixed')) this.v.pad.r = Math.min(240, w * 0.22);
    const pts = this.mode === 'part' ? this.dims.points() : [], view = viewFor(this.mode === 'drape' ? 'drape' : (this.view || this.cmp)?.verb, this.v.ext), o = this.v.orbit, was = { az: o.az, elev: o.elev, dist: o.dist, target: o.target.clone() };
    const how = { travel: this.mode === 'motion' }; this.v.fit(pts, view, false, how);
    if (say && wide && !pts.length && this.v.pad.l > 100) { const beside = this.v.pad, d = o.dist; this.v.pad = { ...beside, l: this.mode === 'stress' ? 96 : 60, t: say + 24 }; this.v.fit(pts, view, false, how); if (o.dist > d) { this.v.pad = beside; this.v.fit(pts, view, false, how); } } // under the words or beside them, whichever shows the part larger
    for (let k = 0; k < 3 && pts.length; k++) { // labels stay on the stage: step back until each has its first place
      const s = this.dims.spill(this.v), p = this.v.pad, up = (x) => (x > 0 ? x + 6 : 0);
      if (Math.max(s.l, s.r, s.t, s.b) <= 0) break;
      this.v.pad = { l: p.l + up(s.l), r: p.r + up(s.r), t: p.t + up(s.t), b: p.b + up(s.b) }; this.v.fit(pts, view, false, how);
    }
    if (glide) { const to = o.home; Object.assign(o, was); o.set(to, true); }
  }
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
      const u = j.kind === 'revolute' ? '°' : 'mm', say = (v) => withUnit(Math.round((jaws ? jaws + v : v) * 10) / 10 || 0, u), out = h('output', { text: say(j.value) }), name = jaws ? 'Gap in the jaws' : partName(j.name);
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
  player(f, label = ['Play', 'Pause']) {
    let t = 0, last = 0;
    const b = h('button', { type: 'button', class: 'play', text: label[0] });
    const tick = (now) => { if (!this.playing) return; t += Math.min(0.05, (now - last) / 1000); last = now; if (f(t) === false) { this.pause(); t = 0; return; } this.playing = requestAnimationFrame(tick); };
    b.onclick = () => { if (this.playing) return this.pause(); b.textContent = label[1]; last = performance.now(); this.playing = requestAnimationFrame(tick); this.stopPlay = () => { b.textContent = label[0]; }; };
    return b;
  }
  pause() { this.v?.pause(); if (this.playing) cancelAnimationFrame(this.playing); this.playing = 0; this.stopPlay?.(); this.stopPlay = null; }

  // ---- stress
  async stress(sim, t) {
    const view = this.view, part = view.parts.find((p) => p.id === sim.part), ok = await this.v.showStress(sim, this.url, part?.pose, { parts: view.parts });
    if (ok === false || this.view !== view || this.item !== sim.id || this.tab !== 'stress') return;
    if (!ok) { this.canvas.style.visibility = 'hidden'; this.message(h('p', { class: 'msg-main', text: 'The stress map couldn’t be opened.' })); return; }
    this.shown = null; this.dims.set([]); this.dims.hide(true);
    this.labels = this.v.loads.slice(0, 8).map((l) => { const el = h('div', { class: `tag ${l.kind}` }, regroup(l.text)); this.tags.append(el); return { load: l, el }; });
    this.read = h('output', { class: 'probe', hidden: true }); this.tags.append(this.read);

    const Y = sim.yield_mpa, c = sim.compare, off = c?.simulated != null && c.formula ? c.simulated / c.formula - 1 : null, sharp = this.v.clipped || sim.peak_mpa > sim.max_mpa * 1.02, cases = sim.cases?.length > 1 ? sim.cases : null;
    const bar = h('div', { class: 'ramp' }), ends = h('div', { class: 'ramp-ends' }), sw = h('button', { type: 'button', class: 'play', 'aria-pressed': 'false', onclick: () => scale(this.v.scale === 'part' ? 'yield' : 'part') });
    let at = this.caseFor(cases), k = at?.scale ?? 1, kind = 'yield'; // the load on show: every number is a straight multiple of the one that was solved
    const words = () => {
      const top = sim.max_mpa * k, pct = Y ? (100 * top) / Y : null, move = sim.max_disp_mm * k, bend = this.v.bend > 1 ? `, drawn ${num(this.v.bend)} times larger` : '', sh = sim.disp || sim.shift, where = sharp ? ', away from the sharp corners' : '';
      this.caption(pct == null ? `${withUnit(top, 'MPa')} at the most` : pct > 100 ? `${num(Math.round(pct))}% of what this metal can take, so it stays bent` : `${pct < 1 ? 'Under 1' : num(Math.round(pct))}% of what would bend it for good`,
        `${at ? `${regroup(at.label)}: ` : ''}${withUnit(top, 'MPa')} at the most${where}${Y ? `; this metal gives way at ${withUnit(Y, 'MPa')}` : ''}.${sh?.value != null ? ` ${regroup(sh.label)} ${withUnit(sh.value * k, sh.unit || 'mm')}${bend}.` : move ? ` The furthest point moves ${move < 0.01 ? `less than ${withUnit(0.01, 'mm')}` : withUnit(move, 'mm')}${bend}.` : ''}${Y && kind === 'part' ? ' The colours are spread over this small range.' : ''}`,
        off != null || sim.note ? h('details', { class: 'working' }, h('summary', { text: 'Compare with the hand calculation' }), off != null ? h('p', { text: `${c.label || 'Stress'}: ${withUnit(c.simulated, c.unit)} simulated, ${withUnit(c.formula, c.unit)} by the formula the check uses. ${Math.abs(off) < 0.01 ? 'They agree to within 1%.' : `The simulation is ${Math.round(Math.abs(off) * 100)}% ${off > 0 ? 'higher' : 'lower'}.`}` }) : null, sim.note ? h('p', { text: regroup(sim.note) }) : null) : null);
    };
    // the same colours on every part, with the place where it bends for good marked; or spread over what this part sees
    const scale = (x) => {
      kind = x; this.v.stressScale(x); const y = this.v.yieldAt, top = this.v.scaleTop * (x === 'part' ? k : 1), mark = (p, text, cls = '') => h('span', { class: cls, style: { left: `${p * 100}%` }, text }); bar.style.setProperty('--ramp', this.v.rampCSS());
      bar.replaceChildren(...[y ? h('i', { class: 'ramp-at', style: { left: `${y * 100}%` } }) : null].filter(Boolean)); ends.replaceChildren(mark(0, '0'), x === 'yield' && y ? mark(y, `${withUnit(Y, 'MPa')}, stays bent`, 'mid') : mark(1, `${withUnit(top, 'MPa')}, the most here`, 'end'));
      sw.setAttribute('aria-pressed', String(x === 'part')); words(); sw.textContent = x === 'part' ? 'Colour up to where it bends' : 'Show small differences';
    };
    const pick = cases && h('div', { class: 'picker', role: 'group', 'aria-label': 'Load' }, cases.map((q) => h('button', { type: 'button', onclick: () => this.setCase(q), text: regroup(q.label), 'aria-pressed': 'false' })));
    const set = (x) => { this.times_ = kind === 'yield' ? 1 : k; this.v.load(x * (kind === 'yield' ? k : 1)); }, go = this.player((s) => { set(1 - (1 - Math.min(1, s / 1.6)) ** 3); return s < 1.6; }, ['Load it again', 'Stop']);
    const loads = () => { for (const l of this.labels) if (l.load && l.load.kind !== 'fixed') { l.raw ??= l.el.textContent; l.el.textContent = l.raw.replace(/(\d[\d,]*(?:\.\d+)?)(?=[\s\u00a0\u2009](?:N|MPa)\b)/, (n) => num(Number(n.replace(/,/g, '')) * k)); } }; // the arrow says the load on show
    this.setCase = (q) => { if (this.item !== sim.id || this.mode !== 'stress') return; this.pause(); at = q; k = q?.scale ?? 1; pick?.querySelectorAll('button').forEach((b, n) => b.setAttribute('aria-pressed', String(cases[n] === q))); scale(kind); loads(); set(1); this.onFrame?.(); };
    this.v.stressScale('auto'); scale(this.v.scaleLow && k * sim.max_mpa < 0.08 * Y || !Y ? 'part' : 'yield'); pick?.querySelectorAll('button').forEach((b, n) => b.setAttribute('aria-pressed', String(cases[n] === at)));
    this.ctl.replaceChildren(...[this.picker(t), pick, h('div', { class: 'legend' }, bar, ends), Y ? sw : null, go].filter(Boolean));
    if (k !== 1) loads(); this.frame(false); if (calm.matches) set(1); else { set(0); go.click(); } this.onFrame?.();
  }
  /** the load the open check is about, or the one that was asked for */
  caseFor(cases) { const l = this.check?.load; if (!cases) return null; return (l && (cases.find((c) => c.id === l.id || c.label === l.label) || cases.find((c) => l.value && c.value && Math.abs(c.value - l.value) < 1))) || cases[0]; }
  /** the open check decides which load the stress is shown at */
  follow(check) { if (this.check?.id === check?.id && this.check === check) return; this.check = check; if (this.mode !== 'stress' || !check) return; const s = this.view?.sims?.find((x) => x.id === this.item), q = this.caseFor(s?.cases?.length > 1 ? s.cases : null); if (q) this.setCase?.(q); }
  /** the stress under the pointer */
  probe(e) {
    if (!this.read || this.mode !== 'stress' || e.buttons) { if (this.read) this.read.hidden = true; return; }
    const r = this.canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, v = this.v.stressAt(x, y); this.read.hidden = !v; if (v) { this.read.textContent = `${v.clipped ? 'over ' : ''}${withUnit(v.mpa * (this.times_ || 1), 'MPa')}`; this.read.style.transform = `translate(${x + 14}px,${y - 30}px)`; }
  }

  placeTags() {
    if (this.notches && this.tab === 'pattern') this.notches.path.setAttribute('d', this.notches.at.map((q) => `M${q.map((a) => { const p = this.v.project(a); return `${p.x.toFixed(1)} ${p.y.toFixed(1)}`; }).join('L')}`).join(''));
    for (const t of this.notches?.text || []) { const p = this.v.project(t.at), q = this.v.project(t.to); t.el.setAttribute('transform', `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)}) rotate(${(Math.atan2(q.y - p.y, q.x - p.x) * 180 / Math.PI).toFixed(1)})`); }
    const taken = [], area = this.v.area, L = area ? area.x0 : 0, W = area ? area.x1 : this.v.w, H = area ? area.y1 : this.v.h, put = (el, x, y) => { el.style.transform = `translate(${x}px,${y}px)`; };
    for (const l of this.labels || []) {
      const el = l.el, w = el.offsetWidth, hh = el.offsetHeight; let bx, by;
      if (l.pts) { const q = l.pts.map((p) => this.v.project(p)), xs = q.map((p) => p.x), ys = q.map((p) => p.y); put(el, (Math.min(...xs) + Math.max(...xs) - w) / 2, Math.min(H - 30, Math.max(...ys) + 10)); continue; } // a version's name stands under it
      if (l.under) { const p = this.v.project(l.under), row = this.labels.filter((o) => o.under).map((o) => this.v.project(o.under).y).filter((y) => Math.abs(y - p.y) < 24); put(el, p.x - w / 2, Math.max(...row) - 2); continue; } // the name of a flat piece
      const { x, y, side } = l.load, P = this.v.screenBox(), held = l.load.kind === 'fixed' && x > P[0] && x < P[2] && y > P[1] && y < P[3]; l.wire ||= held ? this.tags.appendChild(h('i', { class: 'wire' })) : null;
      const away = { left: [-w - 10, -hh / 2], right: [10, -hh / 2], top: [-w / 2, -hh - 8], bottom: [-w / 2, 8] }; [bx, by] = [x + away[side][0], y + away[side][1]];
      if (held) { const right = P[2] + w + 24 < W; bx = right ? P[2] + 16 : P[0] - w - 16; by = y - hh / 2; } // beside the metal, not on it
      if (bx < L + 8 || bx + w > W - 8) { const o = away[side === 'left' ? 'right' : 'left']; if (side === 'left' || side === 'right') { bx = x + o[0]; by = y - hh - 10; } }
      bx = Math.min(W - w - 8, Math.max(L + 8, bx)); by = Math.min(H - hh - 8, Math.max(8, by));
      for (let k = 0; k < 8 && taken.some((t) => bx < t[2] + 8 && bx + w > t[0] - 8 && by < t[3] + 4 && by + hh > t[1] - 4); k++) by += hh + 4;
      taken.push([bx, by, bx + w, by + hh]); put(el, bx, by);
      if (l.wire) { l.wire.hidden = !held; l.wire.style.width = `${Math.max(0, (bx > x ? bx - 2 : bx + w + 2) - x) || Math.max(0, x - bx - w - 2)}px`; put(l.wire, bx > x ? x : bx + w + 2, y); }
    }
  }

  /** the flat pieces as they will be cut, in the real material */
  async cloth(view) {
    this.shown = null; this.canvas.style.visibility = ''; this.dims.set([]); this.dims.hide(true); this.v.pad = { l: 40, r: 40, t: 34, b: 30 };
    const m = (view.sims || []).find((q) => q.kind === 'drape')?.material || view.parts.find((p) => p.material?.double_sided)?.material, out = await this.v.showPattern(view.pattern, { material: m, url: this.url });
    if (this.view !== view || this.tab !== 'pattern') return;
    const of = view.inputs.find((i) => i.show_unit) || {}, n = (x) => num(x / scaleOf({ unit: 'mm', show_unit: of.show_unit })); this.caption('', `${plural(out.length, 'piece')} to cut, all at the same scale.`);
    this.labels = out.map((o) => { const el = h('div', { class: 'tag piece' }, h('b', { text: o.name }), ` ${n(o.size[0])} × ${withUnit(o.size[1] / scaleOf({ unit: 'mm', show_unit: of.show_unit }), of.show_unit || 'mm')}`); this.tags.append(el); return { under: o.at, el }; });
    // the marks that are matched up when it's sewn, drawn over the picture
    const ns = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), path = document.createElementNS(ns.namespaceURI, 'path'); ns.setAttribute('class', 'notches'); ns.setAttribute('aria-hidden', 'true'); ns.append(path); this.tags.append(ns);
    this.notches = { path, at: view.pattern.pieces.filter((p) => p.outline?.length > 2).flatMap((p, n) => { const o = out[n]?.box; if (!o || !p.notches?.length) return []; const dx = o[0] - Math.min(...p.outline.map((a) => a[0])), dy = o[1] - Math.min(...p.outline.map((a) => a[1])); return p.notches.map((q) => q.map(([x, y]) => [x + dx, y + dy, 2])); }) };
    // two edges sewn together carry the same letter, and how long the seam is
    this.notches.text = view.pattern.pieces.filter((p) => p.outline?.length > 2).flatMap((p, k) => { const o = out[k]?.box; if (!o || !p.marks?.length) return []; const dx = o[0] - Math.min(...p.outline.map((a) => a[0])), dy = o[1] - Math.min(...p.outline.map((a) => a[1])); return p.marks.map((q) => { const el = document.createElementNS(ns.namespaceURI, 'text'), r = q.turn * Math.PI / 180, x = q.at[0] + dx, y = q.at[1] + dy; el.textContent = q.text.replace(/[\d.]+ cm$/, (c) => withUnit(parseFloat(c) * 10 / scaleOf({ unit: 'mm', show_unit: of.show_unit }), of.show_unit || 'mm')); ns.append(el); return { el, at: [x, y, 2], to: [x + 20 * Math.cos(r), y + 20 * Math.sin(r), 2] }; }); });
    this.pieces = out; this.frame(false); this.v.draw(); this.onFrame?.();
  }

  // ---- cloth
  async drape(sim) {
    const view = this.view, ok = await this.v.showDrape(sim, this.url);
    if (ok === false || this.view !== view || this.item !== sim.id) return;
    this.shown = null; this.dims.set([]); this.dims.hide(true); if (!ok) return; this.frame(false);
    const n = sim.frames?.length || 0; if (!n) return;
    const dt = sim.dt || 1 / 24, cache = [], get = (i) => (cache[i] ||= fetch(this.url(sim.frames[i])).then((r) => r.arrayBuffer()));
    const r = h('input', { type: 'range', min: 0, max: n - 1, step: 1, value: n - 1, 'aria-label': 'Time in the drape' }); let want = n - 1;
    const set = async (i) => { want = i; r.value = i; r.style.setProperty('--at', `${(100 * i) / Math.max(1, n - 1)}%`); const b = await get(i).catch(() => null); if (b && want === i && this.tab === 'drape' && this.item === sim.id) this.v.clothFrame(b); };
    r.addEventListener('input', () => { this.pause(); set(Number(r.value)); });
    const go = this.player((t) => { const i = Math.min(n - 1, Math.max(0, Math.floor(t / Math.max(dt, 2.4 / n)))); if (i !== want) set(i); get(Math.min(n - 1, i + 4)); return i < n - 1; }, ['Drape it again', 'Stop']);
    this.ctl.replaceChildren(...[go, h('div', { class: 'slide' }, h('span', { text: 'Falling into place' }), r), sim.strain?.url ? this.stretched(sim.strain, () => { this.pause(); set(n - 1); }) : null].filter(Boolean)); r.style.setProperty('--at', '100%');
    if (!calm.matches) go.click();
  }
  /** a switch that colours the finished drape by how far each place is stretched */
  stretched(q, still) {
    const top = Math.max(1, Math.ceil(q.p95)), legend = h('div', { class: 'legend', hidden: true }, h('div', { class: 'ramp', style: { '--ramp': this.v.rampCSS() } }), h('div', { class: 'ramp-ends' }, h('span', { style: { left: 0 }, text: 'no stretch' }), h('span', { class: 'end', style: { left: '100%' }, text: `${top}% or more` })));
    let on = false, own = null; const tint = new Color(), stops = this.v.rampCSS().match(/#[0-9a-f]{6}/gi).map((c) => new Color(c)), view = this.view, b = h('button', { type: 'button', class: 'play', 'aria-pressed': 'false', text: 'Show the stretch' });
    b.onclick = async () => {
      on = !on; const V = this.v, cloth = V.cloth || [], each = (f) => cloth.forEach((g, i) => { const m = V.parts.get(`cloth${i}`)?.children[0]; if (m) f(m, g, i); });
      if (on && !own) { const f = await fetch(this.url(q.url)).then((r) => (r.ok ? r.arrayBuffer() : null)).catch(() => null); if (!f || this.view !== view || this.tab !== 'drape') return; const all = new Float32Array(f); let at = 0; own = []; each((m, g, i) => { const c = g.getAttribute('position').count, A = g.getAttribute('position').constructor; const rgb = new Float32Array(3 * c); for (let k = 0; k < c; k++) { const t = Math.min(0.9999, Math.max(0, all[at + k] / top)) * (stops.length - 1), j = Math.floor(t); tint.copy(stops[j]).lerp(stops[j + 1], t - j).toArray(rgb, 3 * k); } g.setAttribute('color', new A(rgb, 3)); at += c; own[i] = m.material; }); }
      if (on) { still(); const mat = new MeshStandardMaterial({ vertexColors: true, roughness: 0.7, side: 2 }); each((m) => { m.material = mat; }); } else each((m, _, i) => { m.material = own[i]; });
      b.textContent = on ? 'Show the leather' : 'Show the stretch'; if (on && view.sims.find((s) => s.kind === 'drape')?.material?.id === 'cloth') b.textContent = 'Show the cloth'; b.setAttribute('aria-pressed', String(on)); legend.hidden = !on; V.draw();
    };
    return h('div', { class: 'stretch' }, b, legend);
  }
  /** the cloth falling while it is being worked out: each frame is the solver's own */
  async liveStart(d, url) {
    if (!this.gl) return; this.pause(); this.mode = 'drape'; this.tab = 'live'; this.list = []; this.tabs.replaceChildren(); this.blank(); this.back.hidden = true; this.canvas.style.visibility = '';
    this.shown = null; this.dims.set([]); this.dims.hide(true);
    if (await this.v.showDrape({ glb: d.glb, body_glb: d.body, material: d.material }, url)) { this.v.pad = { l: 64, r: 64, t: 24, b: 30 }; this.v.fit([], viewFor('drape', this.v.ext), false); this.v.draw(); }
  }
  async liveFrame(d, url) {
    this.liveAt = d.i; const b = await fetch(url(d.url)).then((r) => r.arrayBuffer()).catch(() => null);
    if (b && this.tab === 'live' && this.liveAt === d.i && this.v.cloth) this.v.clothFrame(b);
  }

  drawFigure() {
    const W = this.figure.clientWidth, H = this.figure.clientHeight; if (!W || !H) return;
    if (this.fig === 'pattern' && !this.view?.pattern?.pieces) return;
    if (this.fig === 'pattern') { this.figure.replaceChildren(h('p', { class: 'fig-note top', text: `${plural(this.view.pattern.pieces.length, 'piece')} to cut, all at the same scale.` }), pattern(this.view.pattern, W, H, this.view.inputs?.some((i) => i.show_unit === 'cm'))); return; }
    const one = this.el.classList.contains('lead'), note = this.fig.note;
    this.figure.replaceChildren(h('div', { class: 'fig-head' }, h('h2', { class: one ? 'fig-title quiet-title' : 'fig-title', text: this.fig.title }), note ? h('p', { class: 'fig-note', text: note }) : ''));
    const top = this.figure.firstChild.offsetHeight; this.figure.append(chart(this.fig, Math.min(W - 2 * parseFloat(getComputedStyle(this.figure).paddingLeft), 1200), Math.max(200, Math.min(H - top - 44, 640))));
  }

  // ---- shapes that haven't been checked
  /** a quick rebuild while a number is moving: shape only, over an outline of the one on screen before */
  async preview(p) {
    if (!this.gl || !this.view) return;
    const base = this.view, parts = p.parts.map((q) => ({ ...q, material: q.material || base.parts.find((b) => b.id === q.id)?.material }));
    if (this.tab !== 'part') { await this.pick('part'); if (this.view !== base) return; }
    this.sketching = true; const joints = p.joints || base.joints, ok = await this.v.preview(parts, { ghost: true, joints, url: this.url });
    if (!ok || this.view !== base || !this.sketching) return;
    this.shown = null; this.old.hidden = true; this.caption('', ''); this.dims.set(this.local(base, p.dims, false), new Map(this.local(base, base.dims).map((d) => [d.id, d.value]))); this.dims.light(this.lit || new Set()); this.dims.hide(false);
    const q = this.v.screenBox(); if (!this.v.orbit.moved && (q[0] < 8 || q[1] < 4 || q[2] > this.v.w - 8 || q[3] > this.v.h - 20)) this.frame(true); this.v.draw();
  }
  /** back to the solved part */
  async unsketch() { if (!this.sketching) return; this.sketching = false; this.v?.clearGhost(); this.shown = null; if (this.view?.parts?.length) await this.pick('part', null, true); }

  /** a part whose new shape can't be drawn ahead of its checks keeps the old one, and says so */
  before(on) { if (this.old_ === on || (this.tab !== 'part' && on)) return; this.old_ = on; if (this.tab === 'part') this.caption('', on ? 'The shape from before your change. It’s drawn again when you solve.' : ''); this.v.draw(); }

  async toggleOld() {
    const on = !this.oldOn, view = this.view, prev = this.prev; this.oldOn = on;
    if (on) await this.over_(prev, view); else await this.v.showParts(this.solid(view), view.joints, this.url);
    if (this.view !== view) return; this.setDims(view, prev); this.old.textContent = on ? 'Hide the old shape' : 'Show the old shape'; this.old.setAttribute('aria-pressed', String(on)); this.v.draw();
  }
  async over_(a, b) { const url = (x) => x; await this.v.showParts(fullPaths(a), a.joints, url); return this.v.preview(fullPaths(b), { ghost: true, joints: b.joints, url }); }

  /** two versions, one over the other or next to each other at the same scale */
  async compare(a, b, how) {
    if (!this.gl) return; this.pause(); this.blank(); this.message(); this.cmp = b; this.mode = 'compare'; this.tab = null; this.shown = null; this.sketching = false; this.old.hidden = true; this.canvas.style.visibility = ''; this.tabs.replaceChildren();
    this.cut.hidden = true; this.v.clearGhost(); this.dims.set([]); this.dims.hide(true);
    const names = this.cmpNames || ['before', 'now'];
    if (how === 'over') { await this.over_(a, b); this.caption('', `Solid: ${names[1].toLowerCase()}. Outline: ${names[0].toLowerCase()}.`); } else {
      const A = fullPaths(a), B = fullPaths(b), box = (l) => l.reduce((o, p) => { for (let i = 0; i < 2; i++) for (let k = 0; k < 3; k++) { const x = p.pose[4 * k] * p.bbox[i][0] + p.pose[4 * k + 1] * p.bbox[i][1] + p.pose[4 * k + 2] * p.bbox[i][2] + p.pose[4 * k + 3]; o[0][k] = Math.min(o[0][k], x); o[1][k] = Math.max(o[1][k], x); } return o; }, [[1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]]);
      const v0 = viewFor(b.verb, { x: 1, y: 1, z: 1 }), rx = -Math.sin(v0.az), ry = Math.cos(v0.az), ax = Math.abs(rx) > Math.abs(ry) ? 0 : 1, sg = (ax ? ry : rx) > 0 ? 1 : -1, ba = box(A), bb = box(B), gap = 0.18 * Math.max(...[0, 1, 2].map((k) => bb[1][k] - bb[0][k])); // apart along whichever way runs across the screen
      const by = sg > 0 ? ba[1][ax] - bb[0][ax] + gap : ba[0][ax] - bb[1][ax] - gap, move = (p, d) => { const q = [...p.pose]; q[4 * ax + 3] += d; return q; };
      await this.v.showParts([...A.map((p) => ({ ...p, id: `a-${p.id}` })), ...B.map((p) => ({ ...p, id: `b-${p.id}`, pose: move(p, by) }))], [], (x) => x);
      const far = (q, d) => [0, 1, 2, 3, 4, 5, 6, 7].map((n) => [0, 1, 2].map((k) => q[(n >> k) & 1][k] + (k === ax ? d : 0)));
      this.labels = [[far(ba, 0), names[0]], [far(bb, by), names[1]]].map(([pts, text]) => { const el = h('div', { class: 'tag name', text }); this.tags.append(el); return { pts, at: pts[0], el, kind: 'name' }; });
    }
    if (this.cmp === b) { this.frame(false); this.v.draw(); }
  }

  /** the shape a new request will have, drawn while its checks are still running */
  async early(p, base, still) {
    if (!this.gl) return;
    const url = (f) => api.file(base.id, f), ok = await this.v.showParts(p.parts.map((q) => ({ ...q, material: q.material || base.parts.find((b) => b.id === q.id)?.material })), p.joints || base.joints, url);
    if (!ok || !still()) return;
    this.canvas.style.visibility = ''; this.mode = 'part'; this.shown = null; const v = this.view; this.view = { verb: base.verb, module: base.module, inputs: base.inputs };
    this.dims.set(this.local(this.view, p.dims, false)); this.dims.hide(false); this.v.resize(); this.frame(false); this.view = v; this.v.framed = true; this.v.draw();
    this.caption('', 'A first shape. Only the sizes you asked for are settled.');
  }
  /** the frame the search is trying, drawn from the sizes it reports */
  trial(sizes) {
    if (!this.gl) return;
    this.canvas.style.visibility = ''; this.mode = 'trial'; this.dims.hide(true);
    if (this.v.showFrame(sizes)) { this.v.pad = { l: 80, r: 80, t: 40, b: 40 }; this.v.resize(); this.v.fit([], viewFor('clamp', this.v.ext), false); }
  }
  light(keys) { this.lit = keys; if (this.gl) this.dims.light(keys); }
}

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
