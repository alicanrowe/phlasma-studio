// Stress between the solved points. A straight blend across each triangle makes contours break at every edge of the mesh; a cubic patch through
// the same values, with slopes that agree between neighbours, does not. It never goes above or below the values of the triangle's own corners.
import { BufferAttribute, BufferGeometry, Triangle, Vector3 } from '/vendor/three.module.js';

/** geometry with a patch per triangle: corner c0, edge points c1 (b210 b021 b102) and c2 (b120 b012 b201), middle c3 */
export function smoothStress(geo) {
  if (geo.userData.patch) return geo.userData.patch;
  const P = geo.getAttribute('position'), N = geo.getAttribute('normal'), S = geo.getAttribute('_von_mises'), D = geo.getAttribute('_disp'), ix = geo.index?.array, n = ix ? ix.length : P.count;
  const ids = new Map(), id = new Int32Array(P.count), at = [], val = [], cnt = [];
  for (let i = 0; i < P.count; i++) { const x = P.getX(i), y = P.getY(i), z = P.getZ(i), k = `${Math.round(x * 1e3)},${Math.round(y * 1e3)},${Math.round(z * 1e3)}`; let v = ids.get(k); if (v === undefined) { v = at.length; ids.set(k, v); at.push([x, y, z]); val.push(0); cnt.push(0); } id[i] = v; val[v] += S.getX(i); cnt[v]++; }
  for (let v = 0; v < val.length; v++) val[v] /= cnt[v];
  // slope at each point: least squares over the edges that meet there
  const M = new Float64Array(val.length * 6), R = new Float64Array(val.length * 3), put = (a, b) => { const e = [at[b][0] - at[a][0], at[b][1] - at[a][1], at[b][2] - at[a][2]], w = 1 / (e[0] * e[0] + e[1] * e[1] + e[2] * e[2] || 1e9), d = val[b] - val[a], m = a * 6, r = a * 3; M[m] += w * e[0] * e[0]; M[m + 1] += w * e[0] * e[1]; M[m + 2] += w * e[0] * e[2]; M[m + 3] += w * e[1] * e[1]; M[m + 4] += w * e[1] * e[2]; M[m + 5] += w * e[2] * e[2]; for (let k = 0; k < 3; k++) R[r + k] += w * d * e[k]; };
  const T = (k) => id[ix ? ix[k] : k];
  for (let t = 0; t < n; t += 3) { const [a, b, c] = [T(t), T(t + 1), T(t + 2)]; put(a, b); put(b, a); put(b, c); put(c, b); put(c, a); put(a, c); }
  const G = val.map((_, v) => { const m = v * 6, q = 1e-3 * (M[m] + M[m + 3] + M[m + 5]) + 1e-12, a = M[m] + q, b = M[m + 1], c = M[m + 2], d = M[m + 3] + q, e = M[m + 4], f = M[m + 5] + q, x = R[v * 3], y = R[v * 3 + 1], z = R[v * 3 + 2], A = d * f - e * e, B = c * e - b * f, C = b * e - c * d, det = a * A + b * B + c * C; return [(A * x + B * y + C * z) / det, (B * x + (a * f - c * c) * y + (b * c - a * e) * z) / det, (C * x + (b * c - a * e) * y + (a * d - b * b) * z) / det]; });
  const edge = (a, b) => { const g = G[a], v = val[a] + (g[0] * (at[b][0] - at[a][0]) + g[1] * (at[b][1] - at[a][1]) + g[2] * (at[b][2] - at[a][2])) / 3; return Math.min(Math.max(val[a], val[b]), Math.max(Math.min(val[a], val[b]), v)); };
  const out = new BufferGeometry(), F = (k) => new Float32Array(n * k), pos = F(3), nor = F(3), dis = F(3), bar = F(3), c0 = F(3), c1 = F(3), c2 = F(3), c3 = F(1);
  for (let t = 0; t < n; t += 3) {
    const [a, b, c] = [T(t), T(t + 1), T(t + 2)], k0 = [val[a], val[b], val[c]], k1 = [edge(a, b), edge(b, c), edge(c, a)], k2 = [edge(b, a), edge(c, b), edge(a, c)], E = (k1[0] + k1[1] + k1[2] + k2[0] + k2[1] + k2[2]) / 6, V = (k0[0] + k0[1] + k0[2]) / 3, mid = Math.min(Math.max(...k0), Math.max(Math.min(...k0), E * 1.5 - V * 0.5));
    for (let k = 0; k < 3; k++) { const i = ix ? ix[t + k] : t + k, o = (t + k) * 3; pos.set([P.getX(i), P.getY(i), P.getZ(i)], o); nor.set([N.getX(i), N.getY(i), N.getZ(i)], o); dis.set([D.getX(i), D.getY(i), D.getZ(i)], o); bar[o + k] = 1; c0.set(k0, o); c1.set(k1, o); c2.set(k2, o); c3[t + k] = mid; }
  }
  for (const [k, a, s] of [['position', pos, 3], ['normal', nor, 3], ['_disp', dis, 3], ['_bary', bar, 3], ['_c0', c0, 3], ['_c1', c1, 3], ['_c2', c2, 3], ['_c3', c3, 1]]) out.setAttribute(k, new BufferAttribute(a, s));
  return (geo.userData.patch = out);
}
/** The mesh the stress was solved on has flat facets round every corner. Here its triangles are split there and laid onto the finer mesh the part itself is
 *  drawn with, and take their shading from it. The solved values are not touched: each small piece keeps its place inside the triangle it came from. */
export function onto(fine, shapes, cuts = 4) {
  if (fine.userData.onto || !shapes?.length) return fine.userData.onto || fine;
  const P = fine.getAttribute('position').array, N0 = fine.getAttribute('normal').array, D = fine.getAttribute('_disp').array, n = P.length / 9, box = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9];
  for (let i = 0; i < P.length; i++) { const k = i % 3; box[k] = Math.min(box[k], P[i]); box[k + 3] = Math.max(box[k + 3], P[i]); }
  const cell = Math.max(box[3] - box[0], box[4] - box[1], box[5] - box[2]) / 36 || 1, grid = new Map(), tris = [], key = (x, y, z) => `${x},${y},${z}`, g = (x) => Math.floor(x / cell);
  const put = (map, lo, hi, v, far = null) => { for (let x = g(lo[0]); x <= g(hi[0]); x++) for (let y = g(lo[1]); y <= g(hi[1]); y++) for (let z = g(lo[2]); z <= g(hi[2]); z++) { if (far && far(x, y, z)) continue; const k = key(x, y, z); let l = map.get(k); if (!l) map.set(k, (l = [])); l.push(v); } };
  for (const q of shapes) {
    const a = q.getAttribute('position'), nn = q.getAttribute('normal'), ix = q.index?.array, m = ix ? ix.length : a.count;
    for (let t = 0; t < m; t += 3) { const id = [0, 1, 2].map((k) => (ix ? ix[t + k] : t + k)), v = id.map((i) => new Vector3().fromBufferAttribute(a, i)), tr = new Triangle(...v), f = tr.getNormal(new Vector3()); if (!f.lengthSq()) continue; const lo = [0, 1, 2].map((k) => Math.min(...v.map((p) => p.getComponent(k)))), hi = [0, 1, 2].map((k) => Math.max(...v.map((p) => p.getComponent(k)))); put(grid, lo, hi, tris.push({ tr, f, n: id.map((i) => new Vector3().fromBufferAttribute(nn, i)) }) - 1, (x, y, z) => Math.abs(f.x * (x + 0.5) * cell + f.y * (y + 0.5) * cell + f.z * (z + 0.5) * cell - f.dot(v[0])) > cell * 0.87); }
  }
  const near = (map, c, f) => { let best = null; const seen = new Set(), [x, y, z] = c.map(g); for (let R = 0; R <= 1 && !(best && best.d < (cell * 0.5) ** 2 && R); R++) for (let i = -R; i <= R; i++) for (let j = -R; j <= R; j++) for (let k = -R; k <= R; k++) { if (R && Math.max(Math.abs(i), Math.abs(j), Math.abs(k)) < R) continue; for (const v of map.get(key(x + i, y + j, z + k)) || []) { if (seen.has(v)) continue; seen.add(v); const q = f(v); if (q && (!best || q.d < best.d)) best = q; } } return best; };
  const c0 = new Vector3(), at = new Vector3(), face = (c, want, least = 0.72) => near(grid, c, (i) => { const t = tris[i]; if (want && t.f.dot(want) < least) return null; t.tr.closestPointToPoint(c0.set(...c), at); return { d: at.distanceToSquared(c0), p: at.toArray(), t }; });
  const V = (t, k) => [P[9 * t + 3 * k], P[9 * t + 3 * k + 1], P[9 * t + 3 * k + 2]], id = (p) => p.map((x) => Math.round(x * 1e3)).join(), fn = [], thin = [], edges = new Map();
  for (let t = 0; t < n; t++) { const [a, b, c] = [0, 1, 2].map((k) => new Vector3(...V(t, k))); { const x = b.clone().sub(a).cross(c.clone().sub(a)), l = Math.max(a.distanceTo(b), b.distanceTo(c), c.distanceTo(a)); thin.push(x.length() < 0.25 * l * l); fn.push(x.normalize()); } const v = [0, 1, 2].map((k) => id(V(t, k))); for (let k = 0; k < 3; k++) { const x = v[k], y = v[(k + 1) % 3], e = x < y ? `${x}|${y}` : `${y}|${x}`; (edges.get(e) || edges.set(e, { t: [] }).get(e)).t.push(t); } }
  // a point on an edge goes where the surface really runs. Both triangles get the same answer
  const lay = (c, len) => { const q = face(c, null); return q && q.d < (len * 0.3) ** 2 ? q.p : c; };
  // the sharp rims: a smooth curve through the solved points, whichever small broken edge the part is drawn with
  // an edge is sharp when the drawn part turns there, not when the coarse mesh does: a round bar's facets can meet at 30 degrees
  const shade = new Map(), nor = (p, t) => { const f = fn[t], k = `${id(p)}|${f.toArray().map((x) => Math.round(x * 4))}`; let v = shade.get(k); if (v) return v; const q = (thin[t] ? face(p, f, 0.3) : face(p, f)) || face(p, null); if (q && q.d < cell * cell) { const b = q.t.tr.getBarycoord(at.set(...q.p), new Vector3()); v = b ? q.t.n[0].clone().multiplyScalar(b.x).addScaledVector(q.t.n[1], b.y).addScaledVector(q.t.n[2], b.z).normalize().toArray() : f.toArray(); } else v = f.toArray(); shade.set(k, v); return v; };
  const sharp = (e, k) => { if (e.sharp != null) return e.sharp; if (e.t.length < 2) return (e.sharp = true); if (fn[e.t[0]].dot(fn[e.t[1]]) > 0.95) return (e.sharp = false); const [a, b] = k.split('|').map((u) => where.get(u)), m = a.map((x, n) => (x + b[n]) / 2), [u, w] = e.t.map((t) => nor(m, t)); return (e.sharp = u[0] * w[0] + u[1] * w[1] + u[2] * w[2] < 0.88); }, where = new Map(), rim = new Map(); for (let t = 0; t < n; t++) for (let k = 0; k < 3; k++) where.set(id(V(t, k)), V(t, k)); for (const [k, e] of edges) if (sharp(e, k)) { const [x, y] = k.split('|'); for (const [u, w] of [[x, y], [y, x]]) (rim.get(u) || rim.set(u, []).get(u)).push(w); }
  const sub = (a, b) => new Vector3(...a).sub(new Vector3(...b)), run = (a, b) => { const k = id(a), to = sub(b, a), l = rim.get(k); if (l?.length !== 2) return to; const o = where.get(l[0] === id(b) ? l[1] : l[0]), back = sub(a, o); if (to.angleTo(back) > 1.1) return to; /* a small hole may have only eight points round it, or six */ const t = to.clone().normalize().multiplyScalar(back.length()).add(back.clone().normalize().multiplyScalar(to.length())).normalize(); return t.multiplyScalar(to.length() / Math.cos(to.angleTo(t) / 2) ** 2); }; // the turn is shared out by length, as on a circle
  const bend = (a, b, e) => {
    if (e.pts) return e.from === id(a) ? e.pts : [...e.pts].reverse(); const len = Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]), rimmed = sharp(e), ta = rimmed && run(a, b), tb = rimmed && run(b, a).negate();
    const at = (u) => { const p = a.map((x, k) => x + (b[k] - x) * u); if (!rimmed) return lay(p, len); const h = [2 * u ** 3 - 3 * u * u + 1, u ** 3 - 2 * u * u + u, 3 * u * u - 2 * u ** 3, u ** 3 - u * u]; return a.map((x, k) => h[0] * x + h[1] * ta.getComponent(k) + h[2] * b[k] + h[3] * tb.getComponent(k)); };
    if (rimmed && Math.max(run(a, b).angleTo(sub(b, a)), 0) > 0.17) { const off = (p) => face(p, null)?.d ?? 1e9, mid = a.map((x, k) => (x + b[k]) / 2); if (off(at(0.5)) > off(mid)) { e.from = id(a); e.curved = false; return (e.pts = Array.from({ length: cuts + 1 }, (_, i) => a.map((x, k) => x + ((b[k] - x) * i) / cuts))); } } /* a real corner, where the drawn part runs straight too */
    const m = at(0.5); e.from = id(a); e.curved = Math.hypot(...m.map((x, k) => x - (a[k] + b[k]) / 2)) > len * 0.004; e.pts = Array.from({ length: cuts + 1 }, (_, i) => (!i ? a : i === cuts ? b : e.curved ? at(i / cuts) : a.map((x, k) => x + ((b[k] - x) * i) / cuts))); return e.pts;
  };
  const out = { position: [], normal: [], _disp: [], _bary: [], _c0: [], _c1: [], _c2: [], _c3: [] }, same = ['_c0', '_c1', '_c2', '_c3'].map((k) => [k, fine.getAttribute(k).array, k === '_c3' ? 1 : 3]);
  const emit = (t, p, w) => { out.position.push(...p); out.normal.push(...nor(p, t)); out._bary.push(...w); for (let k = 0; k < 3; k++) out._disp.push(w[0] * D[9 * t + k] + w[1] * D[9 * t + 3 + k] + w[2] * D[9 * t + 6 + k]); for (const [k, a, s] of same) for (let j = 0; j < s; j++) out[k].push(a[3 * t * s + j]); };
  const edgeOf = (v) => [0, 1, 2].map((k) => { const x = id(v[k]), y = id(v[(k + 1) % 3]); return edges.get(x < y ? `${x}|${y}` : `${y}|${x}`); }), split = Array.from({ length: n }, (_, t) => { const v = [0, 1, 2].map((k) => V(t, k)), E = edgeOf(v); E.forEach((e, k) => bend(v[k], v[(k + 1) % 3], e)); return E.some((e) => e.curved); });
  for (let t = 0; t < n; t++) {
    const v = [0, 1, 2].map((k) => V(t, k)), E = edgeOf(v), S = [0, 1, 2].map((k) => bend(v[k], v[(k + 1) % 3], E[k])); if (!split[t]) {
      const met = E.map((e) => e.t.some((o) => split[o])); if (!met.some(Boolean)) { [0, 1, 2].forEach((k) => emit(t, v[k], [0, 1, 2].map((j) => +(j === k)))); continue; }
      const ring = [], c = [0, 1, 2].map((k) => (v[0][k] + v[1][k] + v[2][k]) / 3); for (let k = 0; k < 3; k++) for (let i = 0; i < (met[k] ? cuts : 1); i++) { const w = [0, 0, 0]; w[k] = 1 - i / cuts; w[(k + 1) % 3] = i / cuts; ring.push([S[k][i], w]); }
      ring.forEach((a, i) => { const b = ring[(i + 1) % ring.length]; emit(t, c, [1 / 3, 1 / 3, 1 / 3]); emit(t, ...a); emit(t, ...b); }); continue; // the same points as the finer neighbour, or pinholes show along the seam
    }
    const len = Math.hypot(...v[0].map((x, k) => x - v[1][k])), pt = (i, j) => { const l = cuts - i - j; if (!j) return S[0][i]; if (!l) return S[1][j]; if (!i) return S[2][cuts - j]; const p = v[0].map((x, k) => (x * l + v[1][k] * i + v[2][k] * j) / cuts), q = face(p, fn[t]); return q && q.d < (len * 0.3) ** 2 ? q.p : p; }, w = (i, j) => [(cuts - i - j) / cuts, i / cuts, j / cuts], G = Array.from({ length: cuts + 1 }, (_, i) => Array.from({ length: cuts + 1 - i }, (_, j) => pt(i, j)));
    for (let i = 0; i < cuts; i++) for (let j = 0; i + j < cuts; j++) { for (const [a, b] of [[i, j], [i + 1, j], [i, j + 1]]) emit(t, G[a][b], w(a, b)); if (i + j < cuts - 1) for (const [a, b] of [[i + 1, j], [i + 1, j + 1], [i, j + 1]]) emit(t, G[a][b], w(a, b)); }
  }
  const o = new BufferGeometry(); for (const k in out) o.setAttribute(k, new BufferAttribute(new Float32Array(out[k]), k === '_c3' ? 1 : 3)); return (fine.userData.onto = o);
}
/** the value inside triangle i (its first vertex), at weights w: the same sum the picture is painted with */
export function smoothAt(geo, i, [x, y, z]) {
  const q = (k) => new Vector3().fromBufferAttribute(geo.getAttribute(k), i), a = q('_c0'), b = q('_c1'), c = q('_c2');
  return x ** 3 * a.x + y ** 3 * a.y + z ** 3 * a.z + 3 * (x * x * (y * b.x + z * c.z) + y * y * (z * b.y + x * c.x) + z * z * (x * b.z + y * c.y)) + 6 * x * y * z * geo.getAttribute('_c3').getX(i);
}
/** the shape as it is drawn: moved by k times its solved displacement */
export function bentCopy(geo, k) {
  const was = geo.userData.bent; if (was && was.k === k) return was.g;
  const g = was?.g || new BufferGeometry(), p = geo.getAttribute('position').array, d = geo.getAttribute('_disp').array, a = was ? was.g.getAttribute('position').array : new Float32Array(p.length);
  for (let i = 0; i < p.length; i++) a[i] = p[i] + d[i] * k;
  if (was) g.getAttribute('position').needsUpdate = true; else g.setAttribute('position', new BufferAttribute(a, 3)); g.computeBoundingSphere(); g.userData.from = geo; geo.userData.bent = { k, g }; return g;
}

