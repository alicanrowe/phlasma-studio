// Crease lines for a CAD mesh. CAD meshes carry hair-thin triangles and split edges that would draw as
// false lines across flat faces, so those are recognised and left out.
import { BufferGeometry, Float32BufferAttribute } from '/vendor/three.module.js';

export function creases(geo, degrees = 28) {
  const p = geo.getAttribute('position').array, ix = geo.index?.array, n = ix ? ix.length : p.length / 3, cos = Math.cos((degrees * Math.PI) / 180);
  const ids = new Map(), at = [], id = (i) => { const k = `${Math.round(p[i * 3] * 1000)},${Math.round(p[i * 3 + 1] * 1000)},${Math.round(p[i * 3 + 2] * 1000)}`; let v = ids.get(k); if (v === undefined) { v = at.length; ids.set(k, v); at.push([p[i * 3], p[i * 3 + 1], p[i * 3 + 2]]); } return v; };
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const open = new Map(), lines = [], one = [], two = [], put = (a, b, n, m) => { lines.push(...a, ...b); one.push(...n); two.push(...(m || n)); };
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
  const g = new BufferGeometry(); g.setAttribute('position', new Float32BufferAttribute(lines, 3)); g.userData = { one, two }; return g;
}

/** the small broken edge every finished part has: a thin band along each sharp outer edge, always facing the camera, so it is the same unbroken line from any side. Its width is set in the
 *  shader (a real 0.5 mm, never thinner than a pixel or so), so it catches the light like a bevel and grows as you come closer. */
export function bevels(lines, stub = 0) {
  const P = lines.getAttribute('position').array, { one, two } = lines.userData, n = P.length / 6, pos = [], nor = [], along = [], side = [], f1 = [], f2 = [], ix = [];
  // stub: a run of edge shorter than this is where a curve only just counts as sharp, and would show as a stray white speck
  const up = new Map(), top = (k) => { while (up.has(k) && up.get(k) !== k) k = up.get(k); return k; }, key = (o) => `${Math.round(P[o] * 1e3)},${Math.round(P[o + 1] * 1e3)},${Math.round(P[o + 2] * 1e3)}`, long = new Map();
  if (stub) { for (let i = 0; i < n; i++) { const a = top(key(6 * i)), b = top(key(6 * i + 3)); up.set(a, a); up.set(b, a); } for (let i = 0; i < n; i++) { const k = top(key(6 * i)); long.set(k, (long.get(k) || 0) + Math.hypot(P[6 * i + 3] - P[6 * i], P[6 * i + 4] - P[6 * i + 1], P[6 * i + 5] - P[6 * i + 2])); } }
  // where short pieces run on into one another (a rim is a few dozen of them) they share one direction at each joint, so the light slides along the edge instead of stepping from piece to piece
  const met = new Map(), face = [], dir = []; for (let i = 0; i < n; i++) {
    const d = [0, 1, 2].map((k) => P[6 * i + 3 + k] - P[6 * i + k]), l = Math.hypot(...d) || 1, q = [0, 1, 2].map((k) => one[3 * i + k] + two[3 * i + k]), m = Math.hypot(...q) || 1; dir.push(d.map((x) => x / l)); face.push(q.map((x) => x / m));
    for (const o of [6 * i, 6 * i + 3]) { const k = key(o); if (!met.has(k)) met.set(k, []); met.get(k).push(i); }
  }
  const dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2], shared = (i, o) => { const s = [0, 0, 0], t = [0, 0, 0]; for (const j of met.get(key(o))) { const c = dot(dir[i], dir[j]); if (Math.abs(c) < 0.8 || dot(face[i], face[j]) < 0.8) continue; for (let k = 0; k < 3; k++) { s[k] += face[j][k]; t[k] += dir[j][k] * Math.sign(c); } } return [s, t].map((v) => { const m = Math.hypot(...v) || 1; return v.map((x) => x / m); }); };
  for (let i = 0; i < n; i++) {
    if (stub && long.get(top(key(6 * i))) < stub) continue;
    const a = [P[6 * i], P[6 * i + 1], P[6 * i + 2]], b = [P[6 * i + 3], P[6 * i + 4], P[6 * i + 5]], d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], l = Math.hypot(...d); if (l < 1e-6) continue; d.forEach((x, k) => { d[k] = x / l; });
    const n1 = one.slice(3 * i, 3 * i + 3), n2 = two.slice(3 * i, 3 * i + 3), x = (u, v) => [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]], t1 = x(n1, d);
    if (n2[0] * t1[0] + n2[1] * t1[1] + n2[2] * t1[2] > 0.02) continue; // an inside corner has no edge to break
    const at = pos.length / 3;
    for (const [p, o] of [[a, 6 * i], [b, 6 * i + 3]]) { const [N, D] = shared(i, o); for (const s of [-1, 1]) { pos.push(...p); nor.push(...N); along.push(...D); side.push(s); f1.push(...n1); f2.push(...n2); } }
    ix.push(at, at + 1, at + 2, at + 2, at + 1, at + 3);
  }
  const g = new BufferGeometry(); for (const [k, v, z] of [['position', pos, 3], ['normal', nor, 3], ['along', along, 3], ['side', side, 1], ['f1', f1, 3], ['f2', f2, 3]]) g.setAttribute(k, new Float32BufferAttribute(v, z)); g.setIndex(ix); return g;
}

/** how near each point of a cut piece is to the piece's own edge, measured flat on the hide: 1 on the edge, 0 from `reach` mm inwards. Found by handing the nearest edge point on from neighbour to neighbour */
export function rims(geo, reach = 80) {
  const uv = geo.getAttribute('uv')?.array, ix = geo.index?.array; if (!uv || !ix || geo.getAttribute('rim')) return geo;
  const n = uv.length / 2, E = new Map(), from = new Int32Array(n).fill(-1), D = new Float32Array(n).fill(Infinity), pairs = [];
  for (let t = 0; t < ix.length; t += 3) for (let k = 0; k < 3; k++) { const a = ix[t + k], b = ix[t + ((k + 1) % 3)], q = a < b ? a * n + b : b * n + a; E.set(q, (E.get(q) || 0) + 1); }
  for (const [q, c] of E) { const a = Math.floor(q / n), b = q % n; pairs.push(a, b); if (c === 1) { from[a] = a; from[b] = b; D[a] = D[b] = 0; } }
  const try_ = (v, s) => { if (s < 0) return false; const d = Math.hypot(uv[2 * v] - uv[2 * s], uv[2 * v + 1] - uv[2 * s + 1]); if (d >= D[v] || d > reach) return false; D[v] = d; from[v] = s; return true; };
  for (let pass = 0, go = true; go && pass < 40; pass++) { go = false; for (let i = 0; i < pairs.length; i += 2) { const a = pairs[i], b = pairs[i + 1]; if (try_(a, from[b])) go = true; if (try_(b, from[a])) go = true; } }
  geo.setAttribute('rim', new Float32BufferAttribute(D.map((d) => Math.max(0, 1 - d / reach)), 1)); return geo;
}
