// The proof: every measured check as a bar against one line, what's needed, so a failure is a bar that stops short.
// Close ones are shown; what has plenty to spare is folded away with the yes-or-no checks.
import { calm, h, mark, maths } from './dom.js';
import { count, low, regroup, times } from './format.js';
import { answer, checkWords, ratio, working } from './plain.js';

const MOST = 7, LINE = 0.4; // where the limit sits across the bars
/** an even scale from nothing: a bar twice as long is twice as strong. What goes past the edge is drawn broken, and its figure says how far it goes */
const at = (r) => (r == null ? 0 : Math.min(1, Math.max(0, r) * LINE)), broken = (r) => r * LINE > 1;
const scale = () => h('div', { class: 'scale', 'aria-hidden': 'true' }, h('span', { class: 'zero', text: '0' }), h('span', { class: 'need', style: { '--x': `${LINE * 100}%` }, text: 'what’s needed' }), h('span', { style: { '--x': `${LINE * 200}%` }, text: 'twice that' }));

const match = (c) => c.kind === 'match';
/** the one figure beside a check: how many times what's needed, or what it came to */
export const figure = (c) => (match(c) ? regroup(c.actual_text || c.short) : c.yes_no || c.status === 'open' ? String(c.short || '').toLowerCase() : times(ratio(c)) || String(c.short || ''));

/** worst first */
export const ranked = (view) => (view.checks || []).map((c) => ({ c, r: ratio(c), w: checkWords(c) })).sort((a, b) => (a.c.status === 'fail' ? 0 : 1) - (b.c.status === 'fail' ? 0 : 1) || (a.c.yes_no ? 1e9 : a.r ?? 1e9) - (b.c.yes_no ? 1e9 : b.r ?? 1e9));
export const tightest = (view) => { const l = ranked(view); return l.find((x) => x.c.status === 'fail') || l.find((x) => x.c.id === view.closest?.id); };

export class Proof {
  constructor({ onSelect }) { this.onSelect = onSelect; this.sel = null; this.more = false; this.el = h('div', { class: 'proof-list' }); }

  /** held: sizes the person holds, which can be what makes a check fail. sizes: ones the solver chose, which can be held */
  render(view, prev, sel, { tell, held = [], sizes = [] } = {}) {
    const fresh = this.id !== view.id; this.id = view.id; this.sel = sel; this.view = view; this.tell = tell; this.held = held; this.sizes = sizes;
    const before = new Map((prev?.verb === view.verb ? prev.checks || [] : []).map((c) => [c.name, c])), kids = [];
    const rows = ranked(view), pass = (x) => x.c.status === 'pass', measured = rows.filter((x) => !x.c.rule && !x.c.yes_no && !match(x.c)).length, own = (x) => x.c.rule && pass(x) && measured > 3, near = rows.filter((x) => !own(x) && !x.c.yes_no && !match(x.c) && x.c.status !== 'open' && !(pass(x) && (x.r == null || x.r > 10))), rest = rows.filter((x) => !near.includes(x));
    // a long list shows the ones closest to their limit, and says how near the others come
    const bars = near.length > MOST + 1 ? near.filter((x, n) => n < MOST || !pass(x)) : near, far = near.filter((x) => !bars.includes(x));
    const bad = rest.filter((x) => !pass(x)), asked = rest.filter((x) => pass(x) && match(x.c)), ok = rest.filter((x) => pass(x) && !match(x.c));
    if (bad.length) kids.push(h('ol', { class: 'plainrows' }, bad.map((x) => this.row(x, before.get(x.c.name)))));
    if (bars.length) kids.push(scale(), h('ol', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, bars.map((x) => this.row(x, before.get(x.c.name)))));
    if (asked.length) kids.push(h('ol', { class: 'plainrows asked' }, asked.map((x) => this.row(x, before.get(x.c.name)))));
    const kept = far.length + ok.length;
    if (kept) {
      const some = bars.length + asked.length + bad.length, n = count(kept), spare = far.length ? `, each with at least ${times(Math.floor(far[0].r * 100) / 100)} what’s needed` : ok.some((x) => !x.c.yes_no) && !ok.some(own) ? ' with plenty to spare' : '';
      const d = h('details', { class: 'more', open: this.more || [...far, ...ok].some((x) => x.c.id === sel) || !some, ontoggle: () => { this.more = d.open; } },
        h('summary', {}, mark('pass'), h('span', { text: `${n.charAt(0).toUpperCase()}${n.slice(1)} ${some ? 'more ' : ''}${kept === 1 ? 'passes' : 'pass'}${far.length && ok.length ? '' : spare}` })), far.length ? h('ol', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, far.map((x) => this.row(x, before.get(x.c.name)))) : null, h('ol', { class: 'plainrows' }, ok.map((x) => this.row(x, null, own(x)))));
      kids.push(d);
    }
    this.el.replaceChildren(...kids);
    if (fresh && !calm.matches) { this.el.classList.remove('in'); requestAnimationFrame(() => requestAnimationFrame(() => this.el.classList.add('in'))); } else this.el.classList.add('in');
  }

  row({ c, r, w }, old, plain = false) {
    const open = this.sel === c.id, fail = c.status === 'fail', bar = !plain && !c.yes_no && !match(c) && c.status !== 'open' && !(c.status === 'pass' && (r == null || r > 10)), x0 = r ?? 0, x = at(r), id = `check-${c.id}`, fig = figure(c);
    const was = old && figure(old) !== fig ? figure(old) : '';
    const btn = h('button', { type: 'button', class: 'check-head', 'aria-expanded': String(open), 'aria-controls': open ? id : null, onclick: () => this.onSelect(open ? null : c.id) },
      h('span', { class: 'check-name' }, fail || !bar ? mark(c.status) : null, h('span', { text: regroup(w.name) }), h('span', { class: 'sr', text: `, ${{ pass: 'passes', fail: 'fails', open: 'not settled' }[c.status]}. ` })),
      h('span', { class: 'check-fig' }, was ? h('small', { text: `was ${was}` }) : null, h('b', { text: fig })), match(c) && c.asked_text ? h('span', { class: 'check-ask', text: regroup(c.asked_text) }) : null, c.reason ? h('span', { class: `check-ask${bar ? ' flush' : ''}`, text: regroup(c.reason) }) : null,
      bar ? h('span', { class: 'track', 'aria-hidden': 'true' },
        h('span', { class: `bar${broken(x0) ? ' broken' : ''}`, style: { '--to': x, '--from': old ? at(ratio(old)) : x } }),
        fail ? h('span', { class: 'gap', style: { left: `${x * 100}%`, width: `${Math.max(0, LINE - x) * 100}%` } }) : null) : null);
    const li = h('li', { class: `check ${c.status}${open ? ' open' : ''}${bar ? ' has-bar' : ''}`, data: { check: c.id } }, btn);
    if (open) li.append(this.detail(c, w, id));
    return li;
  }

  detail(c, w, id) {
    const on = c.inputs || [], held = this.held.filter((x) => on.includes(x.key)), keys = on.map((k) => this.view.inputs.find((i) => i.key === k)).filter(Boolean);
    const frame = c.place?.part === 'frame' || /\b(frame|arm|spine|plate)\b|beside the screw/i.test(c.name), sizes = this.sizes.filter((d) => on.includes(d.pin) || (c.sizes || []).includes(d.pin) || frame); // sizes the solver chose can be changed here too
    const all = [...held.map((x) => ({ key: x.key, label: `${x.label.toLowerCase()} (fixed)`, held: true })), ...sizes.map((d) => ({ key: d.pin, label: low(d.label) })), ...keys.map((i) => ({ key: i.key, label: low(i.label) }))], wk = c.method || c.assumes ? working(c) : null;
    return h('div', { class: 'check-body', id },
      h('p', {}, c.question ? `${regroup(c.question)} ` : '', h('strong', { text: answer(c) })),
      w.why && w.why !== c.question ? h('p', { class: 'check-why', text: w.why }) : null,
      all.length ? h('p', { class: 'drives' }, 'Change it with ', ...all.flatMap((i, n) => [n && n === all.length - 1 ? 'or ' : '', h('span', { class: 'hold' }, h('button', { type: 'button', class: 'link', onclick: (e) => this.tell?.(i.key, i.held, e.currentTarget), text: i.label }), n === all.length - 1 ? '.' : n === all.length - 2 ? '' : ','), ' '])) : null,
      wk && (wk.lines.length || wk.sources.length) ? h('details', { class: 'working' }, h('summary', { text: 'How it was worked out' }), wk.lines[0] ? h('p', { text: wk.lines[0] }) : null, ...(c.working || []).map((q) => h('p', { class: `sum ${q.kind}` }, maths(q.html))), ...wk.lines.slice(1).map((t) => h('p', { class: /[=×/]/.test(t) && !/^Taken/.test(t) ? 'sum' : null, text: t })), wk.sources.length ? h('p', {}, wk.sources.length > 1 ? 'Sources: ' : 'Source: ', ...wk.sources.flatMap((q, n) => [n ? '; ' : '', q.url ? h('a', { class: 'link', href: q.url, target: '_blank', rel: 'noopener', text: q.title }) : q.title]), '.') : null) : null);
  }
}

/** one plain line about how close it is; a size the person holds is named first when it is the cause */
export function summary(view) {
  const m = tightest(view), c = view.failure?.cause; if (!m) return '';
  const own = !m.c.yes_no && !match(m.c) && m.r != null, name = low(regroup(m.c.name));
  if (m.c.status !== 'fail') return !own ? regroup(view.closest?.text || '') : m.r > 10 ? 'Everything has at least ten times what’s needed.' : m.r < 1.03 ? `It passes, with almost nothing to spare: ${name}, ${figure(m.c)} what’s needed.` : `Closest to its limit: ${name}, ${figure(m.c)} what’s needed.`;
  const far = own ? `has ${figure(m.c)} what’s needed` : match(m.c) ? `came to ${figure(m.c)}` : 'is a no';
  return c ? `${regroup(c.text)} The worst check ${far}.` : `${regroup(m.c.name)} ${far}.`;
}
