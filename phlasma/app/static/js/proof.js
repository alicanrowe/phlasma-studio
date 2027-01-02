// The proof: every measured check as a bar against one line, what's needed, so a failure is a bar that stops short.
// The three closest to their limit are shown, and everything that fails. The rest is folded away, what was asked for and the yes-or-no checks with it.
import { calm, h, mark, maths } from './dom.js';
import { count, low, regroup, times } from './format.js';
import { answer, checkWords, ratio, working } from './plain.js';

const MOST = 3, LINE = 0.4; // where the limit sits across the bars
/** an even scale from nothing: a bar twice as long is twice as strong. What goes past the edge is drawn broken, and its figure says how far it goes */
const at = (r) => (r == null ? 0 : Math.min(1, Math.max(0, r) * LINE)), broken = (r) => r * LINE > 1;
const scale = () => h('div', { class: 'scale', 'aria-hidden': 'true' }, h('span', { class: 'zero', text: '0' }), h('span', { class: 'need', style: { '--x': `${LINE * 100}%` }, text: 'what’s needed' }), h('span', { style: { '--x': `${LINE * 200}%` }, text: 'twice that' }));

const match = (c) => c.kind === 'match';
/** the one figure beside a check: how many times what's needed, or what it came to */
export const figure = (c) => (match(c) ? regroup(c.actual_text || c.short) : c.yes_no || c.status === 'open' ? String(c.short || '').toLowerCase() : String(c.short || times(ratio(c))).replace(/ what['’]s needed$/, ''));

/** in the server's own order (words.py rank), which the report has too: what fails, strength and function with the tightest first, rules of thumb, what was asked for, yes or no */
export const ranked = (view) => (view.checks || []).map((c) => ({ c, r: ratio(c), w: checkWords(c) }));
export const tightest = (view) => { const l = ranked(view); return l.find((x) => x.c.status === 'fail') || l.find((x) => x.c.id === view.closest?.id); };

/** what several failed checks have in common, in two or three words: the size the person locked */
const blame = (cause) => { const k = cause.keys || [cause.key], a = k.includes('a_mm'), t = k.includes('t_mm'); return a && t ? 'Frame too thin' : a ? 'Frame too narrow' : t ? 'Plate too thin' : `${cause.label} can’t stay as you locked it`; };
/** how a garment fits: the room in it first, then its length */
const fitOf = (view) => (view.module === 'garment' ? (view.checks || []).filter((c) => match(c) && c.actual_text && /^(Room round|Length)/.test(c.name)).sort((a, b) => /^Length/.test(a.name) - /^Length/.test(b.name)) : []);
/** the check the line under the verdict is about */
export const leading = (view) => (view.status === 'verified' && fitOf(view)[0]) || tightest(view)?.c;

export class Proof {
  constructor({ onSelect }) { this.onSelect = onSelect; this.sel = null; this.more = false; this.el = h('div', { class: 'proof-list' }); }

  /** held: sizes the person holds, which can be what makes a check fail. sizes: ones the solver chose, which can be held */
  render(view, prev, sel, { tell, held = [], sizes = [] } = {}) {
    const fresh = this.id !== view.id; this.id = view.id; this.sel = sel; this.view = view; this.tell = tell; this.held = held; this.sizes = sizes;
    const before = new Map((prev?.verb === view.verb ? prev.checks || [] : []).map((c) => [c.name, c])), kids = [];
    const all = ranked(view), own0 = all.filter((x) => x.c.self && x.c.status === 'pass'), rows = all.filter((x) => !own0.includes(x)), pass = (x) => x.c.status === 'pass', rule = (x) => x.c.group === 'rule' && pass(x), barred = (x) => !rule(x) && !(x.c.back && pass(x)) && !x.c.yes_no && !match(x.c) && x.c.status !== 'open' && !(pass(x) && (x.r == null || x.r > 10));
    // the few closest to their limit are shown, and everything that fails. A rule of thumb that is only just met stays in sight under its own name
    const near = rows.filter(barred), cloth = view.module === 'garment', scaled = near.some((x) => !pass(x) || !broken(x.r)) ? near : [], // a scale that every bar runs off says nothing
      shown = cloth ? scaled.filter((x) => !pass(x) || !broken(x.r)) : scaled, bars = shown.filter((x, n) => n < MOST || !pass(x)), far = near.filter((x) => !bars.includes(x)), rest = rows.filter((x) => !near.includes(x));
    const thumb = rest.filter((x) => rule(x) && x.r < 1.1), bad = rest.filter((x) => !pass(x)), asked = rest.filter((x) => pass(x) && match(x.c) && !x.c.back), ok = rest.filter((x) => pass(x) && (!match(x.c) || x.c.back) && !thumb.includes(x)), own = rule;
    const cause = view.failure?.cause, mine = cause ? rows.filter((x) => x.c.status === 'fail' && (cause.keys || [cause.key]).some((k) => (x.c.inputs || []).includes(k))) : [], one = mine.length > 2 ? new Set(mine) : new Set();
    if (one.size) { // one cause is one line, with everything it breaks inside
      const top = (mine.filter((x) => !x.c.yes_no).length ? mine.filter((x) => !x.c.yes_no) : mine).reduce((a, x) => ((x.r ?? 9) < (a.r ?? 9) ? x : a)), d = h('details', { class: 'cause check fail', open: this.causeOpen, ontoggle: () => { this.causeOpen = d.open; } }, h('summary', { class: 'check-head' }, h('span', { class: 'check-name' }, mark('fail'), h('span', { text: `${blame(cause)}: ${mine.length} checks` })), h('span', { class: 'check-fig' }, h('small', { text: 'the worst' }), h('b', { text: figure(top.c) })),
        h('span', { class: 'track', 'aria-hidden': 'true' }, h('span', { class: 'bar', style: { '--to': at(top.r), '--from': at(top.r) } }), h('span', { class: 'gap', style: { left: `${at(top.r) * 100}%`, width: `${Math.max(0, LINE - at(top.r)) * 100}%` } }))), h('ol', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, mine.map((x) => this.row(x, before.get(x.c.name)))));
      kids.push(h('div', {}, scale(), h('div', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, d)));
    }
    let beyond = []; const few = cloth || (!bars.length && !bad.length); const loose = (l) => l.filter((x) => !one.has(x)), askedRows = () => { if (asked.length) kids.push(h('ol', { class: 'plainrows asked' }, asked.map((x) => this.row(x, before.get(x.c.name))))); };
    if (few) { const first = fitOf(view); if (cloth) asked.sort((a, b) => first.includes(b.c) - first.includes(a.c)); beyond = asked.splice(MOST); askedRows(); }
    if (loose(bad).length) kids.push(h('ol', { class: 'plainrows' }, loose(bad).map((x) => this.row(x, before.get(x.c.name)))));
    if (loose(bars).length) kids.push(h('div', {}, one.size ? null : scale(), h('ol', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, loose(bars).map((x) => this.row(x, before.get(x.c.name)))))); // the scale stays in sight only as long as its bars do
    if (thumb.length) kids.push(h('h3', { class: 'group', text: thumb.length === 1 ? 'Rule of thumb' : 'Rules of thumb' }), h('ol', { class: 'plainrows' }, thumb.map((x) => this.row(x, null, true))));
    const folded = few ? beyond : asked, kept = far.length + folded.length + ok.length;
    if (kept) {
      const some = bars.length + (few ? asked.length : 0) + bad.length + thumb.length, n = count(kept), spare = far.length ? `, each with at least ${times(Math.floor(far[0].r * 100) / 100)} what’s needed` : ok.some((x) => !x.c.yes_no) && !ok.some(own) ? ' with plenty to spare' : '';
      const d = h('details', { class: 'more', open: this.more || [...far, ...folded, ...ok, ...own0].some((x) => x.c.id === sel) || !some, ontoggle: () => { this.more = d.open; } },
        h('summary', {}, mark('pass'), h('span', { text: `${n.charAt(0).toUpperCase()}${n.slice(1)} ${some ? 'other ' : ''}check${kept === 1 ? ' passes' : 's pass'}${(far.length && ok.length) || folded.length ? '' : spare}` })), far.length ? (far.every((x) => broken(x.r)) ? h('ol', { class: 'plainrows' }, far.map((x) => this.row(x, before.get(x.c.name), true))) : h('ol', { class: 'bars', style: { '--limit': `${LINE * 100}%` } }, far.map((x) => this.row(x, before.get(x.c.name))))) : null, folded.length ? h('ol', { class: 'plainrows asked' }, folded.map((x) => this.row(x, before.get(x.c.name)))) : null, h('ol', { class: 'plainrows' }, ok.map((x) => this.row(x, null, own(x)))));
      kids.push(d);
    }
    if (own0.length) { // the program's checks of its own work: about the files and the calculation, not about the part, so apart and not counted
      const d = h('details', { class: 'more own-work', open: this.ownOpen || own0.some((x) => x.c.id === sel), ontoggle: () => { this.ownOpen = d.open; } }, h('summary', {}, h('span', { text: 'Not counted: the files and the calculation were checked too' })), h('ol', { class: 'plainrows' }, own0.map((x) => this.row(x, null, true))));
      if (kept) kids.at(-1).append(d); else kids.push(d); // at the foot of the other checks, one click away
    }
    this.el.replaceChildren(...kids);
    if (fresh && !calm.matches) { this.el.classList.remove('in'); requestAnimationFrame(() => requestAnimationFrame(() => this.el.classList.add('in'))); } else this.el.classList.add('in');
  }

  row({ c, r, w }, old, plain = false) {
    const open = this.sel === c.id, fail = c.status === 'fail', bar = !plain && !c.yes_no && !match(c) && c.status !== 'open' && !(c.status === 'pass' && (r == null || r > 10)), x0 = r ?? 0, x = at(r), id = `check-${c.id}`, fig = figure(c);
    const then = old && figure({ ...old, ...(c.was || {}) }), was = old && then !== fig ? then : ''; // said in the units this version is said in
    const btn = h('button', { type: 'button', class: 'check-head', 'aria-expanded': String(open), 'aria-controls': open ? id : null, onclick: () => this.onSelect(open ? null : c.id) },
      h('span', { class: 'check-name' }, fail || !bar ? mark(c.status) : null, h('span', { text: regroup(fail && c.wrong ? c.wrong : w.name) }), h('span', { class: 'sr', text: `, ${{ pass: 'passes', fail: 'fails', open: 'not settled' }[c.status]}. ` })),
      h('span', { class: 'check-fig' }, was ? h('small', { text: `was ${was}` }) : null, h('b', { text: fig })), match(c) && c.asked_text ? h('span', { class: 'check-ask', text: regroup(c.asked_text) }) : null, bar || !c.reason ? null : h('span', { class: 'check-ask', text: regroup(c.reason) }),
      bar ? h('span', { class: 'track', 'aria-hidden': 'true' },
        h('span', { class: `bar${broken(x0) ? ' broken' : ''}`, style: { '--to': x, '--from': old ? at(ratio(old)) : x } }),
        fail ? h('span', { class: 'gap', style: { left: `${x * 100}%`, width: `${Math.max(0, LINE - x) * 100}%` } }) : null) : null,
      bar && c.reason ? h('span', { class: 'check-ask flush beneath', text: regroup(c.reason) }) : null);
    const li = h('li', { class: `check ${c.status}${open ? ' open' : ''}${bar ? ' has-bar' : ''}`, data: { check: c.id } }, btn);
    if (open) li.append(this.detail(c, w, id));
    return li;
  }

  detail(c, w, id) {
    const on = c.inputs || [], held = this.held.filter((x) => on.includes(x.key)), keys = on.map((k) => this.view.inputs.find((i) => i.key === k)).filter(Boolean);
    const frame = c.place?.part === 'frame' || /\b(frame|arm|spine|plate)\b|beside the screw/i.test(c.name), sizes = this.sizes.filter((d) => on.includes(d.pin) || (c.sizes || []).includes(d.pin) || frame); // sizes the solver chose can be changed here too
    const ways = c.levers?.length ? new Map(c.levers.map((q, n) => [q.key, { n, way: q.way }])) : null, way = (i) => { const q = ways?.get(i.key); if (!q) return i.label; const mm = /_mm$/.test(i.key), rate = /rpm|speed|_h$/.test(i.key); return q.way === 0 ? `another ${i.label}` : q.way > 0 ? `${mm ? 'larger' : 'more'} ${i.label}` : `${mm ? 'smaller' : rate ? 'lower' : 'less'} ${i.label}`; };
    const all = [...held.map((x) => ({ key: x.key, label: `${x.label.toLowerCase()} (locked)`, held: true })), ...sizes.map((d) => ({ key: d.pin, label: low(d.label) })), ...keys.map((i) => ({ key: i.key, label: low(i.label) }))].filter((i) => !ways || ways.has(i.key)).sort((a, b) => (ways ? ways.get(a.key).n - ways.get(b.key).n : 0)), wk = c.method || c.assumes ? working(c) : null;
    return h('div', { class: 'check-body', id },
      h('p', {}, c.question ? `${regroup(c.question)} ` : '', h('strong', { text: answer(c) })),
      c.group === 'rule' ? h('p', { class: 'check-why', text: 'This is a rule of thumb about shape, not a strength. Meeting it exactly is enough.' }) : null,
      w.why && w.why !== c.question ? h('p', { class: 'check-why', text: w.why }) : null,
      all.length ? h('p', { class: 'drives' }, ways ? (all.length > 1 ? 'To give it more room, the strongest first: ' : 'To give it more room: ') : c.inputs?.length > 1 && !held.length ? 'Change any of these and the sizes are chosen again, so this figure can go up or down: ' : 'Change it with ', ...all.flatMap((i, n) => [n && n === all.length - 1 ? 'or ' : '', h('span', { class: 'hold' }, h('button', { type: 'button', class: 'link', onclick: (e) => this.tell?.(i.key, i.held, e.currentTarget), text: way(i) }), n === all.length - 1 ? '.' : n === all.length - 2 ? '' : ','), ' '])) : null,
      wk && (wk.lines.length || wk.sources.length) ? h('details', { class: 'working' }, h('summary', { text: 'How it was worked out' }), wk.lines[0] ? h('p', { text: wk.lines[0] }) : null, ...(c.working || []).map((q) => h('p', { class: `sum ${q.kind}` }, maths(q.html))), ...wk.lines.slice(1).map((t) => h('p', { class: /[=×/]/.test(t) && !/^Taken/.test(t) ? 'sum' : null, text: t })), wk.sources.length ? h('p', {}, wk.sources.length > 1 ? 'Sources: ' : 'Source: ', ...wk.sources.flatMap((q, n) => [n ? '; ' : '', q.url ? h('a', { class: 'link', href: q.url, target: '_blank', rel: 'noopener', text: q.title }) : q.title]), '.') : null) : null);
  }
}

/** a check's name where a thing is meant (words.py about_) */
const meant = (n) => (/^Holds/.test(n) ? `how well it ${low(n)}` : /^Doesn[’']t/.test(n) ? `that it ${low(n)}` : low(n));

/** what a check is about, without what it does: "Inside corners hold the load" is about the inside corners */
const thing = (n) => (/^(?:Holds|Doesn[’']t|Survives)/.test(n) ? { Holds: 'holding the load', Survives: low(n).replace(/^survives/, 'surviving') }[/^\w+/.exec(n)[0]] || `that it ${low(n)}` : low(n).replace(/ (?:holds?|survives?|stays?|lasts?|makes?|fits?|has|have|can|keeps?|hand over|don[’']t|doesn[’']t|aren[’']t|isn[’']t|are|is) .*$/, ''));
/** the line under the verdict of a part that passes: the tightest place and its figure, in a few words. '' when only a sentence will do */
export function nearest(view) {
  const m = tightest(view); if (!m || fitOf(view).length || view.closest?.unsure || m.c.yes_no || match(m.c) || m.r == null || m.r > 10) return '';
  return `Tightest: ${thing(regroup(m.c.name))}, ${figure(m.c)} what’s needed.`;
}

/** one plain line about how close it is; a size the person holds is named first when it is the cause */
export function summary(view) {
  const m = tightest(view), c = view.failure?.cause; if (view.status === 'failed' && m?.c.status !== 'fail' && view.failure?.reason) return regroup(view.failure.reason); if (!m) return ''; // no check of its own failed: the search says why it stopped
  const fit = view.status === 'verified' ? fitOf(view) : []; if (fit.length) { const say = (q) => (/^Length/.test(q.name) ? `${q.actual_text} long` : `${q.actual_text} of room ${low(/^Room (round the \w+)/.exec(q.name)?.[1] || '')}`); return `It fits, with ${fit.map((q, n) => (n && /^Length/.test(q.name) ? `and hangs ${say(q)}` : say(q))).join(', ').replace(', and', ' and')}.`; }
  if (view.closest?.unsure && m.c.status !== 'fail') return regroup(view.closest.text);
  if (view.failure?.bends) return [c ? regroup(c.text) : '', regroup(view.failure.bends)].filter(Boolean).join(' ');
  const own = !m.c.yes_no && !match(m.c) && m.r != null, name = meant(regroup(m.c.name));
  if (m.c.status !== 'fail') return !own || (m.r >= 2 && view.closest?.text) ? regroup(view.closest?.text || '') : m.r > 10 ? 'Everything has at least ten times what’s needed.' : m.r < 1.03 ? `It passes, with almost nothing to spare: ${name}, ${figure(m.c)} what’s needed.` : `Closest to its limit${view.checks.some((c) => c.rule && c.status === 'pass' && (ratio(c) ?? 9) < m.r) ? ', rules of thumb aside' : ''}: ${name}, ${figure(m.c)} what’s needed.`;
  const far = own ? `only ${figure(m.c)} what’s needed` : match(m.c) ? `it came to ${figure(m.c)}` : '', is = own ? `has ${far}` : match(m.c) ? far.slice(3) : 'is a plain no';
  return c ? `${regroup(c.text)} The worst check ${is}.` : `${m.c.wrong ? regroup(m.c.wrong) : `${regroup(m.c.name)}: no`}${far ? `${m.c.wrong ? ':' : ','} ${far}` : ''}.`;
}
