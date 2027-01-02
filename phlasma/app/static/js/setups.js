// One picture for each time a part is set up on a milling machine: the same part as in the window, lying as it lies in the machine, with its stock as a faint outline and the zero marked. The pictures hold no words: the letters of the axes are laid over them.
import { BufferAttribute, BufferGeometry, ConeGeometry, CylinderGeometry, Group, LineBasicMaterial, LineSegments, Mesh, MeshBasicMaterial, SphereGeometry, Vector3 } from '/vendor/three.module.js';
import { api } from './api.js';
import { h } from './dom.js';
import { Viewer, webglWorks } from './view3d/viewer.js';

const VIEW = { az: -Math.PI / 2 + 0.52, elev: 0.58 };
/** 4 x 4, row by row: first b, then a */
const mul = (a, b) => Array.from({ length: 16 }, (_, i) => [0, 1, 2, 3].reduce((s, k) => s + a[i >> 2][k] * b[4 * k + (i % 4)], 0));

function box([x0, y0, z0, x1, y1, z1]) {
  const X = [x0, x1], Y = [y0, y1], Z = [z0, z1], p = [];
  for (const i of [0, 1]) for (const j of [0, 1]) p.push(X[0], Y[i], Z[j], X[1], Y[i], Z[j], X[i], Y[0], Z[j], X[i], Y[1], Z[j], X[i], Y[j], Z[0], X[i], Y[j], Z[1]);
  const g = new BufferGeometry(); g.setAttribute('position', new BufferAttribute(new Float32Array(p), 3)); return new LineSegments(g, new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.42, toneMapped: false }));
}
/** the zero and the three directions the machine counts in. Never hidden by the part: it is where the work starts */
function zero(size) {
  const g = new Group(), mat = new MeshBasicMaterial({ color: 0xffffff, toneMapped: false, depthTest: false, transparent: true }), put = (m) => { m.renderOrder = 9; g.add(m); return m; }, L = 0.2 * size, r = 0.0042 * size; put(new Mesh(new SphereGeometry(0.014 * size, 20, 14), mat));
  for (const d of [new Vector3(1, 0, 0), new Vector3(0, 1, 0), new Vector3(0, 0, 1)]) { const s = put(new Mesh(new CylinderGeometry(r, r, L, 12), mat)), c = put(new Mesh(new ConeGeometry(0.014 * size, 0.045 * size, 18), mat)); for (const m of [s, c]) m.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), d); s.position.copy(d).multiplyScalar(L / 2); c.position.copy(d).multiplyScalar(L); }
  return { g, tips: { X: [L * 1.24, 0, 0], Y: [0, L * 1.24, 0], Z: [0, 0, L * 1.24] } };
}

let seq = 0;
/** draws each setup into the element given for it */
export async function shootSetups(view, setups, into) {
  const n = ++seq, parts = (view?.parts || []).filter((p) => !p.context).slice(0, 1); if (!parts.length || !webglWorks()) return into.forEach((x) => x.remove());
  const room = h('div', { class: 'darkroom setup-room' }), canvas = document.createElement('canvas'); room.append(canvas); document.body.append(room); let cam;
  try {
    cam = new Viewer(canvas);
    for (const [i, q] of setups.entries()) {
      if (n !== seq) return;
      const p = { ...parts[0], pose: mul(q.move, parts[0].pose) }; delete p.bbox; if (!(await cam.showParts([p], [], (x) => api.file(view.id, x)))) { into[i].remove(); continue; }
      for (let k = 0; k < 20 && !cam.w; k++) { cam.resize(); await new Promise((r) => setTimeout(r, 20)); }
      const b = q.block, size = Math.max(b[3] - b[0], b[4] - b[1], b[5] - b[2]), z = zero(size), old = cam.extra.children.find((x) => x.name === 'setup'); if (old) cam.extra.remove(old);
      const g = new Group(); g.name = 'setup'; g.add(box(b), z.g); cam.extra.add(g); cam.floor.group.visible = false;
      const corner = [0, 3].flatMap((x) => [1, 4].flatMap((y) => [2, 5].map((t) => [b[x], b[y], b[t]])));
      cam.pad = { l: 22, r: 22, t: 20, b: 20 }; cam.fit([...corner, ...Object.values(z.tips)], VIEW, false); cam.still = true; cam.paint();
      const S = [...corner, ...Object.values(z.tips)].map((v) => cam.project(v)), y0 = Math.max(0, Math.min(...S.map((s) => s.y)) - 16), y1 = Math.min(cam.h, Math.max(...S.map((s) => s.y)) + 16), k = canvas.height / cam.h, cut = document.createElement('canvas'); cut.width = canvas.width; cut.height = Math.round((y1 - y0) * k); // a flat thing gets a flat picture
      cut.getContext('2d').drawImage(canvas, 0, -y0 * k); into[i].style.aspectRatio = `${cut.width}/${cut.height}`;
      const url = cut.toDataURL('image/webp', 0.9), at = Object.entries(z.tips).map(([t, v]) => { const s = cam.project(v); return h('span', { style: { left: `${(100 * s.x) / cam.w}%`, top: `${(100 * (s.y - y0)) / (y1 - y0)}%` }, 'aria-hidden': 'true', text: t }); });
      into[i].replaceChildren(h('img', { src: url, alt: `The part as it lies in the machine, ${q.name.toLowerCase()} up, with its stock in outline and the zero marked.` }), ...at);
    }
  } catch { into.forEach((x) => { if (!x.firstChild) x.remove(); }); } finally { cam?.clear(); cam?.r.dispose(); cam?.r.forceContextLoss?.(); room.remove(); }
}
