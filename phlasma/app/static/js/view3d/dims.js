// Dimension lines and their labels, laid over the render. Lines are SVG, labels are HTML. A label sits beside the part, never on it,
// keeps its place while the view turns until that place stops working, and points at what it measures with a thin line when it has to stand off.
import { h, s } from '../dom.js';
import { num } from '../format.js';
import { Vector3 as V3 } from '/vendor/three.module.js';
import './look.js';

const hit = (a, b, g = 5) => a[0] < b[2] + g && a[2] > b[0] - g && a[1] < b[3] + g && a[3] > b[1] - g;
const f1 = (x) => x.toFixed(1), L = (x0, y0, x1, y1) => `M${f1(x0)} ${f1(y0)}L${f1(x1)} ${f1(y1)}`;
const boxAt = (x, y, it) => [x - it.w / 2, y - it.hh / 2, x + it.w / 2, y + it.hh / 2];

/** is this the size a change is about? A thickness asked for in words goes by its own name */
export const isFor = (d, key) => d.input === key || d.pin === key || (key === 'thick' && d.label === 'Thickness');

export class Dims {
  constructor(layer, { onPick, fmt } = {}) {
    this.svg = s('svg', { class: 'dim-lines', 'aria-hidden': 'true' });
    this.box = h('div', { class: 'dim-labels' });
    layer.append(this.svg, this.box); this.onPick = onPick; this.fmt = fmt; this.items = []; this.visible = true;
  }
  set(dims, was = new Map()) {
    const spot = new Map(this.items.map((it) => [it.d.id, it.spot])); this.svg.replaceChildren(); this.box.replaceChildren();
    const say = (d, v) => { const q = this.fmt?.({ ...d, value: v }); return q ? [num(q.value), q.unit] : [num(v), d.unit]; };
    this.items = (dims || []).filter((d) => d.a && d.b).map((d) => {
      const live = !!(d.input || d.pin), old = was.get(d.id), changed = old != null && Math.abs(old - d.value) > 1e-3, [v, u] = say(d, d.value), deg = u === 'deg' || u === '°';
      const lab = h(live ? 'button' : 'div', { class: `dim${live ? ' live' : ''}${d.held ? ' held' : ''}${live ? '' : ' second'}`, type: live ? 'button' : null, data: { dim: d.id, key: d.input || '' }, onclick: live ? () => this.onPick?.(d, lab) : null, title: live ? `Change ${d.label.toLowerCase()}` : null },
        h('span', { class: 'dim-name', text: d.label }), ' ', changed ? h('s', { text: say(d, old)[0] }) : null, h('b', { text: d.text && !changed ? d.text : `${d.kind === 'diameter' ? '⌀\u2009' : ''}${v}${deg ? '°' : `\u2009${u}`}` }), d.held ? h('em', { text: 'locked' }) : null);
      const g = s('g', { class: live ? null : 'second' }, s('path', { class: 'under' }), s('path', { class: 'ext' }), s('path', { class: 'ext hid' }), s('path', { class: 'run' }), s('path', { class: 'ticks' }), s('path', { class: 'lead' }), s('path', { class: `tape${/\(body\)/.test(d.label) ? ' inner' : ''}${d.kind === 'girth' ? ' girth' : ''}` })); const show = (on) => g.classList.toggle('hot', on); lab.addEventListener('pointerenter', () => show(true)); lab.addEventListener('pointerleave', () => show(false)); lab.addEventListener('focus', () => show(true)); lab.addEventListener('blur', () => show(false));
      this.svg.append(g); this.box.append(lab); d.auto = d.kind === 'linear' && Math.hypot(...d.off) < 1e-6 && !d.path; d.air = /reach/.test(d.id); const was_ = this.stood?.get(d.id); if (was_) { d.off = was_; d.auto = true; } // air: one end is where the load acts, which may be beside the metal
      return { d, lab, g, pr: d.input ? 0 : d.pin ? 1 : 2, spot: spot.get(d.id) ?? null };
    }).sort((a, b) => a.pr - b.pr);
    this.sized = false;
  }
  size() { const now = `${innerWidth}|${document.fonts?.status}`; if (now !== this.sizedAt) { this.sizedAt = now; this.sized = false; } if (!this.sized) { for (const it of this.items) { it.w = it.lab.offsetWidth; it.hh = it.lab.offsetHeight; } this.sized = this.items.every((it) => it.w); } }
  light(keys) { for (const it of this.items) { const on = !!it.d.input && keys.has(it.d.input); it.lab.classList.toggle('lit', on); it.g.classList.toggle('lit', on); } }
  /** the size is seen so nearly end on, or lies so wholly behind the cloth, that a line for it would mislead */
  lost(it, v, g) {
    const { d } = it; if (this.items.some((o) => o.d.path) && !g.cloth && d.path == null && v.hidden(d.a) && v.hidden(d.b)) return true;
    if (!v.moved || g.cloth || g.pin || d.path) return false;
    const full = (Math.hypot(d.a[0] - d.b[0], d.a[1] - d.b[1], d.a[2] - d.b[2]) * v.h) / 2 / Math.tan((v.cam.fov * Math.PI) / 360) / v.orbit.dist; return Math.hypot(g.a[0] - g.b[0], g.a[1] - g.b[1]) < 0.48 * full;
  }
  /** the four sides a measured line can stand on: where it was drawn for the first view, and a quarter turn each way round what it measures */
  sides(d) { if (d.sides) return d.sides; if (d.keep) return (d.sides = [d.off]); const ax = new V3(...d.b).sub(new V3(...d.a)).normalize(), o = new V3(...d.off); return (d.sides = ax.lengthSq() ? [0, 1, 3, 2].map((k) => o.clone().applyAxisAngle(ax, (k * Math.PI) / 2).toArray()) : [d.off]); }
  /** a size drawn across the part's own face gets a place outside it, on whichever side is nearest and clear of the part and of the other sizes. A hole nobody can see is named at one of its twins that can be seen */
  settle(v) {
    const all = v.outlines(), box = v.near3(), gap = 0.085 * v.size; this.stood = new Map(); this.seen = null;
    for (const it of this.items) { const { d } = it; if (d.kind !== 'diameter' || Math.hypot(...d.off) > 1e-6) continue; const c = d.a.map((x, i) => (x + d.b[i]) / 2); if (!v.hidden(c, 0.004)) continue;
      const twin = this.items.filter((o) => o.d.auto).flatMap((o) => (near3(o.d.a, c) < 0.05 ? [o.d.b] : near3(o.d.b, c) < 0.05 ? [o.d.a] : [])).find((p) => !v.hidden(p, 0.004)); if (twin) { d.a = d.a.map((x, i) => x + twin[i] - c[i]); d.b = d.b.map((x, i) => x + twin[i] - c[i]); } }
    for (const it of this.items) { const { d } = it; if (d.auto || d.keep || d.kind !== 'linear' || d.path) continue; const g = this.line(it, v, all); let on = 0; for (let q = 0; q <= 8; q++) if (all.some((c) => within(g.A[0] + ((g.B[0] - g.A[0]) * q) / 8, g.A[1] + ((g.B[1] - g.A[1]) * q) / 8, c))) on++; if (on > 1) d.auto = true; }
    const lines = this.items.filter((it) => !it.d.auto && !(it.d.kind === 'diameter' && Math.hypot(...it.d.off) < 1e-6)).map((it) => { const g = this.line(it, v, all); return [g.A, g.B, it.d]; });
    for (const it of this.items) { const { d } = it; if (!d.auto) continue; const m = d.b.map((x, i) => x - d.a[i]), run = m.map(Math.abs).indexOf(Math.max(...m.map(Math.abs))), a = v.project(d.a), b = v.project(d.b), la = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; let best = null;
      for (const k of [0, 1, 2]) if (k !== run) for (const s of [-1, 1]) for (const t of [1, 2, 3, 4.2]) {
        const out = Math.max(0, s > 0 ? box.max[k] - Math.min(d.a[k], d.b[k]) : Math.max(d.a[k], d.b[k]) - box.min[k]) + gap * t, off = [0, 0, 0]; off[k] = s * out; const [A, B] = [d.a, d.b].map((p) => v.project(p.map((x, i) => x + off[i])));
        const e = [A[0] - a[0], A[1] - a[1]], el = Math.hypot(...e), lean = Math.abs(e[0] * (b[1] - a[1]) - e[1] * (b[0] - a[0])) / (la * (el || 1)); let on = 0; for (let q = 0; q <= 8; q++) if (all.some((c) => within(A[0] + ((B[0] - A[0]) * q) / 8, A[1] + ((B[1] - A[1]) * q) / 8, c, 9))) on++;
        let cost = on * 70 + el + (d.air && k === 2 && s < 0 ? 400 : 0) + (lean < 0.4 ? 260 : lean < 0.65 ? 60 : 0); for (const l of lines) { if (cuts(A, B, l[0], l[1])) cost += 260; if (cuts(a, A, l[0], l[1]) || cuts(b, B, l[0], l[1])) cost += 130; if (beside({ A, B }, { A: l[0], B: l[1] })) cost += 220; const c = apart(A, B, l[0], l[1]); if (c < 30) cost += 90; } if (!best || cost < best.cost) best = { cost, off, A, B };
      }
      d.off = best.off; d.sides = null;
      // the shorter of two sizes that run along the same side stands nearer the part, as on a drawing
      const k = d.off.findIndex((x) => Math.abs(x) > 1e-6), s = Math.sign(d.off[k]), at = (q) => q.a[k] + q.off[k], long = (q) => near3(q.a, q.b), o = k >= 0 && this.items.find((q) => q.d !== d && !q.d.path && q.d.kind === 'linear' && Math.sign(q.d.off[k]) === s && q.d.off.every((x, i) => i === k || Math.abs(x) < 1e-6) && Math.abs(q.d.b[run] - q.d.a[run]) > 0.99 * long(q.d) && long(q.d) > long(d) && s * (at(d) - at(q.d)) > 0)?.d;
      const over_ = (off) => { const [P, Q] = [d.a, d.b].map((p) => v.project(p.map((x, i) => x + off[i]))); let n = 0; for (let q = 0; q <= 8; q++) if (all.some((c) => within(P[0] + ((Q[0] - P[0]) * q) / 8, P[1] + ((Q[1] - P[1]) * q) / 8, c, 9))) n++; return n; };
      if (o && !over_(d.off.map((x, i) => (i === k ? x + at(o) - at(d) : x)))) { const x = at(d), y = at(o); d.off[k] += y - x; o.off = [...o.off]; o.off[k] += x - y; o.sides = null; this.stood.set(o.id, o.off); for (const q of [d, o]) { const l = [q.a, q.b].map((p) => v.project(p.map((z, i) => z + q.off[i]))), i = lines.findIndex((m) => m[2] === q); if (i >= 0) lines[i] = [...l, q]; else lines.push([...l, q]); } } else lines.push([best.A, best.B, d]);
      this.stood.set(d.id, d.off); }
  }
  /** is there metal in front of this point, asked once for each way the part is turned */
  dark(p, v) { const key = [v.cam.position.toArray(), v.parts.size, v.size].join(); if (this.seen?.key !== key) this.seen = { key, at: new Map() }; const k = p.join(), m = this.seen.at; if (!m.has(k)) m.set(k, v.hidden(p, 0.004)); return m.get(k); }
  points() { return this.items.flatMap(({ d }) => (d.path?.length > 1 ? [d.a, d.b] : [d.a, d.b, d.a.map((x, i) => x + d.off[i]), d.b.map((x, i) => x + d.off[i])])); }
  hide(x) { this.visible = !x; this.svg.style.display = this.box.style.display = x ? 'none' : ''; }

  /** a size that is being typed shows on the part at once, before the new shape is drawn */
  typed(key, value) {
    for (const it of this.items) if (isFor(it.d, key)) {
      const say = (v) => this.fmt?.({ ...it.d, value: v }) || { value: v, unit: it.d.unit }, q = say(value), b = it.lab.querySelector('b'), old = num(say(it.d.value).value), now = num(q.value); it.first ||= [...it.lab.childNodes].map((x) => x.cloneNode(true));
      this.stretch(it.d, value); it.lab.querySelector('s')?.remove(); if (old !== now) b.before(h('s', { text: old })); b.textContent = `${it.d.kind === 'diameter' ? '\u2300\u2009' : ''}${now}${q.unit === 'deg' || q.unit === '\u00b0' ? '\u00b0' : `\u2009${q.unit}`}`; this.sized = false;
    }
  }
  /** back to what the labels said before anything was typed */
  untyped() { for (const it of this.items) if (it.first) { it.lab.replaceChildren(...it.first); it.first = null; if (it.d.ends) this.stretch(it.d, it.d.ends[2]); this.sized = false; } }
  /** the line between two holes opens or closes with the number, about its own middle */
  stretch(d, v) { if (!/_d[xy]$/.test(d.id) || d.path || !(v > 0)) return; d.ends ||= [d.a, d.b, d.value]; const [a, b, was] = d.ends, k = v / was; d.a = a.map((x, i) => (x + b[i]) / 2 + ((x - b[i]) / 2) * k); d.b = b.map((x, i) => (x + a[i]) / 2 + ((x - a[i]) / 2) * k); }
  /** measured lines that run side by side keep a clear distance, enough for the words of the inner one to stand in its own line: the outer one steps further out */
  tiers(G, all = []) {
    const L = G.filter((g) => g.off && !g.pin && !g.cloth && g.len > 30), out = (g) => { const x = g.m[0] - (g.a[0] + g.b[0]) / 2, y = g.m[1] - (g.a[1] + g.b[1]) / 2, l = Math.hypot(x, y) || 1; return [x / l, y / l, l]; }; L.sort((p, q) => p.len - q.len); // the shorter one stands nearer the part
    for (let n = 1; n < L.length; n++) for (let t = 0; t < 4; t++) { const g = L[n], [ox, oy] = out(g); let least = 30; const near = L.slice(0, n).find((o) => { if (Math.abs(o.ux * g.uy - o.uy * g.ux) > 0.12) return false; const e = [g.m[0] - o.m[0], g.m[1] - o.m[1]], across = Math.abs(e[0] * o.uy - e[1] * o.ux), along = Math.abs(e[0] * o.ux + e[1] * o.uy); least = Math.max(30, Math.min(60, ((o.w || 0) / 2) * Math.abs(o.uy) + ((o.hh || 0) / 2) * Math.abs(o.ux) + 11)); return across < least && along < (o.len + g.len) / 2; }); if (!near) break;
      if (!near.eased && Math.abs(near.uy) > 0.12 && Math.abs(near.ux) > 0.12) { near.eased = true; const [x, y] = out(near), [hw, hh] = [(near.w || 0) / 2 + 2, (near.hh || 0) / 2 + 1], on = () => all.some((c) => over([near.m[0] - hw, near.m[1] - hh, near.m[0] + hw, near.m[1] + hh], c)); for (let q = 0; q < 8 && on(); q++) for (const p of [near.A, near.B, near.m]) { p[0] += x * 5; p[1] += y * 5; } } // and its words keep as clear of the part
      const side = Math.sign((g.m[0] - near.m[0]) * near.uy - (g.m[1] - near.m[1]) * near.ux) || 1, was = Math.abs((g.m[0] - near.m[0]) * near.uy - (g.m[1] - near.m[1]) * near.ux), go = (ox * near.uy - oy * near.ux) || 0.01, need = (side * go > 0 ? least - was : least + was) / Math.max(0.3, Math.abs(go)); for (const p of [g.A, g.B, g.m]) { p[0] += ox * (need + 1); p[1] += oy * (need + 1); } }
  }

  /** where sizes may be drawn: the picture's own room, less the strip the words at the top take */
  room(v) { const Z = v.area; return this.top ? { ...Z, y0: Z.y0 + this.top } : Z; }
  /** how far labels would spill past the stage if each sat in its first place */
  spill(v) {
    const Z = this.room(v), o = { l: 0, r: 0, t: 0, b: 0 }, m = 12, [X0, Y0, X1, Y1] = v.screenBox(), e = [X0, Y0, X1, Y1], take = (a, b, c, d) => { e[0] = Math.min(e[0], a); e[1] = Math.min(e[1], b); e[2] = Math.max(e[2], c); e[3] = Math.max(e[3], d); }; this.size(); const all = v.outlines(), geo = new Map(this.items.map((it) => [it, this.line(it, v, all)])); this.tiers([...geo.values()], all);
    for (const it of this.items) { const g = geo.get(it), p = this.spots(it, v, g)[0]; if (!p) continue; const q = boxAt(p[0], p[1], it); if (g.off && !g.pin) for (const u of [g.A, g.B]) { take(u[0], u[1], u[0], u[1]); o.l = Math.max(o.l, Z.x0 + m - u[0]); o.r = Math.max(o.r, u[0] + m - Z.x1); o.t = Math.max(o.t, Z.y0 + 6 - u[1]); o.b = Math.max(o.b, u[1] + 8 - Z.y1); } // the measured line itself stays in, as well as its words
      take(...q); o.l = Math.max(o.l, Math.max(Z.x0 + m, v.w > 900 ? 40 : m) - q[0]); o.r = Math.max(o.r, q[2] + m - Z.x1); o.t = Math.max(o.t, Z.y0 + 4 - q[1]); o.b = Math.max(o.b, q[3] + (this.floor || 70) - v.h); }
    const low = Math.min(v.h - (this.floor || 70), Z.y1 - 8), x0 = Math.max(Z.x0 + m, v.w > 900 ? 40 : m); // off: how far what is drawn stands from the middle of its room; room: what is left over
    return Object.assign(o, { off: [(x0 + Z.x1 - m - e[0] - e[2]) / 2, (Z.y0 + 4 + low - e[1] - e[3]) / 2], room: [Z.x1 - m - x0 - e[2] + e[0], low - Z.y0 - 4 - e[3] + e[1]] });
  }

  /** what is drawn for one dimension, in pixels: its measured line, where it starts from, and which way is clear of the part */
  line(it, v, all) {
    const { d, w, hh } = it, P = (p) => v.project(p), part = v.screenBox(), mid = [(part[0] + part[2]) / 2, (part[1] + part[3]) / 2];
    const pin = this.rod(d, v); if (pin) { const [A, B] = pin, dx = B[0] - A[0], dy = B[1] - A[1], len = Math.hypot(dx, dy) || 1, s = (A[0] + B[0]) / 2 > mid[0] ? 1 : -1, e = s * dx >= 0 ? B : A, ux = ((e === B ? 1 : -1) * dx) / len, uy = ((e === B ? 1 : -1) * dy) / len; return { a: A, b: B, A, B, pin: true, cloth: null, off: false, len, m: [e[0] + ux * 16, e[1] + uy * 16], nx: ux, ny: uy, ux, uy }; }
    let a = P(d.a), b = P(d.b), A, B, cloth = null, on = null, off = Math.hypot(...d.off) > 1e-6;
    if (d.path?.length > 1) {
      cloth = d.kind === 'girth' ? this.tape(d, v) : null; const front = d.kind === 'girth' ? null : this.tape(d, v); // where it lies on the cloth, for when it is asked about
      if (cloth) { A = cloth[0]; B = cloth[cloth.length - 1]; } else if (d.kind !== 'girth') { // a length is measured beside the garment, so nothing crosses its front
        const wide = part[2] - part[0], x0 = (a[0] + b[0]) / 2 - mid[0], side = x0 > wide * 0.1 ? 1 : -1, x = side < 0 ? part[0] - 26 : part[2] + 26, hem = v.hem(), low = b[1] > a[1] ? b : a; if (Math.abs(hem - low[1]) < Math.abs(b[1] - a[1]) * 0.12) low[1] = hem;
        const edge = (y) => { let e = null; for (const q of all) for (let n = 0; n < q.length; n++) { const [p, o] = [q[n], q[(n + 1) % q.length]]; if ((p[1] - y) * (o[1] - y) > 0 || p[1] === o[1]) continue; const z = p[0] + ((o[0] - p[0]) * (y - p[1])) / (o[1] - p[1]); if (e === null || side * (z - e) > 0) e = z; } return e ?? mid[0]; };
        A = [x, a[1]]; B = [x, b[1]]; off = true; a = [edge(a[1] + 2), a[1], a[2]]; b = [edge(b[1] - 2), b[1], b[2]]; on = front; }
    }
    if (!A) { // stand the line further off while it would still run across a turned part
      const to = (k) => [d.a, d.b].map((p) => P(p.map((x, i) => x + d.off[i] * k))), polys = off ? v.rounds() : []; [A, B] = to(1);
      const near = (must = false) => { // the nearest place to stand that is clear of the part and square to what it measures
        let best = 1e9, won = null, clear = false; const la = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
        this.sides(d).forEach((o, n) => { for (const k of [1, 1.35, 1.8, 2.4, 3.2, 4.2]) {
          const [p, q] = [d.a, d.b].map((u) => P(u.map((x, i) => x + o[i] * k))), ex = [p[0] - a[0], p[1] - a[1]], el = Math.hypot(...ex), lean = Math.abs(ex[0] * (b[1] - a[1]) - ex[1] * (b[0] - a[0])) / (la * (el || 1)); let over = 0;
          for (let t = 0; t <= 8; t++) if (all.some((c) => within(p[0] + ((q[0] - p[0]) * t) / 8, p[1] + ((q[1] - p[1]) * t) / 8, c, 9))) over++;
          const c = over * 60 + el + (lean < 0.4 ? 260 : lean < 0.65 ? 60 : 0) + n * 12 + (v.moved ? [p, q].filter((u) => !v.room(u)).length * 160 : 0); if (c < best) { best = c; won = [p, q]; clear = !over && lean > 0.4; } if (!over) break;
        } });
        if (!won || (must && !clear)) return false; [A, B] = won; return true;
      };
      if (off && v.moved && !this.items.some((o) => o.d.path)) near();
      else if (polys.length) for (let k = 1; k < 14; k *= 1.15) { const [p, q] = to(k); if ([0, 0.12, 0.25, 0.38, 0.5, 0.62, 0.75, 0.88, 1].every((t) => !polys.some((c) => within(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t, c, 9)))) { if (!(k > 2 && d.kind === 'diameter' && near(true)) && k > 1) [A, B] = to(k * 1.08); break; } }
    }
    const hole = !off && d.kind === 'diameter' && !cloth && Math.hypot(B[0] - A[0], B[1] - A[1]) < 70;
    const dx = B[0] - A[0], dy = B[1] - A[1], len = Math.hypot(dx, dy), m = [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2], o0 = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    let out = off && !cloth ? [m[0] - o0[0], m[1] - o0[1]] : [m[0] - mid[0], m[1] - mid[1]], nx, ny;
    if (len < 5) { const l = Math.hypot(...out) || 1; nx = out[0] / l; ny = out[1] / l; } else { nx = -dy / len; ny = dx / len; if (nx * out[0] + ny * out[1] < 0) { nx = -nx; ny = -ny; } }
    return { w, hh, hole, a, b, A, B, cloth, on, off: off && !cloth, len, m, nx, ny, ux: len < 5 ? -ny : dx / len, uy: len < 5 ? nx : dy / len };
  }
  /** a thin rod: its width across the view, seen edge to edge, so the marks sit on its two sides whatever way it is turned */
  rod(d, v) {
    if (d.kind !== 'diameter' || Math.hypot(...d.off) < 1e-6) return null;
    const M = v.root.matrix, a = new V3(...d.a), b = new V3(...d.b), c = a.clone().add(b).multiplyScalar(0.5), r = a.distanceTo(b) / 2, ax = b.clone().sub(a).cross(new V3(...d.off)); if (ax.lengthSq() < 1e-9) return null; ax.normalize();
    const see = v.cam.position.clone().applyMatrix4(M.clone().invert()).sub(c).normalize(); if (Math.abs(see.dot(ax)) > 0.85) return null;
    const w = ax.clone().cross(see).normalize().multiplyScalar(r), A = v.project(c.clone().add(w).toArray()), B = v.project(c.clone().sub(w).toArray()); return Math.hypot(A[0] - B[0], A[1] - B[1]) < 70 ? [A, B] : null;
  }
  /** the near side of a tape line that lies on the cloth, as pixels; null when none of it can be seen */
  tape(d, v) {
    let P = (d.smooth ||= d.kind === 'girth' ? tape(d.path) : even(d.path)); const gap = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
    if (d.kind !== 'girth') { const [s0, e0] = gap(P[0], d.a) <= gap(P[0], d.b) ? [d.a, d.b] : [d.b, d.a]; P = [...(gap(P[0], s0) > 1 ? [s0] : []), ...P, ...(gap(P[P.length - 1], e0) > 1 ? [e0] : [])]; if (v.hidden(P[Math.floor(P.length / 2)])) return null; return P.map((p) => v.project(p)); }
    const c = P.reduce((m, p) => m.map((x, k) => x + p[k] / P.length), [0, 0, 0]), e = v.cam.position, loop = gap(P[0], P[P.length - 1]) < 60, near = P.map((p, i) => { const q = P[(i + 1) % P.length], o = P[(i - 1 + P.length) % P.length], nx = q[1] - o[1], ny = o[0] - q[0], s = nx * (p[0] - c[0]) + ny * (p[1] - c[1]) < 0 ? -1 : 1, l = Math.hypot(nx, ny) * Math.hypot(e.x - p[0], e.y - p[1]) || 1; return (s * (nx * (e.x - p[0]) + ny * (e.y - p[1]))) / l > 0.10; }); // where it faces us, stopping short of the turn
    if (!near.some(Boolean)) return null; if (near.every(Boolean)) return P.map((p) => v.project(p));
    const n = P.length, at = loop ? near.findIndex((x, i) => x && !near[(i - 1 + n) % n]) : near.indexOf(true), out = []; for (let k = 0; k < n; k++) { const i = (at + k) % n; if (!near[i] || (!loop && at + k >= n)) break; out.push(v.project(P[i])); }
    return out.length > 1 ? out : null;
  }

  /** places to try for one label, best first: [x, y, anchor x, anchor y, standoff] */
  spots(it, v, g) {
    const { w, hh } = it, { A, B, m, nx, ny, ux, uy } = g, reach = Math.abs(nx) * (w / 2) + Math.abs(ny) * (hh / 2) + 8, out = [], dx = B[0] - A[0], dy = B[1] - A[1];
    if (g.cloth) { // off the end of the tape, level with it, or out to the side of the body
      for (const [e, o] of [[B, A], [A, B]]) { const l = Math.hypot(e[0] - o[0], e[1] - o[1]) || 1, x = (e[0] - o[0]) / l, y = (e[1] - o[1]) / l, r = Math.abs(x) * (w / 2) + Math.abs(y) * (hh / 2); for (const k of [14, 34, 60, 96, 140]) out.push([e[0] + x * (r + k), e[1] + y * (r + k), e[0], e[1], k]); }
      for (const t of [0.5, 0.25, 0.75]) for (const s of [-1, 1]) for (const k of [60, 110, 160, 220, 300]) { const q = g.cloth[Math.round(t * (g.cloth.length - 1))]; out.push([q[0] + s * (w / 2 + k), q[1], q[0], q[1], k]); }
      return out;
    }
    if (g.hole) { const q = len_(g) / 2; for (const k of [26, 50, 84, 130, 190, 260]) for (let t = 0; t < 16; t++) { const x = Math.cos(t * Math.PI / 8), y = Math.sin(t * Math.PI / 8), r = Math.abs(x) * (w / 2) + Math.abs(y) * (hh / 2); out.push([m[0] + x * (q + k + r), m[1] + y * (q + k + r), m[0] + x * q, m[1] + y * q, k]); } return out; }
    if (g.pin) { const r = Math.abs(nx) * (w / 2) + Math.abs(ny) * (hh / 2); for (const k of [6, 24, 50, 90, 140]) for (const s of [1, -1]) { const e = s > 0 ? m : [A[0] + B[0] - m[0], A[1] + B[1] - m[1]]; out.push([e[0] + s * nx * (r + k), e[1] + s * ny * (r + k), e[0], e[1], k]); } return out; }
    for (const r of [0, 18, 40, 70, 110, 160]) for (const t of [0.5, 0.32, 0.68, 0.14, 0.86]) out.push([A[0] + dx * t + nx * (reach + r), A[1] + dy * t + ny * (reach + r), A[0] + dx * t, A[1] + dy * t, r]);
    if (len_(g) > w * 1.35 + 24) for (const t of [0.5, 0.36, 0.64]) out.push([A[0] + dx * t, A[1] + dy * t, A[0] + dx * t, A[1] + dy * t, 0, 20]); // in a gap of its own line, where another line leaves no room beside it
    for (const r of [0, 18, 40]) for (const t of [0.3, 0.7]) { const e = (t < 0.5 ? -1 : 1) * Math.sign(dx || 1) * (w / 2 - 6); if (Math.abs(ny) > 0.7) out.push([A[0] + dx * t + nx * (reach + r) + e, A[1] + dy * t + ny * (reach + r), A[0] + dx * t, A[1] + dy * t, r]); } // over the line but hanging out to one side
    const ex = Math.abs(ux) * (w / 2) + Math.abs(uy) * (hh / 2); for (const k of [14, 34, 62]) for (const [e, s] of [[B, 1], [A, -1]]) out.push([e[0] + s * ux * (ex + k), e[1] + s * uy * (ex + k), e[0], e[1], k]); // in line with it, past an end
    for (const r of [0, 20, 50]) out.push([m[0] - nx * (reach + r), m[1] - ny * (reach + r), m[0], m[1], r]);
    for (const k of [70, 120, 180]) for (let a = 0; a < 8; a++) { const x = Math.cos(a * Math.PI / 4), y = Math.sin(a * Math.PI / 4); out.push([m[0] + x * (w / 2 + k), m[1] + y * (hh / 2 + k), m[0], m[1], k]); }
    return out;
  }

  place(v, keepOut = []) {
    if (!this.visible || !v.w || !v.size) return; const turning = v.orbit.busy; this.svg.classList.toggle('away', turning); this.box.classList.toggle('away', turning); if (turning) return; // sizes step back while the part turns and are set out afresh when it stands still
    this.svg.setAttribute('viewBox', `0 0 ${v.w} ${v.h}`); this.size();
    const Z = this.room(v); this.svg.style.clipPath = `inset(${Math.max(0, Z.y0)}px ${Math.max(0, v.w - Z.x1)}px ${Math.max(0, v.h - Z.y1)}px ${Math.max(0, Z.x0)}px)`; const side = v.w > 900 ? 40 : 8, x0 = Math.max(Z.x0 + 6, side), x1 = Z.x1 - 6, y0 = Z.y0 + 4, all = v.outlines(), low = Math.min(Z.y1 - 4, v.h - (this.floor ? this.floor - 16 : 4)), round = v.rounds(), inside = (u) => u[0] > Z.x0 - 20 && u[0] < Z.x1 + 20 && u[1] > Z.y0 - 20 && u[1] < Z.y1 + 20, geo = new Map(this.items.map((it) => [it, this.line(it, v, all)])), taken = [...keepOut], drawn = [], cloth = this.items.some((it) => it.d.path); this.tiers([...geo.values()], all);
    for (const it of this.items) { const g = geo.get(it); if (!v.moved || !g.off || it.d.path || it.first) continue; const out = !v.room(g.A) || !v.room(g.B); if (!out && !this.lost(it, v, g)) continue; // no line can be drawn for it from here: one that may be changed keeps its words, tied to where it is measured
      const at = [it.d.a, it.d.b].find((p) => v.room(v.project(p)) && !this.dark(p, v)) || it.d.a, m = v.project(at); if (it.pr < 2 && v.room(m)) geo.set(it, { hole: true, at, a: m, b: m, A: m, B: m, m, cloth: null, off: false, len: 0, nx: 0, ny: -1, ux: 1, uy: 0 }); else g.gone = true; }
    for (const it of this.items) {
      const g = geo.get(it), spots = this.spots(it, v, g), ok = !g.gone && (g.at || !this.lost(it, v, g)) && !(g.a[2] > 1 || g.b[2] > 1) && !(v.closed && /\bwall\b/i.test(`${it.d.id} ${it.d.label}`)) && (inside(g.A) || inside(g.B) || inside(g.m)); g.round = round; g.all = all; g.dark = ok && g.off ? [this.dark(it.d.a, v), this.dark(it.d.b, v)] : [false, false]; g.veiled = ok && g.hole && this.dark(g.at || it.d.a.map((x, i) => (x + it.d.b[i]) / 2), v); let best = null, cost = 1e9; const metal = it.d.mouth && v.shape2(true); // measured inside an opening: its words may stand there too, as long as there is no metal behind them
      if (ok) for (let k = 0; k < spots.length; k++) {
        const p = spots[k], q = boxAt(p[0], p[1], it); if (q[0] < x0 || q[1] < y0 || q[2] > x1 || q[3] > low || taken.some((z) => hit(q, z))) continue;
        let c = k * 0.35 + Math.hypot(Math.max(q[0] - p[2], 0, p[2] - q[2]), Math.max(q[1] - p[3], 0, p[3] - q[3])) - (k === it.spot ? 34 : 0) + (p[5] || 0); if (c >= cost || (it.pr === 2 && Math.hypot(p[0] - p[2], Math.max(0, Math.abs(p[1] - p[3]) - it.hh)) > 130 + it.w / 2)) continue; // shortest way from the line to the words
        if (metal) { for (let a = 0; a <= 8; a++) for (let b = 0; b <= 2; b++) if (c < cost && metal(q[0] - 6 + ((q[2] - q[0] + 12) * a) / 8, q[1] - 2 + ((q[3] - q[1] + 4) * b) / 2)) c += 400; } else for (const poly of all) if (c < cost && over(q, poly)) c += 400; if (c >= cost) continue;
        // on another size's line is bad, and right beside one is nearly as bad: it would be read as that size
        for (const o of this.items) { const l = geo.get(o); if (!l.cloth && l.off && (crosses(q, l.a, l.A) || crosses(q, l.b, l.B))) c += 200; if (o !== it && !l.cloth && !l.hole && crosses([q[0] - 4, q[1] - 2, q[2] + 4, q[3] + 2], l.A, l.B)) c += 330; else if (o !== it && !l.cloth && !l.hole) { const e = (u) => Math.hypot(Math.max(q[0] - u[0], 0, u[0] - q[2]), Math.max(q[1] - u[1], 0, u[1] - q[3])), n = Math.min(e(l.m), e(l.A), e(l.B)); if (n < 20 && n < e([p[2], p[3]]) + 1) c += 70; } else if (l.cloth && l.cloth.some((u) => u[0] > q[0] - 3 && u[0] < q[2] + 3 && u[1] > q[1] - 2 && u[1] < q[3] + 2)) c += 90; }
        if (c < cost && p[4] > 12 && !g.cloth) for (const o of this.items) { const l = geo.get(o); if (o !== it && !l.cloth && !l.hole && cuts([p[2], p[3]], [p[0], p[1]], l.A, l.B)) c += 180; }
        if (c < cost && p[4] > 12 && taken.some((z) => crosses(z, [p[2], p[3]], [p[0], p[1]]))) c += 150;
        if (c < cost) { cost = c; best = { p, q, k }; }
      }
      // every place by the line is taken or on the part: the nearest clear patch of black, if there is one
      if (ok && (!best || cost > 300)) { const [p] = spots; let far = 1e9, got = null; for (let y = y0 + it.hh / 2 + 2; y < low - it.hh / 2; y += 14) for (let x = x0 + it.w / 2 + 2; x <= x1 - it.w / 2 - 2; x += 18) { const d = Math.hypot(x - p[2], y - p[3]); if (d >= far) continue; const q = boxAt(x, y, it); if (taken.some((z) => hit(q, z)) || all.some((o) => over(q, o)) || this.items.some((o) => { const l = geo.get(o); return !l.cloth && !l.hole && (crosses(q, l.A, l.B) || (l.off && (crosses(q, l.a, l.A) || crosses(q, l.b, l.B)))); })) continue; far = d; got = { p: [x, y, p[2], p[3], 99], q, k: -2 }; } if (got && far < (it.pr === 2 ? 130 : 420)) best = got; else if (best && it.pr === 2) best = null; }
      if (best && it.pr === 2 && !g.cloth && this.items.some((o) => { const l = geo.get(o); return o !== it && o.pr < 2 && o.spot != null && !l.cloth && beside(g, l); })) best = null;
      if (best && best.k >= 0 && it.pr === 2 && cost > 140) best = null; // a size nobody can change is left out rather than tangled
      // nothing free: a size that can be changed is never lost, it waits at the nearest edge
      if (!best && ok && it.pr < 2) { const [p] = spots; let x = Math.min(x1 - it.w / 2 - 2, Math.max(x0 + it.w / 2 + 2, p[0])), y = Math.min(low - it.hh / 2 - 2, Math.max(y0 + it.hh / 2 + 2, p[1])); for (let k = 0; k < 12 && taken.some((z) => hit(boxAt(x, y, it), z)); k++) y = y > v.h / 2 ? y - it.hh - 6 : y + it.hh + 6; best = { p: [x, y, p[2], p[3], 99], q: boxAt(x, y, it), k: -1 }; }
      if (best && !g.hole && !g.cloth && !g.pin && g.len > 1) { const q = best.q, c = [(q[0] + q[2]) / 2, (q[1] + q[3]) / 2], t = Math.min(1, Math.max(0, ((c[0] - g.A[0]) * (g.B[0] - g.A[0]) + (c[1] - g.A[1]) * (g.B[1] - g.A[1])) / (g.len * g.len))); best.p = [best.p[0], best.p[1], g.A[0] + (g.B[0] - g.A[0]) * t, g.A[1] + (g.B[1] - g.A[1]) * t, best.p[4]]; } // the words are tied to the nearest place on their own line, so the tie never runs along or across it
      it.g.classList.toggle('behind', cloth && !g.cloth && v.hidden(it.d.a) && v.hidden(it.d.b));
      it.lab.style.visibility = it.g.style.visibility = best ? '' : 'hidden'; if (!best) { it.spot = null; continue; }
      it.lab.classList.toggle('slid', !!it.set && it.spot != null && it.spot !== best.k); it.spot = best.k; it.set = true; taken.push(best.q);
      it.lab.style.transform = `translate(${f1(best.q[0])}px,${f1(best.q[1])}px)`; drawn.push([it, this.draw(it, g, best)]);
    }
    // a line never runs through words, its own or another's: it stops short of them and goes on after
    const gaps = taken.slice(keepOut.length); for (const [it, [ext, hid, run, ticks, lead, tape_]] of drawn) { const P = it.g.children, put = (k, L_) => P[k].setAttribute('d', L_.map((l, i) => (i && L_[i - 1][2] === l[0] && L_[i - 1][3] === l[1] ? `L${f1(l[2])} ${f1(l[3])}` : L(...l))).join('')), open = (L_) => L_.flatMap((l) => without(l, gaps)); put(0, open(run)); put(1, open(ext)); put(2, open(hid)); put(3, open(run)); put(4, ticks.filter((l) => !gaps.some((q) => hit(q, [Math.min(l[0], l[2]), Math.min(l[1], l[3]), Math.max(l[0], l[2]), Math.max(l[1], l[3])], 0)))); put(5, open(lead)); put(6, open(tape_ || [])); }
    this.tag(v, taken);
  }
  /** the old shape's name beside its outline: where that is barest, clear of the metal, of every size and of its own outline */
  tag(v, taken) {
    const t = (this.was ||= { lab: h('div', { class: 'dim was' }), line: s('path', { class: 'lead was' }) }), on = this.name && v.ghosted ? v.ghostSpots() : []; t.lab.style.visibility = t.line.style.visibility = 'hidden'; if (!on.length) return;
    if (!t.lab.isConnected) { this.box.append(t.lab); this.svg.append(t.line); } if (t.lab.textContent !== this.name) t.lab.textContent = this.name;
    const w = t.lab.offsetWidth, hh = t.lab.offsetHeight, metal = v.shape2(true), Z = v.area, lines = this.items.filter((it) => it.lab.style.visibility !== 'hidden').map((it) => this.line(it, v, v.outlines())).filter((g) => !g.cloth && !g.hole); let best = null;
    for (const [x, y, n] of on.slice(0, 120)) for (const k of n ? [16, 30, 50] : [30, 60, 90, 130]) for (const [i, j] of [[-1, 0], [1, 0], [-0.8, -0.7], [0.8, -0.7], [-0.8, 0.7], [0.8, 0.7], [0, -1], [0, 1]]) {
      const c = [x + i * (k + w / 2), y + j * (k + hh / 2)], q = [c[0] - w / 2, c[1] - hh / 2, c[0] + w / 2, c[1] + hh / 2], cost = k - n * 1.5 + (j ? 6 : 0); if (best && cost >= best.cost) continue;
      if (q[0] < Z.x0 + 40 || q[2] > Z.x1 - 6 || q[1] < Z.y0 + 4 || q[3] > Z.y1 - 4 || taken.some((z) => hit(q, z)) || lines.some((g) => crosses(q, g.A, g.B))) continue;
      let bad = n > 0 && on.some((u) => u[0] > q[0] - 7 && u[0] < q[2] + 7 && u[1] > q[1] - 4 && u[1] < q[3] + 4); for (let a = 0; a <= 6 && !bad; a++) for (const b of [0, 0.5, 1]) if (metal(q[0] + (w * a) / 6, q[1] + hh * b)) bad = true; if (!bad) best = { cost, q, x, y };
    }
    if (!best) return; const q = best.q, e = [Math.min(q[2] + 3, Math.max(q[0] - 3, best.x)), Math.min(q[3] - 6, Math.max(q[1] + 6, best.y))]; t.lab.style.transform = `translate(${f1(q[0])}px,${f1(q[1])}px)`; t.line.setAttribute('d', L(best.x, best.y, ...e)); t.lab.style.visibility = t.line.style.visibility = '';
  }
  /** the lines of one size as plain segments: from the part, the same where metal hides it, the measured line, its end marks, and the one to the words */
  draw(it, g, { p, q }) {
    const { A, B, a, b } = g, ext = [], hid = [], asked = [], worn = this.items.some((o) => o.d.path), chain = (C) => C.slice(1).map((u, i) => [C[i][0], C[i][1], u[0], u[1]]); // asked: what would cross the front of a garment, kept until its label is pointed at
    const from = (o0, e, dark) => { const o = leave(o0, e, dark || it.d.air || worn ? g.all : g.round || []), l = Math.hypot(e[0] - o[0], e[1] - o[1]); if (Math.hypot(o[0] - o0[0], o[1] - o0[1]) > 6 && (worn || (dark && !it.d.air))) (worn ? asked : hid).push([...o0.slice(0, 2), ...o.slice(0, 2)]); if (l < 2) return; const x = (e[0] - o[0]) / l, y = (e[1] - o[1]) / l; ext.push([o[0] + x * 3, o[1] + y * 3, e[0] + x * 5, e[1] + y * 5]); };
    if (g.off) { from(a, A, g.dark?.[0]); from(b, B, g.dark?.[1]); }
    if (g.cloth || g.on) asked.push(...chain(g.cloth || g.on));
    const ends = (C) => { const near = (e) => chain(C).filter((l) => Math.hypot((l[0] + l[2]) / 2 - e[0], (l[1] + l[3]) / 2 - e[1]) < 16); return [...near(C[0]), ...near(C[C.length - 1])]; };
    const run = g.hole ? [] : g.cloth ? ends(g.cloth) : g.pin ? [[A, B], [B, A]].map(([p, q]) => { const k = 16 / (g.len || 1); return [p[0], p[1], p[0] + (p[0] - q[0]) * k, p[1] + (p[1] - q[1]) * k]; }) : [[A[0], A[1], B[0], B[1]]];
    // end marks: a slash on a straight line, a short bar square to the tape on cloth
    const C = g.cloth, bar = (u, w) => { const l = Math.hypot(u[0] - w[0], u[1] - w[1]) || 1, x = (u[0] - w[0]) / l, y = (u[1] - w[1]) / l; return [u[0] - y * 6, u[1] + x * 6, u[0] + y * 6, u[1] - x * 6]; };
    const ticks = g.hole ? [] : C ? [bar(C[0], C[Math.min(2, C.length - 1)]), bar(C[C.length - 1], C[Math.max(0, C.length - 3)])] : [A, B].map((u) => [u[0] - 4, u[1] + 4, u[0] + 4, u[1] - 4]);
    // from the line to the nearest point of the label
    const x = Math.min(q[2] - 2, Math.max(q[0] + 2, p[2])), y = Math.min(q[3] - 3, Math.max(q[1] + 3, p[3])), far = Math.hypot(x - p[2], y - p[3]), to = far > (g.hole ? 8 : 20) ? [[p[2], p[3], x, y]] : []; if (g.veiled) { hid.push(...to); return [ext, hid, run, ticks, []]; }
    return [ext, hid, run, ticks, to, asked];
  }
}
/** what is left of a straight line outside every box */
function without([x0, y0, x1, y1], boxes, g = 5) {
  let keep = [[0, 1]]; const dx = x1 - x0, dy = y1 - y0, len = Math.hypot(dx, dy) || 1;
  for (const q of boxes) { let t0 = 0, t1 = 1, out = false; for (const [d, p, lo, hi] of [[dx, x0, q[0] - g, q[2] + g], [dy, y0, q[1] - g + 2, q[3] + g - 2]]) { if (Math.abs(d) < 1e-9) { if (p < lo || p > hi) out = true; continue; } const a = (lo - p) / d, b = (hi - p) / d; t0 = Math.max(t0, Math.min(a, b)); t1 = Math.min(t1, Math.max(a, b)); } if (out || t0 >= t1) continue; keep = keep.flatMap(([a, b]) => [[a, Math.min(b, t0)], [Math.max(a, t1), b]].filter(([m, n]) => (n - m) * len > 3)); }
  return keep.map(([a, b]) => [x0 + dx * a, y0 + dy * a, x0 + dx * b, y0 + dy * b]);
}
const near3 = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]), len_ = (g) => Math.hypot(g.A[0] - g.B[0], g.A[1] - g.B[1]);
/** the least distance between two lines, looked at in a few places along the first */
const apart = (A, B, C, D) => { const x = D[0] - C[0], y = D[1] - C[1], q = x * x + y * y || 1; let n = 1e9; for (let k = 0; k <= 6; k++) { const p = [A[0] + ((B[0] - A[0]) * k) / 6, A[1] + ((B[1] - A[1]) * k) / 6], t = Math.min(1, Math.max(0, ((p[0] - C[0]) * x + (p[1] - C[1]) * y) / q)); n = Math.min(n, Math.hypot(p[0] - C[0] - x * t, p[1] - C[1] - y * t)); } return n; };

/** two measured lines so close along one another that they read as one */
const beside = (g, l) => { const d = (p) => { const x = l.B[0] - l.A[0], y = l.B[1] - l.A[1], q = x * x + y * y || 1, t = Math.min(1, Math.max(0, ((p[0] - l.A[0]) * x + (p[1] - l.A[1]) * y) / q)); return Math.hypot(p[0] - l.A[0] - x * t, p[1] - l.A[1] - y * t); }; let n = 0; for (let k = 0; k <= 10; k++) if (d([g.A[0] + ((g.B[0] - g.A[0]) * k) / 10, g.A[1] + ((g.B[1] - g.A[1]) * k) / 10]) < 15) n++; const back = (p) => { const x = g.B[0] - g.A[0], y = g.B[1] - g.A[1], q = x * x + y * y || 1, t = Math.min(1, Math.max(0, ((p[0] - g.A[0]) * x + (p[1] - g.A[1]) * y) / q)); return Math.hypot(p[0] - g.A[0] - x * t, p[1] - g.A[1] - y * t); }; return n > 2 || (back(l.A) < 15 && back(l.B) < 15); };
/** a line followed along the cloth, without the small steps of its mesh */
function even(P, times = 3) { let Q = P.map((p) => [...p]); for (let t = 0; t < times; t++) Q = Q.map((p, i) => (i && i < Q.length - 1 ? p.map((x, k) => (Q[i - 1][k] + 2 * x + Q[i + 1][k]) / 4) : p)); return Q; }
/** a tape pulled round the body: it bridges the folds from crest to crest, so it is the outer curve of the cloth there, closed and smooth */
function tape(P) {
  const H = hull(P.map((p) => [...p])); if (H.length < 4) return P; const out = [];
  for (let i = 0; i < H.length; i++) { const a = H[i], b = H[(i + 1) % H.length], n = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]) / 6)); for (let k = 0; k < n; k++) out.push(a.map((x, j) => x + ((b[j] - x) * k) / n)); }
  const z = out.reduce((s, p) => s + p[2], 0) / out.length, n = out.length; let Q = out; for (let t = 0; t < 30; t++) Q = Q.map((p, i) => p.map((x, k) => (Q[(i - 1 + n) % n][k] + 2 * x + Q[(i + 1) % n][k]) / 4)); return Q.map((p) => [p[0], p[1], z + (p[2] - z) * 0.5]);
}
function hull(P) { P.sort((a, b) => a[0] - b[0] || a[1] - b[1]); const half = (L) => { const h = []; for (const p of L) { while (h.length > 1 && (h.at(-1)[0] - h.at(-2)[0]) * (p[1] - h.at(-2)[1]) - (h.at(-1)[1] - h.at(-2)[1]) * (p[0] - h.at(-2)[0]) <= 0) h.pop(); h.push(p); } h.pop(); return h; }; return [...half(P), ...half([...P].reverse())]; }
/** is a pixel inside a convex outline */
const within = (x, y, P, grow = 0) => { let s = 0, near = false; if (grow) { let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9; for (const p of P) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); } if (x < x0 - grow || x > x1 + grow || y < y0 - grow || y > y1 + grow) return false; } for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length], c = (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]); const L = Math.hypot(b[0] - a[0], b[1] - a[1]); if (L < 0.5) continue; if (Math.abs(c) / L < grow) { near = true; continue; } if (s && Math.sign(c) !== s) return false; s = Math.sign(c); } return true; };
/** the point where a line from o to e leaves the turned parts it starts on, so it never runs across their faces */
function leave(o, e, polys) { let t = 0; for (let k = 20; k >= 0; k--) { const q = k / 20; if (polys.some((P) => within(o[0] + (e[0] - o[0]) * q, o[1] + (e[1] - o[1]) * q, P))) { t = Math.min(1, q + 0.05); break; } } return t ? [o[0] + (e[0] - o[0]) * t, o[1] + (e[1] - o[1]) * t] : o; }
/** do two straight lines cross, or come within a few pixels of it */
export function cuts(a, b, c, d) { const e = 5 / (Math.hypot(d[0] - c[0], d[1] - c[1]) || 1), C = [c[0] - (d[0] - c[0]) * e, c[1] - (d[1] - c[1]) * e], D = [d[0] + (d[0] - c[0]) * e, d[1] + (d[1] - c[1]) * e], s = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]); return s(a, b, C) * s(a, b, D) < 0 && s(C, D, a) * s(C, D, b) < 0; }
/** does a straight line pass through the box */
export function crosses(q, a, b) { for (let k = 0; k <= 16; k++) { const x = a[0] + ((b[0] - a[0]) * k) / 16, y = a[1] + ((b[1] - a[1]) * k) / 16; if (x > q[0] - 3 && x < q[2] + 3 && y > q[1] - 3 && y < q[3] + 3) return true; } return false; }
/** does the box touch a convex outline (separating lines) */
export function over(q, P) {
  const g = 4, c = [[q[0] - g, q[1] - g], [q[2] + g, q[1] - g], [q[2] + g, q[3] + g], [q[0] - g, q[3] + g]]; let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9; for (const p of P) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); }
  if (c[1][0] < x0 || c[0][0] > x1 || c[2][1] < y0 || c[0][1] > y1) return false;
  for (let i = 0; i < P.length; i++) { const a = P[i], b = P[(i + 1) % P.length], nx = b[1] - a[1], ny = a[0] - b[0]; if (c.every((p) => (p[0] - a[0]) * nx + (p[1] - a[1]) * ny > 0)) return false; }
  return true;
}
