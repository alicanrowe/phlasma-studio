// What was asked for, drawn as lines with its sizes while the part itself is still being worked out. Only sizes in the request are
// drawn solid and white. What was assumed is grey, and the rest of the shape is dashed, because nobody has chosen it yet.
import { s } from './dom.js';
import { shown, shownUnit, sized, withUnit } from './format.js';

const SX = [0.83, 0.28], SY = [0.557, -0.38], SZ = -0.9; // how far along and across the picture each direction goes
const flat = ([x, y, z]) => [x * SX[0] + y * SY[0], x * SX[1] + y * SY[1] + z * SZ];
const big = (i) => parseFloat(String(i?.value ?? '').replace(/^M/i, '')) || null; // M6 is 6 mm across

/** the lines and labels of a request, or null when it gives too little to draw */
export function plan(inputs) {
  const by = new Map(inputs.map((i) => [i.key, i])), num = (k) => (typeof by.get(k)?.value === 'number' && by.get(k).value > 0 ? by.get(k).value : null), given = (k) => by.get(k)?.source === 'stated', lines = [], marks = [];
  const line = (pts, sure, soft) => lines.push({ pts, sure, soft }), ring = (c, r, u, v, sure) => line(Array.from({ length: 49 }, (_, n) => { const a = (n * Math.PI) / 24; return c.map((q, k) => q + r * (Math.cos(a) * u[k] + Math.sin(a) * v[k])); }), sure);
  const size = (k, a, b, out, text) => { const i = by.get(k); marks.push({ a, b, out, text: text || (i.unit === 'mm' ? sized(i) : withUnit(shown(i, i.value), shownUnit(i))), sure: given(k) }); }, X = [1, 0, 0], Y = [0, 1, 0], Z = [0, 0, 1];
  const holes = [0, 1, 2, 3].filter((n) => by.has(`i${n}_screw`) || by.has(`i${n}_wscrew`) || by.has(`i${n}_count`) || by.has(`i${n}_d`)).map((n) => { const k = (q) => `i${n}_${q}`, count = num(k('count')) || 1, dx = num(k('dx')), dy = num(k('dy')), sk = ['screw', 'wscrew'].map(k).find((q) => by.has(q)); return { n, k, count, dx, dy, d: num(k('d')) || (sk === k('wscrew') ? null : big(by.get(sk))) || 5, screw: !!sk, dk: by.has(k('d')) ? k('d') : sk }; }).filter((q) => q.dk);
  const spots = (q) => (q.count === 1 ? [[0, 0]] : q.dx && q.dy && q.count === 4 ? [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => [a * q.dx / 2, b * q.dy / 2]) : q.count === 2 && (q.dx || q.dy) && !(q.dx && q.dy) ? [-1, 1].map((a) => (q.dx ? [a * q.dx / 2, 0] : [0, a * q.dy / 2])) : []); // a pattern whose places aren't known is left out

  const D = num('outside_d'), W = num('size_x'), H = num('size_y'), T = num('size_z');
  if (D) {
    const t = T || D * 0.3, r = D / 2, c = Math.hypot(SX[0], SY[0]), e = [SX[0] / c, SY[0] / c]; ring([0, 0, t], r, X, Y, given('outside_d')); // the near half of the far rim, and the two sides
    line(Array.from({ length: 25 }, (_, n) => { const a = Math.atan2(e[1], e[0]) - (n * Math.PI) / 24; return [r * Math.cos(a), r * Math.sin(a), 0]; }), given('outside_d'));
    for (const q of [1, -1]) line([[q * r * e[0], q * r * e[1], 0], [q * r * e[0], q * r * e[1], t]], !!T && given('size_z'));
    size('outside_d', [-r * e[0], -r * e[1], t], [r * e[0], r * e[1], t], [0, -1, r * 0.5]); if (T) size('size_z', [r * e[0], r * e[1], 0], [r * e[0], r * e[1], t], [1, 0, 0]);
    for (const q of holes) for (const [x, y] of spots(q)) ring([x, y, t], q.d / 2, X, Y, given(q.dk));
    const q = holes.find((o) => o.count === 1); if (q) marks.push({ at: [0, 0, t], text: q.screw ? String(by.get(q.dk).value) : sized(by.get(q.dk)), sure: given(q.dk) });
    return { lines, marks, dashed: lines.some((l) => !l.sure) };
  }
  const deep = /^Depth/.test(by.get('size_x')?.label || '') && [...by.keys()].some((k) => /_reach$/.test(k)); // a bracket's depth is how far it stands off the wall, not the side of a plate
  if (W && H && !deep) {
    const t = T || Math.max(W, H) * 0.08, x = W / 2, y = H / 2, a = [-x, -y], b = [x, -y], c = [x, y], d = [-x, y], sx = given('size_x'), sy = given('size_y'), sz = !!T && given('size_z'), up = (p, z) => [...p, z];
    line([up(a, t), up(b, t)], sx); line([up(d, t), up(c, t)], sx); line([up(a, 0), up(b, 0)], sx); line([up(b, t), up(c, t)], sy); line([up(a, t), up(d, t)], sy); line([up(b, 0), up(c, 0)], sy); for (const p of [a, b, c]) line([up(p, 0), up(p, t)], sz);
    size('size_x', up(a, 0), up(b, 0), [0, 1, 0]); size('size_y', up(b, 0), up(c, 0), [0, 1, 0]); if (T) size('size_z', up(a, 0), up(a, t), [-1, 0, 0]);
    const w = num('dim_0'); if (w && T > w * 2 && /wall/i.test(by.get('dim_0').label || '') && Math.min(x, y) > w) line([[-x + w, -y + w, t], [x - w, -y + w, t], [x - w, y - w, t], [-x + w, y - w, t], [-x + w, -y + w, t]], given('dim_0'));
    for (const q of holes) { const at = spots(q); for (const [u, v] of at) ring([u, v, t], q.d / 2, X, Y, given(q.dk)); if (at.length) marks.push({ at: [...at.at(-1), t].map((v, n) => (n ? v : v + q.d / 2)), text: `${q.count > 1 ? `${q.count} × ` : ''}${q.screw ? by.get(q.dk).value : sized(by.get(q.dk))}`, sure: given(q.dk), side: true }); }
    return { lines, marks, dashed: lines.some((l) => !l.sure) };
  }
  const load = [...by.keys()].find((k) => /^load\d+$/.test(k)), rk = [...by.keys()].find((k) => /_reach$/.test(k)), fix = holes.find((q) => q.count > 1 && spots(q).length), pipe = holes.find((q) => !q.screw && q.count === 1 && num(q.dk));
  if (!load && !rk) return null; // something that stands off a wall: the wall, its holes, how far out the load is
  const gap = fix ? fix.dx || fix.dy : 40, out = num(rk) || Math.max(gap, (pipe?.d || 0) * 1.4), h = gap * 0.5 + Math.max(fix?.dx ? 0 : gap / 2, 0) + (fix?.d || 6), b = (fix?.dx ? gap / 2 : gap * 0.25) + (fix?.d || 6) * 1.6, e = Math.max(h, b) * 1.12, t = Math.max(3, gap * 0.08);
  line([[0, -e, -e], [0, e, -e], [0, e, e], [0, -e, e], [0, -e, -e]], true, true); marks.push({ at: [0, e, e], text: 'the wall', soft: true, up: true });
  line([[0, -b, -h], [0, b, -h], [0, b, h], [0, -b, h], [0, -b, -h]], false);
  for (const q of holes.filter((o) => o.screw || o.count > 1)) for (const [u, v] of spots(q)) ring(q.dx ? [0, u, v] : [0, 0, v], q.d / 2, Y, Z, given(q.dk));
  if (fix) { const k = fix.dx ? fix.k('dx') : fix.k('dy'), p = fix.dx ? [[0, -gap / 2, 0], [0, gap / 2, 0]] : [[0, 0, -gap / 2], [0, 0, gap / 2]]; size(k, ...p, fix.dx ? [0, -1, h] : [-1, 0, b], `${fix.count} × ${fix.screw ? by.get(fix.dk).value : ''}${fix.screw ? ', ' : ''}${sized(by.get(k))} apart`); }
  const far = Math.max(deep && W > out ? W : out + (pipe ? pipe.d * 0.7 : gap * 0.12), 1), low = pipe ? t - h : h, mid = low + (pipe ? pipe.d / 2 : 0), w = Math.min(b, Math.max(gap * 0.2, 6)) * 0.8; // the arm is anybody's guess, so it is dashed. It stands out from the top of the plate, where nearly every bracket that is worked out has it
  line([[0, -w, low], [far, -w, low], [far, w, low], [0, w, low]], false); line([[0, -w, low - t], [far, -w, low - t], [far, w, low - t]], false); line([[far, -w, low], [far, -w, low - t]], false); line([[far, w, low], [far, w, low - t]], false);
  if (pipe) { const r = pipe.d / 2, l = w * 1.5, a0 = Math.atan2(0.9, 0.55), near = (a, y) => [out + r * Math.cos(a), y, mid + r * Math.sin(a)], sure = given(pipe.dk); ring([out, -l, mid], r, X, Z, sure); line(Array.from({ length: 25 }, (_, n) => near(a0 + 0.75 - (n * Math.PI) / 24, l)), sure); for (const a of [a0 + 0.75, a0 + 0.75 - Math.PI]) line([near(a, -l), near(a, l)], sure); marks.push({ at: [out + r, l, mid], text: sized(by.get(pipe.dk)), sure, side: true }); }
  if (num(rk)) size(rk, [0, -w, low - t], [out, -w, low - t], [0, 1, 0]);
  if (load && num(load)) { const dir = by.get(`${load}_dir`)?.value || 'down', top = pipe ? mid + pipe.d / 2 : low, L = gap * 0.6, i = by.get(load), ends = { down: [[out, 0, top + L], [out, 0, top]], up: [[out, 0, top], [out, 0, top + L]], out: [[far, 0, mid], [far + L, 0, mid]], in: [[far + L, 0, mid], [far, 0, mid]], left: [[out, 0, top], [out, -L, top]], right: [[out, 0, top], [out, L, top]] }[dir]; if (ends) marks.push({ arrow: ends, text: withUnit(shown(i, i.value), shownUnit(i)), sure: given(load) }); }
  return { lines, marks, dashed: true };
}

/** the drawing of a plan, fitted into a box of w by h */
export function outline(inputs, w, h) {
  const p = plan(inputs); if (!p) return null;
  const pts = [...p.lines.flatMap((l) => l.pts), ...p.marks.flatMap((m) => m.arrow || [])].map(flat), lo = [0, 1].map((k) => Math.min(...pts.map((q) => q[k]))), hi = [0, 1].map((k) => Math.max(...pts.map((q) => q[k])));
  const k = Math.min((w - 260) / (hi[0] - lo[0]), (h - 170) / (hi[1] - lo[1]), (w * 0.62) / (hi[0] - lo[0])), at = (q) => { const f = flat(q); return [w / 2 + (f[0] - (lo[0] + hi[0]) / 2) * k, h / 2 + (f[1] - (lo[1] + hi[1]) / 2) * k].map((v) => Math.round(v * 10) / 10); }, mid = [w / 2, h / 2];
  if (!(k > 0)) return null;
  const kids = p.lines.map((l) => s('path', { class: l.soft ? 'soft' : l.sure ? null : 'loose', d: `M${l.pts.map(at).map((q) => q.join(' ')).join('L')}` })), drawn = p.lines.map((l) => l.pts.map(at)), words = [], taken = [];
  const word = (x, y, m, anchor) => { words.push({ x, y, m, anchor }); return null; };
  for (const m of p.marks) {
    if (m.arrow) { const [a, b] = m.arrow.map(at); drawn.push([a, b]); const n = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, u = [(b[0] - a[0]) / n, (b[1] - a[1]) / n]; kids.push(s('path', { class: m.sure ? 'load' : 'load loose', d: `M${a}L${b}M${b[0] - 11 * u[0] - 5 * u[1]} ${b[1] - 11 * u[1] + 5 * u[0]}L${b}L${b[0] - 11 * u[0] + 5 * u[1]} ${b[1] - 11 * u[1] - 5 * u[0]}` }), word(a[0] + 12, a[1] + 5, m, 'start')); continue; }
    if (m.at) { const [x, y] = at(m.at); kids.push(m.side ? word(x + 16, y + 5, m, 'start') : m.up ? word(x + (m.soft ? -8 : 0), y - (m.soft ? -24 : 24), m, m.soft ? 'end' : 'middle') : word(x, y + 5, m, 'middle')); continue; }
    const [a, b] = [at(m.a), at(m.b)], n = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1; let o = [(b[1] - a[1]) / n, -(b[0] - a[0]) / n]; const away = [(a[0] + b[0]) / 2 - mid[0], (a[1] + b[1]) / 2 - mid[1]], want = Math.abs(m.out[0]) === 1 ? [m.out[0], 0] : [0, m.out[1]]; if (o[0] * want[0] + o[1] * want[1] < 0 || (!want[0] && !want[1] && o[0] * away[0] + o[1] * away[1] < 0)) o = o.map((v) => -v);
    const gap = 20 + (m.out[2] ? Math.abs(flat(Math.abs(m.out[0]) ? [0, m.out[2], 0] : [0, 0, m.out[2]])[Math.abs(m.out[0]) ? 0 : 1]) * k : 0), A = a.map((v, q) => v + o[q] * gap), B = b.map((v, q) => v + o[q] * gap), M = [(A[0] + B[0]) / 2 + o[0] * 12, (A[1] + B[1]) / 2 + o[1] * 12];
    m.along = [0, 0.2, 0.34, -0.2, -0.34, 0.6, 1, 1.3].flatMap((t) => [0, 8, 16, 26, 40].map((r) => [(B[0] - A[0]) * t + o[0] * r, (B[1] - A[1]) * t + o[1] * r])); // it first slides along its own line
    drawn.push([A, B], ...[[a, A], [b, B]].map(([u, v]) => [u.map((x, q) => x + o[q] * 5), v.map((x, q) => x + o[q] * 5)])); kids.push(s('path', { class: 'dim', d: `M${a.map((v, q) => v + o[q] * 5)}L${a.map((v, q) => v + o[q] * (gap + 5))}M${b.map((v, q) => v + o[q] * 5)}L${b.map((v, q) => v + o[q] * (gap + 5))}M${A}L${B}` }), word(M[0], M[1] + 5 + (o[1] > 0.5 ? 6 : o[1] < -0.5 ? -4 : 0), m, o[0] > 0.3 ? 'start' : o[0] < -0.3 ? 'end' : 'middle'));
  }
  // the words go on last, each moved as little as it takes to stand clear of every line and of the words before it
  const meets = ([x0, y0, x1, y1]) => drawn.some((l) => l.slice(1).some((v, n) => { const u = l[n]; let t0 = 0, t1 = 1; for (const [d, q0, q1] of [[v[0] - u[0], x0 - u[0], x1 - u[0]], [v[1] - u[1], y0 - u[1], y1 - u[1]]]) { if (Math.abs(d) < 1e-6) { if (q0 > 0 || q1 < 0) return false; } else { t0 = Math.max(t0, Math.min(q0 / d, q1 / d)); t1 = Math.min(t1, Math.max(q0 / d, q1 / d)); } } return t0 < t1; })) || taken.some((q) => q[0] < x1 && q[2] > x0 && q[1] < y1 && q[3] > y0);
  const ways = [...Array(25).keys()].flatMap((n) => [[0, -1], [0, 1], [-1, 0], [1, 0], [-0.7, -0.7], [0.7, -0.7], [-0.7, 0.7], [0.7, 0.7]].map(([u, v]) => [u * n * 6, v * n * 6]));
  for (const { x, y, m, anchor } of words) { const W = String(m.text).length * 8.6, left = anchor === 'start' ? 0 : anchor === 'end' ? W : W / 2, box = ([u, v]) => [x + u - left - 7, y + v - 15, x + u - left + W + 7, y + v + 7], [u, v] = [...(m.along || []), ...ways].find((q) => { const c = box(q); return c[0] > 4 && c[2] < w - 4 && c[1] > 2 && c[3] < h - 2 && !meets(c); }) || [0, 0]; taken.push(box([u, v])); kids.push(s('text', { x: x + u, y: y + v, 'text-anchor': anchor, class: m.soft ? 'soft' : m.sure ? null : 'loose' }, m.text)); }
  const el = s('svg', { class: 'outline', viewBox: `0 0 ${w} ${h}`, role: 'img', 'aria-label': `An outline of the request: ${p.marks.filter((m) => !m.soft).map((m) => m.text).join(', ')}` }, kids.filter(Boolean));
  return { el, dashed: p.dashed };
}
