// Numbers, units and times as a person would write them.
const UNIT = { 'N m': 'N m', 'lb in': 'in-lb', 'lb ft': 'ft-lb', h: 'hours', x: 'times', 'x safety factor': 'times', 'x margin': 'times', deg: '°', C: '°C', kg: 'kg', ': 1': 'to 1', pass: '' };

/** commas from a thousand up, in the sentence, on the part and in the proof alike */
const group = (t) => { const [i, f] = String(t).split('.'); return i.replace(/\B(?=(\d{3})+$)/g, ',') + (f ? `.${f}` : ''); };
export const THIN = '\u2060\u2009\u2060';
/** the same commas for a measured number inside a sentence that came from the solver; names like 6061 are left alone */
export const regroup = (t) => String(t ?? '').replace(/\b(\d{4})-([TH]\d)/g, '$1\u2011$2').replace(/(\w)'(\w|(?=\s|$))/g, '$1’$2').replace(/(\d)( ?)x( ?)(?=\d)/g, '$1$2×$3').replace(/(?<![.\d])\b(\d{4,})(?=(?: (?:to|→) [\d.,]+)?[ \u00a0\u2009](?:N|mm|MPa|rpm|g|hours?|h|W|lb|kg|psi|bar)\b)/g, (n) => group(n)).replace(/(\d) (?=(?:N m|N|mm|cm|MPa|rpm|kg|g|°C|mm\/s|in|lb|oz|psi|bar|in-lb|ft-lb)(?![\w]))/g, '$1\u00a0').replace(/\u00a0N m\b/g, '\u00a0N\u00a0m'); // a number never parts from its unit at the end of a line, nor a grade from its temper

export function num(v) {
  if (v == null || v === '') return '';
  if (typeof v !== 'number') return String(v);
  const a = Math.abs(v);
  if (a >= 1000) return group(Math.round(v));
  if (a >= 100) return String(Number(v.toFixed(1)));
  if (a === 0) return '0';
  return String(Number(v.toPrecision(3)));
}

/** exactly what was entered, without rounding away what the person typed */
/** six figures at the most: what is past that was left behind by a conversion, not typed */
export const exact = (v) => (typeof v === 'number' ? group(Math.abs(v) >= 1000 ? Number(v.toFixed(Math.abs(v) >= 1e5 ? 0 : 1)) : Number(v.toPrecision(6))) : String(v ?? ''));
/** units people type, in the unit the job keeps */
const IN = {
  mm: { mm: 1, cm: 10, m: 1000, in: 25.4, inch: 25.4, inches: 25.4, '"': 25.4, '”': 25.4, ft: 304.8, foot: 304.8, feet: 304.8, "'": 304.8, '’': 304.8 },
  N: { n: 1, kn: 1000, lbf: 4.4482216152605, lb: 4.4482216152605, lbs: 4.4482216152605, kgf: 9.80665, kg: 9.80665 },
  'N m': { nm: 1, 'n m': 1, 'n·m': 1, ncm: 0.01, 'n cm': 0.01, 'lb ft': 1.35582, 'ft lb': 1.35582, 'lb in': 0.112985, 'in lb': 0.112985, 'in-lb': 0.112985, 'ft-lb': 1.35582 },
  MPa: { mpa: 1, bar: 0.1, kpa: 0.001, psi: 0.00689476, pa: 1e-6 }, kg: { kg: 1, g: 0.001, lb: 0.453592, lbs: 0.453592 },
  'mm/s': { 'mm/s': 1, 'cm/s': 10, 'm/s': 1000, 'm/min': 1000 / 60, 'in/s': 25.4 }, rpm: { rpm: 1 }, h: { h: 1, hour: 1, hours: 1, hr: 1, hrs: 1, day: 24, days: 24, year: 8760, years: 8760 },
};
/** what a person typed in a size field: "2,000", "2,5", "80+15", "4 in", "3 1/2 in", "9 cm - 5 mm" -> {value, plain} in the unit the job keeps, or {bad} with the piece that can't be read.
 *  base is the job's unit, k what a bare number is worth in it */
export function measure(text, base, k = 1) {
  const src = String(text).trim().toLowerCase().replace(/[×✕]/g, '*').replace(/÷/g, '/').replace(/[−–]/g, '-').replace(/\s+/g, ' '), U = IN[base] || { [String(base || '').toLowerCase()]: 1 }; if (!src) return { value: NaN, empty: true };
  const names = Object.keys(U).filter(Boolean).sort((a, b) => b.length - a.length); let at = 0, units = 0, ops = 0, last = null;
  const gap = () => { while (src[at] === ' ') at++; }, eat = (re) => { gap(); const m = re.exec(src.slice(at)); if (m) at += m[0].length; return m; }, stop = () => { throw src.slice(at).trim() || src; };
  const plain = (x) => Number(/^\d{1,3}(,\d{3})+(\.\d*)?$/.test(x) ? x.replace(/,/g, '') : x.replace(',', '.'));
  const word = () => { gap(); const rest = src.slice(at), n = names.find((x) => rest.startsWith(x) && !/^[a-z]/.test(/[a-z]$/.test(x) ? rest.slice(x.length) : '')); if (n) { at += n.length; units++; last = U[n]; return U[n]; } return null; };
  const atom = () => {
    if (eat(/^\(/)) { const v = sum(); if (!eat(/^\)/)) stop(); return v; }
    if (eat(/^-/)) { const v = atom(); return { n: -v.n, u: v.u }; }
    const f = eat(/^(?:(\d+) )?(\d+)\/(\d+)(?= ?(?:in|ft|"|”|inch)|$)/); if (f) { const u = word(); return { n: (Number(f[1] || 0) + f[2] / f[3]) * (u ?? k), u: true }; }
    const m = eat(/^(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d*)?|[.,]\d+)(?:e-?\d+)?/); if (!m) stop(); const u = word(); return u == null ? { n: plain(m[0]), u: false } : { n: plain(m[0]) * u, u: true };
  };
  const times = () => { let a = atom(), o; while ((o = eat(/^[*/x]/))) { ops++; const b = atom(); if (a.u && b.u) stop(); a = { n: o[0] === '/' ? a.n / b.n : a.n * b.n, u: a.u || b.u }; } return a; };
  const sum = () => { let a = times(), o; while ((o = eat(/^[+-]/))) { ops++; const b = times(), s = o[0] === '-' ? -1 : 1; if (a.u !== b.u) { if (!a.u) a = { n: a.n * k, u: true }; if (!b.u) b.n *= k; } a = { n: a.n + s * b.n, u: a.u }; } return a; };
  try { const v = sum(); gap(); if (at < src.length) stop(); const value = Number((v.u ? v.n : v.n * k).toPrecision(10)); return isFinite(value) ? { value, plain: !units && !ops, as: last && unitWorth(base, last) } : { value: NaN, bad: src }; } catch (e) { return { value: NaN, bad: typeof e === 'string' ? e : src }; }
}
export const unit = (u) => UNIT[u] ?? u ?? '';
const tight = (u) => (u === '°' || u === '%' ? '' : THIN);
export const withUnit = (v, u) => { const w = unit(u), n = u === 'in' && typeof v === 'number' ? inches(v) : typeof v === 'number' && v && Math.abs(v) < 0.01 ? String(Number(v.toPrecision(1))) : num(v); return w && n ? `${n}${tight(w)}${w}` : n || w; };

/** a number is shown in the unit the person typed; the job keeps the engine's own (units.py has the same table) */
const LBF = 4.4482216152605, SCALE = { mm: { mm: 1, cm: 10, in: 25.4, m: 1000, ft: 304.8 }, N: { N: 1, kN: 1000, lb: LBF, kg: 9.80665 }, 'N m': { 'N m': 1, 'N cm': 0.01, 'lb in': LBF * 0.0254, 'lb ft': LBF * 0.3048 }, MPa: { MPa: 1, bar: 0.1, psi: 0.00689475729, kPa: 0.001 }, kg: { kg: 1, g: 0.001, lb: LBF / 9.80665, oz: LBF / 9.80665 / 16 }, 'mm/s': { 'mm/s': 1, 'cm/s': 10, 'm/s': 1000, 'in/s': 25.4, 'mm/min': 1 / 60, 'm/min': 1000 / 60, 'in/min': 25.4 / 60 }, 'mm/s²': { 'mm/s²': 1, 'in/s²': 25.4 } };
export const scaleOf = (i) => SCALE[i?.unit]?.[i.show_unit] || 1;
/** the unit that is worth this much of the engine's one */
const unitWorth = (base, k) => Object.entries(SCALE[base] || {}).find(([, f]) => Math.abs(f / k - 1) < 1e-4)?.[0];
/** before there is a run to say it: garments are read in the unit that was typed, else centimetres (words.py length_unit) */
export function lengthUnit(spec, text) { if (spec?.module !== 'garment') return undefined; const m = /\d\s*(cm|centimet|in\b|inch|"|mm|millimet)/i.exec(text || ''); return m ? { c: 'cm', m: 'mm' }[m[1][0].toLowerCase()] || 'in' : 'cm'; }
/** a job is in inches or in millimetres, and everything said about it is in that system (units.py Units.system). What no input holds, such as a stress or the weight of a design being tried, goes by this */
const US = { mm: 'in', N: 'lb', 'N m': 'lb in', MPa: 'psi', kg: 'lb', 'mm/s': 'in/s', 'mm/s²': 'in/s²' }, OTHER = ['in', 'ft', 'lb', 'oz', 'lb in', 'lb ft', 'psi', 'in/s', 'in/min', 'in/s²']; let inches_ = false;
export const setSystem = (x) => { inches_ = x === 'in'; };
/** is this unit from the other system than this input is shown in? */
export const foreign = (u, i) => OTHER.includes(u) !== OTHER.includes(shownUnit(i));
/** a number in the engine's unit, said in the job's */
export const own = (v, base) => { const u = inches_ && typeof v === 'number' && US[base]; if (!u) return withUnit(v, base); const x = v / SCALE[base][u]; return withUnit(Number(x.toPrecision(3)), u); };
/** the weight of a design, from grams */
export const mass = (g) => { const oz = (g / 1000) * 16 * 9.80665 / LBF; return inches_ ? (oz >= 16 ? withUnit(oz / 16, 'lb') : withUnit(oz, 'oz')) : g >= 1000 ? `${(g / 1000).toFixed(2)}${THIN}kg` : withUnit(g >= 10 ? Math.round(g) : Number(g.toFixed(1)), 'g'); };
/** two weights set side by side, in one unit: ounces beside pounds can't be compared at a glance. a: the older one, in grams. -> [as a number, or with its unit when it has its own] */
export const masses = (a, b) => { const u = (g) => mass(g).split(THIN)[1], k = { oz: 1000 * LBF / 9.80665 / 16, lb: 1000 * LBF / 9.80665, g: 1, kg: 1000 }, to = u(b); return u(a) === to ? [mass(a).split(THIN)[0], mass(b)] : [withUnit(Number((a / k[to]).toPrecision(3)), to).split(THIN)[0], mass(b)]; };
export const shownUnit = (i) => (scaleOf(i) === 1 ? i?.unit : i.show_unit);
/** a converted number as a person would write it: a 64th stays exact (3/8 in is 0.375), anything else gets two places */
const tidy = (x) => (Math.abs(x * 64 - Math.round(x * 64)) < 2e-3 * Math.max(1, Math.abs(x) / 10) ? Math.round(x * 64) / 64 : Math.abs(x) >= 1 ? Number(x.toFixed(2)) : Number(x.toPrecision(3)));
/** one step of an input, a neat one in the unit it is shown in */
export const stepOf = (i) => { const k = scaleOf(i), st = i.step || 1; if (k === 1) return st; if (i.show_unit === 'in') for (const q of [1 / 64, 1 / 32, 1 / 16, 1 / 8, 1 / 4, 1 / 2, 1, 2, 5]) if (q * k >= st * 0.75) return q * k; for (const q of [0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1, 5, 10, 50, 100]) if (q * k >= st) return q * k; return st; };
/** a load that was converted, as a person would say it: 2,000 N is 450 lb, not 449.62. One typed in this unit is exact to two places and stays as typed (units.py force) */
const load = (x) => (Math.abs(x) < 10 || Math.abs(x - Number(x.toFixed(2))) < 1e-7 * Math.abs(x) ? tidy(x) : Number(x.toPrecision(3)));
export const shown = (i, v) => (typeof v !== 'number' ? v : scaleOf(i) === 1 ? Number(v.toPrecision(10)) : (i.unit === 'N' || i.unit === 'kg' ? load : tidy)(v / scaleOf(i)));
/** the unit the sizes of a part are read in, for one that has no value of its own yet */
export const lengthIn = (v) => [...(v?.dims || []), ...(v?.inputs || [])].find((q) => q.unit === 'mm' && q.show_unit)?.show_unit;
/** the same as text: inches the way a tape reads them */
export const inWriting = (i, v) => (typeof v === 'number' && i?.unit === 'mm' && i.show_unit === 'in' ? inches(shown(i, v)) : exact(shown(i, v)));
/** an older value said beside a new one. It is the number that was on screen, so with its own unit when that was another one (o: the input as it was) */
export const before = (i, v, o) => (o && typeof v === 'number' && shownUnit(o) !== shownUnit(i) ? sized({ ...o, value: v }) : inWriting(i, v));
/** the two ends of an input's range, as someone would say them in the unit it is shown in, rounded inwards: 10 to 300 mm is 1/2 to 11 3/4 in (units.py ends) */
export function ends(i) {
  const f = scaleOf(i), u = shownUnit(i); if (f === 1) return [num(i.min), withUnit(i.max, u)];
  const near = (v, up) => { const x = v / f, a = Math.abs(x); if (!x) return 0; if (['mm', 'cm', 'm', 'kN', 'N cm'].includes(u)) return Number(x.toPrecision(10)); const p = 10 ** Math.floor(Math.log10(a)), st = i.unit === 'mm' && u === 'in' ? (a < 0.25 ? 1 / 16 : a < 2 ? 1 / 8 : a < 12 ? 1 / 4 : a < 100 ? 1 : 5) : p * (a / p < 5 ? 0.1 : 0.5); return Number(((up ? Math.ceil(x / st - 1e-6) : Math.floor(x / st + 1e-6)) * st).toPrecision(10)) || x; };
  const lo = near(i.min, true); return [u === 'in' ? inches(lo) : num(lo), withUnit(near(i.max, false), u)];
}
/** a size a little larger than this one, on the grid of the unit it is read in */
export const larger = (v, d) => { const g = d?.show_unit === 'in' ? 25.4 / 16 : 0.5; return Number((Math.ceil((v * 1.1) / g - 1e-9) * g).toPrecision(10)); };
/** a size with its unit, in the person's unit when it has one */
export const sized = (d) => (d.show_unit === 'in' && d.unit === 'mm' ? `${inches(shown(d, d.value))}${THIN}in` : d.show_unit && scaleOf(d) !== 1 ? withUnit(shown(d, d.value), shownUnit(d)) : withUnit(d.value, d.unit));
/** inches as a tape reads them, when they fall on a sixteenth: 37.25 is "37 1/4". near: to the nearest eighth whatever they are, for what is measured off a pattern */
export function inches(v, near) { const n = Math.round(v * (near ? 8 : 16)), d = near ? 8 : 16; if (!near && (Math.abs(v * 16 - n) > 0.02 || (!n && v))) return num(v); const w = Math.floor(n / d); let r = n - w * d, q = d; while (r && r % 2 === 0) { r /= 2; q /= 2; } return r ? `${w ? `${w} ` : ''}${r}/${q}` : String(w); }

export function seconds(t) {
  const n = Math.round(t);
  if (n < 60) return `${n} second${n === 1 ? '' : 's'}`;
  const m = Math.floor(n / 60), r = n % 60;
  return `${m} minute${m === 1 ? '' : 's'}${r ? ` ${r} seconds` : ''}`;
}

export const clockWords = (t) => { const n = Math.floor(t); return n < 60 ? `${n} s` : `${Math.floor(n / 60)} min ${String(n % 60).padStart(2, '0')} s`; };

export function bytes(n) {
  if (n < 1000) return `${n} B`;
  if (n < 1e6) return `${Math.round(n / 1000)} KB`;
  return `${(n / 1e6).toFixed(1)} MB`;
}

export function when(t) {
  const d = new Date(t * 1000), now = new Date(), day = 864e5;
  const mid = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const gap = Math.round((mid(now) - mid(d)) / day);
  const date = gap === 0 ? 'Today' : gap === 1 ? 'Yesterday' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' });
  return { day: date, time: d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) };
}

export const nice = (x) => { const t = String(x ?? '').replace(/_+|-+(?!\w*\d)/g, ' ').trim(); return t.charAt(0).toUpperCase() + t.slice(1); };
/** lower-case the first word, unless it's a name like X or M6 */
export const low = (t) => (/^[A-Z][a-z’']/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);
/** how many times what's needed, the one way every margin is said. A failure never rounds up to enough */
export const times = (r) => (r == null ? '' : r <= 0 ? '0×' : r > 10 ? 'over 10×' : `${r < 1 ? Math.min(0.99, Number(r.toFixed(2))) : r >= 3 ? Number(r.toFixed(1)) : r.toFixed(2)}×`);
const ONES = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve'];
export const count = (n) => ONES[n] || String(n);
export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
