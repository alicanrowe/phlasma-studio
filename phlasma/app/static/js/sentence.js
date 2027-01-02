// The sentence is the control: every quantity in it can be typed over, dragged or stepped with the arrow keys.
// Nothing here starts a run by itself. A moved number is staged and the shape follows it; Enter or Solve runs the lot.
import { api } from './api.js';
import { h, say } from './dom.js';
import { before, ends, exact, foreign, inches, inWriting, measure, scaleOf, shown, shownUnit, regroup, sized, stepOf, unit, withUnit } from './format.js';
import { compose, choiceLabel, feel, inWords, means, offWord, unitText } from './templates.js';

const snap = (v, st) => Number((Math.round(v / st) * st).toPrecision(12));
/** a quantity as it stands in the sentence */
const said = (i, v) => (typeof v === 'number' && scaleOf(i) === 25.4 ? inches(shown(i, v)) : exact(shown(i, v)));
let uid = 0;
/** a choice the person named only in part, as [text, asked for] pieces: "oak" of white oak, "leather" but not its 0.8 mm. null when it is all one or the other */
const inPart = (i, text) => {
  if (i.type !== 'choice') return null;
  const word = i.source === 'stated' ? /^[^,]+(?=, [\d.]+ mm)/.exec(text)?.[0] : i.source === 'assumed' ? /you said [“"]([^”"]+)[”"]/.exec(i.why || '')?.[1] : null, at = word ? text.toLowerCase().indexOf(word.toLowerCase()) : -1;
  return at < 0 || word.length === text.length ? null : [[text.slice(0, at), false], [text.slice(at, at + word.length), true], [text.slice(at + word.length), false]].filter(([t]) => t);
};
/** "four" typed for a count */
const fromWords = (t) => { const n = inWords.indexOf(String(t).trim().toLowerCase()); return n > 0 ? String(n) : t; };

/** what a typed entry comes to: {v} when it can be used, else {msg}. `more` is a number that is only too small so far, and `reads` says what a sum or another unit came to */
export function judge(i, text) {
  if (i.count) text = fromWords(text);
  const k = scaleOf(i), m = measure(text, i.unit, k), u = shownUnit(i), like = inWriting(i, i.value ?? i.default ?? i.min), range = `${i.label} can be ${ends(i).join(' to ')}.`;
  if (m.empty) return { empty: true, msg: `Type a number${unit(u) ? ` of ${unit(u)}` : ''}, like ${like}.` };
  if (m.bad) return { msg: `I can’t read “${String(text).trim()}” as ${i.label.toLowerCase()}. Type a number${unit(u) ? ` of ${unit(u)}` : ''}, like ${like}.`, more: /[+\-*/(,.]$|\d [a-z]+$|\d\s*[a-z]$/i.test(String(text).trim()) };
  if (i.free && !(m.value > 0)) return { msg: 'It has to be more than zero.', more: m.value === 0 };
  const came = m.plain ? '' : `${String(text).trim()} is ${withUnit(shown(i, m.value), u)}.`;
  if (m.value < i.min || m.value > i.max) return { msg: `${came ? `${came} ` : ''}${range}`, more: m.value < i.min && m.value >= 0 };
  return { v: m.value, reads: came, as: m.as };
}

export class Sentence {
  /** onDraft(key, value) while a number is moving, onCommit() when the person asks for it to be solved */
  constructor({ onDraft, onCommit, onRelease, onHeld, onPeek, perch, small = false, auto = true }) {
    Object.assign(this, { onDraft, onCommit, onRelease, onHeld, onPeek, perch, auto, small, boxes: new Map(), drafts: {}, units: {}, wrong: {} }); // units: {key: unit}, what was typed since the last solve: a size stays in the unit it was typed in
    // wrong: {key: {text, msg}}, entries that can't be used, kept as they were typed
    this.main = h(small ? 'p' : 'h1', { class: 'say-main' });
    this.tail = h('p', { class: 'say-tail' });
    this.note = h('p', { class: 'say-note' });
    this.el = h('div', { class: `sentence${small ? ' small' : ''}`, role: 'group', 'aria-label': 'The request. Every quantity in it can be changed.' }, this.main, this.tail, this.note);
    this.help = h('div', { class: 'peek', popover: 'manual', id: `peek${++uid}` });
    this.help.addEventListener('focusout', (e) => this.maybeClose(e));
    addEventListener('resize', () => this.peekAt && this.position());
  }

  /** model: {verb, title, inputs, held: [{key, label, value, unit, draft?}], was: {key: value}, lit: Set, blame, busy} */
  render(model) {
    const sig = JSON.stringify([model.verb, model.inputs.map((i) => i.key), (model.held || []).map((x) => x.key)]);
    this.model = model; this.by = new Map(model.inputs.map((i) => [i.key, this.wear(i)]));
    if (sig !== this.sig) { this.sig = sig; this.close(); this.build(); }
    for (const [k, b] of this.boxes) this.paint(k, b);
    for (const el of this.el.querySelectorAll('.feel[data-feel]')) el.textContent = this.by.get(el.dataset.feel)?.typed ? '' : feel(el.dataset.feel, this.drafts[el.dataset.feel] ?? this.by.get(el.dataset.feel)?.value, this.by.get(el.dataset.feel)?.show_unit, this.by.get(el.dataset.feel)?.arm_mm);
    const assumed = model.inputs.some((i) => (['assumed', 'default'].includes(i.source) || i.type === 'choice' && inPart(i, choiceLabel(i, i.value))) && !(i.key in this.drafts)), held = model.held || [];
    const join = (n) => (n === 0 ? '' : n === held.length - 1 ? ' and ' : ', ');
    this.note.replaceChildren(
      ...(held.length ? [h('span', { class: 'held' }, 'You locked ', ...held.flatMap((x, n) => [join(n), `the ${x.label.toLowerCase()} at `, h('button', { type: 'button', class: `link held-v${model.blameHeld?.includes(x.key) ? ' blame' : ''}`, onclick: (e) => this.onHeld?.(x, e.currentTarget), 'aria-label': `Change the locked ${x.label.toLowerCase()}`, text: sized(x) }), ' (', h('button', { type: 'button', class: 'link', onclick: () => this.onRelease(x.key), 'aria-label': `Unlock the ${x.label.toLowerCase()}`, text: 'unlock' }), ')']), '.')] : []),
      ...(assumed ? [h('span', {}, h('span', { class: 'dash-key', 'aria-hidden': 'true' }), 'assumed, not asked for')] : []), ...(this.after && !this.after.hidden ? [this.after] : []));
  }

  /** an input as it is shown while it is being changed: in the unit that was typed, or, when that is from the other system, in the job's own with what was typed beside it */
  wear(i) { const u = this.units[i.key], d = this.drafts[i.key]; if (!u) return d === undefined || !i.typed ? i : { ...i, typed: '' }; return foreign(u, i) ? { ...i, typed: sized({ unit: i.unit, show_unit: u, value: d ?? i.value }) } : { ...i, show_unit: u, typed: '' }; }

  build() {
    const { verb, title, inputs } = this.model, c = compose(verb, title, inputs);
    this.boxes.clear();
    // a quantity keeps the punctuation that follows it, so a comma never starts a line
    const lay = (toks) => toks.flatMap((t, n) => {
      if (t.place) return [h('span', { class: `q place${this.by.get(t.of)?.placed ? '' : ' soft'}`, text: t.place, onclick: () => this.focus(t.of) }), n === toks.length - 1 ? '.' : '']; // where a quantity acts: dashed until somebody said so
      if (t.feel) return [h('span', { class: 'feel', data: { feel: t.feel } }), n === toks.length - 1 ? '.' : ''];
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
      b.input = h('select', { id: `q${++uid}`, name: i.key }, (i.choices || []).map((o) => h('option', { value: o.value ?? '', text: choiceLabel(i, o.value) })));
      b.input.addEventListener('change', () => this.draft(i.key, (i.choices || []).find((o) => String(o.value ?? '') === b.input.value)?.value)); // a number stays a number
    } else {
      b.input = h('input', { id: `q${++uid}`, name: i.key, type: 'text', inputmode: 'decimal', autocomplete: 'off', spellcheck: 'false', role: 'spinbutton', enterkeyhint: 'done', 'aria-invalid': 'false' });
      this.wire(i.key, b);
    }
    const show = () => { if (performance.now() - (this.dragged || 0) > 80) this.open(i.key); };
    b.input.addEventListener('focus', show); b.input.addEventListener('click', show);
    b.input.addEventListener('blur', (e) => { this.maybeClose(e); setTimeout(() => this.boxes.get(i.key) === b && this.paint(i.key, b), 0); });
    b.input.addEventListener('focus', () => this.paint(i.key, b));
    b.part = h('span', { class: 'in-part', 'aria-hidden': 'true' }); b.fit = h('span', { class: 'fit' }, b.input, i.type === 'choice' ? b.part : null);
    b.unit = h('span', { class: 'unit', text: unitText(i) });
    b.typed = h('span', { class: 'feel typed' });
    b.el = h('label', { class: `q ${i.type}`, data: { key: i.key }, for: b.input.id }, label, b.old, b.fit, unitText(i) ? ' ' : '', b.unit, b.typed); b.el.dataset.hint = means(i, i.value);
    b.el.addEventListener('click', (e) => { if (performance.now() - (this.dragged || 0) < 80) { e.preventDefault(); return; } if (i.type !== 'choice' && e.target !== b.input && !b.typing) setTimeout(() => document.activeElement === b.input && b.input.select(), 0); }); // letting go of a drag isn't a click
    this.boxes.set(i.key, b);
    return h('span', { class: 'hold' }, b.el, stop);
  }

  paint(k, b) {
    const i = this.by.get(k), was = this.model.was?.[k], d = this.drafts[k];
    const v = d ?? i.value, bad = this.wrong[k], editing = (document.activeElement === b.input && b.typing) || bad;
    const text = i.type === 'choice' ? choiceLabel(i, v) : i.count && inWords[v] && document.activeElement !== b.input ? inWords[v] : said(i, v), none = offWord(i, v);
    if (i.type !== 'choice') b.el.dataset.hint = means(i, v);
    b.el.classList.toggle('none', !!none && document.activeElement !== b.input); b.unit.textContent = (bad || b.typing) && /[a-z"']\s*$/i.test(b.input.value) ? '' : none && document.activeElement !== b.input ? none : unitText(i);
    if (i.type === 'choice') { // a finished run can call a choice by another name than the request did ("bent from flat bar"): the list says what the room for it was measured from
      const o = (i.choices || []).map((q) => [q.value ?? '', choiceLabel(i, q.value)]), sig = JSON.stringify(o); if (b.list !== sig) { b.list = sig; b.input.replaceChildren(...o.map(([value, t]) => h('option', { value, text: t }))); }
    }
    if (!editing) { b.input.value = i.type === 'choice' ? v ?? '' : text; b.fit.dataset.v = text || '?'; }
    if (i.type !== 'choice') { b.input.setAttribute('aria-valuenow', v ?? ''); b.input.setAttribute('aria-valuetext', `${text} ${unitText(i)}`); b.input.setAttribute('aria-valuemin', shown(i, i.min)); b.input.setAttribute('aria-valuemax', shown(i, i.max)); }
    b.typed.textContent = i.typed && !bad ? `\u00a0(${regroup(i.typed)})` : '';
    const soft = d === undefined && ['assumed', 'default'].includes(i.source);
    b.el.classList.toggle('blank', v == null && i.type !== 'choice'); b.el.classList.toggle('soft', soft);
    const some = d === undefined && inPart(i, text); b.el.classList.toggle('partly', !!some); b.part.replaceChildren(...(some || []).map(([t, own]) => h('span', { class: own ? 'own' : null, text: t }))); b.el.classList.toggle('draft', d !== undefined);
    b.el.classList.toggle('lit', !!this.model.lit?.has(k)); b.el.classList.toggle('blame', !!this.model.blame && !!this.model.lit?.has(k));
    const show = was !== undefined && was !== v;
    b.old.hidden = !show; b.old.textContent = show ? (i.type === 'choice' ? choiceLabel(i, was) : before(i, was, this.model.from?.find((q) => q.key === k))) : '';
  }

  wire(k, b) {
    const el = b.input, i = () => this.by.get(k);
    let drag = null;
    const step = (n) => {
      const d = i(), v = this.drafts[k] ?? d.value ?? d.default, st = stepOf(d);
      b.typing = false; this.open(k); this.draft(k, Math.min(d.max, Math.max(d.min, snap(v + n * st, st))));
    };
    el.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'ArrowDown' || e.key === 'PageUp' || e.key === 'PageDown') { e.preventDefault(); step((e.key.endsWith('Up') ? 1 : -1) * (e.shiftKey || e.key.startsWith('Page') ? 10 : 1)); }
      else if (e.key === 'Enter') { e.preventDefault(); if (this.read(k, b) && !Object.keys(this.wrong).length) this.commit(); }
      else if (e.key === 'Escape') { e.stopPropagation(); this.drop(k); this.close(); el.blur(); }
    });
    el.addEventListener('input', () => {
      this.open(k); b.typing = true; b.fit.dataset.v = el.value || '0'; const j = judge(i(), el.value); delete this.wrong[k];
      if (j.msg) { this.stand(k); this.bad(k, b, j.more || j.empty ? '' : j.msg); b.half = true; } else { b.half = false; this.bad(k, b, ''); this.draft(k, j.v, j.as); } this.reads(j.reads || ''); this.syncPeek();
    });
    el.addEventListener('focus', () => { if (this.wrong[k]) { b.typing = true; this.bad(k, b, this.wrong[k].msg); } });
    el.addEventListener('blur', () => { if (b.typing) this.read(k, b, true); });
    // drag the number sideways to change it; a plain click types over it
    b.input.addEventListener('pointerdown', (e) => { if (e.button === 0 && e.pointerType !== 'touch') drag = { x: e.clientX, v: this.drafts[k] ?? i().value ?? i().default, on: false }; });
    addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, d = i();
      if (!drag.on) { if (Math.abs(dx) < 5) return; drag.on = true; document.documentElement.classList.add('dragging'); b.typing = false; }
      e.preventDefault(); getSelection()?.removeAllRanges();
      const st = stepOf(d), span = (d.max - d.min) / 900, per = e.shiftKey ? st / 6 : Math.max(st / 4, span * 0.5);
      this.draft(k, Math.min(d.max, Math.max(d.min, snap(drag.v + dx * per, st))));
    });
    addEventListener('pointerup', () => {
      if (!drag) return;
      const was = drag; drag = null; document.documentElement.classList.remove('dragging');
      if (was.on) this.dragged = performance.now(); else if (document.activeElement === el) el.select();
    });
  }

  /** false when what was typed can't be used: nothing is staged, and the entry stays as it was typed with the reason */
  read(k, b, leaving) {
    if (!b.typing) return true;
    const j = judge(this.by.get(k), b.input.value);
    if (j.msg && !(leaving && j.empty)) { this.reject(k, b.input.value, j.msg); if (!j.v && !j.empty) this.ask(k, b.input.value); return false; }
    b.typing = b.half = false; this.bad(k, b, '');
    if (j.msg) { this.drop(k); return false; }
    this.draft(k, j.v, j.as); return true;
  }
  reject(k, text, msg) { const b = this.boxes.get(k); if (!b) return; this.wrong[k] = { text, msg }; delete this.drafts[k]; b.half = true; b.input.value = b.fit.dataset.v = text; this.bad(k, b, msg); this.paint(k, b); this.syncPeek(); this.onDraft?.(k); }
  /** the server reads more ways of writing a number than the page does; when it can, its reading stands in for the refusal */
  async ask(k, text) {
    const i = this.by.get(k), r = await api.value(this.model.verb, k, text, i.show_unit, this.model.verb === 'make' ? { label: i.label, unit: i.unit, default: i.default } : undefined).catch(() => null), v = r?.value;
    if (typeof v !== 'number' || v < i.min || v > i.max || this.wrong[k]?.text !== text || this.by.get(k) !== i) return;
    const b = this.boxes.get(k); b.typing = b.half = false; this.bad(k, b, ''); this.draft(k, v); this.reads(`${text.trim()} is ${withUnit(shown(i, v), shownUnit(i))}.`);
  }
  /** nothing staged for this value while what is being typed can't be used yet */
  stand(k) { if (k in this.drafts) { delete this.drafts[k]; const b = this.boxes.get(k); if (b) this.paint(k, b); this.onDraft?.(k); } }
  reads(text) { if (this.read_) { this.read_.textContent = text; this.read_.hidden = !text; } }
  bad(k, b, msg) {
    b.input.setAttribute('aria-invalid', msg ? 'true' : 'false'); b.el.classList.toggle('bad', !!msg);
    if (this.peekAt === k && this.err) { this.err.textContent = msg; if (msg) say(msg); }
  }
  draft(k, v, as) {
    const d = this.by.get(k), base = this.model.inputs.find((x) => x.key === k); if (!d) return; if (as) this.units[k] = as; else if (this.units[k] && foreign(this.units[k], base)) delete this.units[k]; const had = this.wrong[k]; delete this.wrong[k]; { const b = this.boxes.get(k); if (b && !b.typing) { b.half = false; if (had) this.bad(k, b, ''); } }
    if (v === d.value && !(k in this.drafts) && !had) return;
    if (v === d.value) delete this.drafts[k]; else this.drafts[k] = v;
    this.by.set(k, this.wear(base));
    const b = this.boxes.get(k); if (b) this.paint(k, b); this.syncPeek(); this.onDraft?.(k, v);
  }
  /** back in the unit it had */
  own(k) { if (k in this.units) { delete this.units[k]; const i = this.model?.inputs.find((x) => x.key === k); if (i) this.by.set(k, i); } }
  /** put one number back */
  drop(k) { const b = this.boxes.get(k), had = k in this.drafts || k in this.wrong; delete this.wrong[k]; if (b) { b.typing = b.half = false; this.bad(k, b, ''); } delete this.drafts[k]; this.own(k); if (b) this.paint(k, b); if (had) this.onDraft?.(k); }
  /** put them all back */
  discard() { const had = [...Object.keys(this.drafts), ...Object.keys(this.wrong)]; this.drafts = {}; this.wrong = {}; for (const [k, b] of this.boxes) { b.typing = b.half = false; this.own(k); this.bad(k, b, ''); this.paint(k, b); } this.close(); if (had.length) this.onDraft?.(); }
  commit() { this.close(); if (this.auto && this.el.contains(document.activeElement)) document.activeElement.blur(); this.onCommit?.(); }
  settle() { this.drafts = {}; this.wrong = {}; this.units = {}; for (const [k, b] of this.boxes) { b.typing = b.half = false; this.bad(k, b, ''); } this.close(); }

  focus(k) { const b = this.boxes.get(k); if (b) { b.input.focus({ preventScroll: false }); b.input.select?.(); } }

  // ---- the note that opens under a value: what it is, why it has this value, and a slider
  open(k) {
    if (this.peekAt === k) return;
    this.close(); this.peekAt = k;
    const i = this.by.get(k), b = this.boxes.get(k);
    const why = i.value == null && i.type !== 'choice' ? 'Not given yet.' : { assumed: i.why ? `Assumed: ${i.why.charAt(0).toLowerCase()}${i.why.slice(1).replace(/[.]$/, '')}.` : 'Assumed, because it wasn’t in the request.', default: 'Assumed, because it wasn’t in the request. This is a common starting value.', stated: 'From your request.', set: 'Set when this was started.' }[i.source] || '';
    this.err = h('p', { class: 'peek-err' }); this.read_ = h('p', { class: 'peek-reads', hidden: true }); const what = means(i, this.drafts[k] ?? i.value);
    const kids = [h('p', { class: 'peek-name', text: i.label }), what ? h('p', { class: 'peek-what', text: what }) : null, h('p', { class: 'peek-why', text: why }), this.read_].filter(Boolean);
    this.slide = null;
    if (i.type !== 'choice') {
      this.slide = h('input', { type: 'range', min: i.min, max: i.max, step: scaleOf(i) === 1 ? i.step || 1 : 'any', 'aria-label': `${i.label} slider` });
      this.slide.addEventListener('input', () => { b.typing = false; this.draft(k, snap(Number(this.slide.value), stepOf(this.by.get(k)))); });
      kids.push(this.slide, h('p', { class: 'peek-ends' }, ends(i).map((text) => h('span', { text }))));
    }
    kids.push(this.err);
    if (this.auto) kids.push(h('p', { class: 'peek-go', text: 'Enter solves it. Esc puts it back.' }));
    this.help.replaceChildren(...kids);
    b.el.parentElement.after(this.help); this.help.showPopover?.(); this.syncPeek(); this.position(); this.onPeek?.();
  }
  syncPeek() { if (this.slide && this.peekAt) { const v = this.drafts[this.peekAt] ?? this.by.get(this.peekAt).value; this.slide.value = v; const { min, max } = this.slide; this.slide.style.setProperty('--at', `${(100 * (Math.min(max, Math.max(min, v)) - min)) / (max - min)}%`); } }
  position() {
    const r = this.boxes.get(this.peekAt)?.el.getBoundingClientRect();
    if (!r) return;
    if (this.auto && this.perch && innerWidth > 900) return this.perch(this.help, this.boxes.get(this.peekAt).el); // on the work page it stands clear of every size and of the checks
    const w = this.help.offsetWidth, x = Math.max(12, Math.min(innerWidth - w - 12, r.left - 2));
    const foot = this.auto ? Math.max(r.bottom, this.el.getBoundingClientRect().bottom - 4) : r.bottom, below = foot + 12 + this.help.offsetHeight < innerHeight; // under the whole sentence, never over it
    Object.assign(this.help.style, { left: `${x}px`, top: `${below ? foot + 12 : Math.max(8, r.top - this.help.offsetHeight - 10)}px` });
  }
  maybeClose() { setTimeout(() => { const a = document.activeElement; if (!this.help.contains(a) && a !== this.boxes.get(this.peekAt)?.input) this.close(); }, 0); }
  close() { if (!this.peekAt) return; this.peekAt = null; this.help.hidePopover?.(); this.help.remove(); this.read_ = null; this.onPeek?.(); }
}
