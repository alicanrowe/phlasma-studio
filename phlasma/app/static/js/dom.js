// Small DOM helpers shared by every piece of the page.
/** an apostrophe as it is printed, in whatever words are put on the page */
const curl = (t) => (typeof t === 'string' ? t.replace(/([a-z])'(?=[a-z]|[\s,.;:?!)]|$)/gi, '$1\u2019') : t);
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = curl(v);
    else if (k === 'data') Object.assign(el.dataset, v);
    else if (k === 'style') for (const [p, x] of Object.entries(v)) el.style.setProperty(p, x);
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(3).filter((x) => x != null && x !== false).map(curl));
  if (tag === 'details' && !props?.ontoggle) { const k = el.querySelector('summary')?.textContent; if (k in folds) el.open = folds[k]; } // what a person opened stays open when the words round it are written again
  return el;
}
const folds = {};
export const fold = () => { for (const k of Object.keys(folds)) delete folds[k]; };
addEventListener('click', (e) => { const sm = e.target.closest?.('summary'), d = sm?.parentElement; if (d?.tagName === 'DETAILS') folds[sm.textContent] = !d.open; }, true);

const NS = 'http://www.w3.org/2000/svg';
export function s(tag, props, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
  }
  el.append(...kids.flat(3).filter((x) => x != null && x !== false).map(curl));
  return el;
}

const both = (a, c) => Math.max(0, Math.min(a[2], c[2]) - Math.max(a[0], c[0])) * Math.max(0, Math.min(a[3], c[3]) - Math.max(a[1], c[1]));
export const rectOf = (el, g = 0) => { const r = el.getBoundingClientRect(); return [r.left - g, r.top - g, r.right + g, r.bottom + g]; };
/** how much of anything that must stay readable a box at [x, y] would hide */
export const hides = (box, at, solid) => { const q = [at[0], at[1], at[0] + box.offsetWidth, at[1] + box.offsetHeight]; return solid.reduce((n, o) => n + both(q, o), 0); };
/** where a small window stands: inside `walls`, over nothing in `solid` (words and sizes), over as little of `soft` (the part) as can be, and near what it belongs to */
export function perch(box, near, { walls, solid = [], soft = [], pull = 1 }) {
  const w = box.offsetWidth, t = box.offsetHeight, [x0, y0, x1, y1] = walls, X = Math.max(x0, x1 - w), Y = Math.max(y0, y1 - t); let best = [x0, y0], least = Infinity;
  for (let y = y0; ; y = Math.min(Y, y + 12)) {
    for (let x = x0; ; x = Math.min(X, x + 12)) {
      const q = [x, y, x + w, y + t], far = Math.hypot(Math.max(near[0] - q[2], q[0] - near[2], 0), Math.max(near[1] - q[3], q[1] - near[3], 0)), n = far * pull + hides(box, [x, y], solid) * 2 + soft.reduce((a, o) => a + both(q, o), 0) / 90;
      if (n < least) { least = n; best = [x, y]; } if (x >= X) break;
    }
    if (y >= Y) break;
  }
  return best;
}

export const calm = matchMedia('(prefers-reduced-motion: reduce)');

let sayTimer;
export function say(text) {
  clearTimeout(sayTimer);
  const el = document.getElementById('say');
  el.textContent = '';
  sayTimer = setTimeout(() => { el.textContent = text; sayTimer = setTimeout(() => { el.textContent = ''; }, 6000); }, 60); // read out once, then gone, so it never describes an earlier part
}

/** pass, fail and open differ by shape as well as colour */
export function mark(status) {
  const d = { pass: 'M2.5 7.5l3 3 6-7', fail: 'M3 3l8 8M11 3l-8 8', open: 'M7 2.6a4.4 4.4 0 100 8.8 4.4 4.4 0 000-8.8', dash: 'M3 7h8' }[status] || 'M3 7h8';
  return s('svg', { class: `mark mark-${status}`, viewBox: '0 0 14 14', width: 14, height: 14, 'aria-hidden': 'true' }, s('path', { d }));
}

/** what a word means, shown when the pointer rests on anything with data-hint */
export function hints() {
  const tip = h('div', { class: 'tip', popover: 'manual', 'aria-hidden': 'true' }); document.body.append(tip); let on = null, t, quiet = null; // quiet: where a key was last pressed with the pointer resting on it: nothing opens there until the pointer has left
  const hide = () => { clearTimeout(t); on = null; if (tip.matches(':popover-open')) tip.hidePopover(); };
  addEventListener('pointerover', (e) => {
    const el = e.pointerType !== 'touch' && e.target.closest?.('[data-hint]'); if (el !== quiet) quiet = null; if (el === on || (el && el === quiet)) return; hide(); if (!el?.dataset.hint) return; on = el;
    const said = el.dataset.hint; t = setTimeout(() => { if (!el.isConnected || el.dataset.hint !== said || e.buttons || document.querySelector('.peek:popover-open') || document.activeElement?.closest('[data-hint]') === el) return; tip.textContent = el.dataset.hint; tip.showPopover(); const r = el.getBoundingClientRect(); Object.assign(tip.style, { left: `${Math.max(12, Math.min(innerWidth - tip.offsetWidth - 12, r.left))}px`, top: `${r.bottom + 8 + tip.offsetHeight < innerHeight ? r.bottom + 8 : r.top - tip.offsetHeight - 8}px` }); }, 350);
  });
  addEventListener('pointerdown', hide, true); addEventListener('keydown', () => { quiet = document.querySelector('[data-hint]:hover') || document.activeElement?.closest?.('[data-hint]'); hide(); }, true); addEventListener('scroll', hide, true); addEventListener('popstate', hide);
  new MutationObserver(() => { if (on && (!on.isConnected || tip.textContent !== on.dataset.hint) && tip.matches(':popover-open')) hide(); }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-hint'] });
}

/** set maths from the server: only the few tags a formula needs are kept, and everything else becomes its text */
const KEEP = { SPAN: ['frac', 'root'], I: [], SUB: [], SUP: [] };
export function maths(html) {
  const copy = (from, to) => { for (const n of from.childNodes) { if (n.nodeType === 3) to.append(n.data); else if (n.nodeType === 1) { const k = KEEP[n.tagName], el = k ? document.createElement(n.tagName) : to; if (k?.includes(n.className)) el.className = n.className; copy(n, el); if (k) to.append(el); } } };
  const out = document.createDocumentFragment(); copy(new DOMParser().parseFromString(html, 'text/html').body, out); return out;
}
