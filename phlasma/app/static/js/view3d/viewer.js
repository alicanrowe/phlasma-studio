// The photograph of the part. Draws only when something changed; text and dimensions are HTML laid over it (dims.js).
import {
  RepeatWrapping, TextureLoader,
  ACESFilmicToneMapping, Box3, BufferAttribute, BufferGeometry, ExtrudeGeometry, Group, LineBasicMaterial, LineSegments, Matrix4, Mesh, VSMShadowMap, PerspectiveCamera, Raycaster, SRGBColorSpace, Scene, Shape, Vector3, WebGLRenderer,
} from '/vendor/three.module.js';
import { loadGLB } from './glb.js';
import { creases } from './edges.js';
import { Orbit } from './orbit.js';
import { Floor, lamps, stressSurface, studioLight, surface } from './studio.js';

const AZ = -Math.PI / 2; // the lights are drawn for a camera standing at -Y

const FORM = { color: [0.13, 0.13, 0.134], metalness: 0, roughness: 0.66 }; // the tailor's form under a garment

export class Viewer {
  constructor(canvas, { onFrame, onFit } = {}) {
    this.canvas = canvas; this.onFrame = onFrame; this.onFit = onFit;
    const r = this.r = new WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
    r.setClearColor(0x000000, 1); r.toneMapping = ACESFilmicToneMapping; r.toneMappingExposure = 1.12; r.outputColorSpace = SRGBColorSpace;
    r.shadowMap.enabled = true; r.shadowMap.type = VSMShadowMap; r.shadowMap.autoUpdate = false;
    this.scene = new Scene(); this.scene.environment = studioLight(r);
    this.cam = new PerspectiveCamera(26, 1, 1, 1e5);
    this.lamps = lamps(); this.lamps.forEach((l) => this.scene.add(l, l.target));
    this.floor = new Floor(r); this.scene.add(this.floor.group);
    this.root = new Group(); this.scene.add(this.root);
    this.parts = new Map(); this.joints = []; this.values = {}; this.pad = { l: 60, r: 60, t: 40, b: 90 };
    this.orbit = new Orbit(canvas, this.cam, () => this.draw());
    this.seq = 0;
    new ResizeObserver(() => this.resize()).observe(canvas.parentElement);
    canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); this.lost = true; });
    canvas.addEventListener('webglcontextrestored', () => { this.lost = false; this.scene.environment = studioLight(r); this.dirtyShadow = true; this.draw(); });
  }

  resize() {
    const p = this.canvas.parentElement, w = p.clientWidth, h = p.clientHeight;
    if (!w || !h || (w === this.w && h === this.h)) return;
    this.w = w; this.h = h;
    this.r.setPixelRatio(Math.min(3, Math.max(2, devicePixelRatio || 1)));
    this.r.setSize(w, h, false); this.cam.aspect = w / h; this.cam.updateProjectionMatrix();
    if (this.framed && !this.orbit.moved) this.onFit(); this.draw();
  }

  draw() {
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => { this.raf = 0; this.paint(); });
  }

  paint() {
    if (!this.w || this.lost) return;
    const o = this.orbit, rot = o.az - AZ;
    o.apply();
    if (this.size) { this.cam.near = Math.max(0.5, o.dist - this.size * 4); this.cam.far = o.dist + this.size * 6; this.cam.updateProjectionMatrix(); }
    this.scene.environmentRotation.set(0, 0, rot);
    if (this.size) for (const l of this.lamps) { // the lamps follow the camera round, like a turntable
      const d = new Vector3(...l.userData.dir).normalize().applyAxisAngle(new Vector3(0, 0, 1), rot), c = l.shadow.camera, q = this.size * 0.85;
      l.position.copy(this.mid).addScaledVector(d, this.size * 3); l.target.position.copy(this.mid); l.target.updateMatrixWorld();
      Object.assign(c, { left: -q, right: q, top: q, bottom: -q, near: this.size, far: this.size * 5 }); c.updateProjectionMatrix();
      this.r.shadowMap.needsUpdate = true;
    }
    if (this.dirtyShadow && this.size) { this.dirtyShadow = false; this.floor.bake(this.scene, [this.floor.group, ...this.lines()]); }
    this.r.render(this.scene, this.cam);
    this.onFrame?.();
  }

  lines() { const out = []; this.root.traverse((x) => { if (x.isLineSegments || x.userData.noShadow) out.push(x); }); return out; }

  clear() {
    this.root.traverse((x) => { x.material?.dispose?.(); if (x.userData.own) x.geometry?.dispose?.(); });
    this.root.clear(); this.parts.clear(); this.joints = []; this.values = {}; this.size = 0; this.framed = false;
  }

  add(id, geos, material, pose, { edges = 0.34 } = {}) {
    const g = new Group();
    g.userData.base = pose ? new Matrix4().set(...pose) : new Matrix4();
    g.matrixAutoUpdate = false;
    for (const geo of geos) {
      const m = new Mesh(geo, material); m.castShadow = true; m.receiveShadow = true; g.add(m);
      if (edges) {
        geo.userData.edges ||= creases(geo, 28);
        g.add(new LineSegments(geo.userData.edges, new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: edges, depthWrite: false })));
        m.material.polygonOffset = true; m.material.polygonOffsetFactor = 1; m.material.polygonOffsetUnits = 1;
      }
    }
    this.root.add(g); this.parts.set(id, g);
    return g;
  }

  /** the finished parts. Resolves false when a newer call overtook it. */
  async showParts(parts, joints, url) {
    const n = ++this.seq;
    const geos = await Promise.all(parts.map((p) => loadGLB(url(p.glb)).catch(() => null)));
    const bends = await Promise.all((joints || []).map((j) => (j.blend ? loadGLB(url(j.blend.glb)).catch(() => null) : null)));
    if (n !== this.seq) return false;
    this.clear(); this.spread = spread(parts, joints);
    parts.forEach((p, i) => {
      if (!geos[i]) return;
      const pose = [...p.pose];
      if (this.spread) { pose[3] += this.spread[i].x; pose[7] += this.spread[i].y; pose[11] += this.spread[i].z; }
      const k = (joints || []).findIndex((j, n) => bends[n] && j.blend.part === p.id), own = k >= 0 ? geos[i].map(copy) : geos[i];
      const form = p.context && p.id === 'body', mat = surface(form ? FORM : p.material, !form && p.material?.metalness === 0); if (p.material?.normal_map) this.weave(mat, p.material, url);
      const g = this.add(p.id, own, mat, pose, form || p.material?.double_sided || p.material?.id === 'thread' ? { edges: 0 } : p.context ? { edges: 0.13 } : k >= 0 ? { edges: 0 } : {});
      if (form) g.userData.body = true; else if (p.context) { g.userData.context = true; Object.assign(mat, { transparent: true, opacity: 0.2, depthWrite: false }); g.children.forEach((x) => { x.castShadow = false; x.renderOrder = 2; x.userData.noShadow = true; }); }
      if (k >= 0) { g.children.forEach((x) => { if (x.isMesh) x.userData.own = true; }); g.userData.bend = { joint: joints[k], a: geos[i].map((q) => q.getAttribute('position').array), b: bends[k].map((q) => q.getAttribute('position').array), at: null }; }
    });
    this.joints = joints || [];
    for (const j of this.joints) this.values[j.id] = j.value;
    this.move(); this.measure();
    return geos.some(Boolean);
  }

  /** the grain of leather or the weave of cloth, at its true size */
  weave(mat, m, url) {
    if (!m?.normal_map) return mat;
    new TextureLoader().load(url(m.normal_map), (t) => { t.wrapS = t.wrapT = RepeatWrapping; t.repeat.setScalar(1 / (m.tile_mm || 40)); t.anisotropy = 8; mat.normalMap = t; mat.needsUpdate = true; this.draw(); }, undefined, () => {});
    return mat;
  }

  /** a clamp frame at the sizes the search is trying right now, so the search can be watched */
  showFrame({ O, T, a, t }) {
    const key = [O, T, a, t].join(); if (key === this.frameKey && this.parts.has('trial')) return;
    this.seq++; const fresh = !this.parts.has('trial'); this.clear(); this.frameKey = key; this.spread = null;
    const W = T + 2 * a, H = O + 2 * a, s = new Shape(); s.moveTo(0, 0); for (const [x, y] of [[W, 0], [W, a], [a, a], [a, a + O], [W, a + O], [W, H], [0, H]]) s.lineTo(x, y); s.closePath();
    const g = new ExtrudeGeometry(s, { depth: t, bevelEnabled: false }); const grp = this.add('trial', [g], surface({ color: [0.78, 0.79, 0.8], metalness: 1, roughness: 0.34 })); grp.children[0].userData.own = true;
    this.move(); this.measure(); if (fresh) return true; this.draw();
  }

  /** stress on one part, its unbent outline kept as a faint line */
  async showStress(sim, url, pose) {
    const n = ++this.seq, geos = await loadGLB(url(sim.glb)).catch(() => null);
    if (n !== this.seq) return false;
    if (!geos) return null;
    this.clear();
    const mat = stressSurface(sim.max_mpa, sim.yield_mpa);
    for (const g of geos) {
      const c = g.getAttribute('position').count;
      if (!g.getAttribute('_von_mises')) g.setAttribute('_von_mises', new BufferAttribute(new Float32Array(c), 1));
      if (!g.getAttribute('_disp')) g.setAttribute('_disp', new BufferAttribute(new Float32Array(c * 3), 3));
    }
    const grp = this.add(sim.part || 'part', geos, mat, pose, { edges: 0.22 });
    grp.children.forEach((x) => { if (x.isMesh) { x.castShadow = false; x.receiveShadow = false; } });
    this.stress = mat.userData.u; this.move(); this.measure();
    this.bend = sim.max_disp_mm > 0 ? Math.min(2000, (this.size * 0.045) / sim.max_disp_mm) : 0;
    this.bend = this.bend > 10 ? Math.round(this.bend / 5) * 5 : Math.max(1, Math.round(this.bend)); this.stress.uBend.value = sim.max_disp_mm > 0 ? this.bend : 0;
    return true;
  }
  load(k) { if (this.stress) { this.stress.uLoad.value = k; this.draw(); } }

  /** cloth on a body: every frame is the cloth's own solved positions */
  async showDrape(sim, url) {
    const n = ++this.seq;
    const [body, cloth] = await Promise.all([sim.body_glb ? loadGLB(url(sim.body_glb)).catch(() => null) : null, loadGLB(url(sim.glb)).catch(() => null)]);
    if (n !== this.seq) return false;
    if (!cloth) return null;
    this.clear();
    if (body) { const g = this.add('body', body, surface(FORM), null, { edges: 0 }); g.userData.body = true; }
    const own = cloth.map(copy);
    this.cloth = own;
    own.forEach((g, i) => { const col = cloth[i].userData.color; const grp = this.add(`cloth${i}`, [g], this.weave(surface(sim.material || { color: col ? col.toArray() : [0.62, 0.61, 0.59] }, true), sim.material, url), null, { edges: 0 }); grp.children[0].userData.own = true; });
    this.move(); this.measure();
    return true;
  }
  clothFrame(buf) {
    const f = new Float32Array(buf); let at = 0;
    for (const g of this.cloth || []) {
      const p = g.getAttribute('position');
      if (at + p.array.length > f.length) return;
      p.array.set(f.subarray(at, at + p.array.length)); at += p.array.length; p.needsUpdate = true; g.computeVertexNormals();
    }
    this.dirtyShadow = true; this.draw();
  }

  setJoint(id, v) { this.values[id] = v; this.move(); this.dirtyShadow = true; this.draw(); }
  move() {
    const by = new Map(this.joints.map((j) => [j.child, j])), memo = new Map();
    const motion = (id, depth = 0) => {
      if (memo.has(id)) return memo.get(id);
      const j = by.get(id), m = new Matrix4();
      if (j && depth < 20) {
        if (j.blend) return m;
        const a = new Vector3(...j.axis).normalize(), d = this.valueOf_(j) - j.value;
        if (j.kind === 'prismatic') m.makeTranslation(a.x * d, a.y * d, a.z * d);
        else { const o = new Vector3(...j.origin); m.makeTranslation(o.x, o.y, o.z).multiply(new Matrix4().makeRotationAxis(a, (d * Math.PI) / 180)).multiply(new Matrix4().makeTranslation(-o.x, -o.y, -o.z)); }
        if (j.parent) m.premultiply(motion(j.parent, depth + 1));
      }
      memo.set(id, m); return m;
    };
    for (const [id, g] of this.parts) { g.matrix.multiplyMatrices(motion(id), g.userData.base); g.matrixWorldNeedsUpdate = true; this.flex(g); }
  }
  valueOf_(j) { if (!j.ratio_of) return this.values[j.id] ?? j.value; const q = this.joints.find((x) => x.id === j.ratio_of.joint); return q ? j.value + (this.valueOf_(q) - q.value) * j.ratio_of.ratio : j.value; }
  /** a part that bends rather than moves: its solved shape at one end of the travel, blended towards the other */
  flex(g) {
    const f = g.userData.bend; if (!f) return;
    const j = f.joint, k = (this.valueOf_(j) - j.min) / (j.max - j.min || 1); if (f.at === k) return; f.at = k;
    g.children.filter((x) => x.isMesh).forEach((m, i) => { const p = m.geometry.getAttribute('position'), a = f.a[i], b = f.b[i]; if (!b || b.length !== a.length) return; for (let n = 0; n < a.length; n++) p.array[n] = a[n] + (b[n] - a[n]) * k; p.needsUpdate = true; m.geometry.computeVertexNormals(); });
  }

  measure() {
    this.root.updateMatrixWorld(true);
    const b = this.box = new Box3().setFromObject(this.root);
    this.mid = b.getCenter(new Vector3()); this.ext = b.getSize(new Vector3()); this.size = Math.max(this.ext.x, this.ext.y, this.ext.z) || 1;
    this.root.traverse((x) => { if (x.material?.userData.grain) x.material.userData.grain.value = Math.min(3, Math.max(0.3, 70 / this.size)); });
    this.floor.place(this.mid, b.min.z, Math.max(this.ext.x, this.ext.y, this.size * 0.5)); this.dirtyShadow = true;
  }

  /** frame everything, leaving room at the edges for the dimensions */
  fit(points, view, glide) {
    if (!this.size) return;
    this.framed = true;
    if (!this.w) return;
    const P = points.map((p) => new Vector3(...p));
    for (const x of [this.box.min.x, this.box.max.x]) for (const y of [this.box.min.y, this.box.max.y]) for (const z of [this.box.min.z, this.box.max.z]) P.push(new Vector3(x, y, z));
    const az = view.az, elev = view.elev, c = Math.cos(elev), f = new Vector3(-c * Math.cos(az), -c * Math.sin(az), -Math.sin(elev)), rt = new Vector3().crossVectors(f, new Vector3(0, 0, 1)).normalize(), up = new Vector3().crossVectors(rt, f);
    const t = this.mid.clone(), th = Math.tan((this.cam.fov * Math.PI) / 360), q = this.pad;
    const W = Math.max(120, this.w - q.l - q.r), H = Math.max(120, this.h - q.t - q.b), ox = (q.l - q.r) / 2, oy = (q.b - q.t) / 2;
    let dist = this.size * 4;
    for (let k = 0; k < 8; k++) {
      let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
      for (const p of P) {
        const d = p.clone().sub(t), z = dist + d.dot(f), s = this.h / 2 / th / z, x = d.dot(rt) * s, y = d.dot(up) * s;
        x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      }
      const s = this.h / 2 / th / dist;
      t.addScaledVector(rt, ((x0 + x1) / 2 - 0) / s).addScaledVector(up, ((y0 + y1) / 2) / s);
      dist *= Math.max((x1 - x0) / W, (y1 - y0) / H) || 1;
    }
    const s = this.h / 2 / th / dist;
    t.addScaledVector(rt, -ox / s).addScaledVector(up, -oy / s);
    this.orbit.set({ az, elev, dist, target: t }, glide);
  }

  /** world point -> pixels in the stage; z > 1 means behind the camera */
  project(p) { const v = (this._v ||= new Vector3()).set(...p).project(this.cam); return [((v.x + 1) / 2) * this.w, ((1 - v.y) / 2) * this.h, v.z]; }
  /** is there metal behind this patch of screen? */
  covers([x0, y0, x1, y1]) {
    const ray = (this._ray ||= new Raycaster()), ms = []; for (const g of this.parts.values()) for (const m of g.children) if (m.isMesh) ms.push(m);
    for (let k = 0; k < 15; k++) {
      const x = x0 + ((x1 - x0) * (k % 5)) / 4, y = y0 + ((y1 - y0) * Math.floor(k / 5)) / 2;
      ray.setFromCamera({ x: (x / this.w) * 2 - 1, y: 1 - (y / this.h) * 2 }, this.cam); if (ray.intersectObjects(ms, false).length) return true;
    }
    return false;
  }
  /** the part's outline box on screen, for keeping labels off it */
  screenBox() {
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9; const b = this.box;
    for (const x of [b.min.x, b.max.x]) for (const y of [b.min.y, b.max.y]) for (const z of [b.min.z, b.max.z]) { const [u, v] = this.project([x, y, z]); x0 = Math.min(x0, u); x1 = Math.max(x1, u); y0 = Math.min(y0, v); y1 = Math.max(y1, v); }
    return [x0, y0, x1, y1];
  }
}

const copy = (g) => { const c = new BufferGeometry(); for (const [k, a] of Object.entries(g.attributes)) c.setAttribute(k, a.clone()); c.setIndex(g.index); return c; };

/** Parts the run wrote without an assembly all sit on the same spot. Stand them side by side instead of inside each other. */
function spread(parts, joints) {
  if (parts.length < 2 || joints?.length) return null;
  const I = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
  if (!parts.every((p) => p.pose.every((x, i) => Math.abs(x - I[i]) < 1e-9))) return null;
  const mid = parts.map((p) => [0, 1, 2].map((k) => (p.bbox[0][k] + p.bbox[1][k]) / 2)), ext = parts.map((p) => [0, 1, 2].map((k) => p.bbox[1][k] - p.bbox[0][k]));
  const big = Math.max(...ext.flat());
  if (!mid.every((m) => Math.hypot(m[0] - mid[0][0], m[1] - mid[0][1], m[2] - mid[0][2]) < big * 0.02)) return null;
  const gap = big * 0.14, total = ext.reduce((a, e) => a + e[0], 0) + gap * (parts.length - 1);
  let x = -total / 2;
  return parts.map((p, i) => { const o = { x: x + ext[i][0] / 2 - mid[i][0], y: 0, z: ext[i][2] / 2 - mid[i][2] }; x += ext[i][0] + gap; return o; });
}

/** a flattering three-quarter view for the shape of the thing */
export function viewFor(verb, ext) {
  const V = { clamp: { az: -0.62, elev: 0.80 }, stage: { az: -2.2, elev: 0.55 }, drape: { az: Math.PI / 2 - 0.35, elev: 0.08 } }[['vest', 'skirt'].includes(verb) ? 'drape' : verb];
  if (V) return V;
  const flat = ext.z < 0.4 * Math.max(ext.x, ext.y);
  return flat ? { az: -2.0, elev: 0.75 } : { az: -2.0, elev: 0.32 };
}
export function webglWorks() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2')); } catch { return false; }
}
