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
  const X = sim.x.values, [x0, x1] = sim.range.x, [y0, y1] = sim.range.y, L = 64, R = 14, T = 34, B = 54, px = (v) => L + ((v - x0) / (x1 - x0 || 1)) * (W - L - R), py = (v) => H - B - ((v - y0) / (y1 - y0)) * (H - T - B);
  const svg = s('svg', { class: `chart${sim.limit?.met === false ? ' miss' : ''}`, viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': `${sim.title}. ${sim.y.label} against ${sim.x.label}.` });
  const t = (x, y, text, cls = '', anchor = 'start') => s('text', { x, y, class: cls, 'text-anchor': anchor }, text), names = [];
  const name = (q, cls, gap = 9) => { const a = q.at; if (!a) return; const end = a.align === 'end' ? 'end' : a.align === 'middle' ? 'middle' : 'start', dx = { start: gap - 1, end: 1 - gap, middle: 0 }[end]; names.push(t(px(a.x) + dx, py(a.y) + (a.side === 'below' ? gap + 12 : -gap), regroup(q.label), cls, end)); };
  for (const v of ticks(y0, y1, 5)) svg.append(s('path', { class: 'grid', d: `M${L} ${py(v)}H${W - R}` }), t(L - 12, py(v) + 4, num(v), 'tick', 'end'));
  for (const v of ticks(x0, x1, Math.max(3, Math.floor((W - L - R) / 110)))) svg.append(t(px(v), H - B + 22, num(v), 'tick', 'middle'));
  const alone = sim.series.length === 1 && sim.series[0].label === sim.y.label; // said once, on the axis
  svg.append(t(L - 12, 16, `${sim.y.label}${sim.y.unit && sim.y.unit !== 'x' ? `, ${sim.y.unit}` : ''}`, 'axis', 'start'), t(W - R, H - 8, `${sim.x.label}${sim.x.unit ? `, ${sim.x.unit}` : ''}`, 'axis', 'end'));
  sim.series.forEach((q, n) => {
    let d = '', pen = 'M';
    q.values.forEach((v, i) => { if (v == null || !isFinite(v)) { pen = 'M'; return; } d += `${pen}${px(X[i]).toFixed(1)} ${py(v).toFixed(1)}`; pen = 'L'; });
    svg.append(s('path', { class: `series s${n % 4}`, d })); if (!alone) name(q, 'name');
  });
  if (sim.limit) { svg.append(s('path', { class: 'limit', d: `M${L} ${py(sim.limit.value)}H${W - R}` })); name(sim.limit, 'name lim'); }
  if (sim.point) { svg.append(s('circle', { class: 'point', cx: px(sim.point.x), cy: py(sim.point.y), r: 5 })); name(sim.point, 'point-name', 13); }
  svg.append(...names);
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
