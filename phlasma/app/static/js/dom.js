// Small DOM helpers shared by every piece of the page.
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k === 'data') Object.assign(el.dataset, v);
    else if (k === 'style') for (const [p, x] of Object.entries(v)) el.style.setProperty(p, x);
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(3).filter((x) => x != null && x !== false));
  return el;
}

const NS = 'http://www.w3.org/2000/svg';
export function s(tag, props, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v); else el.setAttribute(k, v);
  }
  el.append(...kids.flat(3).filter((x) => x != null && x !== false));
  return el;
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
  const tip = h('div', { class: 'tip', popover: 'manual', 'aria-hidden': 'true' }); document.body.append(tip); let on = null, t;
  const hide = () => { clearTimeout(t); on = null; if (tip.matches(':popover-open')) tip.hidePopover(); };
  addEventListener('pointerover', (e) => {
    const el = e.pointerType !== 'touch' && e.target.closest?.('[data-hint]'); if (el === on) return; hide(); if (!el?.dataset.hint) return; on = el;
    const said = el.dataset.hint; t = setTimeout(() => { if (!el.isConnected || el.dataset.hint !== said || e.buttons || document.querySelector('.peek:popover-open') || document.activeElement?.closest('[data-hint]') === el) return; tip.textContent = el.dataset.hint; tip.showPopover(); const r = el.getBoundingClientRect(); Object.assign(tip.style, { left: `${Math.max(12, Math.min(innerWidth - tip.offsetWidth - 12, r.left))}px`, top: `${r.bottom + 8 + tip.offsetHeight < innerHeight ? r.bottom + 8 : r.top - tip.offsetHeight - 8}px` }); }, 350);
  });
  addEventListener('pointerdown', hide, true); addEventListener('keydown', hide, true); addEventListener('scroll', hide, true); addEventListener('popstate', hide);
  new MutationObserver(() => { if (on && (!on.isConnected || tip.textContent !== on.dataset.hint) && tip.matches(':popover-open')) hide(); }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-hint'] });
}

/** set maths from the server: only the few tags a formula needs are kept, and everything else becomes its text */
const KEEP = { SPAN: ['frac', 'root'], I: [], SUB: [], SUP: [] };
export function maths(html) {
  const copy = (from, to) => { for (const n of from.childNodes) { if (n.nodeType === 3) to.append(n.data); else if (n.nodeType === 1) { const k = KEEP[n.tagName], el = k ? document.createElement(n.tagName) : to; if (k?.includes(n.className)) el.className = n.className; copy(n, el); if (k) to.append(el); } } };
  const out = document.createDocumentFragment(); copy(new DOMParser().parseFromString(html, 'text/html').body, out); return out;
}
