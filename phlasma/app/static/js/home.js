// The first page: say what you need, see it understood, or start from a request that is known to work.
import { api } from './api.js';
import { family } from './dialogs.js';
import { h } from './dom.js';
import { count, lengthUnit, low, regroup } from './format.js';
import { Sentence } from './sentence.js';
import { picture } from './thumbs.js';

const FEW = 6, BESIDE = 3; // what fits above the fold: the rest is a click away. With parts of one's own, three of them stand beside three examples
const SAMPLE = 'A C-clamp that opens 80 mm, reaches 60 mm in and squeezes with 2,000 N'; // the grey line, which Solve makes while the box is empty
const glue = (t) => t.replace(/(\d) (?=(?:N m|N|kN|mm|cm|m|in|kg|g|lb|rpm|MPa|bar)(?![\w]))/g, '$1\u00a0'), cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);

export function inputsFrom(spec, parsed, text) {
  if (parsed.inputs) return parsed.inputs; // a made part: its values are its own, and the server says what each one is
  const why = new Map((parsed.assumed || []).map((a) => [a.key, a]));
  const unit = lengthUnit(spec, text);
  return spec.inputs.map((q) => {
    const i = { ...q, show_unit: unit || parsed.units?.[q.key] };
    if (parsed.job && i.key in parsed.job && !why.has(i.key)) return { ...i, value: parsed.job[i.key], source: 'stated', why: '' };
    const a = why.get(i.key);
    return { ...i, value: a ? a.value : i.default, source: a ? 'assumed' : 'default', why: a?.why || '' };
  });
}

export class Home {
  constructor({ onStart, onOpen }) {
    this.onStart = onStart; this.onOpen = onOpen; this.runs = []; this.parsed = null;
    this.ta = h('textarea', { id: 'ask', name: 'request', rows: 2, spellcheck: 'true', enterkeyhint: 'go', placeholder: glue(SAMPLE) });
    this.sentence = new Sentence({ small: true, auto: false, onDraft: () => this.gap(), onCommit: () => this.go.focus(), onRelease: () => {} });
    this.go = h('button', { class: 'solid', type: 'submit', text: 'Solve' });
    this.got = h('div', { class: 'got', 'aria-live': 'polite' });
    this.err = h('p', { class: 'form-err', role: 'alert' });
    this.form = h('form', { class: 'ask', onsubmit: (e) => { e.preventDefault(); this.submit(); } }, h('label', { for: 'ask', text: 'What do you need made?' }), h('div', { class: 'ask-box' }, this.ta), h('div', { class: 'under' }, this.got, this.go), this.err);
    this.got.append(this.hint());
    this.grid = h('ul', { class: 'examples' }); this.all = false;
    this.past = h('section', { 'aria-labelledby': 'past', hidden: true }, h('div', { class: 'row-head' }, h('h2', { id: 'past', text: 'Your last parts' })), this.mine = h('ul', { class: 'examples' }));
    this.more = h('button', { type: 'button', class: 'link', 'aria-expanded': 'false', onclick: () => { this.all = !this.all; this.sig = ''; this.examples(); } });
    this.el = h('main', { class: 'home', id: 'main' }, this.form, h('div', { class: 'rows' }, this.past, h('section', { 'aria-labelledby': 'ex' }, h('div', { class: 'row-head' }, this.ex = h('h2', { id: 'ex' }), this.more), this.grid)), this.foot = h('p', { class: 'dim-text home-foot', hidden: true }));
    this.ta.addEventListener('input', (e) => { this.join(e); this.size(); this.err.textContent = ''; clearTimeout(this.t); this.t = setTimeout(() => this.parse(), 260); });
    this.ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this.form.requestSubmit(); } });
    new ResizeObserver(() => this.size()).observe(this.form);
  }
  hint() { const n = this.cat?.length; return h('p', { class: 'hint' }, h('b', { text: 'The grey line is an example. Solve makes it, or type your own over it. ' }), `Phlasma makes brackets, plates, spacers, boxes and holders out of one piece${n ? ', and the machines and garments in the examples' : ''}. Say what yours has to do, and how big. Anything you leave out is assumed, marked with a dashed line, and easy to change.`); }
  /** a number never parts from its unit at the end of a line: the space between them is swapped for one that holds, as it is typed. insertText keeps the browser's own undo */
  join(e) {
    if (this.joining || e?.isComposing || /^history/.test(e?.inputType || '')) return; const ta = this.ta, was = ta.value, now = glue(was); if (now === was) return;
    const a = ta.selectionStart, b = ta.selectionEnd; this.joining = true;
    for (let k = 0; k < now.length; k++) if (now[k] !== was[k]) { ta.setSelectionRange(k, k + 1); if (!document.execCommand('insertText', false, '\u00a0')) { ta.value = now; break; } }
    ta.setSelectionRange(a, b); this.joining = false;
  }
  /** what is in the box, with plain spaces */
  words() { return this.ta.value.replace(/\u00a0/g, ' ').trim(); }
  size() { this.ta.style.height = 'auto'; this.ta.style.height = `${this.ta.scrollHeight}px`; }
  catalog(cat) { this.cat = cat; if (!this.ta.value.trim()) this.got.replaceChildren(this.hint()); this.examples(); }
  /** what this computer can't do yet, said once */
  lacks(list) { this.foot.hidden = !list?.length; this.foot.textContent = (list || []).join(' '); }
  /** an example that has already been made opens finished; one that hasn't is made */
  examples(runs = this.runs) {
    this.runs = runs; if (!this.cat) return;
    const same = (t) => String(t || '').toLowerCase().replace(/(\d),(?=\d{3})/g, '$1').replace(/[^a-z0-9.]+/g, ' ').trim();
    const mark_ = [this.cat.find((c) => c.free), this.cat.find((c) => c.verb === 'stage'), this.cat.find((c) => c.module === 'garment')], rank = (c) => (mark_.includes(c) ? mark_.indexOf(c) : 9), order = [...this.cat].sort((a, b) => rank(a) - rank(b)), list = order.map((c) => ({ c, run: runs.find((r) => r.verb === c.verb && r.status === 'verified' && same(r.request) === same(c.example)) })), mine = this.lately(runs, same), sig = JSON.stringify([list.map((x) => [x.c.verb, x.run?.id]), mine.map((r) => r.id), this.all]); if (sig === this.sig) return; this.sig = sig;
    const some = this.all ? list : list.slice(0, mine.length ? BESIDE : FEW); this.ex.textContent = mine.length ? 'Or start from an example' : 'Open one to start from it'; this.more.textContent = this.all ? 'Show fewer' : `Show all ${count(list.length)}`; this.more.setAttribute('aria-expanded', String(this.all)); this.more.hidden = list.length <= (mine.length ? BESIDE : FEW); this.el.classList.toggle('pair', !!mine.length && !this.all);
    this.past.hidden = !mine.length; this.mine.replaceChildren(...mine.map((r) => { const pic = h('span', { class: 'pic' }); picture(r.id, (u) => { if (u) pic.replaceChildren(h('img', { src: u, alt: '' })); }, !!r.thumb); if (r.verb !== 'make') pic.style.setProperty('--ph', `url(/img/${r.verb}.webp)`); return h('li', {}, h('button', { type: 'button', onclick: () => this.onOpen(r.id) }, pic, h('span', { class: 'say', text: cap(regroup(r.request || r.title)) }), r.fixed || r.status === 'failed' ? h('small', { text: [r.fixed && cap(r.fixed), r.status === 'failed' && 'Fails a check'].filter(Boolean).join('. ') }) : null)); }));
    this.grid.replaceChildren(...some.map(({ c, run }) => h('li', {}, h('button', { type: 'button', onclick: () => (run ? this.onOpen(run.id) : this.use(c.example, true)) },
      h('img', { src: `/img/${c.verb}.webp`, alt: '', width: 640, height: 480, onerror: (e) => e.target.classList.add('none') }), h('span', { text: regroup(c.example) }), run ? null : h('small', { text: c.free ? 'Makes it now, in about a minute' : c.slow ? 'Makes it now, in about half a minute' : 'Makes it now, in a few seconds' })))));
  }
  /** the last few parts this person made, the newest version of each. A part that is only an example, opened as it came, isn't one */
  lately(runs, same) {
    const own = new Set(this.cat.map((c) => same(c.example)));
    return [...family(runs).values()].map((l) => [...l].reverse().find((r) => ['verified', 'failed', 'done'].includes(r.status))).filter((r) => r && r.origin !== 'agent' && !own.has(same(r.request))).sort((a, b) => b.created - a.created).slice(0, BESIDE);
  }
  async use(text, now) { this.ta.value = glue(text); this.size(); scrollTo({ top: 0, behavior: 'instant' }); if (now) return this.submit(); await this.parse(); this.go.focus({ focusVisible: false }); }
  cant(text, p) {
    const names = p.can || [], n = names.length;
    return text.length < 6 ? h('p') : h('div', { class: 'cant' }, h('p', { text: regroup(p.refused) || 'I can’t make that yet.' }), this.yours(text, p.unclear), p.rest ? h('p', {}, h('button', { type: 'button', class: 'link', onclick: () => this.use(p.rest.text), text: regroup(p.rest.say) })) : null, p.can_read ? h('p', {}, h('button', { type: 'button', class: 'link', onclick: () => this.readOut(), text: 'Have your language model read it' }), ' instead. Your words go to the model you set up, and nowhere else.') : p.near?.length || p.rest ? null : this.works(), p.near?.length ? h('div', { class: 'can' }, h('p', { text: 'Close to it, and ready to change:' }), h('ul', { class: 'near' }, ...p.near.map((t) => h('li', {}, h('button', { type: 'button', class: 'link', onclick: () => this.use(t), text: regroup(t) }))))) : null, n ? h('p', { class: 'can' }, 'What I can make: ', ...names.flatMap((c, i) => [i ? (i === n - 1 ? ' or ' : ', ') : '', h('button', { type: 'button', class: 'link', onclick: () => this.use(c.example), text: low(c.title) })]), '.') : null);
  }
  /** the person's own words, with the ones that aren't clear underlined; nothing when none are */
  yours(text, at) {
    if (!at?.length) return null;
    const out = []; let n = 0;
    for (const [a, b] of at) { if (a < n) continue; out.push(text.slice(n, a), h('mark', { text: text.slice(a, b) })); n = b; }
    return h('p', { class: 'yours' }, ...out, text.slice(n));
  }
  /** wording that is read for certain */
  works() { return h('p', { class: 'can', text: 'This reads best: name the part, give its sizes, then the holes or screws, then the load and where it acts. “A steel plate 120 by 80 mm, 8 mm thick, with four M6 holes 100 by 60 mm apart.” “A wall bracket for a 25 mm pipe, two M6 screws, holds 150 N.”' }); }
  /** a request the built-in reader gave up on, read by the language model this computer has set up. Only when it's asked for */
  async readOut() {
    const text = this.words(), n = (this.n = (this.n || 0) + 1); clearTimeout(this.t); this.form.classList.remove('ready'); this.go.disabled = true;
    this.got.replaceChildren(h('p', { class: 'looking', role: 'status', text: 'The language model is reading it, twice and separately. This can take a minute or two.' }));
    try { const p = await api.readOut(text); if (n === this.n) this.show(text, p); } catch (e) { if (n === this.n) { this.got.replaceChildren(this.hint()); this.err.textContent = e.message; } } finally { this.go.disabled = false; }
  }
  open() { this.size(); this.ta.focus({ preventScroll: true }); }

  async parse() {
    const text = this.words(), n = (this.n = (this.n || 0) + 1);
    if (!text) { this.parsed = null; this.got.replaceChildren(this.hint()); this.form.classList.remove('ready'); return null; }
    let p;
    try { p = await api.parse(text); } catch (e) { if (n === this.n) { this.parsed = null; this.err.textContent = e.message; } return null; }
    if (n !== this.n) return this.parsed;
    return this.show(text, p);
  }
  /** what was read: the sentence with its values, or why it can't be made */
  show(text, p) {
    this.parsed = p; this.last = text; this.err.textContent = '';
    const kind = this.cat?.find((c) => c.verb === p.verb), spec = kind && p.inputs ? { ...kind, title: p.title, inputs: p.inputs } : kind;
    if (!spec || p.refused) { this.form.classList.remove('ready'); this.got.replaceChildren(this.cant(text, p)); return p; }
    this.sentence.settle();
    this.inputs = inputsFrom(spec, p, text); this.spec = spec;
    for (const m of p.missing || []) { const i = this.inputs.find((x) => x.key === m.key); if (i) { i.value = null; i.source = 'assumed'; i.why = m.question; } }
    this.sentence.render({ verb: spec.verb, title: spec.title, inputs: this.inputs });
    this.got.replaceChildren(h('p', { class: 'got-lead', text: p.reader ? 'This is how a language model read it. Check it before you solve:' : 'This is how it reads:' }), this.sentence.el, this.asks = h('p', { class: 'asks' })); this.gap();
    for (const x of p.unused || []) this.got.append(h('p', { class: 'asks aside', text: regroup(x) }));
    if (p.unread?.length) this.got.append(h('p', { class: 'asks' }, `I didn’t understand ${p.unread.map((x) => `“${x}”`).join(' or ')}. If that matters, put it into one of the values above.`));
    this.form.classList.add('ready');
    return p;
  }

  /** the first size still missing, asked for under the sentence until it has a value */
  gap() {
    const m = (this.parsed?.missing || []).find((x) => this.sentence.drafts[x.key] == null);
    if (!this.asks) return m;
    this.asks.hidden = !m; if (this.asks.dataset.key !== (m?.key || '')) { this.asks.dataset.key = m?.key || ''; this.asks.replaceChildren(...(m ? [`${m.question} `, h('button', { type: 'button', class: 'link', text: 'Fill it in', onclick: () => this.sentence.focus(m.key) })] : [])); }
    return m;
  }

  async submit() {
    clearTimeout(this.t);
    const text = this.words();
    if (!text) return this.use(SAMPLE, true);
    const drafts = { ...this.sentence.drafts };
    if (!this.parsed || this.last !== text) { await this.parse(); this.last = text; this.sentence.drafts = drafts; }
    const p = this.parsed;
    if (!p) return;
    if ((!p.verb || p.refused) && p.can_read) return this.readOut();
    if (!p.verb || p.refused) { this.err.textContent = ''; this.ta.focus(); return; }
    const gap = this.gap();
    if (gap) { this.err.textContent = ''; this.sentence.focus(gap.key); return; }
    const job = { ...p.job }, why = {}, units = { ...p.units, ...this.sentence.units };
    if (!p.inputs) for (const a of p.assumed || []) if (!(a.key in drafts)) { job[a.key] = a.value; why[a.key] = a.why; }
    Object.assign(job, drafts);
    const odd = Object.keys(this.sentence.wrong)[0]; if (odd) { this.err.textContent = this.sentence.wrong[odd].msg; this.sentence.focus(odd); return; }
    const stated = p.inputs ? [] : Object.keys(job).filter((k) => !(k in why));
    this.go.disabled = true;
    try { await this.onStart({ verb: p.verb, job, request: text, stated, why, units }, p.inputs && p.inputs.map((i) => (i.key in drafts ? { ...i, value: drafts[i.key], source: 'stated' } : i))); this.sentence.drafts = {}; } catch (e) { this.err.textContent = e.message; } finally { this.go.disabled = false; }
  }
}
