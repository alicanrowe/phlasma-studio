// The proof: every measured check as a bar against one limit line, so a failure is a bar that stops short.
import { calm, h, mark } from './dom.js';
import { plural, regroup } from './format.js';
import { answer, checkWords, ratio } from './plain.js';

const LINE = 0.4; // where the limit sits across the bars
/** even up to the limit; past it the bar slows down, and ten times is the edge */
const at = (r) => (r == null ? 0 : r <= 1 ? Math.max(0, r) * LINE : Math.min(1, LINE + (1 - LINE) * Math.log10(r)));

/** worst first */
export const ranked = (view) => (view.checks || []).map((c) => ({ c, r: ratio(c), w: checkWords(c) })).sort((a, b) => (a.c.status === 'fail' ? 0 : 1) - (b.c.status === 'fail' ? 0 : 1) || (a.c.yes_no ? 1e9 : a.r ?? 1e9) - (b.c.yes_no ? 1e9 : b.r ?? 1e9));
export const tightest = (view) => { const l = ranked(view); return l.find((x) => x.c.status === 'fail') || l.find((x) => x.c.id === view.closest?.id); };

export class Proof {
  constructor({ onSelect }) { this.onSelect = onSelect; this.sel = null; this.more = false; this.el = h('div', { class: 'proof-list' }); }

  /** held: sizes the person holds, which can be what makes a check fail */
  render(view, prev, sel, { tell, held = [] } = {}) {
    const fresh = this.id !== view.id; this.id = view.id; this.sel = sel; this.view = view; this.tell = tell; this.held = held;
    const before = new Map((prev?.verb === view.verb ? prev.checks || [] : []).map((c) => [c.name, c]));
    const rows = ranked(view), bars = rows.filter((x) => !x.c.yes_no && x.c.status !== 'open'), flat = rows.filter((x) => x.c.yes_no || x.c.status === 'open');
    const bad = flat.filter((x) => x.c.status !== 'pass'), ok = flat.filter((x) => x.c.status === 'pass'), kids = [];
    if (bad.length) kids.push(h('ol', { class: 'plainrows' }, bad.map((x) => this.row(x, null))));
    if (bars.length) kids.push(h('div', { class: 'scale', 'aria-hidden': 'true', style: { '--x': `${LINE * 100}%` } }, h('span', { text: 'Limit' })), h('ol', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, bars.map((x) => this.row(x, before.get(x.c.name)))));
    if (ok.length) {
      const d = h('details', { class: 'more', open: this.more || ok.some((x) => x.c.id === sel) || !bars.length, ontoggle: () => { this.more = d.open; } },
        h('summary', {}, mark('pass'), `${plural(ok.length, bars.length ? 'more check' : 'check')}, yes or no, all yes`), h('ol', { class: 'plainrows' }, ok.map((x) => this.row(x, null))));
      kids.push(d);
    }
    this.el.replaceChildren(...kids);
    if (fresh && !calm.matches) { this.el.classList.remove('in'); requestAnimationFrame(() => requestAnimationFrame(() => this.el.classList.add('in'))); } else this.el.classList.add('in');
  }

  row({ c, r, w }, old) {
    const open = this.sel === c.id, fail = c.status === 'fail', bar = !c.yes_no && c.status !== 'open', x = at(r), id = `check-${c.id}`;
    const was = old && old.short !== c.short ? (/ clear$/.test(old.short) && / clear$/.test(c.short) ? old.short.slice(0, -6) : old.short) : '';
    const btn = h('button', { type: 'button', class: 'check-head', 'aria-expanded': String(open), 'aria-controls': open ? id : null, onclick: () => this.onSelect(open ? null : c.id) },
      h('span', { class: 'check-name' }, fail || !bar ? mark(c.status) : null, h('span', { text: regroup(w.name) }), h('span', { class: 'sr', text: `, ${{ pass: 'passes', fail: 'fails', open: 'not settled' }[c.status]}. ` })),
      h('span', { class: 'check-fig' }, was ? h('small', { text: `was ${was}` }) : null, h('b', { text: c.yes_no ? c.short.toLowerCase() : c.short })),
      bar ? h('span', { class: 'track', 'aria-hidden': 'true' },
        h('span', { class: 'bar', style: { '--to': x, '--from': old ? at(ratio(old)) : x } }),
        fail ? h('span', { class: 'gap', style: { left: `${x * 100}%`, width: `${Math.max(0, LINE - x) * 100}%` } }) : null,
        r != null && r > 10 ? h('span', { class: 'off' }) : null) : null);
    const li = h('li', { class: `check ${c.status}${open ? ' open' : ''}${bar ? ' has-bar' : ''}`, data: { check: c.id } }, btn);
    if (open) li.append(this.detail(c, w, id));
    return li;
  }

  detail(c, w, id) {
    const held = this.held.filter((x) => (c.inputs || []).includes(x.key)), keys = (c.inputs || []).map((k) => this.view.inputs.find((i) => i.key === k)).filter(Boolean);
    const all = [...held.map((x) => ({ key: x.key, label: `${x.label.toLowerCase()} (held)`, held: true })), ...keys.map((i) => ({ key: i.key, label: i.label.toLowerCase() }))];
    const working = [c.method, c.assumes && !/^inputs are the manifest/.test(c.assumes) ? `Takes as given: ${c.assumes.replace(/are the manifest's/g, 'are as entered').replace(/the manifest's/g, 'as entered').replace(/\bmanifest\b/g, 'design')}` : ''].filter(Boolean);
    return h('div', { class: 'check-body', id },
      h('p', {}, c.question ? `${regroup(c.question)} ` : '', h('strong', { text: answer(c) })),
      w.why && w.why !== c.question ? h('p', { class: 'check-why', text: w.why }) : null,
      all.length ? h('p', { class: 'drives' }, 'Change it with: ', ...all.flatMap((i, n) => [n ? ', ' : '', h('button', { type: 'button', class: 'link', onclick: (e) => this.tell?.(i.key, i.held, e.currentTarget), text: i.label })]), '.') : null,
      working.length ? h('details', { class: 'working' }, h('summary', { text: 'The working and its source' }), ...working.map((t) => h('p', { text: t }))) : null);
  }
}

/** one plain line about how close it is; a size the person holds is named first when it is the cause */
export function summary(view) {
  const m = tightest(view), c = view.failure?.cause; if (!m) return '';
  if (m.c.status !== 'fail') return regroup(view.closest?.text || '');
  return c ? `${regroup(c.text)} The worst check is ${m.c.yes_no ? 'a no' : m.c.short}.` : `${regroup(m.c.name)}: ${m.c.yes_no ? 'no' : m.c.short}.`;
}
