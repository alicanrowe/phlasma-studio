// The photographer's studio: softboxes for metal to reflect, a dark floor with a contact shadow, and the surfaces themselves. All neutral.
import {
  AlwaysStencilFunc, EqualStencilFunc, IncrementStencilOp, ReplaceStencilOp,
  BackSide, Color, DirectionalLight, DoubleSide, FrontSide, Group, HalfFloatType, LinearFilter, Mesh, MeshBasicMaterial, MeshDepthMaterial, MeshPhysicalMaterial, OrthographicCamera, PMREMGenerator, PlaneGeometry,
  Scene, ShaderChunk, ShaderMaterial, SphereGeometry, Vector2, Vector3, WebGLRenderTarget,
} from '/vendor/three.module.js';
import { isWood, wood } from './wood.js';

/** softboxes painted on the inside of a sphere. Z is up; +Y points away from the camera, because the lights follow it round. */
export function studioLight(renderer) {
  const sky = new ShaderMaterial({
    side: BackSide, depthWrite: false, toneMapped: false,
    vertexShader: 'varying vec3 d; void main(){ d = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader: `varying vec3 d;
      // a softbox: a rectangle facing the middle, with feathered edges and a hotter centre
      float box(vec3 n, vec3 c, vec2 half_, float soft, float roll){
        c = normalize(c); float f = dot(n, c); if (f <= 0.02) return 0.0;
        vec3 u = normalize(cross(vec3(0.0,0.0,1.0) + 1e-4, c)), v = cross(c, u);
        vec2 p = vec2(dot(n,u), dot(n,v)) / f; p = mat2(cos(roll), -sin(roll), sin(roll), cos(roll)) * p;
        vec2 e = smoothstep(half_ + soft, half_ - soft, abs(p));
        return e.x * e.y * (0.72 + 0.28 * exp(-dot(p, p) * 1.4));
      }
      // a big panel lit from one end, so a flat face shows a slow falloff instead of one flat grey
      float panel(vec3 n, vec3 c, vec2 half_, float soft, float roll, vec2 fall){
        c = normalize(c); float f = dot(n, c); if (f <= 0.02) return 0.0;
        vec3 u = normalize(cross(vec3(0.0,0.0,1.0) + 1e-4, c)), v = cross(c, u);
        vec2 p = vec2(dot(n,u), dot(n,v)) / f; p = mat2(cos(roll), -sin(roll), sin(roll), cos(roll)) * p;
        vec2 e = smoothstep(half_ + soft, half_ - soft, abs(p));
        float g = clamp(0.5 + 0.5 * dot(p / half_, fall), 0.0, 1.0);
        return e.x * e.y * mix(0.06, 1.0, g * g);
      }
      void main(){
        vec3 n = normalize(d);
        float L = 0.028 + 0.05 * smoothstep(-0.3, 1.0, n.z);
        // two long walls of light with a slow falloff along them: one behind for faces that look up, one in front for faces that look at us
        float back = atan(n.x, n.y), front = atan(n.x, -n.y), lift = asin(clamp(n.z, -1.0, 1.0));
        L += 0.80 * mix(0.06, 1.0, smoothstep(0.42, -0.70, back + 0.25 * (lift - 0.6))) * smoothstep(-1.25, -0.85, back) * smoothstep(1.1, 0.5, back) * smoothstep(0.10, 0.34, lift) * (1.0 - 0.55 * smoothstep(0.9, 1.5, lift));
        L += 1.25 * mix(0.10, 1.0, pow(smoothstep(0.50, 1.35, front - 0.6 * lift), 1.4)) * smoothstep(0.1, 0.5, front) * smoothstep(1.62, 1.40, front) * smoothstep(-0.75, -0.3, lift) * smoothstep(0.7, 0.25, lift);
        L += 0.50 * box(n, vec3(0.95, 0.35, 0.9), vec2(0.40, 0.55), 0.40, 0.0);      // weaker twin, right
        L += 5.2 * box(n, vec3(-1.0, -0.18, 0.16), vec2(0.13, 0.95), 0.07, 0.0);     // tall strip, left: the crisp line down a round bar
        L += 6.0 * box(n, vec3(1.0, 0.22, 0.12), vec2(0.07, 0.95), 0.05, 0.0);       // rim strip, right
        L += 1.45 * panel(n, vec3(-0.60, -1.0, 0.24), vec2(0.90, 0.95), 0.40, 0.18, vec2(-1.05, 0.90)); // beside the camera, for faces that look at us
        L += 0.16 * box(n, vec3(0.9, -1.0, -0.1), vec2(0.5, 0.9), 0.5, 0.0);         // the far side of the camera: keeps the dark end readable
        L += 0.17 * box(n, vec3(0.25, -1.0, -0.18), vec2(1.0, 0.75), 0.60, 0.0);     // a white card low in front: fills the lower half of whatever stands up
        L *= mix(0.30, 1.0, smoothstep(-0.98, -0.6, n.z));
        gl_FragColor = vec4(vec3(L), 1.0);
      }`,
  });
  const scene = new Scene();
  const ball = new Mesh(new SphereGeometry(10, 64, 32), sky);
  scene.add(ball);
  const pm = new PMREMGenerator(renderer);
  const rt = pm.fromScene(scene, 0.012);
  pm.dispose(); ball.geometry.dispose(); sky.dispose();
  return rt.texture;
}

/** extra lamps for cloth and leather, which are dark and have no mirror to catch the softboxes: two from behind for the outline, one from the side for the folds */
export function rimLamps() { return [[-1.0, 0.75, 0.55, 5.2], [1.0, 0.6, 0.5, 4.6], [-0.75, -0.55, 0.75, 0.9]].map(([x, y, z, power]) => { const l = new DirectionalLight(0xffffff, power); l.userData.dir = [x, y, z]; l.visible = false; return l; }); }
/** three high lamps. Their overlapping shadows stand in for the soft dark where one part meets another. */
export function lamps() {
  return [[-0.55, 0.5, 1.5, 0.34], [0.5, 0.1, 1.5, 0.16], [-0.05, -0.5, 1.5, 0.18]].map(([x, y, z, power]) => {
    const l = new DirectionalLight(0xffffff, power);
    l.castShadow = true; l.userData.dir = [x, y, z];
    l.shadow.mapSize.set(2048, 2048); l.shadow.radius = 15; l.shadow.bias = -0.0008;
    return l;
  });
}

/** wide, even shadow edges: many fixed samples over a disc, so there is no grain and no stair where one part shades another */
const SOFT = ShaderChunk.shadowmap_pars_fragment.replace(/float phi = interleavedGradientNoise[\s\S]*?\) \* 0\.2;/, 'shadow = 0.0; for (int i = 0; i < uTaps; i++) shadow += texture(shadowMap, vec3(shadowCoord.xy + vogelDiskSample(i, uTaps, 0.4) * radius, shadowCoord.z)); shadow /= float(uTaps);').replace('#ifdef USE_SHADOWMAP', 'uniform int uTaps;\n#ifdef USE_SHADOWMAP');
/** samples per lamp: 20 for a still picture, fewer while a slow machine is moving it */
export const TAPS = { value: 20 };
/** three would look the shadows up once for each lamp and the metal again for what it reflects: here the metal looks once */
const ONCE = ShaderChunk.lights_fragment_begin.replace(/#if defined\( USE_SHADOWMAP \) && \( UNROLLED_LOOP_INDEX < NUM_DIR_LIGHT_SHADOWS \)/g, '#if 0');
export const soften = (sh) => { sh.uniforms.uTaps = TAPS; sh.fragmentShader = sh.fragmentShader.replace('#include <shadowmap_pars_fragment>', SOFT); };

const GRAIN = `
float ph_h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float ph_n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f); return mix(mix(ph_h(i), ph_h(i+vec2(1,0)), f.x), mix(ph_h(i+vec2(0,1)), ph_h(i+vec2(1,1)), f.x), f.y); }
float ph_streak(vec2 p, float fine){ // long along x, hair-thin across y; each octave fades before it can alias
  float w = length(vec2(dFdx(p.y), dFdy(p.y))) * fine, s = 0.0;
  s += (ph_n(vec2(p.x * 0.35, p.y * 7.0 * fine)) - 0.5) * 0.02 * (1.0 - smoothstep(0.04, 0.16, w));
  s += (ph_n(vec2(p.x * 0.9 + 9.0, p.y * 19.0 * fine)) - 0.5) * 0.16 * (1.0 - smoothstep(0.018, 0.06, w));
  s += (ph_n(vec2(p.x * 2.2 + 31.0, p.y * 47.0 * fine)) - 0.5) * 0.72 * (1.0 - smoothstep(0.010, 0.032, w));
  return s; }`;

/** the softboxes stand near the work, not at infinity: what a face reflects shifts from one end of it to the other, which is what gives flat metal its falloff */
export const NEAR = { uMidW: { value: new Vector3() }, uInv: { value: 0 } };
export const NEAR_ENV = ShaderChunk.envmap_physical_pars_fragment.replace('reflectVec = transformDirectionByInverseViewMatrix( reflectVec, viewMatrix );', (x) => `${x} reflectVec = normalize( reflectVec + ( vPhW - uMidW ) * uInv + vPhO );`);
/** how each way of making a face looks. flat / side: roughness on the wide faces and on the edges; lay: how directional the marks are; mark: how deep */
const FINISH = {
  plate: { mode: 1, flat: 0.30, side: 0.34, lay: 0.30, mark: 0.060 },     // brushed along the sheet, hair-thin; its edges milled clean along their length
  milled: { mode: 1, flat: 0.31, side: 0.33, lay: 0.10, mark: 0.045, mill: 1 }, // cut from a block: the cutter leaves overlapping arcs on every flat face
  scale: { mode: 4, flat: 0.44, side: 0.40, lay: 0, mark: 0.07 },       // hot rolled: the dark skin it left the mill with, cloudy and without a direction
  turned: { mode: 2, flat: 0.27, side: 0.25, lay: 0.60, mark: 0.08 },    // rings round the axis
  ground: { mode: 2, flat: 0.29, side: 0.29, lay: 0.34, mark: 0.045 },  // a grinding wheel: even, fine, no single line stands out
  polished: { mode: 2, flat: 0.13, side: 0.11, lay: 0.15, mark: 0.02 },
  drawn: { mode: 3, flat: 0.20, side: 0.20, lay: 0, mark: 0 },          // wire pulled through a die: smooth and round, one soft line of light along it
  blackoxide: { mode: 2, flat: 0.40, side: 0.38, lay: 0.25, mark: 0.08, color: [0.055, 0.056, 0.060] },
  zinc: { mode: 2, flat: 0.32, side: 0.30, lay: 0.10, mark: 0.03, color: [0.60, 0.61, 0.63] },
  bronze: { mode: 2, flat: 0.23, side: 0.22, lay: 0.55, mark: 0.05, color: [0.60, 0.395, 0.215] },
  painted: { mode: 0, flat: 0.42, side: 0.42, lay: 0, mark: 0.05, metalness: 0, color: [0.018, 0.018, 0.019], coat: 0.35 },
  cast: { mode: 4, flat: 0.42, side: 0.42, lay: 0, mark: 0.022, color: [0.52, 0.525, 0.535] },   // die cast: a fine skin with no direction
  rubber: { mode: 4, flat: 0.80, side: 0.80, lay: 0, mark: 0.06, metalness: 0, color: [0.020, 0.020, 0.021] },
};
const BY_MATERIAL = { '8.8_steel': 'blackoxide', bronze: 'bronze', motor: 'painted', bearing_steel: 'polished', music_wire: 'drawn', nickel: 'polished', zinc: 'zinc', zinc_steel: 'zinc' };

function isRound(geos, axis, c, e) { const u = (axis + 1) % 3, v = (axis + 2) % 3, R = (e[u] + e[v]) / 4; let far = 0; for (const g of geos) { const p = g.getAttribute('position').array; for (let i = 0; i < p.length; i += 3) far = Math.max(far, (p[i + u] - c[u]) ** 2 + (p[i + v] - c[v]) ** 2); } return far > 0 && Math.sqrt(far) < R * 1.06; }
/** the finish of a part and the direction it runs, from what the run says or else from the material and the shape of the box round it */
export function finishOf(part, box, geos = []) {
  const e = [0, 1, 2].map((k) => box.max.getComponent(k) - box.min.getComponent(k)), c = [0, 1, 2].map((k) => (box.max.getComponent(k) + box.min.getComponent(k)) / 2), near = (a, b) => Math.abs(a - b) < 0.03 * Math.max(a, b);
  const order = [0, 1, 2].sort((a, b) => e[a] - e[b]), pair = near(e[0], e[1]) ? 2 : near(e[0], e[2]) ? 1 : near(e[1], e[2]) ? 0 : -1;
  const round = pair >= 0 && isRound(geos, pair, c, e);
  const id = part?.material?.id === 'music_wire' ? 'drawn' : FINISH[part?.finish] ? part.finish : BY_MATERIAL[part?.material?.id] || (round ? 'turned' : 'plate');
  const f = { ...FINISH[id === 'plate' && /^(A36|S235|S275|S355)/i.test(part?.material?.id || '') ? 'scale' : id] }, axis = [0, 0, 0], grain = [0, 0, 0];
  if (f.mode === 2 && !round && (part?.grain || id === 'ground')) f.mode = 1; // a block is finished in straight lines, not rings
  if (f.mode === 1) { const g = part?.grain; if (g && Math.hypot(...g) > 0) { const n = Math.hypot(...g); g.forEach((x, k) => { grain[k] = x / n; }); } else grain[order[2]] = 1; const thin = order.find((k) => Math.abs(grain[k]) < 0.5); axis[thin] = 1; } else axis[pair >= 0 ? pair : order[2]] = 1;
  return { id, ...f, name: part?.id || '', round, axis, grain, mid: c, ext: e, given: part?.grain || null, size: Math.max(...e), cut: part?.cut ?? null, quarter: !!part?.quarter };
}

/** sheet stock, whose cut edge is plainly another surface than its face */
const thin = (e) => { const [a, b] = [...e].sort((x, y) => x - y); return a < 0.4 * b; };
/** a real surface: the run's own colour, metalness and roughness, and the marks the tool left in it */
export function surface(m, cloth = false, fin = null) {
  const mat = new MeshPhysicalMaterial({ color: new Color(...(m?.color || [0.7, 0.7, 0.71])), metalness: m?.metalness ?? 0.9, roughness: m?.roughness ?? 0.4, side: cloth ? DoubleSide : FrontSide });
  if (cloth) { mat.metalness = 0; mat.roughness = m?.double_sided ? m.roughness ?? 0.9 : 0.92; if (m?.double_sided && (m.id === 'leather' || /leather/i.test(m.label || ''))) return hide(mat); if (m?.double_sided && mat.roughness < 0.75) { mat.sheen = 0; return mat; } mat.sheen = 0.5; mat.sheenRoughness = 0.6; mat.sheenColor = new Color(0.35, 0.35, 0.35); return mat; }
  if (!fin) return mat; if (isWood(m?.id)) return wood(m.id, fin);
  const steel = !fin.color && mat.metalness > 0.8 && /steel|^1018|^304|^316|^4140|^A36|^A1008|^S235|^S355|^C45|galvanised/i.test(m?.id || ''); // side by side, steel is the darker of the two and takes a finer grain and a tighter shine; aluminium is pale and soft
  if (steel && fin.id !== 'polished') mat.color.multiplyScalar(0.28); const soft_ = steel && fin.id !== 'polished' ? 0.6 : !fin.color && /^(?:[2567]0\d\d|MIC6|alumin)/i.test(m?.id || '') ? 1.2 : 1; if (soft_ !== 1) fin = { ...fin, flat: fin.flat * soft_, side: fin.side * (soft_ < 1 ? 0.75 : 1.08) };
  if (fin.color) mat.color.setRGB(...fin.color); if (fin.id !== 'bronze') { const c = mat.color, lo = Math.min(c.r, c.g, c.b), hi = Math.max(c.r, c.g, c.b); if (hi - lo < 0.05 * hi) c.setRGB(...Array(3).fill((c.r + c.g + c.b) / 3)); } // grey metal is grey: no tint
  if (fin.metalness != null) mat.metalness = fin.metalness;
  if (fin.coat) { mat.clearcoat = fin.coat; mat.clearcoatRoughness = 0.28; }
  mat.roughness = fin.flat;
  const lay = fin.lay > 0, dark = Math.max(mat.color.r, mat.color.g, mat.color.b) < 0.09;
  if (lay) { mat.anisotropy = fin.lay; mat.defines.USE_UV = ''; }
  const u = { uGrain: { value: 1 }, uAxis: { value: new Vector3(...fin.axis) }, uLay: { value: new Vector3(...fin.grain) }, uMid: { value: new Vector3(...fin.mid) }, uRough: { value: new Vector3(fin.flat, fin.side, fin.mark) }, uMill: { value: fin.mill ? Math.min(0.55 * [...fin.ext].sort((a, b) => a - b)[1], 32) : 0 }, uEdge: { value: fin.mill ? 0.85 : fin.id === 'plate' && thin(fin.ext) ? 0.62 : 0.9 }, uCut: { value: fin.cut ?? 0 }, uQuarter: { value: fin.quarter ? 1 : 0 }, uOwn: { value: 0.32 / (fin.size || 1e9) }, uSeatA: { value: new Vector3(1, 1, 1) }, uSeatB: { value: new Vector3(-1, -1, -1) } };
  mat.userData.seat = (key) => { u.uSeatA.value.set(...key.bbox[0]).addScalar(-0.5); u.uSeatB.value.set(...key.bbox[1]).addScalar(0.5); };
  mat.userData.grain = u.uGrain; mat.userData.fine = steel ? 1.9 : 1.25;
  mat.customProgramCacheKey = () => `phlasma-metal-${fin.mode}-${dark}-${lay}-${fin.cut != null}`;
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u, NEAR, { uTaps: TAPS });
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vObj; varying vec3 vObjN; varying float vUp; varying vec3 vPhW, vPhO; uniform vec3 uMid; uniform float uOwn;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvPhW = (modelMatrix * vec4(position, 1.0)).xyz; vPhO = (vPhW - (modelMatrix * vec4(uMid, 1.0)).xyz) * uOwn; vObj = position; vObjN = normal; vUp = normalize((modelMatrix * vec4(normal, 0.0)).xyz).z;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying vec3 vObj; varying vec3 vObjN; varying float vUp; varying vec3 vPhW, vPhO; uniform vec3 uMidW; uniform float uInv, uMill, uEdge; uniform float uGrain; uniform vec3 uAxis, uLay, uMid, uRough, uSeatA, uSeatB; uniform mat3 normalMatrix; vec3 phDir;${GRAIN}`)
      .replace('#include <envmap_physical_pars_fragment>', NEAR_ENV)
      .replace('#include <shadowmap_pars_fragment>', `${SOFT}\n#include <shadowmask_pars_fragment>`)
      .replace('#include <roughnessmap_fragment>', `vec3 oN = normalize(vObjN), q = vObj - uMid; float end = smoothstep(0.55, 0.8, abs(dot(oN, uAxis))); float ax = dot(q, uAxis); vec3 rad = q - uAxis * ax; float rr = length(rad); rad /= max(rr, 1e-4); vec2 sp; float fine = 1.0;
        #if PH_MODE == 1
          // wide faces: brushed along the sheet. edges: milled along their length, so nothing crosses them
          vec3 run = normalize(cross(uAxis, oN) + 1e-5); vec3 acr = normalize(cross(uAxis, uLay)); sp = end > 0.5 ? vec2(dot(q, uLay), dot(q, acr)) : vec2(dot(q, run), ax); phDir = end > 0.5 ? uLay : run; fine = 1.0;
          if (uMill > 0.0 && max(abs(oN.x), max(abs(oN.y), abs(oN.z))) > 0.999) { // a face mill: each pass leaves arcs of its own radius, and the next pass laps over it
            vec3 mu = uLay - oN * dot(uLay, oN); mu = dot(mu, mu) < 0.2 ? acr - oN * dot(acr, oN) : mu; mu = normalize(mu); vec3 mv = cross(oN, mu); float my = dot(q, mv), mw = uMill * 1.5, mp = (fract(my / mw + 0.5) - 0.5) * mw, mx = sqrt(max(uMill * uMill - mp * mp, 0.0)); sp = vec2(atan(mp, mx) * uMill, dot(q, mu) - mx + 7.0 * floor(my / mw + 0.5)); phDir = mv; fine = 0.7; }
        #elif PH_MODE == 2
          // rings round the axis, except on flanks that don't face outward (gear teeth, keyways): those are cut along it
          vec3 turnN = fwidth(vObjN); bool flank = end < 0.5 && (abs(dot(oN, rad)) < 0.90 || dot(turnN, turnN) < 1e-9); vec3 hoop = normalize(cross(uAxis, rad) + 1e-5); float turnA = atan(dot(q, uAxis.zxy), dot(q, uAxis.yzx));
          sp = flank ? vec2(ax, dot(q, normalize(cross(uAxis, oN) + 1e-5))) : vec2(turnA * 3.0, end > 0.5 ? rr : ax); phDir = flank ? uAxis : hoop; fine = flank ? 1.6 : 1.0;
        #elif PH_MODE == 3
          phDir = normalize(cross(vec3(0.0, 0.0, 1.0), oN) + 1e-4); sp = q.xz; fine = 0.0;
        #else
          phDir = vec3(1.0, 0.0, 0.0); sp = abs(oN.z) > 0.6 ? q.xy : abs(oN.x) > 0.6 ? q.yz : q.xz; fine = 0.0;
        #endif
        #if PH_MODE == 1
          sp *= uGrain; float mark = ph_streak(vec2(sp.x * (end > 0.5 || uMill > 0.0 ? 0.22 : 0.5), sp.y), fine) * mix(0.45, 1.0, max(end, step(0.001, uMill)));
        #elif PH_MODE == 4
          sp *= uGrain; float mark = (ph_n(sp * 9.0) + ph_n(sp * 19.0) - 1.0) * (1.0 - smoothstep(0.02, 0.09, length(fwidth(sp))));
        #else
          sp *= uGrain; float mark = fine > 0.0 ? ph_streak(vec2(sp.x / uGrain * 0.25, sp.y), fine) : 0.0;
          #if PH_MODE == 2
            if (fine > 0.0 && !flank && turnA < -2.0) mark = mix(ph_streak(vec2((turnA + 6.2831853) * 0.75, sp.y), fine), mark, smoothstep(-3.1415927, -2.0, turnA)); // the lines run on across the place where the angle starts again
          #endif
        #endif
        float roughnessFactor = clamp(mix(uRough.y, uRough.x, end) + mark * uRough.z, 0.05, 1.0);
        float bore = PH_MODE == 2 && end < 0.5 ? smoothstep(0.55, 0.85, -dot(oN, rad)) : 0.0; roughnessFactor = mix(roughnessFactor, 0.5, bore); // the inside of a hole sees mostly its own other side, not the lamps`)
      // a wide turned face shows a soft sheen, not the spokes of a compact disc
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
        #if PH_MODE == 2 && defined( USE_ANISOTROPY )
          material.anisotropy *= mix(1.0, 0.12, end); material.alphaT = mix(pow2(material.roughness), 1.0, pow2(material.anisotropy));
        #endif`)
      .replace('#include <normal_fragment_begin>', `#include <normal_fragment_begin>
        #ifdef USE_ANISOTROPY
          { vec3 along = normalize(normalMatrix * phDir); vec3 T = normalize(cross(normal, along)); tbn = mat3(T, cross(normal, T), normal); }
        #endif
        // no cut face is perfectly flat: the marks tip it a little, and a slow wave lets reflections drift
        normal = normalize(normal + normalize(normalMatrix * cross(oN, phDir) + 1e-5) * mark * uRough.z * 0.22 + 0.012 * vec3(ph_n(sp * 0.05 + 3.1) - 0.5, ph_n(sp * 0.065 + 17.7) - 0.5, 0.0));`)
      .replace('#include <lights_fragment_begin>', ONCE)
      // light from overhead is blocked where parts sit on one another, and so is what the metal reflects
      .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>\n#ifdef PH_CUT
 float cutF = max(step(0.995, -oN.y) * step(abs(vObj.y - uCut), 0.02), uQuarter * step(0.995, oN.z) * step(abs(vObj.z), 0.02));
#endif
float lidded = smoothstep(0.35, 0.8, vUp), lit = lidded > 0.0 ? getShadowMask() : 1.0, shut = mix(1.0, 0.66 + 0.34 * lit, lidded); reflectedLight.directDiffuse *= mix(1.0, lit, lidded); reflectedLight.indirectSpecular *= shut * max(0.0, 1.0 + mark * uRough.z * PH_LINES); { reflectedLight.indirectSpecular = mix(reflectedLight.indirectSpecular, material.specularColor * getIBLIrradiance(normal) * RECIPROCAL_PI * (0.25 + 2.3 * pow(saturate(dot(normal, geometryViewDir)), 1.8)) * (1.0 + 0.5 * mark * uRough.z), 0.85 * bore); } // soft, with no bright stripe down it
 { vec3 inA = step(uSeatA, vObj) * step(vObj, uSeatB); float walls = inA.x * inA.y * step(uSeatA.z, vObj.z) * (1.0 - end); reflectedLight.indirectSpecular *= 1.0 - 0.9 * walls; }
 #if PH_DARK
 { float turned = 1.0 - saturate(dot(normal, geometryViewDir)); reflectedLight.indirectSpecular += vec3(0.012 + 0.16 * turned * turned * turned) * (0.45 + 0.55 * smoothstep(-0.5, 0.6, vUp)); } // black things on black: a little light round their outline, or they are lost
 #endif
 reflectedLight.indirectDiffuse *= shut; reflectedLight.directSpecular *= 0.3 * (1.0 - bore); reflectedLight.indirectSpecular /= 1.0 + PH_ROLL * max(reflectedLight.indirectSpecular.r, max(reflectedLight.indirectSpecular.g, reflectedLight.indirectSpecular.b)); // bright reflections roll off as they do on film, so a face turned to a lamp keeps its grain. The lamps are for shadows; the softboxes make the shine
 #if PH_MODE == 1
 { vec3 po = (viewMatrix * vec4(vPhO / 0.32, 0.0)).xyz; float key = 1.15 * po.y - 0.90 * po.x; reflectedLight.indirectSpecular *= max(0.52, key > 0.0 ? 1.0 + 0.16 * (1.0 - exp(-4.0 * key)) : 1.0 + 0.72 * key) * mix(uEdge, 1.0, end) * (1.0 + 2.6 * mark * uRough.z); } // one key light, high on the left: every flat piece is light at that corner and falls off away from it, and its cut edge is the darker surface
 #endif
// a white card fills the dark side: inside a corner the metal is dim, never black
 { vec3 see = normalize(geometryViewDir); float facing = saturate(dot(normal, see)), turned = 1.0 - facing, key = pow(saturate(0.45 + 0.55 * dot(normal, normalize(vec3(-0.50, 0.55, 0.65)))), 2.0), under = pow(saturate(dot(normal, normalize(vec3(0.62, -0.62, 0.48)))), 1.5);
  // one wide soft lamp high on the left gives every face its own tone, whatever it happens to mirror; a second, low on the right, runs along whatever turns away underneath, so nothing sinks into the black
  reflectedLight.indirectSpecular += (1.0 - 0.8 * bore) * shut * ((0.05 + material.specularColor) * 0.085 * key + (0.26 + 0.3 * material.specularColor) * 0.105 * under * clamp(1.0 - 2.2 * vPhO.z, 0.6, 1.4) + (0.06 + material.specularColor) * 0.30 * turned * turned * turned * (0.35 + 0.65 * smoothstep(0.35, -0.5, normal.y)));
  vec3 fill = 0.030 + material.specularColor * (0.06 + 0.02 * vUp); fill *= clamp(1.0 + 1.4 * vPhO.z, 0.75, 1.4); reflectedLight.indirectSpecular += fill * exp(-reflectedLight.indirectSpecular / fill); }
#ifdef PH_CUT
 if (cutF > 0.5) { // where the saw went: milled flat, fine lines at 45 degrees, the light falling off across it and the shade of what stands in front of it. Duller and more even than any face that is really there
   vec2 hp = mat2(0.7071, -0.7071, 0.7071, 0.7071) * q.xz * uGrain; vec3 to = (vPhW - uMidW) * uInv; float fall = clamp(0.66 - 0.36 * to.x + 0.28 * to.z, 0.36, 1.15), shade = mix(0.62, 1.0, getShadowMask()), lines = ph_streak(vec2(hp.x * 0.10, hp.y * 0.8), 1.0);
   reflectedLight.indirectSpecular = diffuseColor.rgb * 0.36 * fall * shade * (1.0 + 0.30 * lines); reflectedLight.directSpecular = vec3(0.0); }
#endif`);
    sh.fragmentShader = `#define PH_MODE ${fin.mode}\n#define PH_DARK ${dark ? 1 : 0}\n#define PH_LINES ${fin.mode === 1 ? '4.5' : '3.0'}\n#define PH_ROLL ${fin.mode === 1 ? '1.30' : '0.55'}\n${fin.cut != null ? '#define PH_CUT\nuniform float uCut, uQuarter;\n' : ''}` + sh.fragmentShader;
  };
  return mat;
}

const BUMP = `
vec3 ph_tilt(vec3 p, vec3 n, vec2 dh, float face){ vec3 sx = dFdx(p), sy = dFdy(p), r1 = cross(sy, n), r2 = cross(n, sx); float det = dot(sx, r1) * face; return normalize(abs(det) * n - sign(det) * (dh.x * r1 + dh.y * r2)); }`;
/** leather, worked out at every pixel from its place on the hide in mm: an even, fine grain and one clean sheen. The folds do the rest.
 *  Nothing repeats, and each scale fades out before it is finer than the picture can carry. */
function hide(mat, wear = 1) {
  mat.defines.USE_UV = ''; mat.roughness = 0.45; mat.sheen = 0; mat.specularIntensity = 0.6; mat.clearcoat = 0.18; mat.clearcoatRoughness = 0.34; // a waxed face over a soft one
  const u = { uWear: { value: wear } };
  mat.userData.hide = true; mat.customProgramCacheKey = () => 'phlasma-hide';
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u, NEAR); soften(sh);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nattribute float rim, _seam; varying float vRim, vSeam; varying vec3 vPhW;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvRim = rim; vSeam = _seam; vPhW = (modelMatrix * vec4(position, 1.0)).xyz;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nvarying vec3 vPhW; varying float vRim, vSeam; uniform vec3 uMidW; uniform float uInv;').replace('#include <envmap_physical_pars_fragment>', NEAR_ENV.replace(' + vPhO', ''));
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nuniform float uWear;${GRAIN}${BUMP}
      float hd_cell(vec2 p){ vec2 i = floor(p), f = fract(p); float a = 9.0, b = 9.0; for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) { vec2 g = vec2(x, y), o = vec2(ph_h(i + g), ph_h(i + g + 37.3)) * 0.85, r = g + o - f; float d = dot(r, r); if (d < a) { b = a; a = d; } else if (d < b) b = d; } return smoothstep(0.0, 0.32, sqrt(b) - sqrt(a)); }
      float hd_fold(vec2 p){ float n = ph_n(p) * 0.65 + ph_n(p * 2.13 + 5.7) * 0.35; return 1.0 - smoothstep(0.0, 0.10, abs(n - 0.5)); }
      float hd_h(vec2 p, vec3 on){ vec2 q = p + 7.0 * vec2(ph_n(p * 0.035) - 0.5, ph_n(p * 0.035 + 19.0) - 0.5);
        float h = on.x > 0.0 ? 0.15 * on.x * hd_cell(q * 0.95) + 0.02 * on.x * ph_n(q * 3.1) : 0.0;             // pebbles, a millimetre across
        if (on.y > 0.0) h += on.y * (0.20 * hd_cell(q * 0.34) - 0.08 * hd_fold(q * vec2(0.11, 0.08)) * ph_n(q * 0.03)); // the larger grain and its fine creases
        return h * uWear; }
      // what sewing and wear do to it, in mm of height: d is how far this place is from the edge of its piece
      float hd_worn(vec2 p, float d){
        float roll = -0.9 * exp(-d * d / 5.0), groove = -0.35 * exp(-pow((d - 5.5) / 2.2, 2.0));                                       // the edge turned under, and the row of stitches pulled down into it
        return (roll + groove) * uWear; }`) // the larger folds are the drape's own: nothing is drawn here that was not simulated
      .replace('#include <roughnessmap_fragment>', `vec2 hp = vUv; float hw = max(length(dFdx(hp)), length(dFdy(hp))); vec3 hon = vec3(1.0 - smoothstep(0.22, 0.60, hw), 1.0 - smoothstep(0.7, 2.0, hw), 1.0);
        float roughnessFactor = clamp(roughness + 0.03 * (1.0 - hon.y) + 0.16 * (ph_n(hp * 0.045 + 2.0) - 0.5) + 0.10 * (ph_n(hp * 0.4) - 0.5) * hon.y, 0.2, 1.0);`)
      .replace('#include <normal_fragment_maps>', `{ float h0 = hd_h(hp, hon), he = max(0.12, hw * 0.8); vec2 hg = vec2(hd_h(hp + vec2(he, 0.0), hon) - h0, hd_h(hp + vec2(0.0, he), hon) - h0) / he; float hb = hd_worn(hp, (1.0 - vRim) * 80.0), turn = smoothstep(0.12, 0.55, abs(dot(normalize(vViewPosition), normal))); vec2 wb = vec2(dFdx(hb), dFdy(hb)) * turn; wb /= 1.0 + length(wb) / (0.55 * hw); hg *= 0.4 + 0.6 * turn; /* seen edge on, a relief finer than the picture would only glitter */ normal = ph_tilt(-vViewPosition, normal, vec2(dot(hg, dFdx(hp)), dot(hg, dFdy(hp))) + wb, faceDirection); }`)
      // black leather shows only what it mirrors: one tall, soft lamp at the left front, whose light slides over every fold, and two narrow ones behind for the outline
      .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>
 { vec3 V = normalize(vViewPosition), N0 = normalize(vNormal) * faceDirection, N1 = normalize(mix(N0, normal, 0.6)), R = reflect(-V, N1); float nv = saturate(abs(dot(N1, V))), F = 0.045 + 0.955 * pow(1.0 - nv, 5.0), az = atan(R.x, R.z), up = smoothstep(-0.85, 0.15, R.y) * (1.0 - 0.45 * smoothstep(0.3, 0.95, R.y));
   // two wide soft lamps, one each side of the camera and nearly alike, so both fronts of a garment read as one hide; a turned edge catches a thin line, a sewn one lies in its seam and is dark there
   float key = exp(-pow((az + 0.95) / 0.42, 2.0)), low = exp(-pow((az - 0.98) / 0.40, 2.0)), back = exp(-pow((abs(az) - 2.2) / 0.45, 2.0)), in_ = (1.0 - vSeam) * 12.0, d_ = (1.0 - vRim) * 80.0, edge = exp(-pow((d_ - 0.8) / 0.8, 2.0)) * smoothstep(2.0, 5.0, in_), pressed = exp(-in_ * in_ / 1.6);
   reflectedLight.indirectSpecular = 0.30 * reflectedLight.indirectSpecular + vec3(F * up * (2.2 * key + 1.5 * low) + 0.75 * min(F, 0.5) * back + 0.16 * edge * (0.4 + 0.6 * up)); reflectedLight.indirectSpecular *= 1.0 - 0.75 * pressed; reflectedLight.indirectDiffuse *= 1.0 - 0.5 * pressed; reflectedLight.directSpecular *= 0.6; }`)
      // where the relief is as fine as the picture, its highlights spread into a sheen instead of glittering
      .replace('#include <lights_physical_fragment>', `#include <lights_physical_fragment>
 { vec3 nx = dFdx(normal), ny = dFdy(normal); float rough = min(0.30, 0.55 * (dot(nx, nx) + dot(ny, ny))); material.roughness = min(1.0, sqrt(material.roughness * material.roughness + rough)); material.clearcoatRoughness = min(1.0, sqrt(material.clearcoatRoughness * material.clearcoatRoughness + rough)); }`);
  };
  return mat;
}
/** how far the cloth is stretched, painted over the cloth itself (mat): where it hangs easy it is plain cloth, and the colour comes in over its folds as it stretches. top: the stretch in % at the warm end */
export function strainSurface(mat, top) {
  over(mat, 'strain', (sh) => {
    sh.uniforms.uTop = { value: top };
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nattribute float _strain; varying float vT;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvT = _strain;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying float vT; uniform float uTop;${RAMP_GLSL}`).replace('#include <tonemapping_fragment>', `#include <tonemapping_fragment>
      { float t = max(vT, 0.0) / uTop, lum = dot(gl_FragColor.rgb, vec3(0.2126, 0.7152, 0.0722)), shade = clamp(0.30 + 1.1 * lum / (0.10 + lum), 0.0, 1.15); gl_FragColor.rgb = mix(gl_FragColor.rgb, ramp(max(t, 0.30)) * shade, smoothstep(0.12, 0.60, t) * 0.92); }`);
  });
  return mat;
}
/** the tailor's form: unbleached linen over a padded body, sewn from panels. mid: [x, y] of its axis, waist: where it is narrowest */
export function linen({ mid = [0, 0], waist = 1000 } = {}) {
  const mat = new MeshPhysicalMaterial({ color: new Color(0.150, 0.146, 0.139), metalness: 0, roughness: 0.93, sheen: 0.35, sheenRoughness: 0.55, sheenColor: new Color(0.3, 0.3, 0.3) }), u = { uForm: { value: new Vector3(mid[0], mid[1], waist) } };
  mat.customProgramCacheKey = () => 'phlasma-linen';
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u); soften(sh);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vObj, vObjN;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvObj = position; vObjN = normal;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying vec3 vObj, vObjN; uniform vec3 uForm;${GRAIN}${BUMP}
      float ln_seam(float d, float w){ d = abs(d); return 1.0 - smoothstep(0.5, 0.9 + w, d); }
      float ln_thread(float x, float y){ float n = ph_n(vec2(y * 0.35, floor(x) * 7.7)); return sqrt(max(0.0, 1.0 - pow(2.0 * fract(x) - 1.0, 2.0))) * (0.7 + 0.6 * n); }`)
      .replace('#include <color_fragment>', `#include <color_fragment>
        vec2 lq = vec2(atan(vObj.x - uForm.x, vObj.y - uForm.y) * 150.0, vObj.z); float lw = max(length(fwidth(vec2(vObj.x + vObj.y, vObj.z))), 1e-3), lz = (vObj.z - uForm.z) / 260.0, lx = abs(vObj.x - uForm.x);
        float near = 1.0 - smoothstep(0.25, 0.75, lw), over = mod(floor(lq.x * 0.9) + floor(lq.y * 0.9), 2.0), weft = ln_thread(lq.y * 0.9, lq.x), warp = ln_thread(lq.x * 0.9, lq.y), cloth = mix(0.82, mix(weft, warp, over), near);
        float slub = (ph_n(vec2(lq.x * 0.035, lq.y * 0.85)) - 0.5) * (1.0 - smoothstep(0.5, 1.6, lw)) + (ph_n(vec2(lq.x * 0.85, lq.y * 0.03 + 50.0)) - 0.5) * (1.0 - smoothstep(0.5, 1.6, lw)) + 0.6 * (ph_n(vec2(lq.x * 0.02, lq.y * 0.28)) - 0.5);
        float panel = 66.0 + (lz > 0.0 ? 30.0 : 8.0) * lz * lz, flank = step(0.35, abs(vObjN.y));
        float seam = max(max(ln_seam(lx, lw) * flank, ln_seam((lx - panel) * max(abs(vObjN.y), 0.3), lw) * flank), max(ln_seam(vObj.y - uForm.y, lw) * step(0.5, abs(vObjN.x)), ln_seam(vObj.z - uForm.z, lw)));
        diffuseColor.rgb *= (0.55 + 0.55 * cloth) * (1.0 + 0.22 * slub) * (1.0 - 0.62 * seam * clamp(1.8 / (0.9 + lw), 0.0, 1.0));`)
      .replace('#include <normal_fragment_maps>', `{ float h = cloth * 0.22 * near; normal = ph_tilt(-vViewPosition, normal, vec2(dFdx(h), dFdy(h)), faceDirection); }`);
  };
  return mat;
}
/** light on the broken edges (edges.js makes the bands): bright only where a bevel there would catch a lamp */
/** bent: the load and bending of a stressed part (stressSurface), which its edges then follow */
export function edgeLight(power = 1, thin = 1, bent = null) {
  return new ShaderMaterial({ transparent: true, depthWrite: false, side: DoubleSide, defines: bent ? { PH_BENT: '' } : {}, uniforms: { ...(bent && { uLoad: bent.uLoad, uBend: bent.uBend }), uRot: EDGE_ROT, uPower: { value: power }, uPx: EDGE_PX, uThin: { value: thin } },
    vertexShader: `attribute vec3 along, f1, f2; attribute float side; uniform float uPx, uThin; varying vec3 N, W; varying float S, H, O;
#ifdef PH_BENT
attribute vec3 _disp; uniform float uLoad, uBend;
#endif
void main(){ vec3 P = position;
#ifdef PH_BENT
 P += _disp * uLoad * uBend;
#endif
 vec4 w = modelMatrix * vec4(P, 1.0); vec3 to = normalize(cameraPosition - w.xyz), d = normalize((modelMatrix * vec4(along, 0.0)).xyz), across = cross(to, d); N = normalize((modelMatrix * vec4(normal, 0.0)).xyz);
      float px = length(cameraPosition - w.xyz) * uPx, s1 = dot((modelMatrix * vec4(f1, 0.0)).xyz, to), s2 = dot((modelMatrix * vec4(f2, 0.0)).xyz, to);
      H = 0.5 * clamp(0.5 / px, 1.5 * uThin, 4.0); O = s1 * s2 < 0.0 ? 0.5 : 1.0; // on the outline itself it is fainter, or the part would look drawn round with a pen. // half its width, in pixels
      float r = s1 <= 0.0 && s2 <= 0.0 ? 0.0 : H + 0.75; S = side * r; w.xyz += across / max(length(across), 1e-4) * side * r * px + to * px * 1.6; W = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`,
    fragmentShader: `varying vec3 N, W; varying float S, H, O; uniform float uRot, uPower, uPx;
      void main(){ vec3 V = normalize(cameraPosition - W), n = normalize(N), R = reflect(-V, n); float c = cos(uRot), s = sin(uRot); R = vec3(c * R.x + s * R.y, -s * R.x + c * R.y, R.z);
        float k = 0.95 * pow(max(0.0, dot(R, normalize(vec3(-0.55, 0.62, 1.0)))), 5.0) + 0.9 * pow(max(0.0, dot(normalize(R.xy + 1e-5), normalize(vec2(-1.0, -0.18)))), 24.0) + 0.9 * pow(max(0.0, dot(normalize(R.xy + 1e-5), normalize(vec2(1.0, 0.22)))), 40.0) + 0.45 * pow(max(0.0, dot(R, normalize(vec3(-0.50, -1.0, 0.24)))), 6.0) + 0.40 * smoothstep(-0.15, -0.75, R.z) + 0.30 * smoothstep(0.45, 0.75, n.z); // the last two: a low lamp, a thin line under whatever stands on the floor, and the broken edge round a face that looks up
        float run = 0.5 + 0.5 * sin(dot(W, vec3(0.9, 1.3, 1.1)) * 0.11 / max(uPx * 400.0, 0.02)) * sin(dot(W, vec3(1.7, -0.8, 0.6)) * 0.07 / max(uPx * 400.0, 0.02)); // a hand or a cutter ran along it, so it takes the light a little differently from place to place
        gl_FragColor = vec4(vec3(1.0), clamp(0.055 + k * (0.42 + 0.34 * run), 0.0, 0.72) * clamp(H + 0.5 - abs(S), 0.0, 1.0) * uPower * O); }` });
}
export const EDGE_PX = { value: 0.001 };
export const EDGE_ROT = { value: 0 };

/** stress painted over the part's own surface (mat): where little happens the metal or the wood is simply there, with its reflections and its grain, and colour comes in over it as the stress rises.
 *  The colour is laid on after the picture's own exposure, so it is the colour of the scale, and takes its light and shade from the material under it.
 *  uLoad runs 0 to 1, uBend is how many times larger than life the bending is drawn, uYield is where the colours turn red: the most this part is allowed */
export function stressSurface(mat, top, limit, pale = false) {
  const u = { uLoad: { value: 1 }, uBend: { value: 0 }, uSpan: { value: top }, uYield: { value: limit || 1e9 }, uTop: { value: top } };
  if (pale) mat.specularIntensity *= 0.7;
  over(mat, `stress-${pale}`, (sh) => {
    Object.assign(sh.uniforms, u); sh.vertexShader = bendIt(sh.vertexShader.replace('#include <common>', `#include <common>
      attribute vec3 _bary, _c0, _c1, _c2; attribute float _c3; varying vec3 vB; flat varying vec3 c0, c1, c2; flat varying float c3;`), 'vB = _bary; c0 = _c0 * uLoad; c1 = _c1 * uLoad; c2 = _c2 * uLoad; c3 = _c3 * uLoad;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>
      varying vec3 vB; flat varying vec3 c0, c1, c2; flat varying float c3; uniform float uSpan, uYield, uTop, uLoad;${RAMP_GLSL}`)
      .replace('#include <tonemapping_fragment>', `#include <tonemapping_fragment>
      { vec3 b = vB, B = b * b; float vS = dot(B * b, c0) + 3.0 * (B.x * (b.y * c1.x + b.z * c2.z) + B.y * (b.z * c1.y + b.x * c2.x) + B.z * (b.x * c1.z + b.y * c2.y)) + 6.0 * b.x * b.y * b.z * c3; // a smooth patch through the solved values, worked out at every pixel
        vS = min(vS, uTop * uLoad); // nowhere hotter than the figure the page quotes
        float w = max(fwidth(vS), 1e-5), hot = smoothstep(-w, w, vS - uYield), t = vS / uSpan, lum = dot(gl_FragColor.rgb, vec3(0.2126, 0.7152, 0.0722));
        ${pale ? 'gl_FragColor.rgb = mix(vec3(lum), gl_FragColor.rgb, 0.62) * 0.66; lum *= 0.9; // wood is nearly the colour of the scale: quieter here, so that gold means stress' : ''}
        vec3 paint = mix(ramp(max(t, 0.34)), lin(${glsl(PAST)}), hot); float much = max(hot, smoothstep(0.10, 0.52, t)) * 0.93, shade = clamp(0.24 + 1.05 * lum / (0.16 + lum), 0.0, 1.12);
        gl_FragColor.rgb = mix(gl_FragColor.rgb, paint * shade, much); }`);
  });
  mat.userData.u = u; return mat;
}
/** what stands round the part a picture is about, in its own material but in the dark half of the light. see: how much of it is there, for one that is looked through. bent: the load and bending it sinks with */
export function company(mat, { light = 0.34, see = 1, bent = null } = {}) {
  over(mat, `company-${!!bent}-${light}`, (sh) => { if (bent) { Object.assign(sh.uniforms, { uLoad: bent.uLoad, uBend: bent.uBend }); sh.vertexShader = bendIt(sh.vertexShader); } sh.fragmentShader = sh.fragmentShader.replace('#include <tonemapping_fragment>', `#include <tonemapping_fragment>\n gl_FragColor.rgb *= ${light.toFixed(3)};`); });
  if (see < 1) { mat.transparent = true; mat.opacity = see; mat.depthWrite = false; } return mat;
}
/** one more step in a material's own shader */
function over(mat, name, f) { const was = mat.onBeforeCompile, key = mat.customProgramCacheKey; mat.onBeforeCompile = (sh, r) => { was?.call(mat, sh, r); f(sh); }; mat.customProgramCacheKey = () => `${key?.call(mat) || ''}|${name}`; }
const bendIt = (v, more = '') => v.replace('#include <common>', '#include <common>\nattribute vec3 _disp; uniform float uLoad, uBend;').replace('#include <begin_vertex>', `#include <begin_vertex>\ntransformed += _disp * uLoad * uBend; ${more}`);
/** the shadow of a stressed part, bent as it is drawn */
export function bentDepth(u) { const m = new MeshDepthMaterial(); m.customProgramCacheKey = () => 'phlasma-bent-depth'; m.onBeforeCompile = (sh) => { Object.assign(sh.uniforms, { uLoad: u.uLoad, uBend: u.uBend }); sh.vertexShader = bendIt(sh.vertexShader); }; return m; }
/** Plain grey metal where little happens, then gold, then orange on the way to the most that is allowed. Past it, one red. */
const RAMP = ['#9c9c9c', '#aca48f', '#d2b36a', '#f2bb45', '#f7a636', '#f58d2b', '#ef7322'], PAST = '#e5140c';
/** how much of the scale is used when it is spread over a part that stays within its limit: none of the warning colours */
export const CALM = 0.55;
function glsl(h) { return `vec3(${[1, 3, 5].map((i) => (parseInt(h.slice(i, i + 2), 16) / 255).toFixed(4)).join(',')})`; }
const RAMP_GLSL = `
      vec3 lin(vec3 c){ return pow(c, vec3(2.2)); }
      vec3 ramp(float t){ t = clamp(t, 0.0, 1.0) * ${(RAMP.length - 1).toFixed(1)}; ${RAMP.slice(0, -1).map((c, i) => `if (t < ${i + 1}.0) return lin(mix(${glsl(c)}, ${glsl(RAMP[i + 1])}, t - ${i}.0));`).join(' ')} return lin(${glsl(RAMP[RAMP.length - 1])}); }`;
/** the same scale for the page, and one red for anything past the point where it bends for good. part: how much of it is used */
export const rampCSS = (yieldAt, part = 1) => { const end = yieldAt > 0 && yieldAt < 1 ? yieldAt : 1, stops = RAMP.map((c, i) => `${c} ${((100 * end * i) / (RAMP.length - 1) / part).toFixed(1)}%`); if (end < 1) stops.push(`${PAST} ${(100 * end).toFixed(1)}%`, `${PAST} 100%`); return `linear-gradient(90deg,${stops.join(',')})`; };
export const RAMP_CSS = rampCSS();

/** a dark matte floor that fades to pure black, holding the shadow the parts press into it */
export class Floor {
  constructor(renderer) {
    this.r = renderer;
    this.group = new Group();
    this.cam = new OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const opt = { type: HalfFloatType, minFilter: LinearFilter, magFilter: LinearFilter };
    this.a = new WebGLRenderTarget(512, 512, opt); this.b = new WebGLRenderTarget(512, 512, opt);
    this.depth = new MeshDepthMaterial({ side: DoubleSide });
    this.depth.onBeforeCompile = (sh) => { sh.fragmentShader = sh.fragmentShader.replace(/gl_FragColor = vec4\( vec3\( 1\.0 - fragCoordZ \), opacity \);/, 'gl_FragColor = vec4(vec3(pow(1.0 - fragCoordZ, 2.2)), 1.0);'); };
    this.blur = new ShaderMaterial({ uniforms: { t: { value: null }, d: { value: new Vector2() } }, depthTest: false, depthWrite: false,
      vertexShader: 'varying vec2 u; void main(){ u = uv; gl_Position = vec4(position.xy * 2.0, 0.0, 1.0); }',
      fragmentShader: 'uniform sampler2D t; uniform vec2 d; varying vec2 u; void main(){ float s = 0.0, w = 0.0; for (int i = -12; i <= 12; i++){ float g = exp(-float(i*i) / 60.0); s += g * texture2D(t, u + d * float(i) / 12.0).r; w += g; } gl_FragColor = vec4(vec3(s / w), 1.0); }' });
    this.quad = new Mesh(new PlaneGeometry(1, 1), this.blur); this.quad.frustumCulled = false;
    this.qs = new Scene(); this.qs.add(this.quad);
    this.mat = new ShaderMaterial({ transparent: true, depthWrite: false, toneMapped: false, uniforms: { t: { value: this.a.texture }, k: { value: 1 }, view: { value: new Vector2(1, 1) }, mid: { value: new Vector2() } },
      vertexShader: 'varying vec2 u; void main(){ u = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
      fragmentShader: `uniform sampler2D t; uniform float k; uniform vec2 view, mid; varying vec2 u; float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233))) * 43758.5453); }
        void main(){ vec2 c = (u - 0.5) * 2.0; float r = length(c); float pool = pow(max(0.0, 1.0 - r * 1.5), 2.0) * 0.065 * k; float sh = clamp(texture2D(t, vec2(1.0 - u.x, u.y)).r * 1.9, 0.0, 1.0);
          vec2 e = (gl_FragCoord.xy - mid) / view * 2.0; pool *= smoothstep(0.92, 0.35, length(e)); // round, and gone well before the edge of the picture: no frame ever shows
          float v = pool * (1.0 - sh); v += (h(gl_FragCoord.xy) - 0.5) / 255.0 * smoothstep(0.0, 0.002, v); gl_FragColor = vec4(vec3(max(v, 0.0)), 1.0); }` });
    this.plane = new Mesh(new PlaneGeometry(1, 1), this.mat); this.plane.renderOrder = -5;
    this.group.add(this.plane);
  }
  /** centre, ground height, size of the thing standing on it */
  place(c, z, size) {
    this.size = size * 3.0; this.h = size * 0.42; this.z = z; this.c = c;
    this.plane.position.set(c.x, c.y, z - size * 0.0015); this.plane.scale.set(this.size, this.size, 1);
    const s = this.size / 2;
    Object.assign(this.cam, { left: -s, right: s, top: s, bottom: -s, near: 0, far: this.h });
    this.cam.position.set(c.x, c.y, z - 0.01); this.cam.up.set(0, 1, 0); this.cam.lookAt(c.x, c.y, z + 1); this.cam.updateProjectionMatrix();
  }
  /** the room the part has, in pixels of the picture: the pool of light is gone before its edge */
  look(w, h, k, a) { const u = this.mat.uniforms; u.mid.value.set(((a.x0 + a.x1) / 2) * k, h - ((a.y0 + a.y1) / 2) * k); u.view.value.set(Math.min(w, (a.x1 - a.x0) * k * 1.15), Math.min(h, (a.y1 - a.y0) * k * 1.15)); }
  bake(scene, hide) {
    const was = hide.map((o) => o.visible), bg = scene.background, env = scene.environment;
    hide.forEach((o) => { o.visible = false; }); scene.background = null; scene.overrideMaterial = this.depth;
    const r = this.r, tm = r.toneMapping, col = new Color(); r.getClearColor(col); const al = r.getClearAlpha();
    r.setClearColor(0x000000, 1); r.toneMapping = 0;
    r.setRenderTarget(this.a); r.clear(); r.render(scene, this.cam);
    scene.overrideMaterial = null; hide.forEach((o, i) => { o.visible = was[i]; }); scene.background = bg; scene.environment = env;
    for (const w of [0.035, 0.014]) {
      this.blur.uniforms.t.value = this.a.texture; this.blur.uniforms.d.value.set(w, 0); r.setRenderTarget(this.b); r.render(this.qs, this.cam);
      this.blur.uniforms.t.value = this.b.texture; this.blur.uniforms.d.value.set(0, w); r.setRenderTarget(this.a); r.render(this.qs, this.cam);
    }
    r.setRenderTarget(null); r.toneMapping = tm; r.setClearColor(col, al);
  }
}
/** a part that is only there for company: a faint solid shape, brighter where it turns away, with no lines on it */
/** bent: the load and bending of a stressed part (stressSurface) that this one stands on, and sinks with */
const sunk = (bent) => (bent ? ['attribute vec3 _disp; uniform float uLoad, uBend; ', 'position + _disp * uLoad * uBend', { uLoad: bent.uLoad, uBend: bent.uBend }] : ['', 'position', {}]);
/** body: how much it darkens what stands behind it, so that over a coloured part it is smoked glass and not a white haze */
export const veil = (face = 0.035, rim = 0.34, back = 0, bent = null, body = 0) => new ShaderMaterial({ transparent: true, depthWrite: false, toneMapped: false, uniforms: { uFace: { value: face }, uRim: { value: rim }, uBody: { value: body }, ...sunk(bent)[2] },
  vertexShader: sunk(bent)[0] + 'varying vec3 N, V; void main(){ vec4 w = modelMatrix * vec4(' + sunk(bent)[1] + ', 1.0); N = (modelMatrix * vec4(normal, 0.0)).xyz; V = cameraPosition - w.xyz; gl_Position = projectionMatrix * viewMatrix * w; gl_Position.z += ' + back.toFixed(6) + ' * gl_Position.w; }',
  fragmentShader: 'varying vec3 N, V; uniform float uFace, uRim, uBody; void main(){ vec3 n = normalize(N); float f = 1.0 - abs(dot(n, normalize(V))), a = uFace * (1.0 + 0.8 * n.z) + uRim * f * f * f, A = a + uBody * (1.0 - a); gl_FragColor = vec4(vec3(0.92 * a / max(A, 1e-4)), A); }' });
/** drawn first so that a faint part shows only its nearest skin, never its insides */
export const mask = (back = 0.00002, bent = null) => new ShaderMaterial({ colorWrite: false, uniforms: sunk(bent)[2], vertexShader: sunk(bent)[0] + 'void main(){ vec4 w = modelMatrix * vec4(' + sunk(bent)[1] + ', 1.0); gl_Position = projectionMatrix * viewMatrix * w; gl_Position.z += ' + back.toFixed(6) + ' * gl_Position.w; }', fragmentShader: 'void main(){ gl_FragColor = vec4(0.0); }' });
/** one line round the outside of several meshes taken together. Their filled shape is marked first, then drawn again eight times a little to each side, and only what falls outside it is kept.
 *  A thin dark line outside the grey one keeps it readable where it crosses bright metal.  The first two entries go over the new shape: where the old line would only run along the new outline it is left out, so what is drawn is what changed. Each entry: [order, material, copies, over the new shape] */
export const outline = (renderer) => {
  const px = { value: new Vector2() }, size = new Vector2(), make = (far, tone, mark = null) => { const m = new ShaderMaterial({ transparent: true, depthWrite: false, depthTest: false, side: DoubleSide, colorWrite: !!far && mark === null, toneMapped: false, uniforms: { px },
    vertexShader: `uniform vec2 px; void main(){ gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4(position, 1.0);${far ? ` float a = float(gl_InstanceID) * 0.7853982; gl_Position.xy += vec2(cos(a), sin(a)) * ${far.toFixed(2)} * px * gl_Position.w;` : ''} }`,
    fragmentShader: `void main(){ gl_FragColor = vec4(${tone}); }` }); Object.assign(m, { stencilWrite: true, stencilRef: far ? 0 : 1, stencilFunc: far ? EqualStencilFunc : AlwaysStencilFunc, stencilZPass: far ? IncrementStencilOp : ReplaceStencilOp }); if (mark !== null) Object.assign(m, { stencilRef: mark, stencilFunc: AlwaysStencilFunc, stencilZPass: ReplaceStencilOp }); m.onBeforeRender = () => { renderer.getSize(size); px.value.set(2 / size.x, 2 / size.y); m.uniformsNeedUpdate = true; }; return m; };
  return [[-2, make(3.2, 'vec3(0.0), 0.0', 1), 8, true], [-1, make(0, 'vec3(0.0), 0.0', 0), 1, true], [0, make(0, 'vec3(0.0), 0.0'), 1], [1, make(1.0, 'vec3(0.66), 0.8'), 8], [2, make(2.1, 'vec3(0.0), 0.5'), 8]];
};
