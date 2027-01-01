// Numbers, units and times as a person would write them.
const UNIT = { 'N m': 'N m', h: 'hours', x: 'times', 'x safety factor': 'times', 'x margin': 'times', C: '°C', kg: 'kg', ': 1': 'to 1', pass: '' };

export function num(v) {
  if (v == null || v === '') return '';
  if (typeof v !== 'number') return String(v);
  const a = Math.abs(v);
  if (a >= 10000) return Math.round(v).toLocaleString('en-US');
  if (a >= 100) return String(Math.round(v));
  if (a === 0) return '0';
  return String(Number(v.toPrecision(3)));
}

/** exactly what was entered, without rounding away what the person typed */
export const exact = (v) => (typeof v === 'number' ? String(Number(v.toPrecision(10))) : String(v ?? ''));
export const unit = (u) => UNIT[u] ?? u ?? '';
export const withUnit = (v, u) => [num(v), unit(u)].filter(Boolean).join(' ');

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
