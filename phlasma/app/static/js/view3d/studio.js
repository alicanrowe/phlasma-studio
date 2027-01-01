// The photographer's studio: softboxes for metal to reflect, a dark floor with a contact shadow, and the surfaces themselves. All neutral.
import {
  BackSide, Color, DirectionalLight, DoubleSide, FrontSide, Group, HalfFloatType, LinearFilter, Mesh, MeshBasicMaterial, MeshDepthMaterial, MeshPhysicalMaterial, OrthographicCamera, PMREMGenerator, PlaneGeometry,
  Scene, ShaderMaterial, SphereGeometry, Vector2, WebGLRenderTarget,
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
      void main(){
        vec3 n = normalize(d);
        float L = 0.05 + 0.07 * smoothstep(-0.3, 1.0, n.z);
        L += 4.4 * box(n, vec3(-1.0, 0.70, 0.84), vec2(0.26, 0.9), 0.42, -0.34);  // key, high, behind and to the left: its feathered edge sweeps across flat faces
        L += 0.55 * box(n, vec3(0.9, 0.5, 1.0), vec2(0.45, 0.6), 0.45, 0.0);        // weaker twin on the right
        L += 0.9 * box(n, vec3(-0.1, -0.5, 1.4), vec2(0.8, 0.3), 0.30, 0.0);        // overhead bar
        L += 6.0 * box(n, vec3(-1.0, -0.20, 0.12), vec2(0.16, 0.95), 0.12, 0.0);    // tall strip, left
        L += 8.0 * box(n, vec3(1.0, 0.25, 0.10), vec2(0.10, 0.9), 0.08, 0.0);       // rim strip, right
        L += 1.25 * box(n, vec3(-0.55, -1.0, -0.30), vec2(0.45, 0.80), 0.50, 0.0);   // fill by the camera, for faces that look at us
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
  return [[-0.55, 0.5, 1.5, 0.5], [0.5, 0.1, 1.5, 0.25], [-0.05, -0.5, 1.5, 0.25]].map(([x, y, z, power]) => {
    const l = new DirectionalLight(0xffffff, power);
    l.castShadow = true; l.userData.dir = [x, y, z];
    l.shadow.mapSize.set(1024, 1024); l.shadow.radius = 9; l.shadow.blurSamples = 14; l.shadow.bias = -0.0012; l.shadow.normalBias = 0.05;
    return l;
  });
}

const GRAIN = `
float ph_h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float ph_n(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f); return mix(mix(ph_h(i), ph_h(i+vec2(1,0)), f.x), mix(ph_h(i+vec2(0,1)), ph_h(i+vec2(1,1)), f.x), f.y); }`;

/** a real surface: the run's own colour, metalness and roughness, plus the fine grain every machined face has */
export function surface(m, cloth = false) {
  const mat = new MeshPhysicalMaterial({ color: new Color(...(m?.color || [0.7, 0.7, 0.71])), metalness: m?.metalness ?? 0.9, roughness: m?.roughness ?? 0.4, side: cloth ? DoubleSide : FrontSide });
  if (cloth) { mat.metalness = 0; mat.roughness = m?.double_sided ? m.roughness ?? 0.9 : 0.92; if (m?.double_sided && mat.roughness < 0.75) { mat.sheen = 0; return mat; } mat.sheen = 0.5; mat.sheenRoughness = 0.6; mat.sheenColor = new Color(0.35, 0.35, 0.35); return mat; }
  const u = { uGrain: { value: 1 } };
  mat.userData.grain = u.uGrain;
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 vObj; varying vec3 vObjN; varying float vUp;').replace('#include <begin_vertex>', '#include <begin_vertex>\nvObj = position; vObjN = normal; vUp = (modelMatrix * vec4(normal, 0.0)).z;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying vec3 vObj; varying vec3 vObjN; varying float vUp; uniform float uGrain;${GRAIN}`)
      .replace('#include <shadowmap_pars_fragment>', '#include <shadowmap_pars_fragment>\n#include <shadowmask_pars_fragment>')
      // no real plate is perfectly flat: a slow ripple of about a degree, so reflections drift across it
      .replace('#include <normal_fragment_maps>', '#include <normal_fragment_maps>\nvec2 rq = (abs(normalize(vObjN)).z > 0.7 ? vObj.xy : (abs(vObjN.x) > abs(vObjN.y) ? vObj.yz : vObj.xz)) * uGrain * 0.055; normal = normalize(normal + 0.085 * vec3(ph_n(rq + 3.1) - 0.5, ph_n(rq * 1.3 + 17.7) - 0.5, 0.0));')
      // light from overhead is blocked where parts sit on one another, and so is what the metal reflects
      .replace('#include <lights_fragment_end>', '#include <lights_fragment_end>\nfloat shut = mix(1.0, 0.26 + 0.74 * getShadowMask(), smoothstep(0.45, 0.8, vUp)); reflectedLight.indirectSpecular *= shut; reflectedLight.indirectDiffuse *= shut;')
      .replace('#include <roughnessmap_fragment>', `float roughnessFactor = roughness;
        vec3 aN = abs(normalize(vObjN));
        vec2 gq = uGrain * (aN.z > 0.7 ? vObj.xy : (aN.x > aN.y ? vObj.yz : vObj.xz));
        float fade = 1.0 - smoothstep(0.05, 0.30, length(fwidth(gq)));
        float grain = ph_n(gq * vec2(0.5, 14.0)) * 0.55 + ph_n(gq * vec2(1.6, 37.0)) * 0.45 - 0.5;
        roughnessFactor = clamp(roughnessFactor + grain * 0.17 * fade, 0.06, 1.0);`);
  };
  return mat;
}

/** stress painted on the part: uLoad runs 0 to 1, uBend is how many times larger than life the bending is drawn */
export function stressSurface(top, yieldMpa) {
  const mat = new MeshPhysicalMaterial({ color: 0xffffff, metalness: 0.0, roughness: 0.5, clearcoat: 0.25, clearcoatRoughness: 0.35 });
  const u = { uLoad: { value: 1 }, uBend: { value: 0 }, uTop: { value: top }, uYield: { value: yieldMpa || 1e9 } };
  mat.userData.u = u;
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u);
    sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nattribute float _von_mises; attribute vec3 _disp; uniform float uLoad, uBend; varying float vS;')
      .replace('#include <begin_vertex>', 'vec3 transformed = position + _disp * uLoad * uBend; vS = _von_mises * uLoad;');
    sh.fragmentShader = sh.fragmentShader.replace('#include <common>', `#include <common>\nvarying float vS; uniform float uTop, uYield;
      vec3 ramp(float t){ t = clamp(t, 0.0, 1.0);
        vec3 a = vec3(0.028,0.031,0.037), b = vec3(0.085,0.040,0.040), c = vec3(0.420,0.045,0.018), d = vec3(0.950,0.215,0.030), e = vec3(1.0,0.800,0.380);
        return t < 0.22 ? mix(a,b,t/0.22) : t < 0.5 ? mix(b,c,(t-0.22)/0.28) : t < 0.78 ? mix(c,d,(t-0.5)/0.28) : mix(d,e,(t-0.78)/0.22); }`)
      .replace('#include <color_fragment>', `float q = vS / uTop; vec3 base = ramp(q) * 0.72;
        float k = q * 10.0, w = fwidth(k); float line = 1.0 - smoothstep(0.0, 1.4, abs(fract(k - 0.5) - 0.5) / max(w, 1e-4));
        base *= 1.0 - 0.28 * line * step(0.5, k) * (1.0 - smoothstep(0.25, 0.6, w));
        diffuseColor.rgb = base;`)
      .replace('#include <emissivemap_fragment>', 'totalEmissiveRadiance += diffuseColor.rgb * 0.62;');
  };
  return mat;
}
export const RAMP_CSS = 'linear-gradient(90deg,#33363b,#573a39 22%,#ad3b24 50%,#f98135 78%,#ffe7a6)';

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
    this.mat = new ShaderMaterial({ transparent: true, depthWrite: false, toneMapped: false, uniforms: { t: { value: this.a.texture }, k: { value: 1 } },
      vertexShader: 'varying vec2 u; void main(){ u = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
      fragmentShader: `uniform sampler2D t; uniform float k; varying vec2 u; float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233))) * 43758.5453); }
        void main(){ vec2 c = (u - 0.5) * 2.0; float r = length(c * vec2(1.0, 1.0)); float pool = pow(max(0.0, 1.0 - r * 1.25), 2.2) * 0.075 * k; float sh = clamp(texture2D(t, vec2(1.0 - u.x, u.y)).r * 1.35, 0.0, 1.0);
          float v = pool * (1.0 - sh); v += (h(gl_FragCoord.xy) - 0.5) / 255.0 * step(0.002, pool); gl_FragColor = vec4(vec3(max(v, 0.0)), 1.0); }` });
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
export const ghost = () => new MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.06, depthWrite: false });
