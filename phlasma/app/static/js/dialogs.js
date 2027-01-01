// The files for a part, the versions of a part, and the wall of everything made so far.
import { api } from './api.js';
import { h, mark } from './dom.js';
import { bytes, nice, num, plural, regroup, when } from './format.js';
import { fileWords } from './plain.js';
import { picture } from './thumbs.js';

export class Files {
  constructor() {
    this.body = h('div', { class: 'dlg-body' });
    const d = this.d = h('dialog', { id: 'files', class: 'dlg', closedby: 'any', 'aria-labelledby': 'files-t' }, h('div', { class: 'dlg-head' }, h('h1', { id: 'files-t', text: 'Files for this part' }), h('form', { method: 'dialog' }, h('button', { class: 'quiet', text: 'Close' }))), this.body);
    if (!('closedBy' in HTMLDialogElement.prototype)) d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
    document.body.append(d);
  }
  open(view) {
    const all = view.files.map((f) => ({ f, w: fileWords(f, view) })), groups = new Map();
    const put = (k, x) => groups.set(k, [...(groups.get(k) || []), x]);
    for (const x of all) put(x.f.group === 'proof' ? '\uffffThe proof' : x.w.who || (view.parts?.length === 1 ? nice(view.parts[0].name) : 'The whole thing'), x);
    const order = [...groups].sort(([a], [b]) => (a[0] === '\uffff') - (b[0] === '\uffff'));
    const row = ({ f, w }) => h('li', {}, h('a', { href: `${api.file(view.id, f.path)}?download`, download: w.who && f.name.startsWith('profile') ? `${w.who.toLowerCase().replace(/\W+/g, '-')}-cut.${w.ext.toLowerCase()}` : f.name },
      h('span', { class: 'f-name', text: w.what }), h('span', { class: 'f-use', text: w.use }), h('span', { class: 'f-size', text: `${w.ext}, ${bytes(f.size)}` })));
    const sort = (l) => [...l].sort((a, b) => (b.w.cut ? 1 : 0) - (a.w.cut ? 1 : 0));
    this.body.replaceChildren(...[
      h('a', { class: 'solid wide', href: api.zip(view.id), download: '', autofocus: true }, 'Save everything', h('span', { text: `${plural(view.files.length, 'file')} in one zip` })),
      view.status === 'failed' ? h('p', { class: 'warn' }, mark('fail'), 'This version fails a check. Look at these files, but don’t make the part from them.') : null,
      ...order.map(([k, l]) => h('section', {}, h('h2', { text: k.replace('\uffff', '') }), h('ul', { class: 'files' }, sort(l).map(row)))),
      h('p', { class: 'dim-text last' }, 'To run this again from the command line or an AI agent, ', h('a', { class: 'link', href: api.jobFile(view.id), download: '', text: 'save the inputs' }), '.')].filter(Boolean));
    this.d.showModal(); this.body.scrollTop = 0;
  }
}

export const WORD = { queued: 'Waiting', running: 'Working', verified: 'Passes', failed: 'Fails a check', refused: 'Can’t be built', error: 'Didn’t finish', cancelled: 'Stopped', done: 'Finished' };
export const SHAPE = { verified: 'pass', failed: 'fail', refused: 'fail', error: 'fail' };

/** runs that came from one another count as versions of one part */
export function family(runs) {
  const by = new Map(runs.map((r) => [r.id, r])), root = (r) => { if (r.root) return r.root; let n = 0; while (r.parent && by.has(r.parent) && n++ < 200) r = by.get(r.parent); return r.id; };
  const out = new Map(); for (const r of runs) { const k = root(r); out.set(k, [...(out.get(k) || []), r]); }
  for (const l of out.values()) l.sort((a, b) => a.created - b.created || (a.id < b.id ? -1 : 1));
  return out;
}
export const familyOf = (runs, id) => [...family(runs).values()].find((l) => l.some((r) => r.id === id)) || [];

/** what sets one version apart: what changed, or for the first one, that it was first */
export function versionName(r, l) {
  if (r.label && r.parent) return r.label;
  if (r === l[0]) return 'As first asked';
  const up = l.find((x) => x.id === r.parent) || l[l.indexOf(r) - 1], N = (t) => String(t || '').match(/\d[\d,.]*\d|\d/g) || [], a = N(up?.request), b = N(r.request), words = String(r.request || '').split(/\d[\d,.]*\d|\d/);
  const k = a.length === b.length ? b.findIndex((x, i) => x !== a[i]) : -1;
  return k < 0 ? 'Changed' : `${nice((words[k] || '').replace(/^.*?,\s*/, '').replace(/\b(an?|and|that|the|with)\b/g, '').replace(/\s+/g, ' ').trim()) || 'Changed'} ${a[k]} → ${b[k]}${(/^\s?[a-zA-Z/°]+/.exec(words[k + 1] || '') || [''])[0]}`;
}

/** the list of versions, opened from the line that says which one this is */
export class Versions {
  constructor({ onOpen, onCompare }) { this.onOpen = onOpen; this.onCompare = onCompare; this.el = h('div', { class: 'vers', popover: 'auto', id: 'versions', role: 'dialog', 'aria-label': 'Versions of this part' }); document.body.append(this.el); }
  open(from, l, now) {
    this.el.replaceChildren(h('ol', {}, [...l].reverse().map((r) => h('li', { class: r.id === now ? 'now' : null },
      h('button', { type: 'button', class: 'vers-go', 'aria-current': r.id === now ? 'true' : null, onclick: () => { this.el.hidePopover(); this.onOpen(r.id); } }, mark(SHAPE[r.status] || 'dash'), h('span', { text: versionName(r, l) }), h('span', { class: 'vers-at', text: r.id === now ? 'on screen' : when(r.created).time })),
      r.id !== now && ['verified', 'failed', 'done'].includes(r.status) ? h('button', { type: 'button', class: 'link', onclick: () => { this.el.hidePopover(); this.onCompare(r.id); }, 'aria-label': `Compare with: ${versionName(r, l)}`, text: 'Compare' }) : h('span')))));
    this.el.showPopover({ source: from }); const r = from.getBoundingClientRect();
    Object.assign(this.el.style, { left: `${Math.max(12, Math.min(innerWidth - this.el.offsetWidth - 12, r.left))}px`, top: `${Math.min(innerHeight - this.el.offsetHeight - 12, r.bottom + 8)}px` });
  }
}

/** everything made so far: one picture for each part, its versions folded inside */
export class Wall {
  constructor({ onOpen }) {
    this.onOpen = onOpen; this.opened = new Set();
    this.q = h('input', { type: 'search', placeholder: 'Find a part', 'aria-label': 'Find a part', autocomplete: 'off', oninput: () => this.list() });
    this.count = h('p', { class: 'dim-text', role: 'status' }); this.ul = h('ul', { class: 'wall' });
    this.el = h('main', { class: 'parts', id: 'main' }, h('div', { class: 'parts-head' }, h('h1', { text: 'Earlier parts' }), h('search', {}, this.q)), this.count, this.ul);
    this.see = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) { this.see.unobserve(e.target); picture(e.target.dataset.run, (u) => { if (u) { const im = h('img', { src: u, alt: '' }); e.target.replaceChildren(im); } else e.target.classList.add('none'); }); } }, { rootMargin: '300px' });
  }
  open(runs) { this.q.value = ''; this.load(runs); this.q.focus({ preventScroll: true }); clearInterval(this.t); this.t = setInterval(() => { if (!this.el.isConnected) return clearInterval(this.t); api.runs().then((r) => this.load(r)).catch((e) => { this.count.textContent = e.message; }); }, 4000); }
  load(runs) { const sig = JSON.stringify(runs.map((r) => [r.id, r.status, r.label])); if (sig === this.sig && this.ul.childNodes.length) return; this.sig = sig; this.runs = runs; this.list(); }
  list() {
    const q = this.q.value.trim().toLowerCase(), all = [...family(this.runs || []).values()].map((l) => ({ l, top: l.at(-1) })).sort((a, b) => b.top.created - a.top.created);
    const hit = all.filter(({ l }) => !q || l.some((r) => q.split(/\s+/).every((w) => `${r.request || ''} ${r.title} ${r.label || ''} ${WORD[r.status]} ${r.origin === 'agent' ? 'ai agent' : ''}`.toLowerCase().includes(w))));
    this.count.textContent = !all.length ? 'Nothing yet. Parts you design are kept here, and so are ones an AI agent starts.' : q ? `${plural(hit.length, 'part')} found.` : '';
    this.ul.replaceChildren(...hit.map(({ l, top }) => this.card(l, top)));
  }
  card(l, top) {
    const show = ['verified', 'failed', 'done'].includes(top.status) ? top : [...l].reverse().find((r) => ['verified', 'failed', 'done'].includes(r.status)), w = when(top.created);
    const pic = h('span', { class: 'pic', data: { run: show?.id || '' } }, show ? null : h('span', { class: 'no-pic', text: top.status === 'refused' ? 'No such part exists' : WORD[top.status] })); if (show) this.see.observe(pic);
    const li = h('li', {}, h('button', { type: 'button', class: 'card', onclick: () => this.onOpen(top.id) }, pic, h('span', { class: 'card-say', text: regroup(top.request || top.title) }),
      h('span', { class: `card-state ${top.status}` }, mark(SHAPE[top.status] || 'dash'), WORD[top.status] || top.status, h('span', { text: `${w.day === 'Today' || w.day === 'Yesterday' ? `${w.day}, ${w.time}` : w.day}${top.origin === 'agent' ? ', by an AI agent' : ''}` }))));
    if (l.length > 1) { const d = h('details', { open: this.opened.has(l[0].id), ontoggle: () => (d.open ? this.opened.add(l[0].id) : this.opened.delete(l[0].id)) }, h('summary', { text: `${num(l.length)} versions` }), h('ol', {}, [...l].reverse().map((r) => h('li', {}, h('button', { type: 'button', onclick: () => this.onOpen(r.id) }, mark(SHAPE[r.status] || 'dash'), h('span', { text: versionName(r, l) })))))); li.append(d); }
    return li;
  }
}
