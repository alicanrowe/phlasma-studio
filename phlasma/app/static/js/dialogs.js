// The files for a part, the versions of a part, and the wall of everything made so far.
import { api } from './api.js';
import { h, mark } from './dom.js';
import { bytes, count, low, plural, regroup, when, withUnit } from './format.js';
import { sketch } from './sketch.js';
import { picture } from './thumbs.js';

const cap = (x) => x.charAt(0).toUpperCase() + x.slice(1);
/** the kind of file first, because that is what a shop asks for: "DXF: the outline…" -> DXF, The outline… */
function kindOf(f) { const m = /^([A-Z0-9]{2,5}): (.*)$/s.exec(f.about || ''); const ext = m?.[1] || (/\.([a-z0-9]+)$/i.exec(f.path)?.[1] || '').toUpperCase().replace(/^STP$/, 'STEP'), name = f.label.replace(new RegExp(`^${ext} `), ''); return { ext, name: cap(name), use: cap(m ? m[2] : f.about || '') }; }
const isBuy = (f) => /(^|\/)buy\.(json|csv)$/.test(f.path);

/** one drawing or cutting file, as large as the window, with Save on it. list: [{f, src, url}], every one of this part that can be looked at */
class Sheet {
  constructor() {
    const go = (n) => () => this.show(this.n + n), key = (e) => { const n = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (n && !this.big && this.list.length > 1) { e.preventDefault(); this.show(this.n + n); } };
    this.h1 = h('h1', { id: 'sheet-t' }); this.sub = h('p', { class: 'f-say' }); this.save = h('a', { class: 'solid', text: 'Save' }); this.img = h('img', { alt: '', draggable: 'false' }); this.no = h('p', { class: 'sheet-no', hidden: true, text: 'This one can’t be shown here. Save it and open it in its own program.' });
    this.turn = h('div', { class: 'sheet-turn' }, h('button', { type: 'button', class: 'line', onclick: go(-1), text: 'Previous' }), this.at = h('span', { role: 'status' }), h('button', { type: 'button', class: 'line', onclick: go(1), text: 'Next' }));
    this.paper = h('button', { type: 'button', class: 'sheet-paper', onclick: (e) => this.zoom(!this.big, e) }, this.img);
    this.d = h('dialog', { id: 'sheet', class: 'dlg sheet', 'aria-labelledby': 'sheet-t', onkeydown: key }, h('div', { class: 'dlg-head' }, h('div', {}, this.h1, this.sub), h('div', { class: 'sheet-acts' }, this.turn, this.save, h('form', { method: 'dialog' }, h('button', { class: 'quiet', text: 'Back to the files' })))), this.paper, this.no);
    this.img.addEventListener('error', () => { this.paper.hidden = true; this.no.hidden = false; }); document.body.append(this.d);
  }
  zoom(on, e) { const b = this.paper, r = this.img.getBoundingClientRect(), u = e?.clientX ? (e.clientX - r.left) / r.width : 0.5, v = e?.clientY ? (e.clientY - r.top) / r.height : 0.5; this.big = on; b.classList.toggle('big', on); b.setAttribute('aria-label', on ? 'Show the whole sheet' : 'Look closer'); if (on) { b.scrollLeft = u * b.scrollWidth - b.clientWidth / 2; b.scrollTop = v * b.scrollHeight - b.clientHeight / 2; } }
  show(n) {
    const l = this.list, { f, src, url } = l[this.n = (n + l.length) % l.length], k = kindOf(f); this.h1.textContent = f.part && !['Proof', 'Check data', 'To buy'].includes(f.part) ? f.part : k.name; this.sub.textContent = `${k.ext} ${low(k.name)}, ${bytes(f.size)}. ${/pattern/i.test(k.name) && k.ext === 'PDF' ? 'The pieces as they lie in the file, before it is split over its sheets.' : k.use}${f.says ? ` ${f.says}` : ''}`;
    Object.assign(this.save, { href: url, download: f.save_as || f.name }); this.save.textContent = `Save the ${k.ext}`; this.paper.hidden = false; this.no.hidden = true; this.img.src = src; this.img.alt = `${this.h1.textContent}, ${k.name}`; this.turn.hidden = l.length < 2; this.at.textContent = `${this.n + 1} of ${l.length}`; this.zoom(false);
  }
  open(list, f) { this.list = list; this.show(list.findIndex((x) => x.f === f)); this.d.showModal(); this.save.focus(); }
}

let sheet;
/** the files of one run as a person meets them: each opens large when it can be looked at, and is saved at once when it can't. list: all of them, because a cutting file's picture may be another one. white: cutting files are drawn by the server, as on paper, whatever else lies beside them */
export function shelf(id, list, white = false) {
  const url = (f) => `${api.file(id, f.path)}?download`, have = new Set(list.map((f) => f.path)),
    /** the picture of a file: a drawing's or a pattern's own SVG, or a cutting file drawn by the server */
    src = (f) => { const cut = white && f.path.replace(/\.svg$/, '.dxf'); if (cut && /\.dxf$/.test(cut) && have.has(cut)) return `${api.file(id, cut)}?sheet`; const twin = f.path.replace(/\.(pdf|dxf)$/, '.svg').replace(/pattern-(large|letter|a4)\.svg$/, 'pattern.svg'); return /\.svg$/.test(f.path) || (twin !== f.path && have.has(twin)) ? api.file(id, twin) : /\.dxf$/.test(f.path) ? `${api.file(id, f.path)}?sheet` : ''; }, look = (f) => { const l = list.filter((x) => x.group === f.group && src(x)).map((x) => ({ f: x, src: src(x), url: url(x) })); (sheet ||= new Sheet()).open(l, f); },
    link = (f, kids, c) => (src(f) ? h('button', { type: 'button', class: c, onclick: () => look(f) }, kids) : h('a', { class: c, href: url(f), download: f.save_as || f.name }, kids));
  /** one file on a line of its own: what it is, then how big */
  const row = (f) => { const k = kindOf(f); return h('li', {}, link(f, [h('span', { class: 'f-ext', text: k.ext }), h('span', { class: 'f-name', text: k.name }), h('span', { class: 'f-use', text: [k.use, f.lacks].filter(Boolean).join(' ') }), h('span', { class: 'f-size', text: bytes(f.size) })])); };
  return { link, row };
}

/** a window over the page: a heading, Close, and a body that fades where there is more to see */
export class Pane {
  constructor(id, title) {
    this.body = h('div', { class: 'dlg-body', onscroll: () => this.edge() }); this.top = h('h1', { id: `${id}-t`, text: title });
    const d = this.d = h('dialog', { id, class: 'dlg', closedby: 'any', 'aria-labelledby': `${id}-t` }, h('div', { class: 'dlg-head' }, this.top, h('form', { method: 'dialog' }, h('button', { class: 'quiet', text: 'Close' }))), this.body);
    if (!('closedBy' in HTMLDialogElement.prototype)) d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
    document.body.append(d);
  }
  edge() { this.body.classList.toggle('more', this.body.scrollHeight - this.body.clientHeight - this.body.scrollTop > 6); }
}

export class Files extends Pane {
  /** how(view): the window that says how to make this part, when there is one: the steps stand there and not here as well */
  constructor(how = () => null) { super('files', 'Files for this part'); this.how = how; }
  open(view, saved = false, extra = 0) {
    const G = (k) => view.files.filter((f) => f.group === k), buy = G('buy').concat(view.files.filter((f) => isBuy(f) && f.group !== 'buy')), take = (k) => G(k).filter((f) => !isBuy(f)), bad = view.status === 'failed', cloth = view.module === 'garment';
    const { link, row } = shelf(view.id, view.files);
    /** one part on a line, with its files side by side */
    const byPart = (list) => { const m = new Map(); for (const f of list) m.set(f.part, [...(m.get(f.part) || []), f]); return h('ul', { class: 'f-rows' }, [...m].map(([p, l]) => h('li', {}, h('span', { class: 'f-name', text: p }), h('span', { class: 'f-kinds' }, l.map((f) => { const k = kindOf(f), two = l.filter((x) => kindOf(x).ext === k.ext).length > 1; return link(f, [two ? `${k.name} ${k.ext}` : k.ext, h('span', { class: 'sr', text: two ? `, ${p}` : `, ${p}, ${k.name}` })], 'f-kind'); }))))); };
    const sec = (title, say, body) => h('section', {}, h('h2', { text: title }), say ? h('p', { class: 'f-say', text: say }) : null, body), cut = take('cut'), send = take('send'), print = take('print'), more = take('more'), proof = take('proof'), made = [];
    if (cut.length) made.push(sec(['saw', 'mill'].includes(view.way) ? 'Full-size pattern' : 'Cut it', cloth ? 'Every piece at full size, for a laser or knife cutter.' : [cut[0].about?.includes('board') ? 'The outline at full size, as a pattern to saw along.' : cut[0].about?.includes('bend lines') ? 'The flat sheet before bending, for a laser or waterjet. The bend lines are on a layer of their own: don’t cut them.' : (view.way === 'mill' ? 'The outline at full size, to stick on the plate and saw along, or for a waterjet.' : 'The outline at full size, for a laser, waterjet or router.'), ...new Set(cut.map((f) => f.lacks).filter(Boolean))].join(' '), byPart(cut)));
    if (print.length) made.push(sec('Print it', '', h('ul', { class: 'files' }, print.map(row))));
    if (send.length) made.push(sec('Send it to a shop', [send.some((f) => kindOf(f).ext === 'STEP') && 'STEP is the 3D solid a machine works from.', send.some((f) => kindOf(f).ext === 'PDF') && 'PDF is the drawing with its sizes.', send.some((f) => /tooth outline/i.test(f.label)) && 'DXF is the tooth outline, for reference: have the teeth hobbed or wire cut.'].filter(Boolean).join(' '), byPart(send)));
    const shop = h('section', { hidden: !buy.length }, h('div', { class: 'f-head' }, h('h2', { text: 'Buy' }), ...buy.filter((f) => /csv$/.test(f.path)).slice(0, 1).map((f) => link(f, ['Save the list', h('span', { class: 'sr', text: ' as a spreadsheet' })], 'link'))), h('ul', { class: 'buy' }));
    const todo = (Array.isArray(view.todo) ? view.todo : []).map(regroup), left = todo.length ? todo : (regroup(view.context_note).match(/[^.]+\.(?=\s|$)/g) || []).map((x) => x.trim());
    const make = this.how(view);
    this.top.textContent = bad ? 'Files from a version that fails' : cloth ? 'Files for this garment' : 'Files for this part'; const pic = h('span', { class: 'f-pic' });
    this.body.replaceChildren(...[
      h('div', { class: 'f-top' }, pic, h('div', {}, bad ? h('p', { class: 'warn' }, mark('fail'), 'It fails a check, so don’t make it from these.') : null, h('a', { class: bad ? 'line' : 'solid', href: api.zip(view.id), download: '', autofocus: true, text: bad ? 'Save them to look at' : 'Save them all' }), h('p', { class: 'f-say', text: `${plural((view.packed || view.files.length) + extra, 'file')} in one folder${bad ? '. There is no cutting file in it, and nothing for a shop.' : extra || view.howto?.files?.length ? ', with the ones from “How to make it”.' : ', sorted as below.'}` }))),
      ...made, shop,
      left.length && !bad && make ? h('section', {}, h('div', { class: 'f-head' }, h('h2', { text: 'How to make it' }), h('button', { type: 'button', class: 'link', 'aria-haspopup': 'dialog', onclick: () => { this.d.close(); make.open(); }, text: cloth ? 'Show the sewing order' : 'Show the steps' })), h('p', { class: 'f-say', text: cloth ? 'Which seam comes first, and what to do with each edge.' : regroup(make.a.headline || '') })) : left.length && !bad ? sec(todo.length ? 'What to do' : 'Before you make it', '', h(todo.length ? 'ol' : 'ul', { class: 'todo' }, left.map((x) => h('li', { text: x })))) : null,
      proof.length ? sec(bad ? 'What fails, and why' : 'Keep with it', '', h('ul', { class: 'files' }, proof.map(row))) : null,
      more.length ? h('details', { class: 'working f-more' }, h('summary', { text: 'More formats' }), h('p', { class: 'f-say', text: 'The same things again, for other programs.' }), byPart(more), h('p', { class: 'f-say' }, 'To run this again from the command line or an AI agent, ', h('a', { class: 'link', href: api.jobFile(view.id), download: '', text: 'save the inputs' }), '.')) : null].filter(Boolean));
    this.body.querySelector('.f-more')?.addEventListener('toggle', () => this.edge());
    this.d.showModal(); this.body.scrollTop = 0; this.edge();
    if (view.parts?.length) picture(view.id, (u) => { if (u && pic.isConnected) pic.replaceChildren(h('img', { src: u, alt: '' })); }, saved);
    const said = view.shopping || view.buy, list = Array.isArray(said) ? Promise.resolve(said) : buy.some((f) => /json$/.test(f.path)) ? fetch(api.file(view.id, buy.find((f) => /json$/.test(f.path)).path)).then((r) => r.json()) : Promise.resolve([]);
    list.then((l) => { if (!Array.isArray(l) || !l.length) return; shop.hidden = false; shop.querySelector('.buy').replaceChildren(...l.map((x) => h('li', {}, h('b', { text: `${x.qty ?? 1} ×` }), h('span', {}, regroup(x.name), x.spec || x.note ? h('small', { text: regroup([x.spec, x.note].filter(Boolean).join('. ')) }) : null)))); this.edge(); }).catch(() => {});
  }
}

export const WORD = { queued: 'Waiting', running: 'Working', verified: 'Passes', failed: 'Fails a check', refused: 'Can’t be built', error: 'Didn’t finish', cancelled: 'Stopped', done: 'Finished' };
export const SHAPE = { verified: 'pass', failed: 'fail', refused: 'fail', error: 'fail' };

/** runs that came from one another count as versions of one part, and so does the same request made again */
export function family(runs) {
  const out = new Map(), first = new Map(), lead = new Map(), same = (r) => (r.request && r.origin !== 'agent' ? `${r.verb} ${r.request.toLowerCase().replace(/[^a-z0-9.,]+/g, ' ').trim()}` : r.root);
  for (const r of [...runs].sort((a, b) => a.created - b.created || (a.id < b.id ? -1 : 1))) if (r.id === r.root || !lead.has(r.root)) { const k = same(r); if (!first.has(k)) first.set(k, r.root); if (!lead.has(r.root)) lead.set(r.root, first.get(k)); }
  for (const r of runs) { const k = lead.get(r.root); out.set(k, [...(out.get(k) || []), k !== r.root && r.label === 'First version' ? { ...r, label: r.again || 'The same request, worked out again' } : r]); }
  for (const l of out.values()) l.sort((a, b) => a.created - b.created || (a.id < b.id ? -1 : 1));
  return out;
}
export const familyOf = (runs, id) => [...family(runs).values()].find((l) => l.some((r) => r.id === id)) || [];
/** what a version is: its number, where it came from when that isn't the one before, and what was changed */
export const versionName = (r) => (r.label === 'First version' && r.fixed ? cap(regroup(r.fixed)) : regroup(r.label));
export function versionFrom(l, r) { const n = l.indexOf(r), q = l.findIndex((x) => x.id === r.parent), p = q >= 0 ? q : (r.from_version || 0) - 1; return p >= 0 && p !== n - 1 ? `from version ${p + 1}` : ''; }

const at = (r) => { const w = when(r.created); return w.day === 'Today' ? w.time : `${w.day === 'Yesterday' ? 'yesterday' : w.day} at ${w.time}`; };
/** the list of versions, opened from the line that says which one this is */
export class Versions {
  constructor({ onOpen, onCompare }) { this.onOpen = onOpen; this.onCompare = onCompare; this.el = h('div', { class: 'vers', popover: 'auto', id: 'versions', role: 'dialog', 'aria-label': 'Versions of this part' }); document.body.append(this.el); }
  open(from, l, now) {
    this.el.replaceChildren(h('ol', {}, [...l].reverse().map((r) => h('li', { class: r.id === now ? 'now' : null },
      h('button', { type: 'button', class: 'vers-go', 'aria-current': r.id === now ? 'true' : null, onclick: () => { this.el.hidePopover(); this.onOpen(r.id); } }, mark(SHAPE[r.status] || 'dash'), h('span', {}, h('b', { text: `Version ${l.indexOf(r) + 1}` }), versionName(r) === 'First version' ? '' : ` ${versionName(r)}`, h('small', { text: [r.status === 'cancelled' ? 'stopped' : '', versionFrom(l, r), r.weight ? withUnit(r.weight.value, r.weight.unit) : '', at(r), r.id === now ? 'on screen' : ''].filter(Boolean).join(', ') }))),
      r.id !== now && ['verified', 'failed', 'done'].includes(r.status) ? h('button', { type: 'button', class: 'link', onclick: () => { this.el.hidePopover(); this.onCompare(r.id); }, 'aria-label': `Compare with: ${versionName(r)}`, text: 'Compare' }) : h('span')))));
    this.el.showPopover({ source: from }); const r = from.getBoundingClientRect();
    Object.assign(this.el.style, { left: `${Math.max(12, Math.min(innerWidth - this.el.offsetWidth - 12, r.left))}px`, top: `${Math.min(innerHeight - this.el.offsetHeight - 12, r.bottom + 8)}px` });
  }
}

/** runs that ended with nothing to look at */
const CUT = ['cancelled', 'error'];
/** how a run came out. A part that was given no load passes only what could be checked */
export const stateOf = (r) => (r.status === 'verified' && r.unchecked ? `Passes, ${r.unchecked} not checked` : WORD[r.status] || r.status);
const drawn = new Map(); // id -> the sizes that were asked for, read once
/** what stands where a part has no photograph: its own request in a few lines. Never the picture of another part, not even for a moment */
export async function lines(el, r) {
  if (!drawn.has(r.id)) drawn.set(r.id, api.view(r.id).then((v) => v.inputs || [], () => { drawn.delete(r.id); return []; }));
  const o = sketch(r.verb, await drawn.get(r.id)); if (o && !el.querySelector('img')) el.replaceChildren(o);
}

/** everything made so far: one picture for each part, its versions folded inside */
export class Wall {
  constructor({ onOpen }) {
    this.onOpen = onOpen; this.opened = new Set();
    this.q = h('input', { type: 'search', placeholder: 'Find a part', 'aria-label': 'Find a part', autocomplete: 'off', oninput: () => this.list() });
    this.count = h('p', { class: 'dim-text', role: 'status' }); this.ul = h('ul', { class: 'wall' }); this.cut = h('section', { class: 'wall-cut', hidden: true });
    this.el = h('main', { class: 'parts', id: 'main' }, h('div', { class: 'parts-head' }, h('h1', { text: 'Earlier parts' }), h('search', {}, this.q)), this.count, this.ul, this.cut);
    this.see = new IntersectionObserver((es) => { for (const e of es) if (e.isIntersecting) { this.see.unobserve(e.target); this.show(e.target, e.target.run); } }, { rootMargin: '300px' });
  }
  /** the photograph when there is one or one can be taken, and nothing until it is there: lines would pass for the part. The sketch only when there is no photograph to take */
  show(el, { show, top }) { if (!show) { lines(el, top); return; } picture(show.id, (u) => { if (u) el.replaceChildren(h('img', { src: u, alt: '' })); else lines(el, show); }, !!show.thumb); }
  open(runs) { this.q.value = ''; this.load(runs); this.q.focus({ preventScroll: true }); clearInterval(this.t); this.t = setInterval(() => { if (!this.el.isConnected) return clearInterval(this.t); api.runs().then((r) => this.load(r)).catch((e) => { this.count.textContent = e.message; }); }, 4000); }
  load(runs) { const sig = JSON.stringify(runs.map((r) => [r.id, r.status, r.label, r.unchecked, r.thumb])); if (sig === this.sig && this.ul.childNodes.length) return; this.sig = sig; this.runs = runs; this.list(); }
  list() {
    const q = this.q.value.trim().toLowerCase(), all = [...family(this.runs || []).values()].map((l) => ({ l, top: [...l].reverse().find((r) => !CUT.includes(r.status)) || l.at(-1) })).sort((a, b) => b.top.created - a.top.created);
    const hit = all.filter(({ l }) => !q || l.some((r) => q.split(/\s+/).every((w) => `${r.request || ''} ${r.title} ${r.label || ''} ${stateOf(r)} ${r.origin === 'agent' ? 'ai agent' : ''}`.toLowerCase().includes(w))));
    this.count.textContent = !all.length ? 'Nothing yet. Parts you design are kept here, and so are ones an AI agent starts.' : q ? `${plural(hit.length, 'part')} found.` : '';
    const same = new Map(), cut = hit.filter((x) => CUT.includes(x.top.status)); for (const x of all) { const k = this.title(x.top).toLowerCase(); same.set(k, [...(same.get(k) || []), x]); }
    this.ul.replaceChildren(...hit.filter((x) => !cut.includes(x)).map(({ l, top }) => this.card(l, top, same.get(this.title(top).toLowerCase()).length > 1)));
    this.cut.hidden = !cut.length; this.cut.replaceChildren(h('h2', { text: 'Stopped before they finished' }), h('ul', {}, cut.map(({ top }) => h('li', {}, h('button', { type: 'button', onclick: () => this.onOpen(top.id) }, h('span', { text: this.title(top) }), h('small', { text: `${WORD[top.status]}, ${at(top)}` }))))));
  }
  title(top) { return cap(regroup(top.request && !(top.parent && top.summary && !/^an? /i.test(top.request)) ? top.request : [top.title, top.summary].filter(Boolean).join(', '))); }
  /** what sets this one apart: its last change, or when it was made if the same thing was asked for more than once */
  apart(l, top, twin) { const n = l.length, w = when(top.created), own = top.fixed ? cap(top.fixed) : ''; if (n === 1 && own) return own; return n > 1 ? `Version ${n}: ${low(versionName(top))}` : twin ? `Asked for again ${w.day === 'Today' ? 'today' : w.day === 'Yesterday' ? 'yesterday' : `on ${w.day}`} at ${w.time}` : ''; }
  card(l, top, twin) {
    const show = ['verified', 'failed', 'done'].includes(top.status) ? top : [...l].reverse().find((r) => ['verified', 'failed', 'done'].includes(r.status)), w = when(top.created);
    const pic = h('span', { class: 'pic' }); pic.run = { show, top }; if (show?.thumb) this.show(pic, pic.run); else this.see.observe(pic);
    const li = h('li', {}, h('button', { type: 'button', class: 'card', onclick: () => this.onOpen(top.id) }, pic, h('span', { class: 'card-say', text: this.title(top) }), this.apart(l, top, twin) ? h('span', { class: 'card-apart', text: this.apart(l, top, twin) }) : null,
      h('span', { class: `card-state ${top.status}` }, mark(SHAPE[top.status] || 'dash'), stateOf(top), h('span', { text: `${w.day === 'Today' || w.day === 'Yesterday' ? `${w.day}, ${w.time}` : w.day}${top.origin === 'agent' ? ', by an AI agent' : ''}` }))));
    if (l.length > 1) { const d = h('details', { open: this.opened.has(l[0].id), ontoggle: () => (d.open ? this.opened.add(l[0].id) : this.opened.delete(l[0].id)) }, h('summary', { text: l.length === 2 ? 'Both versions' : `All ${count(l.length)} versions` }), h('ol', {}, [...l].reverse().map((r) => h('li', {}, h('button', { type: 'button', onclick: () => this.onOpen(r.id) }, mark(SHAPE[r.status] || 'dash'), h('span', {}, h('b', { text: `${l.indexOf(r) + 1}` }), ` ${versionName(r)}${versionFrom(l, r) ? `, ${versionFrom(l, r)}` : ''}`)))))); li.append(d); }
    return li;
  }
}
