// The first page: say what you need, see it understood, or start from a request that is known to work.
import { api } from './api.js';
import { h } from './dom.js';
import { Sentence } from './sentence.js';

export function inputsFrom(spec, parsed) {
  const why = new Map((parsed.assumed || []).map((a) => [a.key, a]));
  return spec.inputs.map((i) => {
    if (parsed.job && i.key in parsed.job && !why.has(i.key)) return { ...i, value: parsed.job[i.key], source: 'stated', why: '' };
    const a = why.get(i.key);
    return { ...i, value: a ? a.value : i.default, source: a ? 'assumed' : 'default', why: a?.why || '' };
  });
}

export class Home {
  constructor({ onStart }) {
    this.onStart = onStart; this.parsed = null;
    this.ta = h('textarea', { id: 'ask', name: 'request', rows: 2, spellcheck: 'true', enterkeyhint: 'go', placeholder: 'A C-clamp that opens 80 mm, reaches 60 mm in and squeezes with 2000 N' });
    this.sentence = new Sentence({ small: true, auto: false, onDraft: () => {}, onCommit: () => this.go.focus(), onRelease: () => {} });
    this.go = h('button', { class: 'solid', type: 'submit', text: 'Design it' });
    this.got = h('div', { class: 'got', 'aria-live': 'polite' });
    this.err = h('p', { class: 'form-err', role: 'alert' });
    this.form = h('form', { class: 'ask', onsubmit: (e) => { e.preventDefault(); this.submit(); } }, h('label', { for: 'ask', text: 'What do you need made?' }), this.ta, h('div', { class: 'under' }, this.got, this.go), this.err);
    this.got.append(this.hint());
    this.grid = h('ul', { class: 'examples' });
    this.el = h('main', { class: 'home', id: 'main' }, this.form, h('section', { 'aria-labelledby': 'ex' }, h('h2', { id: 'ex', text: 'Or start from one of these. Each has been designed and checked.' }), this.grid));
    this.ta.addEventListener('input', () => { this.size(); this.err.textContent = ''; clearTimeout(this.t); this.t = setTimeout(() => this.parse(), 260); });
    this.ta.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); this.form.requestSubmit(); } });
    new ResizeObserver(() => this.size()).observe(this.form);
  }
  hint() { return h('p', { class: 'hint', text: 'Say what it has to do, and how big. Anything you leave out is assumed, and you’ll see what before it runs.' }); }
  size() { this.ta.style.height = 'auto'; this.ta.style.height = `${this.ta.scrollHeight}px`; }
  catalog(cat) {
    this.cat = cat;
    this.grid.replaceChildren(...cat.map((c) => h('li', {}, h('button', { type: 'button', onclick: () => this.use(c.example) },
      h('img', { src: `/img/${c.verb}.webp`, alt: '', width: 640, height: 480, loading: 'lazy', onerror: (e) => e.target.classList.add('none') }), h('span', { text: c.example })))));
  }
  use(text) { this.ta.value = text; this.size(); this.parse(); scrollTo({ top: 0, behavior: 'instant' }); this.go.focus({ focusVisible: false }); }
  open() { this.size(); this.ta.focus({ preventScroll: true }); }

  async parse() {
    const text = this.ta.value.trim(), n = (this.n = (this.n || 0) + 1);
    if (!text) { this.parsed = null; this.got.replaceChildren(this.hint()); this.form.classList.remove('ready'); return null; }
    let p;
    try { p = await api.parse(text); } catch (e) { if (n === this.n) { this.parsed = null; this.err.textContent = e.message; } return null; }
    if (n !== this.n) return this.parsed;
    this.parsed = p; this.err.textContent = '';
    const spec = this.cat?.find((c) => c.verb === p.verb);
    if (!spec || p.refused) { this.form.classList.remove('ready'); this.got.replaceChildren(h('p', { class: 'cant', text: text.length < 6 ? '' : p.refused || 'That isn’t something Phlasma can make yet.' })); return p; }
    this.sentence.drafts = {};
    this.inputs = inputsFrom(spec, p); this.spec = spec;
    for (const m of p.missing || []) { const i = this.inputs.find((x) => x.key === m.key); if (i) { i.value = null; i.source = 'assumed'; i.why = m.question; } }
    this.sentence.render({ verb: spec.verb, title: spec.title, inputs: this.inputs });
    this.got.replaceChildren(h('p', { class: 'got-lead', text: 'Here is what will be designed:' }), this.sentence.el, ...(p.missing || []).map((m) => h('p', { class: 'asks' }, `${m.question} `, h('button', { type: 'button', class: 'link', text: 'Fill it in', onclick: () => this.sentence.focus(m.key) }))));
    if (p.unread?.length) this.got.append(h('p', { class: 'asks' }, `Not used: ${p.unread.join(', ')}. If that matters, put it into one of the values above.`));
    this.form.classList.add('ready');
    return p;
  }

  async submit() {
    clearTimeout(this.t);
    const text = this.ta.value.trim();
    if (!text) { this.err.textContent = 'Type what you need first, or pick one of the examples below.'; this.ta.focus(); return; }
    const drafts = { ...this.sentence.drafts };
    if (!this.parsed || this.last !== text) { await this.parse(); this.last = text; this.sentence.drafts = drafts; }
    const p = this.parsed;
    if (!p) return;
    if (!p.verb || p.refused) { this.err.textContent = ''; this.ta.focus(); return; }
    const gap = (p.missing || []).find((m) => drafts[m.key] == null);
    if (gap) { this.err.textContent = gap.question; this.sentence.focus(gap.key); return; }
    const job = { ...p.job }, why = {};
    for (const a of p.assumed || []) if (!(a.key in drafts)) { job[a.key] = a.value; why[a.key] = a.why; }
    Object.assign(job, drafts);
    const stated = Object.keys(job).filter((k) => !(k in why));
    this.go.disabled = true;
    try { await this.onStart({ verb: p.verb, job, request: text, stated, why }); this.sentence.drafts = {}; } catch (e) { this.err.textContent = e.message; } finally { this.go.disabled = false; }
  }
}
