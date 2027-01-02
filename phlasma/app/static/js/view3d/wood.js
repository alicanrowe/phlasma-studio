// Wood, worked out at every pixel from its place inside the solid, in mm at true size. Nothing is wrapped round the part: a face shows whatever it cuts through,
// so a long face has long grain, a cut end has the rings, and the two meet at the corner as they do in a real board. No picture files.
import { Color, MeshPhysicalMaterial, Vector3 } from '/vendor/three.module.js';
import { NEAR, NEAR_ENV, TAPS, soften } from './studio.js';

const NOISE = `
float wd_h(vec3 p){ p = fract(p * vec3(0.1031, 0.1030, 0.0973)); p += dot(p, p.yxz + 33.33); return fract((p.x + p.y) * p.z); }
float wd_n(vec3 p){ vec3 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(mix(wd_h(i), wd_h(i + vec3(1,0,0)), f.x), mix(wd_h(i + vec3(0,1,0)), wd_h(i + vec3(1,1,0)), f.x), f.y), mix(mix(wd_h(i + vec3(0,0,1)), wd_h(i + vec3(1,0,1)), f.x), mix(wd_h(i + vec3(0,1,1)), wd_h(i + vec3(1,1,1)), f.x), f.y), f.z); }
float wd_1(float x){ float i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f); return mix(wd_h(vec3(i, 1.7, 9.2)), wd_h(vec3(i + 1.0, 1.7, 9.2)), f); }
vec3 wd_tilt(vec3 p, vec3 n, float h, float face){ vec3 sx = dFdx(p), sy = dFdy(p), r1 = cross(sy, n), r2 = cross(n, sx); float det = dot(sx, r1) * face; return normalize(abs(det) * n - sign(det) * (dFdx(h) * r1 + dFdy(h) * r2)); }`;

/* White oak (Quercus alba), from photographs of planed flat-sawn, quarter-sawn and end-grain samples. Ring-porous: each year starts with a band of wide open pores, which reads as a darker, coarse,
   feathery stripe, and ends in dense smooth wood. Broad rays run from the middle of the tree outwards: short dark lines on a flat-sawn face, pale shining flecks on a quarter-sawn one, thin pale spokes on a cut end. */
const OAK = `
  // the heart of the tree lies outside the piece, behind its widest face, so that face is flat-sawn
  vec2 drift = vec2(wd_1(z * 0.0065 + 3.0) - 0.5, wd_1(z * 0.0055 + 41.0) - 0.5) * vec2(14.0, 9.0);
  vec2 c = vec2(w.x + uSeed.y * uDim.x, w.y + 0.5 * uDim.y + uHeart) + drift + vec2(0.010, 0.050) * z;
  float R = length(c), th = atan(c.x, c.y);
  R += (wd_n(vec3(th * 4.0, z * 0.0055, 2.0)) - 0.5) * 6.0 + (wd_n(vec3(th * 26.0, z * 0.016, R * 0.02)) - 0.5) * 0.9;
  float year = R / 2.9 + 1.5 * wd_1(R * 0.10) + 0.6 * wd_1(R * 0.27 + 7.0), f = fract(year), yw = fwidth(year), px = length(fwidth(vec3(w, z)));
  vec2 rh = c / max(length(c), 1e-3);                                       // the way out from the heart
  float endK = smoothstep(0.45, 0.85, abs(oN.z)), quarter = abs(dot(oN.xy, vec2(rh.y, -rh.x))), flatK = abs(dot(oN.xy, rh));
  // the long streaks of the fibre itself
  float fine = wd_n(vec3(w * 3.4, z * 0.045)) * 0.55 + wd_n(vec3(w * 7.5 + 9.0, z * 0.10)) * 0.45 - 0.5, broad = wd_n(vec3(w * 0.055 + 5.0, z * 0.004)) - 0.5, mid = wd_n(vec3(w * 0.9 + 15.0, z * 0.014)) - 0.5;
  // open pores: tubes along the grain, so a dash on a long face and a dot on a cut end. Wide and crowded at the start of the year, then few
  float feather = (fine * 0.9 + mid * 0.5) * 0.55, start = smoothstep(0.0, 0.05 + yw, f) * (1.0 - smoothstep(0.24, 0.62, f + feather)), show = 1.0 - smoothstep(0.35, 1.1, yw); start = mix(0.36, start, show);
  float tube = wd_n(vec3(w * 4.6 + 31.0, z * 0.085)), dash = smoothstep(0.60, 0.74, tube) * start + 0.25 * smoothstep(0.74, 0.84, tube) * (1.0 - start), near = 1.0 - smoothstep(0.35, 1.1, px); dash = mix(0.26 * start, dash, near);
  dash *= uOpen; float flame = uOpen * endK * (1.0 - start) * smoothstep(0.50, 0.72, wd_n(vec3(th * 300.0, year * 2.2, 3.0))) * near;                          // on a cut end the dense wood is broken into small dark flames
  // rays: thin sheets that stand on the grain and point at the heart. Each is a few centimetres tall and comes and goes along the way out
  float ray = 0.0, fleck = 0.0;
  for (int k = 0; k < 2; k++) { float q = float(k), N = k == 0 ? 19.0 : 47.0, a = th * N + 11.3 * q + 0.9 * (wd_n(vec3(R * 0.05, z * 0.022, 7.0 + q)) - 0.5), i = floor(a), s = wd_h(vec3(i, 5.0 + q, 1.0)), tall = z / (17.0 + 16.0 * s) + 7.0 * s, out_ = R / (26.0 + 22.0 * s) + 5.0 * s, on = step(0.42, wd_h(vec3(i, floor(tall), floor(out_) * (1.0 - 0.999 * endK))));
    float ends = smoothstep(0.0, 0.22, fract(tall)) * smoothstep(1.0, 0.74, fract(tall)); ends = mix(ends * smoothstep(0.0, 0.14, fract(out_)) * smoothstep(1.0, 0.84, fract(out_)), 1.0, endK);
    float d = abs(fract(a) - (0.3 + 0.4 * s)) / N * R, wide = (k == 0 ? 0.17 : 0.085) * (0.35 + 0.65 * ends), aw = max(fwidth(a) / N * R, 1e-4), hit = clamp((wide - d) / aw + 0.5, 0.0, 1.0) * min(1.0, 2.0 * wide / aw + 0.25) * step(fwidth(a), 0.8);
    ray = max(ray, hit * on * ends); float m = (0.9 + 0.5 * s) * ends; fleck = max(fleck, k == 0 ? on * smoothstep(m, m * 0.55, d * (1.0 + 2.0 * wd_n(vec3(R * 0.5, z * 0.6, i)))) * ends : 0.0); }
  ray *= uOpen; fleck *= uOpen * smoothstep(0.90, 0.985, quarter) * (1.0 - endK);
  vec3 late = vec3(0.515, 0.322, 0.156), early = vec3(0.360, 0.204, 0.088), pore = vec3(0.105, 0.056, 0.024), pale = vec3(0.60, 0.415, 0.235);
  vec3 wood = mix(late, early, clamp(start * 0.78 + 0.12 * wd_h(vec3(floor(year), 3.0, 3.0)), 0.0, 1.0));
  wood *= 1.0 + 0.26 * fine * mix(1.0, 0.5, endK) + 0.16 * mid + 0.30 * broad; wood.b *= 1.0 - 0.10 * broad;
  wood = mix(wood, pore, dash * mix(0.62, 0.80, endK));
  wood = mix(wood, wood * vec3(0.66, 0.60, 0.54), flame); wood *= 1.0 - 0.34 * endK * start * show;
  wood = mix(wood, vec3(0.165, 0.088, 0.038), ray * flatK * (1.0 - endK) * 0.78);           // flat-sawn: dark lines
  wood = mix(wood, pale, fleck * 0.55);                                                          // quarter-sawn: pale flecks
  wood = mix(wood, wood * vec3(0.63, 0.57, 0.51), endK); wood = mix(wood, vec3(0.44, 0.285, 0.15), ray * endK * 0.55); // a cut end drinks the oil and goes darker; its rays stay pale
  float rough = mix(0.47, 0.66, endK) + 0.16 * dash - 0.13 * fleck + 0.05 * start, relief = -0.10 * dash * near - 0.02 * start + 0.012 * fine;`;

/* Birch plywood, after the makers' own section: veneers 1.4 mm thick glued crosswise, 13 to an 18 mm sheet, and sheets glued face to face when the part is thicker than one. The faces are peeled birch: pale, close and nearly plain. */
const PLY = `
  float h = (w.y + 0.5 * uDim.y) / uPly.x, sheet = floor(h), e = fract(h) * uPly.y, n = floor(e), v = fract(e), lw = fwidth(h) * uPly.y, px = length(fwidth(vec3(w, z))), faceK = smoothstep(0.80, 0.95, abs(oN.y));
  float cross_ = mod(n, 2.0), id = n + sheet * 17.0, turn = wd_h(vec3(id, 4.0, 8.0));
  vec2 along = vec2(z, w.x), lay = mix(along, along.yx, cross_) + 37.0 * turn;                // x: along the fibres of this layer
  float cut = mix(abs(oN.z), abs(oN.x), cross_); cut = smoothstep(0.35, 0.85, cut);            // how much of it is seen end on
  float seen = 1.0 - smoothstep(0.35, 0.95, lw), near = 1.0 - smoothstep(0.35, 1.0, px);
  float fibre = wd_n(vec3(lay.x * 0.05, lay.y * 2.4, w.y * 2.4)) - 0.5, speck = smoothstep(0.66, 0.80, wd_n(vec3(lay.x * mix(0.22, 3.4, cut), lay.y * 3.4, w.y * 3.4 + 9.0)));
  vec3 side = vec3(0.560, 0.400, 0.235) * (0.94 + 0.16 * turn), end_ = vec3(0.265, 0.160, 0.082) * (0.90 + 0.25 * turn), edge = mix(side, end_, cut); edge *= 1.0 + 0.24 * fibre * near; edge = mix(edge, edge * 0.55, speck * near * mix(0.35, 0.55, cut));
  float glue = 1.0 - smoothstep(0.05, 0.05 + max(lw, 0.05), min(v, 1.0 - v)); edge = mix(edge, vec3(0.115, 0.062, 0.030), glue * 0.62 * min(1.0, 0.25 / max(lw, 0.05)));
  float gap = step(0.82, wd_h(vec3(floor(lay.y / 55.0), id, 6.0))) * smoothstep(1.3, 0.9, abs(fract(lay.y / 55.0) * 55.0 - 20.0 - 20.0 * turn)) * step(0.5, n) * step(n, uPly.y - 1.5); edge = mix(edge, vec3(0.05, 0.028, 0.014), gap * 0.75 * seen * (1.0 - cut)); // where two strips of an inner layer didn't quite meet
  edge = mix(vec3(0.405, 0.272, 0.150), edge, seen);
  // the face: one peeled sheet. Its figure is the years unrolled: broad, soft, wandering. Every face was peeled somewhere else, so no two show the same piece of it
  { float leaf = floor(w.y * 0.37 + 0.19) + 50.0 * step(0.0, oN.y); w.x += 190.0 * wd_h(vec3(leaf, 2.0, 7.0)); z += 700.0 * wd_h(vec3(leaf, 9.0, 4.0)); }
  float wave = w.x * 0.055 + 2.6 * wd_n(vec3(w.x * 0.012, z * 0.0045, 2.0)) + 0.5 * wd_n(vec3(w.x * 0.05, z * 0.014, 6.0)), year = smoothstep(0.55, 0.98, abs(fract(wave) * 2.0 - 1.0)), silk = wd_n(vec3(w.x * 1.5, 1.0, z * 0.030)) * 0.6 + wd_n(vec3(w.x * 4.0, 4.0, z * 0.06)) * 0.4 - 0.5, cloud = wd_n(vec3(w.x * 0.03, 8.0, z * 0.010)) - 0.5;
  float pin = smoothstep(0.78, 0.88, wd_n(vec3(w.x * 2.6, 7.0, z * 0.20))) * near; vec3 top = mix(vec3(0.640, 0.475, 0.300), vec3(0.520, 0.350, 0.195), 0.55 * year); top *= 1.0 + 0.20 * silk + 0.16 * cloud; top = mix(top, top * vec3(0.62, 0.52, 0.42), pin * 0.55);
  vec3 wood = mix(edge, top, faceK); float rough = mix(mix(0.56, 0.70, cut), 0.46, faceK), relief = mix(-0.05 * glue * seen - 0.03 * speck * near - 0.25 * gap * seen * (1.0 - cut), 0.01 * silk, faceK);`;

// The other woods are drawn from the same board, in their own colour, with the pores and rays each has: [colour over white oak's, how much of oak's pores and rays is left]. By eye, from photographs of planed boards
const KIN = { white_oak: [1, 1, 1, 1], red_oak: [1.06, 0.92, 0.88, 1], ash: [1.32, 1.45, 1.75, 0.75], walnut: [0.36, 0.28, 0.27, 0.45], hard_maple: [1.42, 1.62, 2.05, 0.12], cherry: [0.92, 0.68, 0.58, 0.15], beech: [1.18, 1.14, 1.2, 0.3], yellow_pine: [1.42, 1.42, 1.3, 0.1], white_pine: [1.5, 1.7, 2.0, 0.08],
  yellow_poplar: [1.09, 1.42, 1.47, 0.1], douglas_fir: [1.13, 1.03, 1, 0.08], western_redcedar: [0.78, 0.61, 0.65, 0.06], red_maple: [1.3, 1.45, 1.76, 0.12], yellow_birch: [1.24, 1.29, 1.41, 0.12], hickory: [1.09, 1.1, 1.18, 0.7], basswood: [1.39, 1.65, 2, 0.05], mahogany: [0.61, 0.39, 0.35, 0.55], teak: [0.76, 0.65, 0.53, 0.6], sitka_spruce: [1.35, 1.48, 1.71, 0.06], western_hemlock: [1.26, 1.42, 1.71, 0.06], black_locust: [0.91, 1.03, 0.82, 0.7] };
export const isWood = (id) => id in KIN || id === 'birch_ply';
/** the piece a part is cut from, for a shader: where its grain runs, where the heart of the tree lay, and which piece of the tree it is. That last comes from its own name and size, so two parts in oak are two pieces of oak and never show one and the same patch.
 *  head goes before main; body works out `wood` (the colour), `rough` and `relief` from vObj and vObjN, the place and the normal in the part's own frame */
export function boards(id, fin) {
  const ply = id === 'birch_ply', e = fin.ext, unit = (k) => new Vector3().setComponent(k, 1), order = [0, 1, 2].sort((a, b) => e[b] - e[a]), g = fin.given ? [0, 1, 2].reduce((a, k) => (Math.abs(fin.given[k]) > Math.abs(fin.given[a]) ? k : a), 0) : order[0];
  const [wide, thin] = order.filter((k) => k !== g), T = e[thin], sheets = T > 26 ? Math.max(2, Math.round(T / 18)) : 1, each = T / sheets, plies = Math.max(3, 2 * Math.round((each / 1.4 - 1) / 2) + 1);
  const key = `${id}|${fin.name || ''}|${[...e, ...fin.mid].map((x) => x.toFixed(1)).join()}`, hash = (n) => { let h = n; for (let i = 0; i < key.length; i++) h = Math.imul(h ^ key.charCodeAt(i), 16777619) >>> 0; return ((h ^ (h >>> 13)) % 9973) / 9973; };
  const u = { uSeed: { value: new Vector3(420 * hash(2166136261), 0.34 * (hash(7919) - 0.5), 0) }, uW: { value: unit(wide) }, uT: { value: unit(thin) }, uG: { value: unit(g) }, uMid: { value: new Vector3(...fin.mid) }, uDim: { value: new Vector3(e[wide], T, e[g]) }, uHeart: { value: Math.max(62, 0.6 * T) }, uPly: { value: new Vector3(each, plies, 0) }, uTint: { value: new Vector3(...(KIN[id] || KIN.white_oak)) }, uOpen: { value: (KIN[id] || KIN.white_oak)[3] } };
  const head = `uniform vec3 uW, uT, uG, uMid, uDim, uPly, uTint, uSeed; uniform float uHeart, uOpen;${NOISE}`, body = `vec3 q = vObj - uMid, o_ = normalize(vObjN), oN = vec3(dot(o_, uW), dot(o_, uT), dot(o_, uG)); vec2 w = vec2(dot(q, uW), dot(q, uT)); float z = dot(q, uG) + uSeed.x;${ply ? PLY : OAK}\n`;
  return { u, head, body, ply };
}
/** fin: finishOf's answer, for the size of the stock and, when the run gives one, the way its grain runs. Left to itself the grain follows the longest side of the block the part is cut from */
export function wood(id, fin) {
  const ply = id === 'birch_ply';
  const mat = new MeshPhysicalMaterial({ color: new Color(1, 1, 1), metalness: 0, roughness: 0.5, specularIntensity: 0.42 }), { u, head, body } = boards(id, fin);
  mat.userData.wood = true; mat.customProgramCacheKey = () => `phlasma-wood-${ply}`;
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u, NEAR, { uTaps: TAPS }); soften(sh);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vObj, vObjN, vPhW;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvObj = position; vObjN = normal; vPhW = (modelMatrix * vec4(position, 1.0)).xyz;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying vec3 vObj, vObjN, vPhW; uniform vec3 uMidW; uniform float uInv; float wdRough, wdRelief;${head}`)
      .replace('#include <envmap_physical_pars_fragment>', NEAR_ENV.replace(' + vPhO', ''))
      .replace('#include <color_fragment>', `{ ${body}
        diffuseColor.rgb = max(wood * uTint, 0.0); wdRough = rough; wdRelief = relief; }`)
      .replace('#include <roughnessmap_fragment>', 'float roughnessFactor = clamp(wdRough, 0.2, 1.0);')
      .replace('#include <normal_fragment_maps>', 'normal = wd_tilt(-vViewPosition, normal, wdRelief, faceDirection);');
  };
  return mat;
}
