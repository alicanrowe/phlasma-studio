// A chart as a figure on the page: every line named at its end, one limit line, one marked point, and a reading line under the pointer.
// No dashes here: on this page a dashed line means something was assumed.
import { h, s } from './dom.js';
import { num, regroup, unit, withUnit } from './format.js';

const ticks = (a, b, n) => {
  const raw = (b - a) / n || 1, p = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 2.5, 5, 10].map((k) => k * p).find((k) => k >= raw) || raw, out = [];
  for (let v = Math.ceil(a / st) * st; v <= b + st * 1e-6; v += st) out.push(Number(v.toPrecision(10)));
  return out;
};
const withU = (v, u) => withUnit(v, u);

let pen_;
const wide = (text, px, bold) => { pen_ ||= document.createElement('canvas').getContext('2d'); pen_.font = `${bold ? 600 : 400} ${px}px "DM Sans",sans-serif`; return pen_.measureText(text).width; };
/** a label broken into lines no wider than lim */
const wrap = (text, px, lim) => { const out = []; for (const w of text.split(' ')) { const l = out.length ? `${out.at(-1)} ${w}` : w; if (out.length && wide(l, px) <= lim) out[out.length - 1] = l; else out.push(w); } return out; };

export function chart(sim, W, H) {
  const F = Math.max(13, parseFloat(getComputedStyle(document.documentElement).fontSize) * 0.87), lh = F * 1.25, X = sim.x.values, [x0, x1] = sim.range.x, all = sim.series.flatMap((q) => q.values).filter((v) => v != null && isFinite(v)), lim = sim.limit?.value;
  // a need far below what there is would lie on the floor of the scale and say nothing: two plain bars say it at a glance
  if (sim.point && sim.y.scale !== 'log' && lim > 0 && sim.limit.good === 'above' && sim.point.y > 8 * lim && !/^motor/.test(sim.id || '')) return bars(sim, W, F);
  const log = sim.y.scale === 'log', y0 = log ? 10 ** Math.floor(Math.log10(Math.min(lim, ...all) * 0.999)) : sim.range.y[0], y1 = log ? 10 ** Math.ceil(Math.log10(Math.max(...all, lim) * 1.001)) : sim.range.y[1], f = log ? Math.log10 : (v) => v;
  const P_ = sim.fix, near = P_ && X.reduce((b, x, k) => (Math.abs(x - P_.x) < Math.abs(X[b] - P_.x) ? k : b), 0), off = (q) => (q.values[near] == null ? 1e9 : Math.abs(q.values[near] * (P_.x / (X[near] || 1)) - P_.y)), lit = P_ ? sim.series.reduce((b, q, n) => (off(q) < off(sim.series[b]) ? n : b), 0) : -1; // the line that the fix stands on is as bright as the fix
  const alone = sim.series.length === 1 && (sim.series[0].label === sim.y.label || !sim.series[0].label), ends = []; // said once, on the axis
  sim.series.forEach((q, n) => { if (!alone) { let k = q.values.length - 1; while (k > 0 && (q.values[k] == null || !isFinite(q.values[k]))) k--; ends.push({ text: regroup(q.label), v: q.values[k], x: X[k], cls: `name n${n % 4}${n === lit ? ' lit' : ''}` }); } });
  if (sim.limit) ends.push({ text: regroup(sim.limit.label), v: lim, x: x1, cls: 'name lim' });
  for (const e of ends) { e.lines = wrap(e.text, F, Math.max(90, Math.min(190, W * 0.2))); e.h = e.lines.length * lh; e.w = Math.max(...e.lines.map((l) => wide(l, F))); }
  const ys = log ? Array.from({ length: Math.round(Math.log10(y1 / y0)) + 1 }, (_, k) => Number((y0 * 10 ** k).toPrecision(6))) : ticks(y0, y1, 5), L = Math.max(...ys.map((v) => wide(num(v), F))) + 16, R = ends.length ? Math.max(...ends.map((e) => e.w)) + 18 : 30, T = lh * 2.2, B = lh * 3.2;
  const px = (v) => L + ((v - x0) / (x1 - x0 || 1)) * (W - L - R), py = (v) => H - B - ((f(Math.max(v, log ? y0 : -1e99)) - f(y0)) / (f(y1) - f(y0))) * (H - T - B);
  const svg = s('svg', { class: `chart${sim.limit?.met === false ? ' miss' : ''}`, viewBox: `0 0 ${W} ${H}`, width: W, height: H, style: `font-size:${F}px`, role: 'img', 'aria-label': `${sim.title}. ${sim.y.label} against ${sim.x.label}.` });
  const t = (x, y, text, cls = '', anchor = 'start') => s('text', { x, y, class: cls, 'text-anchor': anchor }, text);
  for (const v of ys) svg.append(s('path', { class: 'grid', d: `M${L} ${py(v)}H${W - R}` }), t(L - 12, py(v) + F * 0.33, num(v), 'tick', 'end'));
  for (const v of ticks(x0, x1, Math.max(3, Math.floor((W - L - R) / 110)))) svg.append(t(px(v), H - B + lh * 1.35, num(v), 'tick', 'middle'));
  svg.append(t(0, F, `${regroup(sim.y.label)}${sim.y.unit && sim.y.unit !== 'x' ? `, ${unit(sim.y.unit)}` : ''}${log ? '. Each line is ten times the one below' : ''}`, 'axis'), t(W - R, H - 6, `${sim.x.label}${sim.x.unit ? `, ${unit(sim.x.unit)}` : ''}`, 'axis', 'end'));
  if (sim.limit) svg.append(s('path', { class: 'limit', d: `M${L} ${py(lim)}H${W - R}` }));
  sim.series.forEach((q, n) => { let d = '', pen = 'M'; q.values.forEach((v, i) => { if (v == null || !isFinite(v)) { pen = 'M'; return; } d += `${pen}${px(X[i]).toFixed(1)} ${py(v).toFixed(1)}`; pen = 'L'; }); svg.append(s('path', { class: `series s${n % 4}${n === lit ? ' lit' : ''}`, d })); });
  for (const e of ends.filter((q) => px(q.x) < W - R - 60)) { ends.splice(ends.indexOf(e), 1); e.lines = [e.text]; svg.append(t(px(e.x) + 8, py(e.v) + F * 0.2, e.text, e.cls)); } // a line that stops early is named where it stops
  // names stand at the end of their lines, pushed apart where two lines end close together
  ends.sort((a, b) => py(a.v) - py(b.v)); let y = T - lh; for (const e of ends) { e.y = Math.max(y, py(e.v) - e.h / 2); y = e.y + e.h + 4; }
  y = H - B + lh * 0.6; for (const e of [...ends].reverse()) { e.y = Math.min(e.y, y - e.h); y = e.y - 4; }
  for (const e of ends) { const at = px(e.x), x = W - R + 12, mid = e.y + e.h / 2; if (Math.abs(mid - py(e.v)) > 5 || at < W - R - 3) svg.append(s('path', { class: 'tie', d: `M${at + 3} ${py(e.v)}L${x - 4} ${mid}` })); e.lines.forEach((l, k) => svg.append(t(x, e.y + lh * k + F * 0.98, l, e.cls))); }
  const named = []; // where words already stand
  for (const P of [sim.point, sim.fix].filter(Boolean)) {
    const ok = P === sim.fix ? ' ok' : '', cx = px(P.x), cy = py(P.y), text = regroup(sim.fix ? P.label.replace(/, [\d.]+\u00d7 what.s needed$/, '') : P.label), w = wide(text, F, true), g = 12; // beside its dot, on whichever side is clear of the lines
    for (const o of [sim.point, sim.fix]) if (o && o !== P) named.push([px(o.x) - 8, py(o.y) - 8, px(o.x) + 8, py(o.y) + 8]);
    const spots = [12, 26, 42, 60, 80, 102].flatMap((d) => [-w - g, Math.max(-w - g, L + 5 - cx), g, -w / 2, -w * 0.8, -w * 0.2].flatMap((dx) => [[cx + dx, cy - d], [cx + dx, cy + d + F * 0.8]])); // the nearest clear place
    const clash = ([x, b]) => { const q = [x - 4, b - F - 2, x + w + 4, b + 5]; let n = q[0] < L || q[2] > W - R || q[1] < T - lh ? 400 : 0; if (sim.limit && py(lim) > q[1] && py(lim) < q[3]) n += 30; if (named.some((o) => q[0] < o[2] && q[2] > o[0] && q[1] < o[3] && q[3] > o[1])) n += 200; for (const o of sim.series) for (let i = 1; i < X.length; i++) { const a = o.values[i - 1], c = o.values[i]; if (a == null || c == null) continue; for (let k = 0; k <= 24; k++) { const u = px(X[i - 1] + ((X[i] - X[i - 1]) * k) / 24), v = py(a + ((c - a) * k) / 24); if (u > q[0] && u < q[2] && v > q[1] && v < q[3]) n += 4; } } return n; };
    const [x, b] = spots.map((p, k) => [p, clash(p) + k * 0.15]).sort((a, c) => a[1] - c[1])[0][0]; if (ok && b < cy - 24) svg.append(s('path', { class: 'tie', d: `M${cx} ${cy - 8}L${Math.max(x, Math.min(cx, x + w))} ${b + 5}` })); named.push([x - 4, b - F - 2, x + w + 4, b + 5]); svg.append(s('circle', { class: `point${ok}`, cx, cy, r: 5 }), t(x, b, text, `point-name${ok}`));
  }
  const rule = s('path', { class: 'rule' }), read = t(0, T - 8, '', 'read'); svg.append(rule, read);
  svg.addEventListener('pointermove', (e) => {
    const b = svg.getBoundingClientRect(), v = x0 + (((e.clientX - b.left) * (W / b.width) - L) / (W - L - R)) * (x1 - x0);
    let i = 0; X.forEach((x, k) => { if (Math.abs(x - v) < Math.abs(X[i] - v)) i = k; });
    rule.setAttribute('d', `M${px(X[i])} ${T}V${H - B}`); read.textContent = `${withU(X[i], sim.x.unit)}: ${sim.series.filter((q) => q.values[i] != null).map((q) => withU(q.values[i], sim.y.unit)).join(', ')}`;
    read.setAttribute('x', Math.max(L, Math.min(px(X[i]) + 8, W - wide(read.textContent, F) - 8))); svg.classList.add('reading');
  });
  svg.addEventListener('pointerleave', () => svg.classList.remove('reading'));
  return svg;
}

/** what there is over what is needed, at one even scale that starts at nothing */
function bars(sim, W, F) {
  const P = sim.point, lim = sim.limit.value, at = (q) => q.values[sim.x.values.reduce((b, x, k) => (Math.abs(x - P.x) < Math.abs(sim.x.values[b] - P.x) ? k : b), 0)], big = F * 1.9, full = Math.min(W, 760), gap = F * 5.4, least = sim.series.slice(1).map((q) => [q.label, at(q)]).filter(([, v]) => v > 0);
  const rows = [[sim.series[0].label || sim.y.label, P.y, 'has'], ...least.map(([l, v]) => [l, v, 'needs']), [sim.limit.label, lim, 'needs']], said = /([\d.,]+)× what['’]s needed/.exec(P.label || '')?.[1], times = P.y / lim, H = big * 2.2 + gap * rows.length, head = `${said || (times >= 10 ? num(Math.round(times)) : num(Number(times.toPrecision(2))))}× what’s needed`;
  const svg = s('svg', { class: 'chart plain', viewBox: `0 0 ${full} ${H}`, width: full, height: H, style: `font-size:${F}px`, role: 'img', 'aria-label': `${sim.title}. ${head}.` });
  svg.append(s('text', { x: 0, y: big, class: 'point-name', style: `font-size:${big}px` }, head), s('text', { x: 0, y: big + F * 1.7, class: 'axis' }, `${sim.x.label ? `${sim.x.label}: ` : 'At '}${withU(P.x, sim.x.unit)}`));
  rows.forEach(([label, v, cls], n) => { const y = big * 2.2 + F * 2.2 + n * gap; svg.append(s('text', { x: 0, y, class: 'name n0' }, regroup(label)), s('text', { x: full, y, class: 'point-name', 'text-anchor': 'end' }, withU(v, sim.y.unit)), s('rect', { x: 0, y: y + F * 0.8, width: Math.max(2, (full * v) / P.y), height: 6, fill: cls === 'has' ? '#fff' : '#b5b5b5' })); });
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
