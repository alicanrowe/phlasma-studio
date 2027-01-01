// The files for a part, the versions of a part, and the wall of everything made so far.
import { api } from './api.js';
import { h, mark } from './dom.js';
import { bytes, count, low, plural, regroup, when } from './format.js';
import { picture } from './thumbs.js';

const cap = (x) => x.charAt(0).toUpperCase() + x.slice(1);
/** the kind of file first, because that is what a shop asks for: "DXF: the outline…" -> DXF, The outline… */
function kindOf(f) { const m = /^([A-Z0-9]{2,5}): (.*)$/s.exec(f.about || ''); const ext = m?.[1] || (/\.([a-z0-9]+)$/i.exec(f.path)?.[1] || '').toUpperCase().replace(/^STP$/, 'STEP'), name = f.label.replace(new RegExp(`^${ext} `), ''); return { ext, name: cap(name), use: cap(m ? m[2] : f.about || '') }; }
const isBuy = (f) => /(^|\/)buy\.(json|csv)$/.test(f.path), isDrawing = (f) => /\.svg$/i.test(f.path);

export class Files {
  constructor() {
    this.body = h('div', { class: 'dlg-body', onscroll: () => this.edge() }); this.top = h('h1', { id: 'files-t', text: 'Files for this part' });
    const d = this.d = h('dialog', { id: 'files', class: 'dlg', closedby: 'any', 'aria-labelledby': 'files-t' }, h('div', { class: 'dlg-head' }, this.top, h('form', { method: 'dialog' }, h('button', { class: 'quiet', text: 'Close' }))), this.body);
    if (!('closedBy' in HTMLDialogElement.prototype)) d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
    document.body.append(d);
  }
  edge() { this.body.classList.toggle('more', this.body.scrollHeight - this.body.clientHeight - this.body.scrollTop > 6); }
  open(view, saved = false) {
    const proof = view.files.filter((f) => f.group === 'proof'), buy = view.files.filter(isBuy), groups = new Map(); for (const f of view.files) if (!proof.includes(f) && !buy.includes(f)) groups.set(f.part, [...(groups.get(f.part) || []), f]); // the server has them in the order to show
    const row = (f) => { const k = kindOf(f); return h('li', {}, h('a', { href: `${api.file(view.id, f.path)}?download`, download: f.save_as || f.name }, h('span', { class: 'f-ext', text: k.ext }), h('span', { class: 'f-name', text: k.name }), h('span', { class: 'f-use', text: [k.use, f.lacks].filter(Boolean).join(' ') }), h('span', { class: 'f-size', text: bytes(f.size) }))); };
    const pic = h('span', { class: 'f-pic' }), made = [...groups].map(([k, l]) => h('section', { class: 'f-part' }, this.sheet(view, l.find(isDrawing)), h('div', {}, h('h2', { text: k }), h('ul', { class: 'files' }, l.map(row)))));
    const shop = h('section', { hidden: !buy.length }, h('h2', { text: 'Shopping list' }), h('ul', { class: 'buy' }), buy.length ? h('ul', { class: 'files' }, buy.filter((f) => /csv$/.test(f.path) || buy.length === 1).map(row)) : null);
    const todo = (Array.isArray(view.todo) ? view.todo : []).map(regroup), left = todo.length ? todo : (regroup(view.context_note).match(/[^.]+\.(?=\s|$)/g) || []).map((x) => x.trim());
    this.cloth = view.module === 'garment'; this.top.textContent = view.status === 'failed' ? 'Files from a version that fails' : 'Files for this part';
    this.body.replaceChildren(...[
      h('div', { class: 'f-top' }, pic, h('div', {}, view.status === 'failed' ? h('p', { class: 'warn' }, mark('fail'), 'It fails a check. Look at these files, but don’t make the part from them.') : h('p', { class: 'f-gist', text: this.gist(groups, buy) }), h('a', { class: 'solid', href: api.zip(view.id), download: '', autofocus: true, text: `Save all ${plural(view.files.length, 'file')}` }))),
      ...made, shop,
      left.length ? h('section', {}, h('h2', { text: todo.length ? 'What you still have to do' : 'Before you make it' }), h('ul', { class: 'todo' }, left.map((x) => h('li', { text: x })))) : null,
      proof.length ? h('section', {}, h('h2', { text: 'The checks' }), h('ul', { class: 'files' }, proof.map(row))) : null,
      h('p', { class: 'dim-text last' }, 'To run this again from the command line or an AI agent, ', h('a', { class: 'link', href: api.jobFile(view.id), download: '', text: 'save the inputs' }), '.')].filter(Boolean));
    this.d.showModal(); this.body.scrollTop = 0; this.edge();
    if (view.parts?.length) picture(view.id, (u) => { if (u && pic.isConnected) pic.replaceChildren(h('img', { src: u, alt: '' })); }, saved);
    const said = view.shopping || view.buy, list = Array.isArray(said) ? Promise.resolve(said) : buy.some((f) => /json$/.test(f.path)) ? fetch(api.file(view.id, buy.find((f) => /json$/.test(f.path)).path)).then((r) => r.json()) : Promise.resolve([]);
    list.then((l) => { if (!Array.isArray(l) || !l.length) return; shop.hidden = false; shop.querySelector('.buy').replaceChildren(...l.map((x) => h('li', {}, h('b', { text: `${x.qty ?? 1} ×` }), h('span', {}, regroup(x.name), x.spec || x.note ? h('small', { text: regroup([x.spec, x.note].filter(Boolean).join('. ')) }) : null)))); this.edge(); }).catch(() => {});
  }
  /** the drawing itself, small, so it's plain which part is which */
  sheet(view, f) { if (!f) return null; const u = api.file(view.id, f.path); return h('a', { class: 'f-sheet', href: u, target: '_blank', rel: 'noopener', 'aria-label': 'Open the drawing' }, h('img', { src: u, alt: '', loading: 'lazy', onerror: (e) => e.target.parentElement.remove() })); }
  /** what there is, said first: how many parts to make and in which kinds of file */
  gist(groups, buy) { const n = groups.size, ext = [...new Set([...groups.values()].flat().map((f) => kindOf(f).ext))]; if (!n) return 'The record of the checks.'; const made = [...groups.values()].filter((l) => l.some((f) => f.group === 'make')).length === n && n < 7, one = (x) => (x.length > 1 ? `${x.slice(0, -1).join(', ')} and ${x.at(-1)}` : x[0]); if (!made || this.cloth) return `${cap(one([...groups.keys()].map((k) => low(k))))}, as ${one(ext)}.`; return `${cap(count(n))} ${n === 1 ? 'part' : 'parts'} to make: ${one([...groups.keys()].map((k) => low(k)))}. ${n === 1 ? 'It comes' : 'They come'} as ${one(ext)}${buy.length ? ', with a shopping list for the rest' : ''}.`; }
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
/** what a version is: its number, where it came from when that isn't the one before, and what was changed */
export const versionName = (r) => regroup(r.label);
export function versionFrom(l, r) { const n = l.indexOf(r), p = r.from_version ? r.from_version - 1 : l.findIndex((x) => x.id === r.parent); return p >= 0 && p !== n - 1 ? `from version ${p + 1}` : ''; }

/** the list of versions, opened from the line that says which one this is */
export class Versions {
  constructor({ onOpen, onCompare }) { this.onOpen = onOpen; this.onCompare = onCompare; this.el = h('div', { class: 'vers', popover: 'auto', id: 'versions', role: 'dialog', 'aria-label': 'Versions of this part' }); document.body.append(this.el); }
  open(from, l, now) {
    this.el.replaceChildren(h('ol', {}, [...l].reverse().map((r) => h('li', { class: r.id === now ? 'now' : null },
      h('button', { type: 'button', class: 'vers-go', 'aria-current': r.id === now ? 'true' : null, onclick: () => { this.el.hidePopover(); this.onOpen(r.id); } }, mark(SHAPE[r.status] || 'dash'), h('span', {}, h('b', { text: `Version ${l.indexOf(r) + 1}` }), versionName(r) === 'First version' ? '' : ` ${versionName(r)}`, versionFrom(l, r) ? h('small', { text: versionFrom(l, r) }) : null), h('span', { class: 'vers-at', text: r.id === now ? 'on screen' : when(r.created).time })),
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
    this.see = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) { this.see.unobserve(e.target); picture(e.target.dataset.run, (u) => { if (u) { const im = h('img', { src: u, alt: '' }); e.target.replaceChildren(im); } else e.target.classList.add('none'); }, !!e.target.dataset.saved); } }, { rootMargin: '300px' });
  }
  open(runs) { this.q.value = ''; this.load(runs); this.q.focus({ preventScroll: true }); clearInterval(this.t); this.t = setInterval(() => { if (!this.el.isConnected) return clearInterval(this.t); api.runs().then((r) => this.load(r)).catch((e) => { this.count.textContent = e.message; }); }, 4000); }
  load(runs) { const sig = JSON.stringify(runs.map((r) => [r.id, r.status, r.label])); if (sig === this.sig && this.ul.childNodes.length) return; this.sig = sig; this.runs = runs; this.list(); }
  list() {
    const q = this.q.value.trim().toLowerCase(), all = [...family(this.runs || []).values()].map((l) => ({ l, top: l.at(-1) })).sort((a, b) => b.top.created - a.top.created);
    const hit = all.filter(({ l }) => !q || l.some((r) => q.split(/\s+/).every((w) => `${r.request || ''} ${r.title} ${r.label || ''} ${WORD[r.status]} ${r.origin === 'agent' ? 'ai agent' : ''}`.toLowerCase().includes(w))));
    this.count.textContent = !all.length ? 'Nothing yet. Parts you design are kept here, and so are ones an AI agent starts.' : q ? `${plural(hit.length, 'part')} found.` : '';
    const same = new Map(); for (const x of all) { const k = this.title(x.top).toLowerCase(); same.set(k, [...(same.get(k) || []), x]); }
    this.ul.replaceChildren(...hit.map(({ l, top }) => this.card(l, top, same.get(this.title(top).toLowerCase()).length > 1)));
  }
  title(top) { return regroup(top.request && !(top.parent && top.summary && !/^an? /i.test(top.request)) ? top.request : [top.title, top.summary].filter(Boolean).join(', ')); }
  /** what sets this one apart: its last change, or when it was made if the same thing was asked for more than once */
  apart(l, top, twin) { const n = l.length, w = when(top.created); return n > 1 ? `Version ${n}${versionFrom(l, top) ? `, ${versionFrom(l, top)}` : ''}: ${low(versionName(top))}` : twin ? `Asked for again ${w.day === 'Today' ? 'today' : w.day === 'Yesterday' ? 'yesterday' : `on ${w.day}`} at ${w.time}` : ''; }
  card(l, top, twin) {
    const show = ['verified', 'failed', 'done'].includes(top.status) ? top : [...l].reverse().find((r) => ['verified', 'failed', 'done'].includes(r.status)), w = when(top.created);
    const pic = h('span', { class: 'pic', data: { run: show?.id || '', saved: show?.thumb ? '1' : '' } }, show ? null : h('span', { class: 'no-pic', text: top.status === 'refused' ? 'Not built' : WORD[top.status] })); if (show) pic.style.setProperty('--ph', `url(/img/${top.verb}.webp)`); if (show) this.see.observe(pic);
    const li = h('li', {}, h('button', { type: 'button', class: 'card', onclick: () => this.onOpen(top.id) }, pic, h('span', { class: 'card-say', text: this.title(top) }), this.apart(l, top, twin) ? h('span', { class: 'card-apart', text: this.apart(l, top, twin) }) : null,
      h('span', { class: `card-state ${top.status}` }, mark(SHAPE[top.status] || 'dash'), WORD[top.status] || top.status, h('span', { text: `${w.day === 'Today' || w.day === 'Yesterday' ? `${w.day}, ${w.time}` : w.day}${top.origin === 'agent' ? ', by an AI agent' : ''}` }))));
    if (l.length > 1) { const d = h('details', { open: this.opened.has(l[0].id), ontoggle: () => (d.open ? this.opened.add(l[0].id) : this.opened.delete(l[0].id)) }, h('summary', { text: `All ${count(l.length)} versions` }), h('ol', {}, [...l].reverse().map((r) => h('li', {}, h('button', { type: 'button', onclick: () => this.onOpen(r.id) }, mark(SHAPE[r.status] || 'dash'), h('span', {}, h('b', { text: `${l.indexOf(r) + 1}` }), ` ${versionName(r)}${versionFrom(l, r) ? `, ${versionFrom(l, r)}` : ''}`)))))); li.append(d); }
    return li;
  }
}
