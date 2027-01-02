// Small photographs of finished parts for the wall, taken once and kept with the run on disk; the browser's own cache stands in when the server can't keep them.
import { api } from './api.js';
import { Viewer, viewFor, webglWorks } from './view3d/viewer.js';

const W = 480, H = 360, STORE = 'phlasma-pictures-5', mem = new Map(), want = new Map(), has = new Map(), line = [];
let cam, box, busy = false, rest, off = false;
const key = (id) => `/picture/${id}`;

let shelf = true; // false once the server has said it can't keep pictures
const thumb = (id) => `/api/runs/${encodeURIComponent(id)}/thumb`;
async function kept(id, has) {
  try { const r = await (await caches.open(STORE)).match(key(id)); if (r) return URL.createObjectURL(await r.blob()); } catch { /* no cache here */ }
  if (shelf && has) try { const r = await fetch(thumb(id)); if (r.ok && /^image\//.test(r.headers.get('content-type') || '')) return URL.createObjectURL(await r.blob()); } catch { /* taken again */ }
  return null;
}
async function keep(id, blob) {
  if (shelf) try { const image = await new Promise((ok) => { const f = new FileReader(); f.onload = () => ok(f.result); f.readAsDataURL(blob); }), r = await fetch(thumb(id), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ image }) }); if (r.ok) return; if ([404, 405, 501].includes(r.status)) shelf = false; } catch { /* kept in the browser */ }
  try { await (await caches.open(STORE)).put(key(id), new Response(blob)); } catch { /* only kept until the page closes */ }
}

/** a part that has just been finished is on the page already: its picture is taken there, so the wall never has to make it. shoot() gives a blob */
export async function snap(id, shoot) { if (mem.has(id) || has.get(id)) return; const b = await shoot().catch(() => null); if (!b) return; mem.set(id, URL.createObjectURL(b)); await keep(id, b); }

async function take(id) {
  const v = await api.view(id); if (!v.parts?.length) return null;
  if (!cam) { box = document.createElement('div'); box.className = 'darkroom'; const c = document.createElement('canvas'); box.append(c); document.body.append(box); cam = new Viewer(c); }
  const ok = await cam.showParts(v.section?.on ? v.parts.map((q) => (q.section_glb ? { ...q, glb: q.section_glb, context: false } : q)) : v.parts, v.joints, (p) => api.file(id, p)); if (!ok) return null;
  for (let k = 0; k < 20 && !cam.w; k++) { cam.resize(); await new Promise((r) => setTimeout(r, 20)); }
  if (v.parts.some((p) => p.material?.normal_map)) await new Promise((r) => setTimeout(r, 350)); // the leather's grain loads by itself
  cam.pad = { l: 34, r: 34, t: 26, b: 30 }; cam.fit([], viewFor(v.verb, cam.ext, v.low), false); cam.paint();
  return new Promise((r) => cam.canvas.toBlob(r, 'image/webp', 0.86)); // straight after paint, while the drawing is still there
}

async function pump() {
  if (busy || !line.length) return; busy = true; clearTimeout(rest);
  const id = line.shift();
  try { let u = await kept(id, has.get(id)); if (!u) { await new Promise((r) => (window.requestIdleCallback ? requestIdleCallback(r, { timeout: 900 }) : setTimeout(r, 60))); const b = await take(id); if (b) { keep(id, b); u = URL.createObjectURL(b); } } mem.set(id, u); want.get(id)?.forEach((f) => f(u)); } catch { if (!cam) off = true; want.get(id)?.forEach((f) => f(null)); }
  want.delete(id); busy = false;
  if (line.length) pump(); else rest = setTimeout(() => { if (cam) { cam.clear(); cam.r.dispose(); cam.r.forceContextLoss?.(); box.remove(); cam = null; } }, 5000);
}
/** calls back with a picture's address, or null when there is none to take. saved: the server has one already */
export function picture(id, done, saved = false) {
  if (mem.has(id)) return done(mem.get(id)); if (saved && shelf) { mem.set(id, thumb(id)); return done(thumb(id)); } // one that is kept already is only an address: all of them load at once
  if (off || !webglWorks()) return done(null);
  if (want.has(id)) { want.get(id).push(done); return; } want.set(id, [done]); has.set(id, saved); line.push(id); pump();
}
