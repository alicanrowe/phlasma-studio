// Stress between the solved points. A straight blend across each triangle makes contours break at every edge of the mesh; a cubic patch through
// the same values, with slopes that agree between neighbours, does not. It never goes above or below the values of the triangle's own corners.
import { BufferAttribute, BufferGeometry, Vector3 } from '/vendor/three.module.js';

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
