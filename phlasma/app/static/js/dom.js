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
