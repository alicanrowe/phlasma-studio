// The sentence is the control: every quantity in it can be typed over, dragged or stepped with the arrow keys.
import { h, say } from './dom.js';
import { exact, num } from './format.js';
import { compose, choiceLabel, offWord, unitText } from './templates.js';

const snap = (v, st) => Number((Math.round(v / st) * st).toPrecision(12));
let uid = 0;

export class Sentence {
  /** onDraft(key, value) while a number is moving, onCommit({key: value}) when it settles */
  constructor({ onDraft, onCommit, onRelease, small = false, auto = true }) {
    Object.assign(this, { onDraft, onCommit, onRelease, auto, small, boxes: new Map(), drafts: {} });
    this.main = h(small ? 'p' : 'h1', { class: 'say-main' });
    this.tail = h('p', { class: 'say-tail' });
    this.note = h('p', { class: 'say-note' });
    this.el = h('div', { class: `sentence${small ? ' small' : ''}`, role: 'group', 'aria-label': 'The request. Every quantity in it can be changed.' }, this.main, this.tail, this.note);
    this.help = h('div', { class: 'peek', popover: 'manual', id: `peek${++uid}` });
    this.help.addEventListener('focusout', (e) => this.maybeClose(e));
    addEventListener('resize', () => this.peekAt && this.position());
  }

  /** model: {verb, title, inputs, held: [{key, label, value, unit}], was: {key: value}, lit: Set} */
  render(model) {
    const sig = JSON.stringify([model.verb, model.inputs.map((i) => i.key), (model.held || []).map((x) => x.key)]);
    this.model = model; this.by = new Map(model.inputs.map((i) => [i.key, i]));
    if (sig !== this.sig) { this.sig = sig; this.close(); this.build(); }
    for (const [k, b] of this.boxes) this.paint(k, b);
    const assumed = model.inputs.filter((i) => ['assumed', 'default'].includes(i.source) && !(i.key in this.drafts));
    const held = model.held || [], one = assumed.length === 1;
    this.note.replaceChildren(
      ...(assumed.length ? [h('span', {}, h('span', { class: 'dash-key', 'aria-hidden': 'true' }), `${one ? 'The dashed value wasn’t' : 'Dashed values weren’t'} in the request, so ${one ? 'it’s' : 'they’re'} assumed. Any value can be changed.`)] : []),
      ...held.map((x) => h('span', { class: 'held' }, `You’re holding the ${x.label.toLowerCase()} at ${num(x.value)} ${x.unit}. `, h('button', { type: 'button', class: 'link', onclick: () => this.onRelease(x.key), 'aria-label': `Stop holding the ${x.label.toLowerCase()}`, text: 'Let it go' }))));
  }

  build() {
    const { verb, title, inputs } = this.model, c = compose(verb, title, inputs);
    this.boxes.clear();
    // a quantity keeps the punctuation that follows it, so a comma never starts a line
    const lay = (toks) => toks.flatMap((t, n) => {
      if (t.key) { const p = /^[,.]/.exec(toks[n + 1]?.text || ''); return this.token(this.by.get(t.key), p?.[0] || (n === toks.length - 1 ? '.' : '')); }
      return (toks[n - 1]?.key ? t.text.replace(/^[,.]/, '') : t.text) + (n === toks.length - 1 ? '.' : '');
    });
    this.main.replaceChildren(...lay(c.main));
    this.tail.replaceChildren(...lay(c.tail));
    this.tail.hidden = !this.tail.childNodes.length;
  }

  token(i, stop) {
    const label = h('span', { class: 'sr', text: `${i.label} ` });
    const b = { old: h('s', { class: 'was' }) };
    if (i.type === 'choice') {
      b.input = h('select', { id: `q${++uid}`, name: i.key }, (i.choices || []).map((o) => h('option', { value: o.value, text: choiceLabel(i, o.value) })));
      b.input.addEventListener('change', () => { this.draft(i.key, b.input.value); this.commit(); });
    } else {
      b.input = h('input', { id: `q${++uid}`, name: i.key, type: 'text', inputmode: 'decimal', autocomplete: 'off', spellcheck: 'false', role: 'spinbutton', enterkeyhint: 'done', 'aria-invalid': 'false' });
      this.wire(i.key, b);
    }
    const show = () => { if (performance.now() - (this.dragged || 0) > 80) this.open(i.key); };
    b.input.addEventListener('focus', show); b.input.addEventListener('click', show);
    b.input.addEventListener('blur', (e) => { this.maybeClose(e); setTimeout(() => this.boxes.get(i.key) === b && this.paint(i.key, b), 0); });
    b.input.addEventListener('focus', () => this.paint(i.key, b));
    b.fit = h('span', { class: 'fit' }, b.input);
    b.unit = h('span', { class: 'unit', text: unitText(i) });
    b.el = h('label', { class: `q ${i.type}`, data: { key: i.key }, for: b.input.id }, label, b.old, b.fit, unitText(i) ? ' ' : '', b.unit);
    b.el.addEventListener('click', (e) => { if (performance.now() - (this.dragged || 0) < 80) e.preventDefault(); }); // letting go of a drag isn't a click
    this.boxes.set(i.key, b);
    return h('span', { class: 'hold' }, b.el, stop);
  }

  paint(k, b) {
    const i = this.by.get(k), was = this.model.was?.[k], d = this.drafts[k];
    const v = d ?? i.value, editing = document.activeElement === b.input && b.typing;
    const text = i.type === 'choice' ? choiceLabel(i, v) : exact(v), none = offWord(i, v);
    b.el.classList.toggle('none', !!none && document.activeElement !== b.input); b.unit.textContent = none && document.activeElement !== b.input ? none : unitText(i);
    if (!editing) { b.input.value = i.type === 'choice' ? v : text; b.fit.dataset.v = text || '?'; }
    if (i.type !== 'choice') { b.input.setAttribute('aria-valuenow', v ?? ''); b.input.setAttribute('aria-valuetext', `${text} ${unitText(i)}`); b.input.setAttribute('aria-valuemin', i.min); b.input.setAttribute('aria-valuemax', i.max); }
    const soft = d === undefined && ['assumed', 'default'].includes(i.source);
    b.el.classList.toggle('soft', soft); b.el.classList.toggle('draft', d !== undefined);
    b.el.classList.toggle('lit', !!this.model.lit?.has(k)); b.el.classList.toggle('blame', !!this.model.blame && !!this.model.lit?.has(k));
    const show = was !== undefined && was !== v;
    b.old.hidden = !show; b.old.textContent = show ? (i.type === 'choice' ? choiceLabel(i, was) : exact(was)) : '';
  }

  wire(k, b) {
    const el = b.input, i = () => this.by.get(k);
    let drag = null, idle;
    const step = (n) => {
      const d = i(), v = this.drafts[k] ?? d.value ?? d.default, st = d.step || 1;
      b.typing = false; this.open(k); this.draft(k, Math.min(d.max, Math.max(d.min, snap(v + n * st, st))));
      clearTimeout(idle); if (this.auto) idle = setTimeout(() => { if (document.activeElement === el) this.commit(); }, 1100);
    };
    el.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown' || e.key === 'PageUp' || e.key === 'PageDown') { e.preventDefault(); step((e.key.endsWith('Up') ? 1 : -1) * (e.shiftKey || e.key.startsWith('Page') ? 10 : 1)); }
      else if (e.key === 'Enter') { e.preventDefault(); clearTimeout(idle); if (this.read(k, b)) { this.commit(); this.close(); el.select(); } }
      else if (e.key === 'Escape') { clearTimeout(idle); b.typing = false; this.bad(k, b, ''); delete this.drafts[k]; this.paint(k, b); this.onDraft?.(k, i().value); this.close(); el.blur(); }
      else clearTimeout(idle);
    });
    el.addEventListener('input', () => { clearTimeout(idle); this.open(k); b.typing = true; b.fit.dataset.v = el.value || '0'; this.bad(k, b, ''); });
    el.addEventListener('blur', () => { clearTimeout(idle); if (b.typing && !this.read(k, b, true)) return; if (this.auto) setTimeout(() => { if (!this.help.contains(document.activeElement)) this.commit(); }, 0); });
    // drag the number sideways to change it; a plain click types over it
    b.input.addEventListener('pointerdown', (e) => { if (e.button === 0 && e.pointerType !== 'touch') drag = { x: e.clientX, v: this.drafts[k] ?? i().value ?? i().default, on: false }; });
    addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, d = i();
      if (!drag.on) { if (Math.abs(dx) < 5) return; drag.on = true; clearTimeout(idle); document.documentElement.classList.add('dragging'); b.typing = false; }
      e.preventDefault(); getSelection()?.removeAllRanges();
      const st = d.step || 1, span = (d.max - d.min) / 900, per = e.shiftKey ? st / 6 : Math.max(st / 4, span * 0.5);
      this.draft(k, Math.min(d.max, Math.max(d.min, snap(drag.v + dx * per, st))));
    });
    addEventListener('pointerup', () => {
      if (!drag) return;
      const was = drag; drag = null; document.documentElement.classList.remove('dragging');
      if (was.on) { this.dragged = performance.now(); if (this.auto) { this.commit(); this.close(); el.blur(); } } else if (document.activeElement === el) el.select();
    });
  }

  read(k, b, leaving) {
    if (!b.typing) return true;
    const d = this.by.get(k), t = b.input.value.trim().replace(',', '.'), v = Number(t);
    if (!t || !isFinite(v)) { this.bad(k, b, `Type a number${unitText(d) ? ` of ${unitText(d)}` : ''}, like ${num(d.default)}.`); if (leaving) { b.typing = false; delete this.drafts[k]; this.bad(k, b, ''); this.paint(k, b); return false; } return false; }
    if (v < 0 || (v === 0 && d.min > 0)) { this.bad(k, b, 'This has to be more than zero.'); if (leaving) { b.typing = false; this.bad(k, b, ''); this.paint(k, b); } return false; }
    b.typing = false; this.draft(k, v); return true;
  }
  bad(k, b, msg) {
    b.input.setAttribute('aria-invalid', msg ? 'true' : 'false'); b.el.classList.toggle('bad', !!msg);
    if (this.peekAt === k && this.err) { this.err.textContent = msg; if (msg) say(msg); }
  }
  draft(k, v) {
    const d = this.by.get(k);
    if (v === d.value && !(k in this.drafts)) return;
    if (v === d.value) delete this.drafts[k]; else this.drafts[k] = v;
    this.paint(k, this.boxes.get(k)); this.syncPeek(); this.onDraft?.(k, v);
  }
  commit() {
    const ch = { ...this.drafts };
    if (!Object.keys(ch).length) return;
    const key = JSON.stringify(ch); if (this.auto && this.sent === key) return; // already on its way
    this.sent = key; this.onCommit(ch);
  }
  settle() { this.drafts = {}; this.sent = ''; }

  focus(k) { const b = this.boxes.get(k); if (b) { b.input.focus({ preventScroll: false }); b.input.select?.(); } }

  // ---- the note that opens under a value: what it is, why it has this value, and a slider
  open(k) {
    if (this.peekAt === k) return;
    this.close(); this.peekAt = k;
    const i = this.by.get(k), b = this.boxes.get(k);
    const why = { assumed: i.why ? `Assumed: ${i.why.charAt(0).toLowerCase()}${i.why.slice(1).replace(/[.]$/, '')}.` : 'Assumed, because it wasn’t in the request.', default: 'Assumed, because it wasn’t in the request. This is a common starting value.', stated: 'From your request.', set: 'Set when this was started.' }[i.source] || '';
    this.err = h('p', { class: 'peek-err' });
    const kids = [h('p', { class: 'peek-name', text: i.label }), h('p', { class: 'peek-why', text: why })];
    this.slide = null;
    if (i.type !== 'choice') {
      this.slide = h('input', { type: 'range', min: i.min, max: i.max, step: i.step, 'aria-label': `${i.label} slider` });
      this.slide.addEventListener('input', () => { b.typing = false; this.draft(k, snap(Number(this.slide.value), i.step || 1)); });
      this.slide.addEventListener('change', () => { if (this.auto) { this.commit(); this.close(); } });
      kids.push(this.slide, h('p', { class: 'peek-ends' }, h('span', { text: `${num(i.min)}` }), h('span', { text: `${num(i.max)} ${unitText(i)}` })), h('p', { class: 'peek-how', text: 'Type a number, drag it sideways, or press the up and down arrows.' }));
    }
    kids.push(this.err);
    this.help.replaceChildren(...kids);
    b.el.parentElement.after(this.help); this.help.showPopover?.(); this.syncPeek(); this.position();
  }
  syncPeek() { if (this.slide && this.peekAt) { const v = this.drafts[this.peekAt] ?? this.by.get(this.peekAt).value; this.slide.value = v; const { min, max } = this.slide; this.slide.style.setProperty('--at', `${(100 * (Math.min(max, Math.max(min, v)) - min)) / (max - min)}%`); } }
  position() {
    const r = this.boxes.get(this.peekAt)?.el.getBoundingClientRect();
    if (!r) return;
    const w = this.help.offsetWidth, x = Math.max(12, Math.min(innerWidth - w - 12, r.left - 2));
    const below = r.bottom + 12 + this.help.offsetHeight < innerHeight;
    Object.assign(this.help.style, { left: `${x}px`, top: `${below ? r.bottom + 12 : Math.max(8, r.top - this.help.offsetHeight - 10)}px` });
  }
  maybeClose() { setTimeout(() => { const a = document.activeElement; if (!this.help.contains(a) && a !== this.boxes.get(this.peekAt)?.input) this.close(); }, 0); }
  close() { if (!this.peekAt) return; this.peekAt = null; this.help.hidePopover?.(); this.help.remove(); }
}
