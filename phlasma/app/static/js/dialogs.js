// Two panels: the files for a part, and everything made so far.
import { api } from './api.js';
import { h, mark } from './dom.js';
import { bytes, plural, when } from './format.js';
import { fileWords } from './plain.js';

function shell(id, title, cls = '') {
  const body = h('div', { class: 'dlg-body' });
  const d = h('dialog', { id, class: `dlg ${cls}`, closedby: 'any', 'aria-labelledby': `${id}-t` }, h('div', { class: 'dlg-head' }, h('h1', { id: `${id}-t`, text: title }), h('form', { method: 'dialog' }, h('button', { class: 'quiet', text: 'Close' }))), body);
  if (!('closedBy' in HTMLDialogElement.prototype)) d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
  document.body.append(d);
  return { d, body };
}

export class Files {
  constructor() { Object.assign(this, shell('files', 'Files for this part')); }
  open(view) {
    const G = [['make', 'To make it'], ['drawing', 'To read or print'], ['proof', 'To prove it']];
    const row = (f) => { const w = fileWords(f); return h('li', {}, h('a', { href: `${api.file(view.id, f.path)}?download`, download: f.name }, h('span', { class: 'f-name' }, w.who, w.what ? h('em', { text: ` ${w.what.charAt(0).toLowerCase()}${w.what.slice(1)}` }) : null), h('span', { class: 'f-use', text: w.use }), h('span', { class: 'f-size', text: `${w.ext}, ${bytes(f.size)}` }))); };
    this.body.replaceChildren(...[
      h('a', { class: 'solid wide', href: api.zip(view.id), download: '', autofocus: true }, 'Download everything', h('span', { text: `${plural(view.files.length, 'file')} in one zip` })),
      view.status === 'failed' ? h('p', { class: 'warn' }, mark('fail'), 'This version fails a check. The files are for looking at, not for making.') : null,
      ...G.map(([k, title]) => { const fs = view.files.filter((f) => f.group === k); return fs.length ? h('section', {}, h('h2', { text: title }), h('ul', { class: 'files' }, fs.map(row))) : null; }).filter(Boolean),
      h('p', { class: 'dim-text' }, 'To run this again from the command line or an AI agent, ', h('a', { class: 'link', href: api.jobFile(view.id), download: '', text: 'download the inputs' }), '.')].filter(Boolean));
    this.d.showModal(); this.body.scrollTop = 0;
  }
}

const WORD = { queued: 'Waiting', running: 'Working', verified: 'Passes', failed: 'Fails a check', refused: 'Can’t be built', error: 'Broke', cancelled: 'Stopped', done: 'Finished' };
const SHAPE = { verified: 'pass', failed: 'fail', refused: 'fail', error: 'fail' };

/** runs that came from one another count as versions of one part */
export function family(runs) {
  const by = new Map(runs.map((r) => [r.id, r])), root = (r) => { let n = 0; while (r.parent && by.has(r.parent) && n++ < 200) r = by.get(r.parent); return r.id; };
  const out = new Map(); for (const r of runs) { const k = root(r); out.set(k, [...(out.get(k) || []), r]); }
  for (const l of out.values()) l.sort((a, b) => a.created - b.created || (a.id < b.id ? -1 : 1));
  return out;
}

export class History {
  constructor({ onOpen }) {
    Object.assign(this, shell('history', 'Earlier parts', 'tall')); this.onOpen = onOpen;
    this.q = h('input', { type: 'search', placeholder: 'Find a part', 'aria-label': 'Find a part', autocomplete: 'off', oninput: () => this.list() });
    this.count = h('p', { class: 'dim-text', role: 'status' }); this.ul = h('div', { class: 'past' });
    this.body.append(h('search', {}, this.q), this.count, this.ul); this.openSet = new Set();
  }
  async open(current) {
    this.current = current; this.q.value = ''; this.d.showModal(); await this.load();
    clearInterval(this.t); this.t = setInterval(() => { if (this.d.open) this.load(); else clearInterval(this.t); }, 4000);
  }
  async load() {
    let runs; try { runs = await api.runs(); } catch (e) { this.count.textContent = e.message; return; }
    const sig = JSON.stringify(runs.map((r) => [r.id, r.status])); if (sig === this.sig && this.ul.childNodes.length) return;
    this.sig = sig; this.runs = runs; this.list();
  }
  list() {
    const q = this.q.value.trim().toLowerCase(), fam = [...family(this.runs || []).values()].map((l) => ({ l, top: l.at(-1) })).sort((a, b) => b.top.created - a.top.created);
    const hit = fam.filter(({ l }) => !q || l.some((r) => `${r.request || ''} ${r.title} ${WORD[r.status]} ${r.origin === 'agent' ? 'ai agent' : ''}`.toLowerCase().includes(q)));
    this.count.textContent = !fam.length ? 'Nothing yet. Parts you design are kept here, and so are ones an AI agent starts.' : q ? `${plural(hit.length, 'part')} found.` : '';
    const days = []; for (const x of hit) { const d = when(x.top.created).day; if (days.at(-1)?.d !== d) days.push({ d, items: [] }); days.at(-1).items.push(x); }
    this.ul.replaceChildren(...days.map(({ d, items }) => h('section', {}, h('h2', { text: d }), h('ul', {}, items.map(({ l, top }) => this.item(l, top))))));
  }
  line(r, small) {
    return h('button', { type: 'button', class: `past-run${small ? ' small' : ''}`, 'aria-current': r.id === this.current ? 'true' : null, onclick: () => { this.d.close(); this.onOpen(r.id); } },
      h('span', { class: 'past-say', text: r.request || r.title }), h('span', { class: `past-state ${r.status}` }, mark(SHAPE[r.status] || 'dash'), WORD[r.status] || r.status),
      h('span', { class: 'past-when', text: `${when(r.created).time}${r.origin === 'agent' ? ', started by an AI agent' : ''}${r.id === this.current ? ', open now' : ''}` }));
  }
  item(l, top) {
    const old = l.slice(0, -1).reverse(); const li = h('li', {}, this.line(top));
    if (old.length) { const d = h('details', { open: this.openSet.has(top.id), ontoggle: () => (d.open ? this.openSet.add(top.id) : this.openSet.delete(top.id)) }, h('summary', { text: plural(old.length, 'earlier version') }), ...old.map((r) => this.line(r, true))); li.append(d); }
    return li;
  }
}
