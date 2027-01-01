// Dimension lines and their labels, laid over the render. Lines are SVG, labels are buttons. Labels never cover one another:
// each tries a few places along and beside its line, and the least important steps aside when there is no room.
import { h, s } from '../dom.js';
import { num } from '../format.js';

const hit = (a, b, g = 6) => a[0] < b[2] + g && a[2] > b[0] - g && a[1] < b[3] + g && a[3] > b[1] - g;

export class Dims {
  constructor(layer, { onPick }) {
    this.svg = s('svg', { class: 'dim-lines', 'aria-hidden': 'true' });
    this.box = h('div', { class: 'dim-labels' });
    layer.append(this.svg, this.box); this.onPick = onPick; this.items = []; this.visible = true;
  }
  set(dims, was = new Map()) {
    this.svg.replaceChildren(); this.box.replaceChildren();
    this.items = (dims || []).filter((d) => d.a && d.b).map((d) => {
      const live = !!(d.input || d.pin), old = was.get(d.id), changed = old != null && Math.abs(old - d.value) > 1e-3;
      const lab = h(live ? 'button' : 'div', { class: `dim${live ? ' live' : ''}`, type: live ? 'button' : null, data: { dim: d.id, key: d.input || '' }, onclick: live ? () => this.onPick(d, lab) : null, title: live ? `Change ${d.label.toLowerCase()}` : null },
        h('span', { class: 'dim-name', text: d.label }), ' ', changed ? h('s', { text: num(old) }) : null, h('b', { text: `${d.kind === 'diameter' ? '⌀ ' : ''}${num(d.value)}` }), h('i', { text: ` ${d.unit === 'deg' ? '°' : d.unit}` }));
      const g = s('g', {}, s('path', { class: 'ext' }), s('path', { class: 'run' }), s('path', { class: 'ticks' }), s('path', { class: 'lead' }));
      this.svg.append(g); this.box.append(lab);
      return { d, lab, g, pr: d.input ? 0 : d.pin ? 1 : 2 };
    }).sort((a, b) => a.pr - b.pr);
    this.sized = false;
  }
  /** how far each label would spill past the stage if it sat in its first place */
  spill(v) {
    const o = { l: 0, r: 0, t: 0, b: 0 }; this.svg.parentNode && this.size();
    for (const it of this.items) { const c = this.spots(it, v)[0], m = 10; o.l = Math.max(o.l, m - (c.p[0] - it.w / 2)); o.r = Math.max(o.r, c.p[0] + it.w / 2 + m - v.w); o.t = Math.max(o.t, m - (c.p[1] - it.hh / 2)); o.b = Math.max(o.b, c.p[1] + it.hh / 2 + (this.floor || 70) - v.h); }
    return o;
  }
  size() { if (!this.sized) { for (const it of this.items) { it.w = it.lab.offsetWidth; it.hh = it.lab.offsetHeight; } this.sized = true; } }
  light(keys) { for (const it of this.items) { const on = !!it.d.input && keys.has(it.d.input); it.lab.classList.toggle('lit', on); it.g.classList.toggle('lit', on); } }
  points() { return this.items.flatMap(({ d }) => [d.a, d.b, d.a.map((x, i) => x + d.off[i]), d.b.map((x, i) => x + d.off[i])]); }
  hide(x) { this.visible = !x; this.svg.style.display = this.box.style.display = x ? 'none' : ''; }

  /** places to try for one label, best first */
  spots(it, v) {
    const { d, w, hh } = it, part = v.screenBox(), mid = [(part[0] + part[2]) / 2, (part[1] + part[3]) / 2], a = v.project(d.a), b = v.project(d.b), A = v.project(d.a.map((x, i) => x + d.off[i])), B = v.project(d.b.map((x, i) => x + d.off[i]));
      const dx = B[0] - A[0], dy = B[1] - A[1], len = Math.hypot(dx, dy), ux = dx / (len || 1), uy = dy / (len || 1);
      const off = Math.hypot(...d.off) > 1e-6;
      let nx = -uy, ny = ux;
      const m = [(A[0] + B[0]) / 2, (A[1] + B[1]) / 2], o0 = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
      const out = off ? [m[0] - o0[0], m[1] - o0[1]] : [m[0] - mid[0], m[1] - mid[1]];
      if (nx * out[0] + ny * out[1] < 0) { nx = -nx; ny = -ny; }
      const reach = Math.abs(nx) * (w / 2) + Math.abs(ny) * (hh / 2) + 9;
      const spots = [];
      for (const r of off ? [reach, reach + 22, reach + 48, -reach, reach + 80] : [reach, -reach, reach + 24, -reach - 24, reach + 60]) for (const t of [0.5, 0.3, 0.7, 0.12, 0.88]) spots.push([A[0] + dx * t + nx * r, A[1] + dy * t + ny * r, A[0] + dx * t, A[1] + dy * t, r]);
      for (const r of [reach + 40, reach + 70]) for (const k of [-1.3, 1.3]) spots.push([m[0] + nx * r + ux * w * k, m[1] + ny * r + uy * w * k, m[0], m[1], r]);
    return Object.assign(spots.map((p) => ({ p })), { geo: { a, b, A, B, off, reach } });
  }

  place(v, keepOut = []) {
    if (!this.visible || !v.w || !v.size) return;
    this.svg.setAttribute('viewBox', `0 0 ${v.w} ${v.h}`);
    if (!this.sized) { for (const it of this.items) { it.w = it.lab.offsetWidth; it.hh = it.lab.offsetHeight; } this.sized = true; }
    const taken = [...keepOut], lines = new Map(this.items.map((it) => { const g = this.spots(it, v).geo; return [it, [g.A[0], g.A[1], g.B[0], g.B[1]]]; }));
    for (const it of this.items) {
      const { w, hh } = it, all = this.spots(it, v), { a, b, A, B, off, reach } = all.geo;
      let best = null, over_ = null;
      const front = a[2] < 1 && b[2] < 1;
      if (front) for (const { p } of all) {
        const q = [p[0] - w / 2, p[1] - hh / 2, p[0] + w / 2, p[1] + hh / 2];
        if (q[0] < 6 || q[1] < 4 || q[2] > v.w - 6 || q[3] > v.h - (this.floor ? this.floor - 16 : 4) || taken.some((z) => hit(q, z)) || this.items.some((o) => o !== it && o.lab.style.visibility !== 'hidden' && crosses(q, lines.get(o)))) continue;
        if (v.covers(q)) { over_ ||= { p, q }; continue; } // rather beside the part than on it
        best = { p, q }; break;
      }
      best ||= over_;
      it.lab.style.visibility = best ? '' : 'hidden'; it.g.style.visibility = best ? '' : 'hidden';
      if (!best) continue;
      taken.push(best.q);
      it.lab.style.transform = `translate(${Math.round(best.q[0])}px,${Math.round(best.q[1])}px)`;
      const [ext, run, ticks, lead] = it.g.children, f = (x) => x.toFixed(1), L = (x0, y0, x1, y1) => `M${f(x0)} ${f(y0)}L${f(x1)} ${f(y1)}`;
      const over = (p, P) => { const l = Math.hypot(P[0] - p[0], P[1] - p[1]) || 1; return [P[0] + ((P[0] - p[0]) / l) * 6, P[1] + ((P[1] - p[1]) / l) * 6, p[0] + ((P[0] - p[0]) / l) * 3, p[1] + ((P[1] - p[1]) / l) * 3]; };
      if (off) { const e0 = over(a, A), e1 = over(b, B); ext.setAttribute('d', L(e0[2], e0[3], e0[0], e0[1]) + L(e1[2], e1[3], e1[0], e1[1])); }
      if (it.d.path?.length > 1) { // a tape round the body: only the near side is drawn
        const P = it.d.path, c = P.reduce((m, p) => m.map((x, k) => x + p[k] / P.length), [0, 0, 0]), e = v.cam.position, girth = it.d.kind === 'girth'; let on = false, d = '';
        for (const p of P) { const near = !girth || (p[0] - c[0]) * (e.x - c[0]) + (p[1] - c[1]) * (e.y - c[1]) > 0; if (near) { const q = v.project(p); d += `${on ? 'L' : 'M'}${f(q[0])} ${f(q[1])}`; } on = near; }
        run.setAttribute('d', d); ticks.setAttribute('d', ''); lead.setAttribute('d', ''); continue;
      }
      run.setAttribute('d', L(A[0], A[1], B[0], B[1]));
      ticks.setAttribute('d', [A, B].map((p) => L(p[0] - 4, p[1] + 4, p[0] + 4, p[1] - 4)).join(''));
      const gone = Math.abs(best.p[4]) > reach + 4;
      lead.setAttribute('d', gone ? L(best.p[2], best.p[3], best.p[2] + (best.p[0] - best.p[2]) * (1 - (reach - 4) / Math.abs(best.p[4])), best.p[3] + (best.p[1] - best.p[3]) * (1 - (reach - 4) / Math.abs(best.p[4]))) : '');
    }
  }
}

function crosses(q, l) { // does a line pass through the box
  for (let k = 0; k <= 12; k++) { const x = l[0] + ((l[2] - l[0]) * k) / 12, y = l[1] + ((l[3] - l[1]) * k) / 12; if (x > q[0] - 3 && x < q[2] + 3 && y > q[1] - 3 && y < q[3] + 3) return true; }
  return false;
}
