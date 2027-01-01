// Crease lines for a CAD mesh. CAD meshes carry hair-thin triangles and split edges that would draw as
// false lines across flat faces, so those are recognised and left out.
import { BufferGeometry, Float32BufferAttribute } from '/vendor/three.module.js';

export function creases(geo, degrees = 28) {
  const p = geo.getAttribute('position').array, ix = geo.index?.array, n = ix ? ix.length : p.length / 3, cos = Math.cos((degrees * Math.PI) / 180);
  const ids = new Map(), at = [], id = (i) => { const k = `${Math.round(p[i * 3] * 1000)},${Math.round(p[i * 3 + 1] * 1000)},${Math.round(p[i * 3 + 2] * 1000)}`; let v = ids.get(k); if (v === undefined) { v = at.length; ids.set(k, v); at.push([p[i * 3], p[i * 3 + 1], p[i * 3 + 2]]); } return v; };
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const open = new Map(), lines = [], norms = [], put = (a, b, n, m) => { lines.push(...a, ...b); const s = m ? [n[0] + m[0], n[1] + m[1], n[2] + m[2]] : n, l = Math.hypot(...s) || 1, q = s.map((x) => x / l); norms.push(...q, ...q); };
  for (let t = 0; t < n; t += 3) {
    const v = [0, 1, 2].map((k) => id(ix ? ix[t + k] : t + k)); if (v[0] === v[1] || v[1] === v[2] || v[0] === v[2]) continue;
    const [A, B, C] = v.map((k) => at[k]), c = cross(sub(B, A), sub(C, A)), area = Math.hypot(...c), long = Math.max(Math.hypot(...sub(B, A)), Math.hypot(...sub(C, A)), Math.hypot(...sub(C, B)));
    const nrm = area / long > 0.004 ? c.map((x) => x / area) : null; // null: too thin to have a direction
    for (let k = 0; k < 3; k++) {
      const a = v[k], b = v[(k + 1) % 3], back = `${b}_${a}`, twin = open.get(back);
      if (twin) { open.delete(back); if (nrm && twin.nrm && dot(nrm, twin.nrm) < cos) put(at[a], at[b], nrm, twin.nrm); } else open.set(`${a}_${b}`, { a, b, nrm });
    }
  }
  const left = [...open.values()].filter((e) => e.nrm); // edges with no exact partner: real only if nothing flat continues past them
  if (left.length < 3000) for (const e of left) {
    const a = at[e.a], d = sub(at[e.b], a), len = Math.hypot(...d), m = [a[0] + d[0] / 2, a[1] + d[1] / 2, a[2] + d[2] / 2];
    const met = left.some((o) => { if (o === e || dot(o.nrm, e.nrm) < cos) return false; const q = sub(at[o.b], at[o.a]), l = Math.hypot(...q), r = sub(m, at[o.a]), s = dot(r, q) / l; return Math.abs(dot(q, d)) > 0.9999 * l * len && s > -0.01 && s < l + 0.01 && Math.hypot(...cross(r, q)) / l < 0.01; });
    if (!met) put(a, at[e.b], e.nrm);
  }
  const g = new BufferGeometry(); g.setAttribute('position', new Float32BufferAttribute(lines, 3)); g.setAttribute('normal', new Float32BufferAttribute(norms, 3)); return g;
}
