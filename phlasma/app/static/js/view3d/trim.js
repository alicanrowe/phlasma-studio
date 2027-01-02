// Stitches and zips are their own meshes. While cloth falls, each stitch and each tooth rides on the bit of cloth it is sewn to.

/** stitches that know their cloth. rides: for every point of the thread, the cloth point it is sewn to and the one across its seam (the same again where there is no seam), counted through all
 *  the cloth in order. A stitch on a seam shows when the two edges have come together: it isn't sewn before. */
function sewn(geo, cloth, rides) {
  const pos = geo.getAttribute('position'), P = pos.array, rest = P.slice(), C = cloth.map((g) => g.getAttribute('position')), start = C.map((c) => c.array.slice()), from = []; let n = 0; for (const c of C) { from.push(n); n += c.count; }
  const at = (i) => { let k = from.length - 1; while (from[k] > i) k--; return [k, 3 * (i - from[k])]; }, who = Array.from({ length: P.length / 3 }, (_, i) => [at(rides[2 * i]), at(rides[2 * i + 1])]);
  const seams = who.filter((_, i) => rides[2 * i] !== rides[2 * i + 1]).length || 1, go = () => {
    let apart = 0; for (let i = 0; i < who.length; i++) {
      const [[k, a], [q, b]] = who[i], A = C[k].array, B = C[q].array, S = start[k], open = Math.hypot(A[a] - B[b], A[a + 1] - B[b + 1], A[a + 2] - B[b + 2]) > 4; if (open) apart++;
      for (let j = 0; j < 3; j++) P[3 * i + j] = open ? A[a + j] : rest[3 * i + j] + A[a + j] - S[a + j];
    }
    go.apart = apart / seams; pos.needsUpdate = true; return 0; // an open stitch is folded away above, so what is left shows in full
  }; return go;
}

/** geo: the trim. cloth: the cloth geometries at the position the trim was made for. Returns a function that moves the trim to where the cloth is now. */
export function bindTrim(geo, cloth, rides) {
  if (rides) return sewn(geo, cloth, rides);
  const pos = geo.getAttribute('position'), P = pos.array, rest = P.slice(), n = P.length / 3, ix = geo.index?.array;
  // one piece of trim = everything joined by triangles
  const up = new Int32Array(n).map((_, i) => i), find = (i) => { while (up[i] !== i) i = up[i] = up[up[i]]; return i; };
  const at = new Map(); for (let i = 0; i < n; i++) { const k = `${Math.round(P[3 * i] * 50)},${Math.round(P[3 * i + 1] * 50)},${Math.round(P[3 * i + 2] * 50)}`, j = at.get(k); if (j === undefined) at.set(k, i); else up[find(i)] = find(j); }
  for (let t = 0, m = ix ? ix.length : n; t < m; t += 3) { const a = find(ix ? ix[t] : t); up[find(ix ? ix[t + 1] : t + 1)] = a; up[find(ix ? ix[t + 2] : t + 2)] = a; }
  const sum = new Map(); for (let i = 0; i < n; i++) { const r = find(i), s = sum.get(r) || [0, 0, 0, 0]; s[0] += P[3 * i]; s[1] += P[3 * i + 1]; s[2] += P[3 * i + 2]; s[3]++; sum.set(r, s); }
  // nearest cloth vertex to the middle of each piece
  const cell = 20, grid = new Map(), C = cloth.map((g) => g.getAttribute('position')); // the arrays are rewritten in place, so keep the attributes and a copy of the start
  const start = C.map((c) => c.array.slice());
  start.forEach((a, k) => { for (let i = 0; i < a.length / 3; i++) { const key = `${Math.floor(a[3 * i] / cell)},${Math.floor(a[3 * i + 1] / cell)},${Math.floor(a[3 * i + 2] / cell)}`; let l = grid.get(key); if (!l) grid.set(key, l = []); l.push([k, i]); } });
  const own = new Map();
  for (const [r, s] of sum) {
    const c = [s[0] / s[3], s[1] / s[3], s[2] / s[3]], g = c.map((x) => Math.floor(x / cell)); let best = null, d0 = Infinity;
    for (let R = 1; R <= 4 && !best; R++) for (let x = -R; x <= R; x++) for (let y = -R; y <= R; y++) for (let z = -R; z <= R; z++) for (const q of grid.get(`${g[0] + x},${g[1] + y},${g[2] + z}`) || []) { const a = start[q[0]], i = 3 * q[1], d = (a[i] - c[0]) ** 2 + (a[i + 1] - c[1]) ** 2 + (a[i + 2] - c[2]) ** 2; if (d < d0) { d0 = d; best = q; } }
    own.set(r, best);
  }
  // a long thing such as the tape of a zip bends with the cloth, so each of its points holds on by itself
  const size = new Map(); for (let i = 0; i < n; i++) { const r = find(i), b = size.get(r) || [1e9, 1e9, 1e9, -1e9, -1e9, -1e9]; for (let k = 0; k < 3; k++) { b[k] = Math.min(b[k], P[3 * i + k]); b[k + 3] = Math.max(b[k + 3], P[3 * i + k]); } size.set(r, b); }
  const long = new Set([...size].filter(([, b]) => Math.hypot(b[3] - b[0], b[4] - b[1], b[5] - b[2]) > 40).map(([r]) => r)), nearest = (c) => { const g = c.map((x) => Math.floor(x / cell)); let best = null, d0 = Infinity; for (let x = -1; x <= 1; x++) for (let y = -1; y <= 1; y++) for (let z = -1; z <= 1; z++) for (const q of grid.get(`${g[0] + x},${g[1] + y},${g[2] + z}`) || []) { const a = start[q[0]], i = 3 * q[1], d = (a[i] - c[0]) ** 2 + (a[i + 1] - c[1]) ** 2 + (a[i + 2] - c[2]) ** 2; if (d < d0) { d0 = d; best = q; } } return best; };
  const who = Array.from({ length: n }, (_, i) => (long.has(find(i)) && nearest([P[3 * i], P[3 * i + 1], P[3 * i + 2]])) || own.get(find(i)));
  /** moves it, and says how far (mm) the cloth under it still is from where it ends up: nine tenths of it is nearer than this */
  const few = Math.max(1, Math.floor(n / 400)); return () => { const d = []; for (let i = 0; i < n; i += few) { const q = who[i]; if (!q) continue; const a = C[q[0]].array, b = start[q[0]], k = 3 * q[1]; d.push(Math.hypot(a[k] - b[k], a[k + 1] - b[k + 1], a[k + 2] - b[k + 2])); } d.sort((x, y) => x - y); for (let i = 0; i < n; i++) { const q = who[i]; if (!q) continue; const a = C[q[0]].array, b = start[q[0]], k = 3 * q[1]; P[3 * i] = rest[3 * i] + a[k] - b[k]; P[3 * i + 1] = rest[3 * i + 1] + a[k + 1] - b[k + 1]; P[3 * i + 2] = rest[3 * i + 2] + a[k + 2] - b[k + 2]; } pos.needsUpdate = true; return d[Math.floor(d.length * 0.9)] || 0; };
}
