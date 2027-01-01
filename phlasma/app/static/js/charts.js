// A chart as a figure on the page: direct labels, one limit line, one marked point, and a reading line under the pointer.
import { h, s } from './dom.js';
import { num, regroup, withUnit } from './format.js';

const ticks = (a, b, n) => {
  const raw = (b - a) / n || 1, p = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 2.5, 5, 10].map((k) => k * p).find((k) => k >= raw) || raw, out = [];
  for (let v = Math.ceil(a / st) * st; v <= b + st * 1e-6; v += st) out.push(Number(v.toPrecision(10)));
  return out;
};
const withU = (v, u) => withUnit(v, u);

export function chart(sim, W, H) {
  const X = sim.x.values, all = sim.series.flatMap((q) => q.values).filter((v) => v != null && isFinite(v));
  const extra = [sim.limit?.value, sim.point?.y].filter((v) => v != null);
  let y0 = Math.min(0, ...all, ...extra), y1 = Math.max(...all, ...extra); if (y1 === y0) y1 = y0 + 1; y1 += (y1 - y0) * 0.08;
  const x0 = Math.min(...X, ...(sim.point ? [sim.point.x] : [])), x1 = Math.max(...X, ...(sim.point ? [sim.point.x] : []));
  const L = 64, R = Math.min(190, W * 0.2), T = 34, B = 54, px = (v) => L + ((v - x0) / (x1 - x0 || 1)) * (W - L - R), py = (v) => H - B - ((v - y0) / (y1 - y0)) * (H - T - B);
  const svg = s('svg', { class: 'chart', viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': `${sim.title}. ${sim.y.label} against ${sim.x.label}.` });
  const t = (x, y, text, cls = '', anchor = 'start') => s('text', { x, y, class: cls, 'text-anchor': anchor }, text);
  for (const v of ticks(y0, y1, 5)) svg.append(s('path', { class: 'grid', d: `M${L} ${py(v)}H${W - R}` }), t(L - 12, py(v) + 4, num(v), 'tick', 'end'));
  for (const v of ticks(x0, x1, Math.max(3, Math.floor((W - L - R) / 110)))) svg.append(t(px(v), H - B + 22, num(v), 'tick', 'middle'));
  svg.append(t(L - 12, 16, `${sim.y.label}${sim.y.unit && sim.y.unit !== 'x' ? `, ${sim.y.unit}` : ''}`, 'axis', 'start'), t(W - R, H - 8, `${sim.x.label}${sim.x.unit ? `, ${sim.x.unit}` : ''}`, 'axis', 'end'));
  const ends = [];
  sim.series.forEach((q, n) => {
    let d = '', pen = 'M';
    q.values.forEach((v, i) => { if (v == null || !isFinite(v)) { pen = 'M'; return; } d += `${pen}${px(X[i]).toFixed(1)} ${py(v).toFixed(1)}`; pen = 'L'; });
    svg.append(s('path', { class: `series s${n % 4}`, d }));
    const last = q.values.findLastIndex((v) => v != null && isFinite(v)); ends.push({ y: py(q.values[last]), x: px(X[last]), text: q.label, cls: `name s${n % 4}` });
  });
  if (sim.limit) { svg.append(s('path', { class: 'limit', d: `M${L} ${py(sim.limit.value)}H${W - R}` })); ends.push({ y: py(sim.limit.value), x: W - R, text: sim.limit.label, cls: 'name lim' }); }
  for (const e of ends) { e.lines = ['']; for (const w of regroup(e.text).replace(/(\d)x\b/g, '$1×').split(' ')) { if ((e.lines.at(-1) + w).length > Math.max(14, R / 7.4)) e.lines.push(''); e.lines[e.lines.length - 1] += `${w} `; } e.tall = 4 + e.lines.length * 15; }
  ends.sort((a, b) => a.y - b.y).forEach((e, i, a) => { if (i) e.y = Math.max(e.y, a[i - 1].y + a[i - 1].tall); });
  let low = H - B + 8; for (const e of [...ends].reverse()) { e.y = Math.min(e.y, low - (e.lines.length - 1) * 15); low = e.y - 19; } // pushed back up when they'd run past the axis
  for (const e of ends) {
    e.lines.forEach((l, k) => svg.append(t(W - R + 12, e.y + 4 + k * 15, l.trim(), e.cls)));
  }
  if (sim.point) {
    const { x, y, label } = sim.point, words = regroup(label?.replace(/(\d)x\b/g, '$1×') || withU(y, sim.y.unit)), w = words.length * 7.2, cx = px(x), cy = py(y);
    const lines = [...sim.series.flatMap((q) => q.values.slice(1).map((v, i) => [px(X[i]), q.values[i] == null ? null : py(q.values[i]), px(X[i + 1]), v == null ? null : py(v)])).filter((l) => l[1] != null && l[3] != null), ...(sim.limit ? [[L, py(sim.limit.value), W - R, py(sim.limit.value)]] : [])];
    const cost = ([bx, by]) => { let n = bx < L || bx + w > W - R || by < T || by + 18 > H - B ? 500 : 0; for (const l of lines) for (let k = 0; k <= 12; k++) { const u = l[0] + ((l[2] - l[0]) * k) / 12, v = l[1] + ((l[3] - l[1]) * k) / 12; if (u > bx - 4 && u < bx + w + 4 && v > by - 3 && v < by + 21) n++; } return n; };
    const spots = [[12, 10], [-w - 12, -28], [12, -28], [-w - 12, 10], [14, 40], [-w - 14, -58], [14, 70], [-w - 14, -88]].map(([dx, dy]) => [cx + dx, cy + dy]), at = spots.reduce((a, b) => (cost(b) < cost(a) ? b : a)); // clear of every line on the chart
    svg.append(s('circle', { class: 'point', cx, cy, r: 5 }), t(at[0], at[1] + 14, words, 'point-name'));
    const g = sim.limit?.good; if ((g === 'above' && y < sim.limit.value) || (g === 'below' && y > sim.limit.value)) svg.classList.add('miss');
  }
  const rule = s('path', { class: 'rule' }), read = t(0, T - 8, '', 'read'); svg.append(rule, read);
  svg.addEventListener('pointermove', (e) => {
    const b = svg.getBoundingClientRect(), v = x0 + (((e.clientX - b.left) * (W / b.width) - L) / (W - L - R)) * (x1 - x0);
    let i = 0; X.forEach((x, k) => { if (Math.abs(x - v) < Math.abs(X[i] - v)) i = k; });
    rule.setAttribute('d', `M${px(X[i])} ${T}V${H - B}`); read.setAttribute('x', Math.min(px(X[i]) + 8, W - R - 160));
    read.textContent = `${withU(X[i], sim.x.unit)}: ${sim.series.map((q) => withU(q.values[i], sim.y.unit)).join(', ')}`; svg.classList.add('reading');
  });
  svg.addEventListener('pointerleave', () => svg.classList.remove('reading'));
  return svg;
}

/** flat garment pieces laid out at one scale */
export function pattern(p, W, H, cm) {
  const pieces = p.pieces.map((q) => { const xs = q.outline.map((a) => a[0]), ys = q.outline.map((a) => a[1]); return { q, x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) }; }).sort((a, b) => b.h - a.h);
  const gap = 40, lay = (lim) => { let x = 0, y = 0, row = 0, wide = 0; for (const q of pieces) { if (x + q.w > lim && x) { x = 0; y += row + gap; row = 0; } q.at = [x, y]; x += q.w + gap; wide = Math.max(wide, x - gap); row = Math.max(row, q.h); } return { wide, k: Math.min((W - 84) / wide, (H - 62) / (y + row)) }; };
  const least = Math.max(...pieces.map((q) => q.w)), most = pieces.reduce((a, q) => a + q.w + gap, 0), tries = Array.from({ length: 40 }, (_, i) => least + ((most - least) * i) / 39 + 0.01); // the row width that shows the pieces largest
  const { wide, k } = lay(tries.reduce((a, b) => (lay(b).k > lay(a).k * 1.001 ? b : a))), svg = s('svg', { class: 'pattern', viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': `${pieces.length} flat pattern pieces` }), ox = (W - wide * k) / 2, oy = 44;
  for (const q of pieces) {
    const P = (a) => `${(ox + (q.at[0] + a[0] - q.x) * k).toFixed(1)} ${(oy + (q.at[1] + q.h - (a[1] - q.y)) * k).toFixed(1)}`, line = (l, c) => s('path', { class: c, d: `M${l.map(P).join('L')}Z` });
    svg.append(line(q.q.outline, 'piece')); if (q.q.seam) svg.append(line(q.q.seam, 'seam')); if (q.q.grain) svg.append(s('path', { class: 'grain', d: `M${q.q.grain.map(P).join('L')}` }));
    const cx = ox + (q.at[0] + q.w / 2) * k, cy = oy + (q.at[1] + q.h / 2) * k; if (q.w * k > 46) svg.append(s('text', { x: cx, y: q.h * k < 40 ? cy + 4 : cy, 'text-anchor': 'middle', class: 'piece-name' }, q.q.name)); if (q.w * k > 46 && q.h * k >= 40) svg.append(s('text', { x: cx, y: cy + 16, 'text-anchor': 'middle', class: 'piece-size' }, `${num(q.w / (cm ? 10 : 1))} × ${num(q.h / (cm ? 10 : 1))}\u2009${cm ? 'cm' : p.unit || 'mm'}`));
  }
  return h('div', { class: 'figure-fit' }, svg);
}
