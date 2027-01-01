// The proof: every measured check as a bar against one shared limit line, so a failure is a bar that stops short.
import { calm, h, mark } from './dom.js';
import { low, num, plural } from './format.js';
import { checkWords, figures, ratio, verdict } from './plain.js';

const LINE = 0.36; // where the limit sits across the bars
/** up to the limit the scale is even; past it each step right is a multiple, and ten times is the edge */
const at = (r) => (r == null ? 0 : r <= 1 ? Math.max(0, r) * LINE : Math.min(1, LINE + (1 - LINE) * Math.log10(r)));

export class Proof {
  constructor({ onSelect }) {
    this.onSelect = onSelect; this.sel = null; this.more = false;
    this.el = h('div', { class: 'proof-list' });
  }

  render(view, prev, sel, { tell } = {}) {
    const fresh = this.id !== view.id; this.id = view.id; this.sel = sel;
    const before = new Map((prev?.verb === view.verb ? prev.checks || [] : []).map((c) => [checkWords(c).name, c]));
    const rows = (view.checks || []).map((c) => ({ c, r: ratio(c), w: checkWords(c) }));
    const bars = rows.filter((x) => !x.c.yes_no && x.c.status !== 'open').sort((a, b) => (a.c.status === 'fail' ? 0 : 1) - (b.c.status === 'fail' ? 0 : 1) || (a.r ?? 1e9) - (b.r ?? 1e9));
    const flat = rows.filter((x) => x.c.yes_no || x.c.status === 'open');
    const bad = flat.filter((x) => x.c.status !== 'pass'), ok = flat.filter((x) => x.c.status === 'pass');
    this.view = view; this.tell = tell;
    const scale = h('div', { class: 'scale', 'aria-hidden': 'true' }, h('span', { class: 'at-limit', style: { '--x': `${LINE * 100}%` }, text: 'Limit' }), ...[2, 5, 10].map((m) => h('span', { style: { '--x': `${at(m) * 100}%` }, class: m === 10 ? 'last' : '', text: `${m}×` })));
    const list = h('ol', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, bars.map((x) => this.row(x, before.get(x.w.name), fresh)));
    const kids = [];
    if (bad.length) kids.push(h('ol', { class: 'plainrows' }, bad.map((x) => this.row(x, null, fresh))));
    if (bars.length) kids.push(scale, list);
    if (ok.length) {
      const body = h('ol', { class: 'plainrows' }, ok.map((x) => this.row(x, null, fresh)));
      const d = h('details', { class: 'more', open: this.more || ok.some((x) => x.c.id === sel) || !bars.length, ontoggle: () => { this.more = d.open; } }, h('summary', {}, mark('pass'), `${plural(ok.length, bars.length ? 'more check' : 'check')} with a yes or no answer, all yes`), body);
      kids.push(d);
    }
    this.el.replaceChildren(...kids);
    if (fresh && !calm.matches) requestAnimationFrame(() => requestAnimationFrame(() => this.el.classList.add('in'))); else this.el.classList.add('in');
  }

  row({ c, r, w }, old, fresh) {
    const open = this.sel === c.id, fail = c.status === 'fail', f = figures(c), bar = !c.yes_no && c.status !== 'open';
    const x = at(r), ox = old ? at(ratio(old)) : null, moved = ox != null && Math.abs(ox - x) > 0.006;
    const id = `check-${c.id}`;
    const btn = h('button', { type: 'button', class: 'check-head', 'aria-expanded': String(open), 'aria-controls': id, onclick: () => this.onSelect(open ? null : c.id) },
      h('span', { class: 'check-name' }, fail || !bar ? mark(c.status) : null, w.name, h('span', { class: 'sr', text: `, ${{ pass: 'passes', fail: 'fails', open: 'not settled' }[c.status]}. ` })),
      h('span', { class: 'check-fig' }, h('b', { text: f.got }), f.need ? ` ${f.need}` : ''),
      bar ? h('span', { class: 'track', 'aria-hidden': 'true' },
        h('span', { class: 'bar', style: { '--to': x, '--from': moved ? ox : 0 } }),
        fail ? h('span', { class: 'gap', style: { left: `${x * 100}%`, width: `${(LINE - x) * 100}%` } }) : null,
        r != null && r > 10 ? h('span', { class: 'off' }) : null,
        moved ? h('span', { class: 'then', style: { left: `${ox * 100}%` }, title: 'Before the change' }) : null) : null);
    const li = h('li', { class: `check ${c.status}${open ? ' open' : ''}${bar ? ' has-bar' : ''}` }, btn);
    if (open) li.append(this.detail(c, w, id, moved ? old : null));
    return li;
  }

  detail(c, w, id, old) {
    const keys = (c.inputs || []).map((k) => this.view.inputs.find((i) => i.key === k)).filter(Boolean);
    const working = [c.method, c.assumes && c.assumes !== 'inputs are the manifest\'s' ? `Takes as given: ${c.assumes.replace(/the manifest's/g, 'as entered').replace(/\bmanifest\b/g, 'design')}` : ''].filter(Boolean);
    return h('div', { class: 'check-body', id },
      h('p', {}, w.why ? `${w.why} ` : '', h('strong', { text: verdict(c) })),
      old ? h('p', { class: 'dim-text', text: `Before the change it was ${figures(old).got}.` }) : null,
      keys.length ? h('p', { class: 'drives' }, 'Moved by ', ...keys.flatMap((i, n) => [n ? (n === keys.length - 1 ? ' and ' : ', ') : '', h('button', { type: 'button', class: 'link', onclick: () => this.tell?.(i.key), text: i.label.toLowerCase() })]), '.') : null,
      working.length ? h('details', { class: 'working' }, h('summary', { text: 'Show the working and its source' }), ...working.map((t) => h('p', { text: t }))) : null);
  }
}

/** one plain line about how close it is */
export function summary(view) {
  const f = (view.checks || []).filter((c) => c.status === 'fail').map((c) => ({ c, r: ratio(c) ?? 0 })).sort((a, b) => a.r - b.r)[0];
  if (f) { const t = verdict(f.c); return `${f.c && checkWords(f.c).name}? ${f.r ? `No. ${t}` : t.replace('It doesn’t.', 'No.')}`; }
  const m = (view.checks || []).filter((c) => !c.yes_no && c.status === 'pass').map((c) => ({ c, r: ratio(c) })).filter((x) => x.r != null).sort((a, b) => a.r - b.r)[0];
  if (!m) return '';
  const n = low(checkWords(m.c).name);
  return m.r < 1.005 ? `The closest call is “${n}”, right at its limit.` : `The closest call is “${n}”, ${m.r < 2 ? `${Math.round((m.r - 1) * 100)}% clear of its limit` : `${num(m.r)} times better than its limit`}.`;
}
