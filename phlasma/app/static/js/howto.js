// How to make a finished part: one line under the files, and the window it opens. The server works it out when it's asked for (app/howto.py), and keeps the answer with the run.
import { api } from './api.js';
import { Pane, shelf } from './dialogs.js';
import { h, mark } from './dom.js';
import { clockWords, plural, regroup } from './format.js';
import { shootSetups } from './setups.js';

const LIVE = ['waiting', 'working'], on = (a) => LIVE.includes(a?.state);

export class Howto extends Pane {
  /** onMark(on): a place on the part was marked, or let go */
  constructor({ onMark }) {
    super('howto', 'How to make it'); this.onMark = onMark; this.spot = null; this.a = null;
    this.ask = h('button', { type: 'button', class: 'link', 'aria-haspopup': 'dialog', onclick: () => this.open() }); this.gist = h('span', { class: 'howto-gist' }); this.says = h('span', {});
    this.next = h('button', { type: 'button', class: 'link', text: 'Next place', onclick: () => this.point((this.spot.n + 1) % this.a.spots.length) });
    this.at = h('div', { class: 'howto-at', hidden: true }, h('p', { role: 'status' }, this.says), h('p', { class: 'dim-text', text: 'The mark shows through the part. Turn the part to see where it sits.' }), h('p', { class: 'howto-ways' }, this.next, h('button', { type: 'button', class: 'link', text: 'Take the mark away', onclick: () => { this.unmark(); this.ask.focus(); } })));
    this.el = h('div', { class: 'howto' }, h('p', {}, this.ask, this.gist), this.at);
    this.told = h('p', { class: 'sr', role: 'status' }); this.d.append(this.told); // the page's own voice is silent behind an open window
    this.d.addEventListener('close', () => { clearInterval(this.tick); this.tick = 0; });
  }

  of(v) { return !!v && v.id === this.id && !!this.a; }
  /** a finished version comes on screen, with what is known of how to make it */
  take(v) {
    if (this.id === v.id && this.d.open) return; this.unmark(); if (this.d.open) this.d.close();
    this.el.classList.remove('held'); this.id = v.id; this.v = v; this.set(v.howto || null);
  }
  set(a) {
    const was = this.a, done = on(was) && !on(a); this.a = a; clearTimeout(this.t); if (!a) return; if (on(a)) this.t = setTimeout(() => this.look(), 1000);
    if (on(a)) this.el.classList.add('held'); this.ask.textContent = on(a) ? 'Working out how to make it' : 'How to make it';
    this.gist.textContent = a.state === 'done' && a.given && this.v.module === 'garment' ? 'has the sewing order.' : a.state === 'done' ? regroup(a.headline) : a.state === 'error' ? 'It couldn’t be worked out.' : on(a) ? 'It can take minutes. You can carry on meanwhile.' : '';
    this.gist.classList.toggle('on', /^has /.test(this.gist.textContent)); // one sentence with the link before it
    if (this.d.open) { this.draw(); if (done) this.told.textContent = a.state === 'done' ? regroup(a.headline) : a.why || ''; if (document.activeElement === document.body) this.d.querySelector('.dlg-head button').focus(); }
  }
  async look() {
    const id = this.id; let a; try { a = await api.howto(id); } catch (e) { if (this.id !== id) return; if (e.code) return this.set({ state: 'error', why: e.message }); this.lost = true; if (this.d.open) this.draw(); this.t = setTimeout(() => this.look(), 3000); return; } // the program was closed: what it was doing is known once it answers again
    if (this.id === id) { this.lost = false; this.set(a); }
  }
  async begin(again, way) {
    const id = this.id; this.told.textContent = ''; if (way || !this.a.back && !this.a.second) this.set({ state: 'waiting', started: Date.now() / 1000, steps: [] });
    try { const a = await api.askHowto(id, again, way); if (this.id === id) this.set(a); } catch (e) { if (this.id === id) this.set({ state: 'error', why: e.message }); }
  }
  async halt() { const id = this.id; try { await api.stopHowto(id); } catch { /* the next look says how it stands */ } if (this.id === id) { await this.look(); this.body.querySelector('button')?.focus(); } }
  open() { this.unmark(); this.sig = ''; if (this.a.state === 'none') this.begin(); this.d.showModal(); this.draw(); this.body.scrollTop = 0; this.edge(); }

  // ---- a place no cutter gets to, marked on the part the way a failed check is
  point(n) { const s = this.a.spots[n]; this.spot = { n, at: s.at }; this.says.textContent = regroup(s.text); this.next.hidden = this.a.spots.length < 2; this.at.hidden = false; if (this.d.open) this.d.close(); this.next.hidden ? this.at.querySelector('.howto-ways button:last-child').focus() : this.next.focus(); this.onMark(true); }
  unmark() { if (!this.spot) return; this.spot = null; this.at.hidden = true; this.onMark(false); }

  // ---- the window
  draw() {
    const a = this.a; if (on(a)) return this.working(a); clearInterval(this.tick); this.tick = 0; const sig = JSON.stringify(a); if (sig === this.sig) return; this.sig = sig;
    if (a.state === 'done') this.answer(a);
    else this.body.replaceChildren(h('p', { class: 'howto-head', text: a.state === 'stopped' ? 'Stopped' : 'It couldn’t be worked out' }), h('p', { class: 'f-say', text: regroup(a.why || '') }), h('div', { class: 'acts' }, h('button', { type: 'button', class: 'line', onclick: () => this.begin(true), text: a.back ? 'Go back to the first answer' : a.state === 'stopped' ? 'Start again' : 'Try again' })));
    this.edge();
  }
  working(a) {
    if (!this.tick) {
      this.sig = ''; this.head = h('h2', {}); this.clock = h('span', { class: 'clock', 'aria-hidden': 'true' }); this.steps = h('ol', { class: 'steps' });
      this.body.replaceChildren(h('div', { class: 'run' }, h('div', { class: 'run-head' }, this.head, this.clock), h('div', { class: 'run-bar', 'aria-hidden': 'true' }), this.steps, this.note = h('p', { class: 'dim-text' }), h('div', { class: 'acts' }, h('button', { type: 'button', class: 'line', onclick: () => this.halt(), text: 'Stop' }))));
      const beat = () => { this.clock.textContent = clockWords(Math.max(0, Date.now() / 1000 - (this.a.started || Date.now() / 1000))); }; this.tick = setInterval(beat, 250); beat();
    }
    const l = a.steps || [], head = this.lost ? 'Phlasma isn’t answering' : a.state === 'waiting' ? 'Waiting for another part' : 'Working it out', sig = `${head}${l.join()}`; if (sig === this.stepSig && this.steps.childNodes.length) return; this.stepSig = sig; this.head.textContent = head;
    this.steps.replaceChildren(...(l.length ? l : [a.state === 'waiting' ? 'It starts by itself when there is room.' : 'Opening the part.']).slice(-6).map((x, n, q) => h('li', { class: n === q.length - 1 ? 'now' : 'pass' }, n === q.length - 1 ? h('i', { 'aria-hidden': 'true' }) : mark('pass'), h('span', { text: regroup(x) }))));
    this.told.textContent = l.at(-1) || ''; this.note.textContent = this.lost ? 'The program on this computer may have been closed. Start it again and this page picks up where it was.' : 'A flat, bent or printed part takes seconds. A milled one takes minutes, up to 15 for a big metal part. You can close this window and the work goes on.'; this.edge();
  }
  answer(a) {
    const sec = (t, ...kids) => h('section', {}, h('h2', { text: t }), ...kids), list = (l, tag = 'ul') => h(tag, { class: 'todo' }, l.map((x) => h('li', { text: regroup(x) }))), files = a.files.map((f) => ({ ...f, about: regroup(f.about), says: a.label })), { row } = shelf(this.id, a.given ? this.v.files || [] : files, !a.given), rows = (l) => h('ul', { class: 'files' }, l.map(row));
    const mine = (this.v.files || []).filter((f) => a.given && (['cut', 'print'].includes(f.group) || f.group === 'send' && /\.pdf$/.test(f.path))), own_ = mine.length > 4 ? mine.filter((f) => f.group !== 'send').slice(0, 4) : mine;
    const sheets = (this.v.files || []).filter((f) => f.group === 'send' && /\.pdf$/.test(f.path));
    const main = files.filter((f) => f.group !== 'more'), more = files.filter((f) => f.group === 'more');
    const at = (q) => files.find((f) => f.group === 'cut' && f.label.startsWith(`${q.name}, `)), own = new Set(a.setups.map(at).filter(Boolean)), loose = main.filter((f) => !own.has(f)), shots = a.setups.map(() => h('div', { class: 'setup-pic' })); if (shots.length) shootSetups(this.v, a.setups, shots);
    const say = (k, x) => h('div', {}, h('dt', { text: k }), h('dd', {}, x)), same = new Map(); for (const t of a.tools) same.set(t.source, [...(same.get(t.source) || []), t.name]);
    this.body.replaceChildren(...[
      h('p', { class: 'howto-head', text: regroup(a.headline) }), ...(a.result === 'refused' ? [...a.why, ...a.instead] : [...a.instead, ...a.why]).map((x) => h('p', { class: 'f-say', text: regroup(x) })),
      a.again ? h('div', { class: 'acts' }, h('button', { type: 'button', class: 'line', onclick: () => this.begin(true), text: 'Try again' })) : null,
      a.spots.length ? sec(a.spots.length === 1 ? 'The place' : 'The places', h('ol', { class: 'f-rows howto-spots' }, a.spots.map((s, n) => h('li', {}, h('span', { text: regroup(s.text) }), h('button', { type: 'button', class: 'f-kind', onclick: () => this.point(n), 'aria-label': `Show on the part: ${s.text}`, text: 'Show on the part' })))), a.more_spots ? h('p', { class: 'f-say', text: `${plural(a.more_spots, 'more place')} like these ${a.more_spots === 1 ? 'isn’t' : 'aren’t'} listed.` }) : null) : null,
      a.suggest.length ? sec('What you can do', list(a.suggest)) : null,
      a.start?.length ? sec('Start from', ...[...a.start.reduce((m, s) => m.set(s.name, [...(m.get(s.name) || []), s]), new Map())].map(([name, l]) => h('div', { class: 'howto-start' }, h('p', { text: regroup(name) }), ...l.map((s) => h('p', { class: 'f-say', text: regroup(`${s.qty > 1 ? `${s.qty} × ` : ''}${s.spec}`) }))))) : null,
      a.steps.length ? sec(this.v.module === 'garment' ? 'Sewing order' : 'What to do', list(a.steps, 'ol')) : null,
      a.machine ? sec('Machine', h('p', { text: regroup(a.machine.name) }), h('p', { class: 'f-say', text: regroup(a.machine.source) })) : null,
      own_.length ? sec('Files for this', rows(own_)) : null, a.given && !a.start?.length || a.result === 'parts' ? h('p', { class: 'f-say howto-label', text: 'The full shopping list is with the files.' }) : null,
      ...a.setups.map((q, n) => sec(a.setups.length > 1 ? `Setup ${n + 1}: ${q.name.toLowerCase()} up` : 'Setup', shots[n], h('dl', { class: 'setup' }, say('Stock', `${regroup(q.stock)}, left to right, front to back, height`), say('Zero', regroup(q.zero)), say('Side up', regroup(q.up)), say('Hold it', regroup(q.hold)), say('Cutters, in order', h('ol', {}, q.cutters.map((x) => h('li', { text: regroup(x) }))))), at(q) ? rows([at(q)]) : null)),
      a.result === 'turn' && !a.given && sheets.length ? sec('The drawing', h('ul', { class: 'files' }, sheets.map(shelf(this.id, this.v.files).row))) : null, // whoever turns it reads this first, and the program after it
      loose.length ? sec(a.result === 'turn' && !a.given ? 'The lathe program' : 'Files to save', h('p', { class: 'f-say', text: a.label }), rows(loose)) : own.size ? h('p', { class: 'f-say howto-label', text: a.label }) : null,
      a.by_hand.length ? sec(a.setups.length ? 'After the machine' : 'Do by hand', list(a.by_hand, 'ol')) : null,
      a.tools.length && !a.setups.length ? sec('Cutters', ...[...same].map(([source, names]) => h('div', {}, h('p', { class: 'f-say', text: source === 'Yours' ? 'These are from your own list.' : 'The program was made for these. They are assumed, so check that you have them.' }), h('ul', { class: 'todo' }, names.map((n) => h('li', { text: n })))))) : null,
      a.also === 'cnc3' ? sec(a.result === 'mill' ? 'A program for the machine' : 'Another way', h('p', { class: 'f-say', text: `${a.result === 'mill' ? 'A computer-controlled mill needs one.' : 'It can be milled as well.'} Working out the program takes minutes, and its answer takes the place of this one.` }), h('div', { class: 'acts' }, h('button', { type: 'button', class: 'line', onclick: () => this.begin(true, 'cnc3'), text: 'Work out a milling program' }))) : a.also === 'turn' ? sec('A program for the lathe', h('p', { class: 'f-say', text: 'A computer-controlled lathe needs one. Working out the program can take a minute, and its answer takes the place of this one.' }), h('div', { class: 'acts' }, h('button', { type: 'button', class: 'line', onclick: () => this.begin(true, 'turn'), text: 'Work out a lathe program' }))) : a.also === 'p3' ? sec('A file for your laser', h('p', { class: 'f-say', text: 'With the width of the laser’s own cut allowed for, as the xTool P3 takes it.' }), h('div', { class: 'acts' }, h('button', { type: 'button', class: 'line', onclick: () => this.begin(true, 'p3'), text: 'Work out the laser file' }))) : a.second ? sec('Another way', h('div', { class: 'acts' }, h('button', { type: 'button', class: 'line', onclick: () => this.begin(true), text: 'Go back to the first answer' }))) : null,
      a.assumes.length ? sec('What this takes for granted', list(a.assumes)) : null,
      more.length ? h('details', { class: 'working f-more' }, h('summary', { text: 'More files' }), h('p', { class: 'f-say', text: a.label }), rows(more)) : null,
      a.sources.length ? h('details', { class: 'working f-more' }, h('summary', { text: 'Where the speeds come from' }), ...a.sources.map((x) => h('p', { text: regroup(x) }))) : null,
      !a.files.length && a.label ? h('p', { class: 'f-say howto-label', text: a.label }) : null].filter(Boolean));
    for (const d of this.body.querySelectorAll('details')) d.addEventListener('toggle', () => this.edge());
  }
}
