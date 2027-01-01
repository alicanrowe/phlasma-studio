// The photographer's studio: softboxes for metal to reflect, a dark floor with a contact shadow, and the surfaces themselves. All neutral.
import {
  BackSide, Color, DirectionalLight, DoubleSide, FrontSide, Group, HalfFloatType, LinearFilter, Mesh, MeshBasicMaterial, MeshDepthMaterial, MeshPhysicalMaterial, OrthographicCamera, PMREMGenerator, PlaneGeometry,
  Scene, ShaderChunk, ShaderMaterial, SphereGeometry, Vector2, Vector3, WebGLRenderTarget,
} from '/vendor/three.module.js';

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
        L += 1.15 * mix(0.06, 1.0, smoothstep(0.42, -0.70, back + 0.25 * (lift - 0.6))) * smoothstep(-1.25, -0.85, back) * smoothstep(1.1, 0.5, back) * smoothstep(0.10, 0.34, lift) * (1.0 - 0.55 * smoothstep(0.9, 1.5, lift));
        L += 2.5 * mix(0.07, 1.0, pow(smoothstep(0.50, 1.35, front - 0.6 * lift), 1.4)) * smoothstep(0.1, 0.5, front) * smoothstep(1.62, 1.40, front) * smoothstep(-0.75, -0.3, lift) * smoothstep(0.7, 0.25, lift);
        L += 0.50 * box(n, vec3(0.95, 0.35, 0.9), vec2(0.40, 0.55), 0.40, 0.0);      // weaker twin, right
        L += 5.2 * box(n, vec3(-1.0, -0.18, 0.16), vec2(0.13, 0.95), 0.07, 0.0);     // tall strip, left: the crisp line down a round bar
        L += 6.0 * box(n, vec3(1.0, 0.22, 0.12), vec2(0.07, 0.95), 0.05, 0.0);       // rim strip, right
        L += 0.95 * panel(n, vec3(-0.60, -1.0, 0.24), vec2(0.90, 0.95), 0.40, 0.18, vec2(-0.70, 0.62)); // beside the camera, for faces that look at us
        L += 0.16 * box(n, vec3(0.9, -1.0, -0.1), vec2(0.5, 0.9), 0.5, 0.0);         // the far side of the camera: keeps the dark end readable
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

/** three high lamps. Their overlapping shadows stand in for the soft dark where one part meets another. */
export function lamps() {
  return [[-0.55, 0.5, 1.5, 0.34], [0.5, 0.1, 1.5, 0.16], [-0.05, -0.5, 1.5, 0.18]].map(([x, y, z, power]) => {
    const l = new DirectionalLight(0xffffff, power);
    l.castShadow = true; l.userData.dir = [x, y, z];
    l.shadow.mapSize.set(1024, 1024); l.shadow.radius = 9; l.shadow.blurSamples = 14; l.shadow.bias = -0.0012; l.shadow.normalBias = 0.05;
    return l;
  });
}

const GRAIN = `
float ph_h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float ph_n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f); return mix(mix(ph_h(i), ph_h(i+vec2(1,0)), f.x), mix(ph_h(i+vec2(0,1)), ph_h(i+vec2(1,1)), f.x), f.y); }
float ph_streak(vec2 p, float fine){ // long along x, hair-thin across y; each octave fades before it can alias
  float w = length(vec2(dFdx(p.y), dFdy(p.y))) * fine, s = 0.0;
  s += (ph_n(vec2(p.x * 0.35, p.y * 7.0 * fine)) - 0.5) * 0.06 * (1.0 - smoothstep(0.04, 0.16, w));
  s += (ph_n(vec2(p.x * 0.9 + 9.0, p.y * 19.0 * fine)) - 0.5) * 0.45 * (1.0 - smoothstep(0.018, 0.06, w));
  s += (ph_n(vec2(p.x * 2.2 + 31.0, p.y * 47.0 * fine)) - 0.5) * 0.80 * (1.0 - smoothstep(0.008, 0.026, w));
  return s; }`;

/** the softboxes stand near the work, not at infinity: what a face reflects shifts from one end of it to the other, which is what gives flat metal its falloff */
export const NEAR = { uMidW: { value: new Vector3() }, uInv: { value: 0 } };
const NEAR_ENV = ShaderChunk.envmap_physical_pars_fragment.replace('reflectVec = transformDirectionByInverseViewMatrix( reflectVec, viewMatrix );', (x) => `${x} reflectVec = normalize( reflectVec + ( vPhW - uMidW ) * uInv + vPhO );`);
/** how each way of making a face looks. flat / side: roughness on the wide faces and on the edges; lay: how directional the marks are; mark: how deep */
const FINISH = {
  plate: { mode: 1, flat: 0.27, side: 0.42, lay: 0.36, mark: 0.085 },     // brushed along the sheet, its edge cut by a waterjet
  turned: { mode: 2, flat: 0.27, side: 0.25, lay: 0.60, mark: 0.08 },    // rings round the axis
  ground: { mode: 2, flat: 0.29, side: 0.29, lay: 0.34, mark: 0.045 },  // a grinding wheel: even, fine, no single line stands out
  polished: { mode: 2, flat: 0.13, side: 0.11, lay: 0.15, mark: 0.02 },
  drawn: { mode: 3, flat: 0.24, side: 0.24, lay: 0.50, mark: 0.10 },     // wire and bar pulled through a die
  blackoxide: { mode: 2, flat: 0.40, side: 0.38, lay: 0.25, mark: 0.08, color: [0.055, 0.056, 0.060] },
  zinc: { mode: 2, flat: 0.32, side: 0.30, lay: 0.10, mark: 0.03, color: [0.60, 0.61, 0.63] },
  bronze: { mode: 2, flat: 0.27, side: 0.30, lay: 0.30, mark: 0.012, color: [0.62, 0.325, 0.12] },
  painted: { mode: 0, flat: 0.42, side: 0.42, lay: 0, mark: 0.05, metalness: 0, color: [0.018, 0.018, 0.019], coat: 0.35 },
  cast: { mode: 4, flat: 0.44, side: 0.44, lay: 0, mark: 0.10, color: [0.52, 0.525, 0.535] },   // die cast: a fine skin with no direction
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
  const f = { ...FINISH[id] }, axis = [0, 0, 0], grain = [0, 0, 0];
  if (f.mode === 2 && !round && (part?.grain || id === 'ground')) f.mode = 1; // a block is finished in straight lines, not rings
  if (f.mode === 1) { const g = part?.grain; if (g && Math.hypot(...g) > 0) { const n = Math.hypot(...g); g.forEach((x, k) => { grain[k] = x / n; }); } else grain[order[2]] = 1; const thin = order.find((k) => Math.abs(grain[k]) < 0.5); axis[thin] = 1; } else axis[pair >= 0 ? pair : order[2]] = 1;
  return { id, ...f, axis, grain, mid: c, size: Math.max(...e), cut: part?.cut ?? null };
}

/** a real surface: the run's own colour, metalness and roughness, and the marks the tool left in it */
export function surface(m, cloth = false, fin = null) {
  const mat = new MeshPhysicalMaterial({ color: new Color(...(m?.color || [0.7, 0.7, 0.71])), metalness: m?.metalness ?? 0.9, roughness: m?.roughness ?? 0.4, side: cloth ? DoubleSide : FrontSide });
  if (cloth) { mat.metalness = 0; mat.roughness = m?.double_sided ? m.roughness ?? 0.9 : 0.92; if (m?.double_sided && mat.roughness < 0.75) { mat.sheen = 0; return mat; } mat.sheen = 0.5; mat.sheenRoughness = 0.6; mat.sheenColor = new Color(0.35, 0.35, 0.35); return mat; }
  if (!fin) return mat;
  if (fin.color) mat.color.setRGB(...fin.color);
  if (fin.metalness != null) mat.metalness = fin.metalness;
  if (fin.coat) { mat.clearcoat = fin.coat; mat.clearcoatRoughness = 0.28; }
  mat.roughness = fin.flat;
  const lay = fin.lay > 0;
  if (lay) { mat.anisotropy = fin.lay; mat.defines.USE_UV = ''; }
  const u = { uGrain: { value: 1 }, uAxis: { value: new Vector3(...fin.axis) }, uLay: { value: new Vector3(...fin.grain) }, uMid: { value: new Vector3(...fin.mid) }, uRough: { value: new Vector3(fin.flat, fin.side, fin.mark) }, uCut: { value: fin.cut ?? 0 }, uOwn: { value: 0.32 / (fin.size || 1e9) } };
  mat.userData.grain = u.uGrain;
  mat.customProgramCacheKey = () => `phlasma-metal-${fin.mode}-${lay}-${fin.cut != null}`;
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u, NEAR);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vObj; varying vec3 vObjN; varying float vUp; varying vec3 vPhW, vPhO; uniform vec3 uMid; uniform float uOwn;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvPhW = (modelMatrix * vec4(position, 1.0)).xyz; vPhO = (vPhW - (modelMatrix * vec4(uMid, 1.0)).xyz) * uOwn; vObj = position; vObjN = normal; vUp = normalize((modelMatrix * vec4(normal, 0.0)).xyz).z;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying vec3 vObj; varying vec3 vObjN; varying float vUp; varying vec3 vPhW, vPhO; uniform vec3 uMidW; uniform float uInv; uniform float uGrain; uniform vec3 uAxis, uLay, uMid, uRough; uniform mat3 normalMatrix; vec3 phDir;${GRAIN}`)
      .replace('#include <envmap_physical_pars_fragment>', NEAR_ENV)
      .replace('#include <shadowmap_pars_fragment>', '#include <shadowmap_pars_fragment>\n#include <shadowmask_pars_fragment>')
      .replace('#include <roughnessmap_fragment>', `vec3 oN = normalize(vObjN), q = vObj - uMid; float end = smoothstep(0.55, 0.8, abs(dot(oN, uAxis))); float ax = dot(q, uAxis); vec3 rad = q - uAxis * ax; float rr = length(rad); rad /= max(rr, 1e-4); vec2 sp; float fine = 1.0;
        #if PH_MODE == 1
          // wide faces: brushed along the sheet. edges: fine lines through the thickness, as a jet of water leaves them
          vec3 run = normalize(cross(uAxis, oN) + 1e-5); vec3 acr = normalize(cross(uAxis, uLay)); sp = end > 0.5 ? vec2(dot(q, uLay), dot(q, acr)) : vec2(ax, dot(q, run)); phDir = end > 0.5 ? uLay : uAxis; fine = end > 0.5 ? 1.0 : 0.8;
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
          sp *= uGrain; float mark = ph_streak(vec2(sp.x * (end > 0.5 ? 0.22 : 0.7), sp.y), fine) * (end > 0.5 ? 1.0 : 0.45);
        #elif PH_MODE == 4
          sp *= uGrain; float mark = (ph_n(sp * 9.0) + ph_n(sp * 19.0) - 1.0) * (1.0 - smoothstep(0.02, 0.09, length(fwidth(sp))));
        #else
          sp *= uGrain; float mark = fine > 0.0 ? ph_streak(vec2(sp.x / uGrain * 0.25, sp.y), fine) : 0.0;
        #endif
        float roughnessFactor = clamp(mix(uRough.y, uRough.x, end) + mark * uRough.z, 0.05, 1.0);`)
      .replace('#include <normal_fragment_begin>', `#include <normal_fragment_begin>
        #ifdef USE_ANISOTROPY
          { vec3 along = normalize(normalMatrix * phDir); vec3 T = normalize(cross(normal, along)); tbn = mat3(T, cross(normal, T), normal); }
        #endif
        // no cut face is perfectly flat: the marks tip it a little, and a slow wave lets reflections drift
        normal = normalize(normal + normalize(normalMatrix * cross(oN, phDir) + 1e-5) * mark * uRough.z * 0.22 + 0.012 * vec3(ph_n(sp * 0.05 + 3.1) - 0.5, ph_n(sp * 0.065 + 17.7) - 0.5, 0.0));`)
      // light from overhead is blocked where parts sit on one another, and so is what the metal reflects
      .replace('#include <lights_fragment_end>', `#include <lights_fragment_end>\n#ifdef PH_CUT
 float cutF = step(0.995, -oN.y) * step(vObj.y, uCut + 0.02); reflectedLight.indirectSpecular *= mix(1.0, 0.34, cutF); reflectedLight.directSpecular *= mix(1.0, 0.3, cutF);
#endif
float shut = mix(1.0, 0.16 + 0.84 * getShadowMask(), smoothstep(0.35, 0.8, vUp)); reflectedLight.indirectSpecular *= shut; reflectedLight.indirectDiffuse *= shut; reflectedLight.directSpecular *= 0.3; // the lamps are for shadows; the softboxes make the shine`);
    sh.fragmentShader = `#define PH_MODE ${fin.mode}\n${fin.cut != null ? '#define PH_CUT\nuniform float uCut;\n' : ''}` + sh.fragmentShader;
  };
  return mat;
}

/** the small broken edge every finished part has, drawn as a hairline that only lights up where its bevel would catch a lamp */
export function edgeLight(base = 0.12, power = 1) {
  return new ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { uRot: EDGE_ROT, uBase: { value: base }, uPower: { value: power } },
    vertexShader: 'varying vec3 N, W; void main(){ vec4 w = modelMatrix * vec4(position, 1.0); W = w.xyz; N = (modelMatrix * vec4(normal, 0.0)).xyz; gl_Position = projectionMatrix * viewMatrix * w; }',
    fragmentShader: `varying vec3 N, W; uniform float uRot, uBase, uPower;
      void main(){ vec3 V = normalize(cameraPosition - W), R = reflect(-V, normalize(N)); float c = cos(uRot), s = sin(uRot); R = vec3(c * R.x + s * R.y, -s * R.x + c * R.y, R.z);
        float k = 0.95 * pow(max(0.0, dot(R, normalize(vec3(-0.55, 0.62, 1.0)))), 5.0) + 0.9 * pow(max(0.0, dot(normalize(R.xy + 1e-5), normalize(vec2(-1.0, -0.18)))), 24.0) + 0.9 * pow(max(0.0, dot(normalize(R.xy + 1e-5), normalize(vec2(1.0, 0.22)))), 40.0) + 0.45 * pow(max(0.0, dot(R, normalize(vec3(-0.50, -1.0, 0.24)))), 6.0);
        gl_FragColor = vec4(vec3(1.0), clamp(uBase + k * 0.75, 0.0, 0.92) * uPower); }` });
}
export const EDGE_ROT = { value: 0 };

/** stress painted on the part: uLoad runs 0 to 1, uBend is how many times larger than life the bending is drawn */
export function stressSurface(top, yieldMpa) {
  const mat = new MeshPhysicalMaterial({ color: 0xffffff, metalness: 0.0, roughness: 0.55 });
  const u = { uLoad: { value: 1 }, uBend: { value: 0 }, uSpan: { value: top }, uYield: { value: yieldMpa || 1e9 } };
  mat.userData.u = u;
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nattribute vec3 _bary, _disp, _c0, _c1, _c2; attribute float _c3; uniform float uLoad, uBend; varying vec3 vB; flat varying vec3 c0, c1, c2; flat varying float c3;')
      .replace('#include <begin_vertex>', 'vec3 transformed = position + _disp * uLoad * uBend; vB = _bary; c0 = _c0 * uLoad; c1 = _c1 * uLoad; c2 = _c2 * uLoad; c3 = _c3 * uLoad;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying vec3 vB; flat varying vec3 c0, c1, c2; flat varying float c3; uniform float uSpan, uYield;
      vec3 lin(vec3 c){ return pow(c, vec3(2.2)); }
      vec3 ramp(float t){ t = clamp(t, 0.0, 1.0) * ${(RAMP.length - 1).toFixed(1)}; ${RAMP.slice(0, -1).map((c, i) => `if (t < ${i + 1}.0) return lin(mix(${glsl(c)}, ${glsl(RAMP[i + 1])}, t - ${i}.0));`).join(' ')} return lin(${glsl(RAMP[RAMP.length - 1])}); }`)
      .replace('#include <color_fragment>', `vec3 b = vB, B = b * b; float vS = dot(B * b, c0) + 3.0 * (B.x * (b.y * c1.x + b.z * c2.z) + B.y * (b.z * c1.y + b.x * c2.x) + B.z * (b.x * c1.z + b.y * c2.y)) + 6.0 * b.x * b.y * b.z * c3; // a smooth patch through the solved values, worked out at every pixel
        float w = max(fwidth(vS), 1e-5); diffuseColor.rgb = mix(ramp(vS / uSpan), lin(${glsl(PAST)}), smoothstep(-w, w, vS - uYield)) * 0.62;`)
      .replace('#include <emissivemap_fragment>', 'totalEmissiveRadiance += diffuseColor.rgb * 0.85;');
  };
  return mat;
}
const RAMP = ['#5c5d60', '#6e5a4b', '#9c6a3a', '#d6953a', '#f8dc86'], PAST = '#ff2f1f';
function glsl(h) { return `vec3(${[1, 3, 5].map((i) => (parseInt(h.slice(i, i + 2), 16) / 255).toFixed(4)).join(',')})`; }
/** the same scale for the page: grey to straw, and one red for anything past the point where it bends for good */
export const rampCSS = (yieldAt) => { const end = yieldAt > 0 && yieldAt < 1 ? yieldAt : 1, stops = RAMP.map((c, i) => `${c} ${((100 * end * i) / (RAMP.length - 1)).toFixed(1)}%`); if (end < 1) stops.push(`${PAST} ${(100 * end).toFixed(1)}%`, `${PAST} 100%`); return `linear-gradient(90deg,${stops.join(',')})`; };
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
    this.mat = new ShaderMaterial({ transparent: true, depthWrite: false, toneMapped: false, uniforms: { t: { value: this.a.texture }, k: { value: 1 }, view: { value: new Vector2(1, 1) } },
      vertexShader: 'varying vec2 u; void main(){ u = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
      fragmentShader: `uniform sampler2D t; uniform float k; uniform vec2 view; varying vec2 u; float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233))) * 43758.5453); }
        void main(){ vec2 c = (u - 0.5) * 2.0; float r = length(c); float pool = pow(max(0.0, 1.0 - r * 1.6), 2.0) * 0.055 * k; float sh = clamp(texture2D(t, vec2(1.0 - u.x, u.y)).r * 1.9, 0.0, 1.0);
          vec2 e = gl_FragCoord.xy / view * 2.0 - 1.0; pool *= smoothstep(0.92, 0.35, length(e)); // round, and gone well before the edge of the picture: no frame ever shows
          float v = pool * (1.0 - sh); v += (h(gl_FragCoord.xy) - 0.5) / 255.0 * step(0.003, v); gl_FragColor = vec4(vec3(max(v, 0.0)), 1.0); }` });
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
export const ghost = () => new MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.07, depthWrite: false });
