// The object: the 3D part with its dimensions, and the simulations that were run on it, one at a time.
import { api } from './api.js';
import { chart, pattern } from './charts.js';
import { calm, h } from './dom.js';
import { num, plural } from './format.js';
import { partName } from './plain.js';
import { Dims } from './view3d/dims.js';
import { RAMP_CSS } from './view3d/studio.js';
import { Viewer, viewFor, webglWorks } from './view3d/viewer.js';

export class Stage {
  constructor({ onPick }) {
    this.canvas = h('canvas', { tabindex: 0, role: 'img', 'aria-label': 'The part' });
    this.over = h('div', { class: 'over' });
    this.tags = h('div', { class: 'tags' });
    this.figure = h('div', { class: 'figure', hidden: true });
    this.tabs = h('div', { class: 'tabs', role: 'group', 'aria-label': 'What to look at' });
    this.ctl = h('div', { class: 'ctl' });
    this.back = h('button', { type: 'button', class: 'quiet back', hidden: true, onclick: () => this.v.orbit.reset(), text: 'Reset the view' });
    this.msg = h('div', { class: 'stage-msg', hidden: true });
    this.el = h('section', { class: 'stage', 'aria-label': 'The part' }, h('div', { class: 'canvas-box' }, this.canvas, this.over, this.tags), this.figure, this.msg, this.back, h('div', { class: 'stage-foot' }, this.tabs, this.ctl));
    this.gl = webglWorks();
    if (this.gl) {
      this.dims = new Dims(this.over, { onPick });
      this.v = new Viewer(this.canvas, { onFrame: () => { this.dims.place(this.v); this.placeTags(); this.back.hidden = !this.v.orbit.moved || this.mode === 'chart' || this.mode === 'trial'; }, onFit: () => this.mode !== 'trial' && this.view && this.frame(false) });
    } else this.canvas.hidden = true;
    new ResizeObserver(() => { if (this.fig) this.drawFigure(); }).observe(this.el);
    document.addEventListener('visibilitychange', () => { if (document.hidden) this.pause(); });
  }

  clear() { this.pause(); this.view = null; this.tab = null; this.fig = null; this.tags.replaceChildren(); this.tabs.replaceChildren(); this.ctl.replaceChildren(); this.figure.hidden = true; this.back.hidden = true; if (this.gl) { this.v.seq++; this.v.clear(); this.dims.set([]); this.v.draw(); } this.canvas.style.visibility = 'hidden'; }
  message(...all) { const kids = all.filter(Boolean); this.msg.hidden = !kids.length; this.msg.replaceChildren(...kids); this.el.classList.toggle('lead', !!this.fig && !!kids.length); if (this.fig) this.drawFigure(); }

  async show(view, prev) {
    const same = this.view?.verb === view.verb && this.view?.parts?.length;
    this.pause(); this.view = view; this.prev = prev; this.message();
    if (!view.parts?.length && !view.sims?.length) { this.clear(); this.view = view; return; }
    const sims = view.sims || [], tabs = [];
    if (view.parts?.length) tabs.push({ id: 'part', label: view.module === 'garment' ? 'The garment' : view.parts.length > 1 ? 'The parts' : 'The part' });
    for (const s of sims) tabs.push({ id: s.id, label: s.title, sim: s, wait: s.state === 'running' });
    if (view.joints?.length && !sims.some((s) => s.kind === 'motion')) tabs.push({ id: 'motion', label: 'Motion' });
    if (view.pattern?.pieces?.length) tabs.push({ id: 'pattern', label: 'Flat pattern' });
    this.list = tabs;
    const first = view.parts?.length ? null : sims.find((s) => s.kind === 'drape');
    await this.pick(same && tabs.some((t) => t.id === this.tab) ? this.tab : first ? first.id : tabs[0]?.id, !!same);
  }

  renderTabs() {
    this.tabs.replaceChildren(...(this.list.length > 1 ? this.list.map((t) => h('button', { type: 'button', 'aria-pressed': String(t.id === this.tab), onclick: () => this.pick(t.id), text: t.label.split(':')[0], class: t.wait ? 'waiting' : null, title: t.wait ? 'Still being worked out' : null })) : []));
  }
  /** a simulation landed after the verdict */
  arrived(sim) {
    const t = this.list?.find((x) => x.id === sim.id); if (!t) return;
    t.sim = sim; t.wait = false; this.view.sims = this.view.sims.map((s) => (s.id === sim.id ? sim : s)); this.renderTabs(); if (this.tab === sim.id) { this.message(); this.pick(sim.id); }
  }
  url = (p) => api.file(this.view.id, p);

  async pick(id, keep = false) {
    const t = this.list.find((x) => x.id === id), view = this.view;
    if (!t) return;
    const was = this.tab; this.pause(); this.message(); this.tab = id; this.renderTabs(); this.ctl.replaceChildren(); this.tags.replaceChildren(); this.labels = []; this.fig = null; this.figure.hidden = true;
    const kind = t.sim?.kind || id; this.mode = kind;
    if (kind === 'chart' || kind === 'pattern') {
      this.fig = t.sim || 'pattern'; this.canvas.style.visibility = 'hidden'; this.dims?.hide(true); this.back.hidden = true; this.figure.hidden = false; this.drawFigure(); return;
    }
    if (!this.gl) { this.message(h('p', { class: 'msg-main', text: 'This browser can’t show 3D.' }), h('p', { text: 'The checks, charts and files are all still here. Turning on graphics acceleration in the browser’s settings usually brings the picture back.' })); return; }
    this.message();
    if (t.sim?.state === 'running' || t.sim?.state === 'failed') {
      this.canvas.style.visibility = 'hidden'; this.dims.hide(true); this.shown = null; const on = t.sim.state === 'running';
      this.message(h('p', { class: 'msg-main', text: on ? 'Working out where the stress goes.' : 'This simulation didn’t finish.' }), h('p', { class: 'msg-why', text: on ? 'The checks are already done. This picture is a second, slower look at the same part, and it will appear here when it’s ready.' : t.sim.note || 'The checks don’t depend on it.' }), on ? h('div', { class: 'run-bar', 'aria-hidden': 'true' }) : null); return;
    }
    this.canvas.style.visibility = '';
    if (kind === 'stress') return this.stress(t.sim);
    if (kind === 'drape') return this.drape(t.sim);
    const solid = was === 'part' || was === 'motion';
    if (!solid || !keep || this.shown !== view.id) {
      const ok = await this.v.showParts(view.parts, view.joints, this.url);
      if (ok === false && this.v.seq) { if (this.view !== view) return; }
      if (this.view !== view) return;
      this.shown = view.id;
    }
    const dims = this.v.spread ? sideDims(view, this.v) : view.dims, before = new Map((this.prev?.verb === view.verb && !this.v.spread ? this.prev.dims || [] : []).map((d) => [d.id, d.value]));
    this.dims.set(dims, before); this.dims.light(this.lit || new Set());
    this.canvas.setAttribute('aria-label', `${view.title}: ${view.parts.map((p) => `${partName(p.name)} in ${p.material.label}`).join(', ')}. Arrow keys turn it, plus and minus zoom.`);
    const motion = kind === 'motion'; this.dims.hide(motion);
    if (!(keep && solid) || !this.v.orbit.moved) this.frame(keep || (solid && was !== id));
    this.v.draw();
    if (motion) this.motion(view); else for (const j of view.joints || []) this.v.setJoint(j.id, j.value);
    if (!motion) this.caption(view);
  }

  frame(glide) {
    if (!this.v.w) { this.v.framed = true; this.v.resize(); return; }
    const w = this.el.clientWidth;
    this.v.pad = w < 700 ? { l: 30, r: 30, t: 24, b: 96 } : this.mode === 'stress' ? { l: 90, r: Math.min(360, w * 0.3), t: 40, b: 84 } : { l: 64, r: 64, t: 22, b: Math.max(84, this.tabs.offsetHeight + 46) };
    this.dims && (this.dims.floor = this.tabs.parentNode.offsetHeight + (w < 700 ? 20 : 34));
    const pts = this.mode === 'part' ? this.dims.points() : [], view = viewFor(this.mode === 'drape' ? 'drape' : this.view.verb, this.v.ext), o = this.v.orbit, was = { az: o.az, elev: o.elev, dist: o.dist, target: o.target.clone() };
    this.v.fit(pts, view, false);
    for (let k = 0; k < 3 && pts.length; k++) { // labels stay on the stage: step back until each has its first place
      const s = this.dims.spill(this.v), p = this.v.pad, up = (x) => (x > 0 ? x + 6 : 0);
      if (Math.max(s.l, s.r, s.t, s.b) <= 0) break;
      this.v.pad = { l: p.l + up(s.l), r: p.r + up(s.r), t: p.t + up(s.t), b: p.b + up(s.b) }; this.v.fit(pts, view, false);
    }
    if (glide) { const to = o.home; Object.assign(o, was); o.set(to, true); }
  }

  caption(view) {
    const t = this.v.spread ? 'Shown side by side, not assembled.' : '';
    this.ctl.replaceChildren(t ? h('p', { class: 'cap', text: t }) : '');
  }

  // ---- motion: the travel the checks were run over
  motion(view) {
    const rows = view.joints.filter((j) => !j.ratio_of).map((j) => {
      const u = j.kind === 'revolute' ? '°' : ' mm', out = h('output', { text: `${num(j.value)}${u}` });
      const r = h('input', { type: 'range', min: j.min, max: j.max, step: (j.max - j.min) / 400, value: j.value, 'aria-label': partName(j.name) });
      const set = (v) => { r.value = v; r.style.setProperty('--at', `${(100 * (v - j.min)) / (j.max - j.min)}%`); out.textContent = `${num(Math.round(v * 10) / 10)}${u}`; this.v.setJoint(j.id, Number(v)); };
      r.addEventListener('input', () => { this.pause(); set(Number(r.value)); }); set(j.value);
      return { j, set, el: h('div', { class: 'slide' }, h('span', { text: partName(j.name) }), r, out) };
    });
    for (const q of rows) q.phase = Math.acos(1 - 2 * Math.min(1, Math.max(0, (q.j.value - q.j.min) / (q.j.max - q.j.min || 1)))); // start from where it stands
    const go = this.player((t) => { rows.forEach((q, n) => q.set(q.j.min + ((1 - Math.cos(t * (1.1 + n * 0.45) + q.phase)) / 2) * (q.j.max - q.j.min))); });
    this.ctl.replaceChildren(go, h('div', { class: 'slides' }, rows.slice(0, 4).map((r) => r.el)));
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
  pause() { if (this.playing) cancelAnimationFrame(this.playing); this.playing = 0; this.stopPlay?.(); this.stopPlay = null; }

  // ---- stress
  async stress(sim) {
    const view = this.view, part = view.parts.find((p) => p.id === sim.part), ok = await this.v.showStress(sim, this.url, part?.pose);
    if (ok === false || this.view !== view || this.tab !== sim.id) return;
    if (!ok) { this.canvas.style.visibility = 'hidden'; this.message(h('p', { class: 'msg-main', text: 'The stress map couldn’t be opened.' })); return; }
    this.shown = null; this.dims.set([]); this.dims.hide(true); this.frame(false);
    const P = part?.pose, at = (p) => (P ? [0, 4, 8].map((r) => P[r] * p[0] + P[r + 1] * p[1] + P[r + 2] * p[2] + P[r + 3]) : p), dir = (p) => (P ? [0, 4, 8].map((r) => P[r] * p[0] + P[r + 1] * p[1] + P[r + 2] * p[2]) : p);
    this.labels = [...(sim.loads || []).slice(0, 5).map((l) => ({ at: at(l.at), vec: l.vec && l.kind !== 'torque' ? dir(l.vec) : null, text: l.label, kind: 'load' })), ...(sim.fixed || []).slice(0, 4).map((l) => ({ at: at(l.at), text: l.label, kind: 'fixed' }))].map((l) => { const el = h('div', { class: `tag ${l.kind}` }, l.text); this.tags.append(el); return { ...l, el }; });
    const pct = sim.yield_mpa ? Math.round((100 * sim.max_mpa) / sim.yield_mpa) : null;
    const out = h('output', {}), r = h('input', { type: 'range', min: 0, max: 100, step: 1, 'aria-label': 'How much of the load is on' });
    const set = (k) => { r.value = k * 100; r.style.setProperty('--at', `${k * 100}%`); out.textContent = `${Math.round(k * 100)}%`; this.v.load(k); };
    r.addEventListener('input', () => { this.pause(); set(r.value / 100); });
    const go = this.player((t) => { set(Math.min(1, 1 - (1 - Math.min(1, t / 1.6)) ** 3)); return t < 1.6; }, ['Load it again', 'Stop']);
    this.ctl.replaceChildren(h('div', { class: 'stack' }, h('div', { class: 'legend' }, h('div', { class: 'ramp', style: { background: RAMP_CSS } }), h('div', { class: 'ramp-ends' }, h('span', { text: 'No stress' }), h('span', { text: `${num(sim.max_mpa)} MPa` })),
      h('p', { text: [pct != null ? (pct > 100 ? `That’s ${pct}% of what this metal can take, so it would stay bent.` : `${sim.peak_mpa > sim.max_mpa * 1.02 ? 'Away from its sharp inside corners, the' : 'The'} highest stress is ${pct}% of what would bend this metal for good.`) : '', sim.max_disp_mm ? ` It moves ${num(sim.max_disp_mm)} mm, drawn ${this.v.bend} times larger.` : ''].join('') }), beside(sim)),
    h('div', { class: 'slide' }, h('span', { text: 'Load' }), r, out), go));
    if (calm.matches) set(1); else { set(0); go.click(); }
  }

  placeTags() {
    const taken = [];
    for (const l of this.labels || []) {
      const p = this.v.project(l.at); let x = p[0], y = p[1], d = [0, -1];
      if (l.vec) { const n = Math.hypot(...l.vec) || 1, q = this.v.project(l.at.map((a, i) => a + (l.vec[i] / n) * this.v.size * 0.2)), m = Math.hypot(q[0] - x, q[1] - y) || 1; d = [(q[0] - x) / m, (q[1] - y) / m]; }
      const w = l.el.offsetWidth, hh = l.el.offsetHeight, ang = (Math.atan2(d[1], d[0]) * 180) / Math.PI, sgn = l.vec ? -1 : 1;
      const far = (l.vec ? 48 : 12) + Math.abs(d[0]) * (w / 2) + Math.abs(d[1]) * (hh / 2);
      let bx = x + sgn * d[0] * far - w / 2, by = y + sgn * d[1] * far - hh / 2;
      bx = Math.min(this.v.w - w - 8, Math.max(8, bx)); by = Math.min(this.v.h - hh - 90, Math.max(8, by));
      for (let k = 0; k < 8 && taken.some((t) => bx < t[2] + 8 && bx + w > t[0] - 8 && by < t[3] + 6 && by + hh > t[1] - 6); k++) by += hh + 6;
      taken.push([bx, by, bx + w, by + hh]); l.el.style.transform = `translate(${bx}px,${by}px)`;
      if (!l.pin) { l.pin = h('span', { class: `pin ${l.kind}` }); this.tags.append(l.pin); }
      l.pin.style.transform = `translate(${x}px,${y}px) rotate(${ang}deg)`;
    }
  }

  // ---- cloth
  async drape(sim) {
    const view = this.view, ok = await this.v.showDrape(sim, this.url);
    if (ok === false || this.view !== view || this.tab !== sim.id) return;
    this.shown = null; this.dims.set([]); this.dims.hide(true); if (!ok) return; this.frame(false);
    const n = sim.frames?.length || 0; if (!n) return;
    const dt = sim.dt || 1 / 24, cache = [], get = (i) => (cache[i] ||= fetch(this.url(sim.frames[i])).then((r) => r.arrayBuffer()));
    const r = h('input', { type: 'range', min: 0, max: n - 1, step: 1, value: n - 1, 'aria-label': 'Time in the drape' }); let want = n - 1;
    const set = async (i) => { want = i; r.value = i; r.style.setProperty('--at', `${(100 * i) / Math.max(1, n - 1)}%`); const b = await get(i).catch(() => null); if (b && want === i && this.tab === sim.id) this.v.clothFrame(b); };
    r.addEventListener('input', () => { this.pause(); set(Number(r.value)); });
    const go = this.player((t) => { const i = Math.min(n - 1, Math.max(0, Math.floor(t / Math.max(dt, 2.4 / n)))); if (i !== want) set(i); get(Math.min(n - 1, i + 4)); return i < n - 1; }, ['Drape it again', 'Stop']);
    this.ctl.replaceChildren(go, h('div', { class: 'slides' }, h('div', { class: 'slide' }, h('span', { text: 'Falling into place' }), r))); r.style.setProperty('--at', '100%');
    if (!calm.matches) go.click();
  }
  /** the cloth falling while it is being worked out: each frame is the solver's own */
  async liveStart(d, url) {
    if (!this.gl) return; this.pause(); this.mode = 'drape'; this.tab = 'live'; this.list = []; this.tabs.replaceChildren(); this.ctl.replaceChildren(); this.tags.replaceChildren(); this.fig = null; this.figure.hidden = true; this.back.hidden = true; this.canvas.style.visibility = '';
    this.shown = null; this.dims.set([]); this.dims.hide(true);
    if (await this.v.showDrape({ glb: d.glb, body_glb: d.body, material: d.material }, url)) { this.v.pad = { l: 64, r: 64, t: 30, b: 60 }; this.v.fit([], viewFor('drape', this.v.ext), false); this.v.draw(); }
  }
  async liveFrame(d, url) {
    this.liveAt = d.i; const b = await fetch(url(d.url)).then((r) => r.arrayBuffer()).catch(() => null);
    if (b && this.tab === 'live' && this.liveAt === d.i && this.v.cloth) this.v.clothFrame(b);
  }

  drawFigure() {
    const W = this.figure.clientWidth, H = this.figure.clientHeight; if (!W || !H) return;
    if (this.fig === 'pattern') { this.figure.replaceChildren(pattern(this.view.pattern, W, H)); this.ctl.replaceChildren(h('p', { class: 'cap', text: `${plural(this.view.pattern.pieces.length, 'piece')} to cut, all at the same scale.` })); } else this.figure.replaceChildren(h('h2', { class: 'fig-title', text: this.fig.title }), this.fig.note ? h('p', { class: 'fig-note', text: this.fig.note }) : '', chart(this.fig, Math.min(W - 80, 1100), Math.min(H - (this.fig.note ? 210 : 170), 620)));
  }

  /** a quick rebuild while a number is moving: shape only, no checks */
  async preview(p) {
    if (!this.gl || this.tab !== 'part' || !this.view) return;
    const base = this.view, parts = p.parts.map((q) => ({ ...q, material: q.material || base.parts.find((b) => b.id === q.id)?.material }));
    const ok = await this.v.showParts(parts, p.joints || base.joints, this.url);
    if (ok && this.view === base) { this.shown = null; this.dims.set(p.dims || [], new Map((base.dims || []).map((d) => [d.id, d.value]))); this.dims.hide(false); const q = this.v.screenBox(); if (!this.v.orbit.moved && (q[0] < 8 || q[1] < 4 || q[2] > this.v.w - 8 || q[3] > this.v.h - 70)) this.frame(true); this.v.draw(); }
  }
  /** the shape a new request will have, drawn while its checks are still running */
  async early(p, base, still) {
    if (!this.gl) return;
    const url = (f) => api.file(base.id, f), ok = await this.v.showParts(p.parts.map((q) => ({ ...q, material: q.material || base.parts.find((b) => b.id === q.id)?.material })), p.joints || base.joints, url);
    if (!ok || !still()) return;
    this.canvas.style.visibility = ''; this.mode = 'early'; this.shown = null; this.dims.set([]); this.dims.hide(true);
    this.mode = 'part'; const v = this.view; this.view = { verb: base.verb }; this.v.resize(); this.frame(false); this.view = v; this.v.framed = true; this.v.draw();
    this.ctl.replaceChildren(h('p', { class: 'cap', text: 'A first shape, built on the last one like it. The final sizes are still being worked out.' }));
  }
  /** the frame the search is trying, drawn from the sizes it reports */
  trial(sizes, label) {
    if (!this.gl) return;
    this.canvas.style.visibility = ''; this.mode = 'trial'; this.dims.hide(true);
    if (this.v.showFrame(sizes)) { this.v.pad = { l: 80, r: 80, t: 40, b: 90 }; this.v.resize(); this.v.fit([], viewFor('clamp', this.v.ext), false); }
    this.ctl.replaceChildren(h('p', { class: 'cap', text: label }));
  }
  light(keys) { this.lit = keys; if (this.gl) { this.dims.light(keys); } }
}

/** the simulation set beside the record's own hand calculation */
function beside(sim) {
  const c = sim.compare; if (!c || c.simulated == null || c.formula == null) return null;
  return h('p', { title: c.label || null, text: `The formula used in the checks gives ${num(c.formula)} ${c.unit}. This simulation gives ${num(c.simulated)}.` });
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
