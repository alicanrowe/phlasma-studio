// Numbers, units and times as a person would write them.
const UNIT = { 'N m': 'N m', h: 'hours', x: 'times', 'x safety factor': 'times', 'x margin': 'times', deg: '°', C: '°C', kg: 'kg', ': 1': 'to 1', pass: '' };

/** commas from a thousand up, in the sentence, on the part and in the proof alike */
const group = (t) => { const [i, f] = String(t).split('.'); return i.replace(/\B(?=(\d{3})+$)/g, ',') + (f ? `.${f}` : ''); };
export const THIN = '\u2060\u2009\u2060';
/** the same commas for a measured number inside a sentence that came from the solver; names like 6061 are left alone */
export const regroup = (t) => String(t ?? '').replace(/(\w)'(\w|(?=\s|$))/g, '$1’$2').replace(/\b(\d{4,})(?=(?: (?:to|→) [\d.,]+)?[ \u00a0\u2009](?:N|mm|MPa|rpm|g|hours?|h|W)\b)/g, (n) => group(n));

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
export const exact = (v) => (typeof v === 'number' ? group(Number(v.toPrecision(10))) : String(v ?? ''));
/** what a person typed, as a number: "2,000" is two thousand, "2,5" is two and a half */
export const typed = (t) => { const x = String(t).trim().replace(/\s+/g, ''); return x === '' ? NaN : Number(/^-?\d{1,3}(,\d{3})+(\.\d*)?$/.test(x) ? x.replace(/,/g, '') : x.replace(',', '.')); };
export const unit = (u) => UNIT[u] ?? u ?? '';
const tight = (u) => (u === '°' || u === '%' ? '' : THIN);
export const withUnit = (v, u) => { const w = unit(u), n = num(v); return w && n ? `${n}${tight(w)}${w}` : n || w; };

/** lengths a person gave in centimetres or inches are shown that way; the job keeps millimetres */
export const scaleOf = (i) => (i?.unit === 'mm' ? { cm: 10, in: 25.4 }[i.show_unit] || 1 : 1);
/** before there is a run to say it: garments are read in the unit that was typed, else centimetres (words.py length_unit) */
export function lengthUnit(spec, text) { if (spec?.module !== 'garment') return undefined; const m = /\d\s*(cm|centimet|in\b|inch|"|mm|millimet)/i.exec(text || ''); return m ? { c: 'cm', m: 'mm' }[m[1][0].toLowerCase()] || 'in' : 'cm'; }
export const shownUnit = (i) => (scaleOf(i) === 1 ? i?.unit : i.show_unit);
export const shown = (i, v) => (typeof v !== 'number' ? v : scaleOf(i) === 25.4 ? Number((v / 25.4).toFixed(2)) : Number((v / scaleOf(i)).toPrecision(10)));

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

export const nice = (x) => { const t = String(x ?? '').replace(/[_-]+/g, ' ').trim(); return t.charAt(0).toUpperCase() + t.slice(1); };
/** lower-case the first word, unless it's a name like X or M6 */
export const low = (t) => (/^[A-Z][a-z’']/.test(t) ? t.charAt(0).toLowerCase() + t.slice(1) : t);
export const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
