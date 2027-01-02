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
/** The mesh the stress was solved on is coarse: round corners become polygons and small holes squares. So the picture is the part itself, in the same fine mesh as everywhere else,
 *  cut into pieces small enough to carry the colours, and every point of it takes the stress and the bending of the nearest place on the solved skin. The solved values are not changed.
 *  Where the two shapes don't agree the solved mesh is shown as it is. */
export function paintOn(fine, shapes, fineness = 84) {
  if (fine.userData.painted !== undefined) return fine.userData.painted || fine; if (!shapes?.length) return fine;
  const P = fine.getAttribute('position').array, D = fine.getAttribute('_disp').array, n = P.length / 9, box = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9]; for (let i = 0; i < P.length; i++) { const k = i % 3; box[k] = Math.min(box[k], P[i]); box[k + 3] = Math.max(box[k + 3], P[i]); }
  const size = Math.max(box[3] - box[0], box[4] - box[1], box[5] - box[2]) || 1, cell = size / 40, grid = new Map(), tris = [], g = (x) => Math.floor(x / cell), key = (x, y, z) => x * 73856093 ^ y * 19349663 ^ z * 83492791;
  for (let t = 0; t < n; t++) { const v = [0, 1, 2].map((k) => new Vector3(P[9 * t + 3 * k], P[9 * t + 3 * k + 1], P[9 * t + 3 * k + 2])), tr = new Triangle(...v), f = tr.getNormal(new Vector3()); tris.push({ tr, f, t }); if (!f.lengthSq()) continue; const lo = [0, 1, 2].map((k) => g(Math.min(...v.map((p) => p.getComponent(k))))), hi = [0, 1, 2].map((k) => g(Math.max(...v.map((p) => p.getComponent(k)))));
    for (let x = lo[0]; x <= hi[0]; x++) for (let y = lo[1]; y <= hi[1]; y++) for (let z = lo[2]; z <= hi[2]; z++) { if (Math.abs(f.x * (x + 0.5) * cell + f.y * (y + 0.5) * cell + f.z * (z + 0.5) * cell - f.dot(v[0])) > cell * 0.87) continue; const k = key(x, y, z), l = grid.get(k); if (l) l.push(t); else grid.set(k, [t]); } }
  const at = new Vector3(), q = new Vector3(), w = new Vector3(), seen = new Int32Array(n).fill(-1); let ask = 0;
  const near = (x, y, z, nx, ny, nz, least) => { // the closest place on the solved skin that faces the same way
    q.set(x, y, z); ask++; let best = null, d = Infinity; const [X, Y, Z] = [g(x), g(y), g(z)];
    for (let R = 0; R <= 5 && !(best && d < ((R - 1) * cell) ** 2); R++) for (let i = -R; i <= R; i++) for (let j = -R; j <= R; j++) for (let k = -R; k <= R; k++) { if (Math.max(Math.abs(i), Math.abs(j), Math.abs(k)) < R) continue; const l = grid.get(key(X + i, Y + j, Z + k)); if (!l) continue;
      for (const t of l) { if (seen[t] === ask) continue; seen[t] = ask; const T = tris[t]; if (T.f.x * nx + T.f.y * ny + T.f.z * nz < least) continue; T.tr.closestPointToPoint(q, at); const e = at.distanceToSquared(q); if (e < d) { d = e; best = { T, d, p: [at.x, at.y, at.z] }; } } }
    return best; };
  // the part's own triangles, halved along every side that is too long. A side is cut the same way for both its triangles, so nothing opens up
  const long = (size / fineness) ** 2, V = [], N = [], ids = new Map(); let F = [];
  const put = (p, m) => { const k = `${Math.round(p[0] * 2e3)},${Math.round(p[1] * 2e3)},${Math.round(p[2] * 2e3)}|${Math.round(m[0] * 50)},${Math.round(m[1] * 50)},${Math.round(m[2] * 50)}`; let i = ids.get(k); if (i === undefined) { i = V.length; ids.set(k, i); V.push(p); N.push(m); } return i; };
  for (const s of shapes) { const a = s.getAttribute('position'), b = s.getAttribute('normal'), ix = s.index?.array, m = ix ? ix.length : a.count; for (let t = 0; t < m; t += 3) F.push([0, 1, 2].map((k) => { const i = ix ? ix[t + k] : t + k; return put([a.getX(i), a.getY(i), a.getZ(i)], [b.getX(i), b.getY(i), b.getZ(i)]); })); }
  const far = (a, b) => (V[a][0] - V[b][0]) ** 2 + (V[a][1] - V[b][1]) ** 2 + (V[a][2] - V[b][2]) ** 2, half = (a, b) => { const m = [0, 1, 2].map((k) => N[a][k] + N[b][k]), l = Math.hypot(...m) || 1; return put([0, 1, 2].map((k) => (V[a][k] + V[b][k]) / 2), m.map((x) => x / l)); };
  for (let pass = 0; pass < 10 && F.length < 160000; pass++) { const out = []; let any = false;
    for (const f of F) { const c = [0, 1, 2].map((k) => far(f[k], f[(k + 1) % 3]) > long), c3 = c.filter(Boolean).length; if (!c3) { out.push(f); continue; } any = true; const m = c.map((x, k) => (x ? half(f[k], f[(k + 1) % 3]) : -1));
      if (c3 === 3) { out.push([f[0], m[0], m[2]], [m[0], f[1], m[1]], [m[2], m[1], f[2]], [m[0], m[1], m[2]]); continue; }
      const k = c3 === 1 ? c.indexOf(true) : (c.indexOf(false) + 1) % 3, [A, B, C] = [f[k], f[(k + 1) % 3], f[(k + 2) % 3]], x = m[k]; if (c3 === 1) out.push([A, x, C], [x, B, C]); else { const y = m[(k + 1) % 3]; out.push([x, B, y]); if (far(A, y) < far(x, C)) out.push([A, x, y], [A, y, C]); else out.push([A, x, C], [x, y, C]); } }
    F = out; if (!any) break; }
  const val = new Float32Array(V.length), dis = new Float32Array(V.length * 3); let off = 0;
  for (let i = 0; i < V.length; i++) { const b = near(...V[i], ...N[i], 0.5) || near(...V[i], ...N[i], -2); if (!b) { off++; continue; } if (b.d > (size * 0.03) ** 2) off++; const t = b.T.t, m = b.T.tr.getBarycoord(q.set(...b.p), w); if (!m) continue; val[i] = smoothAt(fine, 3 * t, [m.x, m.y, m.z]); for (let k = 0; k < 3; k++) dis[3 * i + k] = m.x * D[9 * t + k] + m.y * D[9 * t + 3 + k] + m.z * D[9 * t + 6 + k]; }
  if (off > V.length * 0.15) { fine.userData.painted = null; return fine; }
  const m = F.length * 3, out = new BufferGeometry(), A = (k) => new Float32Array(m * k), pos = A(3), nor = A(3), ds = A(3), bar = A(3), c0 = A(3), c1 = A(3), c2 = A(3), c3 = A(1);
  F.forEach((f, t) => { const v = f.map((i) => val[i]), mid = (v[0] + v[1] + v[2]) / 3; for (let k = 0; k < 3; k++) { const i = f[k], o = 9 * t + 3 * k; pos.set(V[i], o); nor.set(N[i], o); ds.set(dis.subarray(3 * i, 3 * i + 3), o); bar[o + k] = 1; c0.set(v, o); for (let j = 0; j < 3; j++) { c1[o + j] = (2 * v[j] + v[(j + 1) % 3]) / 3; c2[o + j] = (v[j] + 2 * v[(j + 1) % 3]) / 3; } c3[3 * t + k] = mid; } });
  for (const [k, a, s] of [['position', pos, 3], ['normal', nor, 3], ['_disp', ds, 3], ['_bary', bar, 3], ['_c0', c0, 3], ['_c1', c1, 3], ['_c2', c2, 3], ['_c3', c3, 1]]) out.setAttribute(k, new BufferAttribute(a, s)); return (fine.userData.painted = out);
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

