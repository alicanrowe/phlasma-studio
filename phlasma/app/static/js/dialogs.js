// The files for a part, the versions of a part, and the wall of everything made so far.
import { api } from './api.js';
import { h, mark } from './dom.js';
import { bytes, num, plural, regroup, when } from './format.js';
import { picture } from './thumbs.js';

export class Files {
  constructor() {
    this.body = h('div', { class: 'dlg-body' });
    const d = this.d = h('dialog', { id: 'files', class: 'dlg', closedby: 'any', 'aria-labelledby': 'files-t' }, h('div', { class: 'dlg-head' }, h('h1', { id: 'files-t', text: 'Files for this part' }), h('form', { method: 'dialog' }, h('button', { class: 'quiet', text: 'Close' }))), this.body);
    if (!('closedBy' in HTMLDialogElement.prototype)) d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
    document.body.append(d);
  }
  open(view) {
    const groups = new Map(), last = (f) => f.group === 'proof'; for (const f of [...view.files.filter((f) => !last(f)), ...view.files.filter(last)]) groups.set(f.part, [...(groups.get(f.part) || []), f]); // the server has them in the order to show
    const row = (f) => h('li', {}, h('a', { href: `${api.file(view.id, f.path)}?download`, download: f.save_as || f.name }, h('span', { class: 'f-name', text: f.label }), h('span', { class: 'f-use', text: f.about }), h('span', { class: 'f-size', text: bytes(f.size) })));
    this.body.replaceChildren(...[
      h('a', { class: 'solid wide', href: api.zip(view.id), download: '', autofocus: true }, 'Save everything', h('span', { text: `${plural(view.files.length, 'file')} in one zip` })),
      view.status === 'failed' ? h('p', { class: 'warn' }, mark('fail'), 'This version fails a check. Look at these files, but don’t make the part from them.') : null,
      ...[...groups].map(([k, l]) => h('section', {}, h('h2', { text: k }), h('ul', { class: 'files' }, l.map(row)))),
      h('p', { class: 'dim-text last' }, 'To run this again from the command line or an AI agent, ', h('a', { class: 'link', href: api.jobFile(view.id), download: '', text: 'save the inputs' }), '.')].filter(Boolean));
    this.d.showModal(); this.body.scrollTop = 0;
  }
}

export const WORD = { queued: 'Waiting', running: 'Working', verified: 'Passes', failed: 'Fails a check', refused: 'Can’t be built', error: 'Didn’t finish', cancelled: 'Stopped', done: 'Finished' };
export const SHAPE = { verified: 'pass', failed: 'fail', refused: 'fail', error: 'fail' };

/** runs that came from one another count as versions of one part */
export function family(runs) {
  const out = new Map(); for (const r of runs) out.set(r.root, [...(out.get(r.root) || []), r]);
  for (const l of out.values()) l.sort((a, b) => a.created - b.created || (a.id < b.id ? -1 : 1));
  return out;
}
export const familyOf = (runs, id) => [...family(runs).values()].find((l) => l.some((r) => r.id === id)) || [];
export const versionName = (r) => regroup(r.label);

/** the list of versions, opened from the line that says which one this is */
export class Versions {
  constructor({ onOpen, onCompare }) { this.onOpen = onOpen; this.onCompare = onCompare; this.el = h('div', { class: 'vers', popover: 'auto', id: 'versions', role: 'dialog', 'aria-label': 'Versions of this part' }); document.body.append(this.el); }
  open(from, l, now) {
    this.el.replaceChildren(h('ol', {}, [...l].reverse().map((r) => h('li', { class: r.id === now ? 'now' : null },
      h('button', { type: 'button', class: 'vers-go', 'aria-current': r.id === now ? 'true' : null, onclick: () => { this.el.hidePopover(); this.onOpen(r.id); } }, mark(SHAPE[r.status] || 'dash'), h('span', { text: versionName(r) }), h('span', { class: 'vers-at', text: r.id === now ? 'on screen' : when(r.created).time })),
      r.id !== now && ['verified', 'failed', 'done'].includes(r.status) ? h('button', { type: 'button', class: 'link', onclick: () => { this.el.hidePopover(); this.onCompare(r.id); }, 'aria-label': `Compare with: ${versionName(r)}`, text: 'Compare' }) : h('span')))));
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
    const li = h('li', {}, h('button', { type: 'button', class: 'card', onclick: () => this.onOpen(top.id) }, pic, h('span', { class: 'card-say', text: regroup(top.request && !(top.parent && top.summary && !/^an? /i.test(top.request)) ? top.request : [top.title, top.summary].filter(Boolean).join(', ')) }),
      h('span', { class: `card-state ${top.status}` }, mark(SHAPE[top.status] || 'dash'), WORD[top.status] || top.status, h('span', { text: `${w.day === 'Today' || w.day === 'Yesterday' ? `${w.day}, ${w.time}` : w.day}${top.origin === 'agent' ? ', by an AI agent' : ''}` }))));
    if (l.length > 1) { const d = h('details', { open: this.opened.has(l[0].id), ontoggle: () => (d.open ? this.opened.add(l[0].id) : this.opened.delete(l[0].id)) }, h('summary', { text: `${num(l.length)} versions` }), h('ol', {}, [...l].reverse().map((r) => h('li', {}, h('button', { type: 'button', onclick: () => this.onOpen(r.id) }, mark(SHAPE[r.status] || 'dash'), h('span', { text: versionName(r) })))))); li.append(d); }
    return li;
  }
}
