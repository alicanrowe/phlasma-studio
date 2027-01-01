// The photograph of the part. Draws only when something changed; text and dimensions are HTML laid over it (dims.js).
import {
  ACESFilmicToneMapping, LatheGeometry, Vector2, ConeGeometry, CylinderGeometry, MeshBasicMaterial, RepeatWrapping, ShapeGeometry, SphereGeometry, TextureLoader, TorusGeometry, Box3, BufferAttribute, BufferGeometry, ExtrudeGeometry, Group, LineSegments, LineBasicMaterial, Matrix4, Mesh, PCFShadowMap, PerspectiveCamera, Raycaster, SRGBColorSpace, Scene, Shape, Vector3, WebGLRenderer,
} from '/vendor/three.module.js';
import { loadGLB } from './glb.js';
import { bevels, creases } from './edges.js';
import { Orbit } from './orbit.js';
import { bentCopy, smoothAt, smoothStress } from './smooth.js';
import { bindTrim } from './trim.js';
import { EDGE_PX, EDGE_ROT, Floor, NEAR, edgeLight, finishOf, lamps, linen, rimLamps, rampCSS, stressSurface, studioLight, surface } from './studio.js';

/** the metal or cloth itself, not the light on its edges */
const solid = (x) => x.isMesh && !x.userData.edge;
const AZ = -Math.PI / 2; // the lights are drawn for a camera standing at -Y

export class Viewer {
  constructor(canvas, { onFrame, onFit } = {}) {
    this.canvas = canvas; this.onFrame = onFrame; this.onFit = onFit; this.subs = new Set(); this.loads = []; this.scale = 'part';
    const r = this.r = new WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
    r.setClearColor(0x000000, 1); r.toneMapping = ACESFilmicToneMapping; r.toneMappingExposure = 1.0; r.outputColorSpace = SRGBColorSpace;
    r.shadowMap.enabled = true; r.shadowMap.type = PCFShadowMap; r.shadowMap.autoUpdate = false;
    this.scene = new Scene(); this.scene.environment = studioLight(r);
    this.cam = new PerspectiveCamera(26, 1, 1, 1e5);
    this.lamps = lamps(); this.lamps.forEach((l) => this.scene.add(l, l.target)); this.rims = rimLamps(); this.rims.forEach((l) => this.scene.add(l, l.target));
    this.floor = new Floor(r); this.scene.add(this.floor.group);
    this.root = new Group(); this.root.matrixAutoUpdate = false; this.scene.add(this.root); this.extra = new Group(); this.extra.matrixAutoUpdate = false; this.scene.add(this.extra); // arrows and the old outline: drawn, never measured
    this.parts = new Map(); this.joints = []; this.values = {}; this.pad = { l: 60, r: 60, t: 40, b: 90 };
    this.orbit = new Orbit(canvas, this.cam, () => this.draw());
    this.seq = 0; this.wasMoved = false;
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
    o.apply(); if (this.spin()) this.draw();
    if (this.size) { this.cam.near = Math.max(0.5, o.dist - this.size * 4); this.cam.far = o.dist + this.size * 6; this.cam.updateProjectionMatrix(); }
    this.scene.environmentRotation.set(0, 0, rot); EDGE_ROT.value = rot; EDGE_PX.value = (2 * Math.tan((this.cam.fov * Math.PI) / 360)) / this.h; this.floor.mat.uniforms.view.value.set(this.canvas.width, this.canvas.height);
    if (this.size) for (const l of this.lamps) { // the lamps follow the camera round, like a turntable
      const d = new Vector3(...l.userData.dir).normalize().applyAxisAngle(new Vector3(0, 0, 1), rot), c = l.shadow.camera, q = this.size * 0.85;
      l.position.copy(this.mid).addScaledVector(d, this.size * 3); l.target.position.copy(this.mid); l.target.updateMatrixWorld();
      Object.assign(c, { left: -q, right: q, top: q, bottom: -q, near: this.size, far: this.size * 5 }); l.shadow.normalBias = this.size * 0.008; c.updateProjectionMatrix();
      this.r.shadowMap.needsUpdate = true;
    }
    for (const l of this.rims) { l.visible = !!this.dressed; l.position.set(...l.userData.dir).applyAxisAngle(new Vector3(0, 0, 1), rot); } this.scene.environmentIntensity = this.dressed ? 1.15 : 1;
    if (this.dirtyShadow && this.size) { this.dirtyShadow = false; this.floor.bake(this.scene, [this.floor.group, this.extra, ...this.lines()]); }
    this.r.render(this.scene, this.cam); this.hang();
    if (o.moved !== this.wasMoved) { this.wasMoved = o.moved; this.canvas.dispatchEvent(new CustomEvent('moved', { detail: { moved: o.moved } })); }
    this.onFrame?.(); for (const f of this.subs) f(this);
  }

  lines() { const out = []; this.root.traverse((x) => { if (x.isLineSegments || x.userData.noShadow) out.push(x); }); return out; }

  clear() {
    this.dressed = false;
    this.root.traverse((x) => { x.material?.dispose?.(); if (x.userData.own) x.geometry?.dispose?.(); });
    this.floor.group.visible = true; this.root.clear(); this.parts.clear(); this.pause(); this.loads = []; this.stress = null; this.cloth = null; this.trim = []; this.wipe('arrows'); this.joints = []; this.values = {}; this.size = 0; this.framed = false;
  }

  add(id, geos, material, pose, { edges = 1 } = {}) {
    const g = new Group();
    g.userData.base = pose ? new Matrix4().set(...pose) : new Matrix4();
    g.matrixAutoUpdate = false;
    for (const geo of geos) {
      const m = new Mesh(geo, material); m.castShadow = true; m.receiveShadow = true; g.add(m);
      if (edges) {
        geo.userData.edges ||= creases(geo, 28); geo.userData.bevel ||= bevels(geo.userData.edges);
        const n = geo.userData.edges.getAttribute('position').count / 2, e = new Mesh(geo.userData.bevel, edgeLight(edges * (n > 3000 ? 0.3 : n > 900 ? 0.6 : 1), n > 900 ? 0.6 : 1)); // a thread or a fine gear has thousands of edges: quieter, or they turn to frost
        e.userData.edge = geo.userData.edges; e.userData.noShadow = true; g.add(e);
        m.material.polygonOffset = true; m.material.polygonOffsetFactor = 1; m.material.polygonOffsetUnits = 1;
      }
    }
    this.root.add(g); this.parts.set(id, g);
    return g;
  }

  /** the finished parts. Resolves false when a newer call overtook it. */
  async showParts(parts, joints, url, { ghost = false, section = false } = {}) {
    const n = ++this.seq, cut = (p) => section && p.section_glb;
    const geos = await Promise.all(parts.map((p) => loadGLB(url(cut(p) || p.glb)).catch(() => null)));
    const bends = await Promise.all((joints || []).map((j) => (j.blend ? loadGLB(url(j.blend.glb)).catch(() => null) : null)));
    if (n !== this.seq) return false;
    if (ghost) this.keepGhost(); else this.clearGhost();
    const held = { ...this.values }, same = this.last?.parts === parts; this.clear(); this.last = { parts, joints, url, section }; this.spread = spread(parts, joints); this.kit = { at: url(''), parts: parts.filter((p) => TRIM.includes(p.material?.id)), url };
    parts.forEach((p, i) => {
      if (!geos[i]) return;
      const pose = [...p.pose];
      if (this.spread) { pose[3] += this.spread[i].x; pose[7] += this.spread[i].y; pose[11] += this.spread[i].z; }
      const k = (joints || []).findIndex((j, n) => bends[n] && j.blend.part === p.id), own = k >= 0 ? geos[i].map(copy) : geos[i];
      const see = p.context && !p.shown && !cut(p), form = p.context && p.id === 'body', cloth = !form && !!(p.material?.double_sided || p.material?.id === 'thread'), mat = form ? linen(formOf(geos[i])) : surface(p.material, cloth, form || cloth ? null : finishOf(cut(p) ? { ...p, cut: boxOf(geos[i]).min.y } : p, cut(p) && p.bbox ? new Box3(new Vector3(...p.bbox[0]), new Vector3(...p.bbox[1])) : boxOf(geos[i]), geos[i])); if (!form && p.material?.normal_map) this.weave(mat, p.material, url);
      const g = this.add(p.id, own, mat, pose, form || p.material?.double_sided || p.material?.id === 'thread' ? { edges: 0 } : see ? { edges: 0.6 } : k >= 0 ? { edges: 0 } : {});
      if (form) g.userData.body = true; else if (cut(p)) g.children.forEach((x) => { x.castShadow = x.receiveShadow = false; }); // the half that is left would keep the light off what it holds
      else if (see) { g.userData.context = true; Object.assign(mat, { transparent: true, opacity: 0.2, depthWrite: false }); g.children.forEach((x) => { x.castShadow = x.receiveShadow = false; x.renderOrder = 2; x.userData.noShadow = true; }); }
      if (k >= 0) { g.children.forEach((x) => { if (solid(x)) x.userData.own = true; }); g.userData.bend = { joint: joints[k], a: geos[i].map((q) => q.getAttribute('position').array), b: bends[k].map((q) => q.getAttribute('position').array), at: null }; }
    });
    this.stand(); this.joints = joints || [];
    for (const j of this.joints) this.values[j.id] = same && j.id in held ? held[j.id] : j.value;
    this.turns = new Map();
    this.solid = true; this.move(); this.measure();
    return geos.some(Boolean);
  }
  /** open or close the parts that can be cut open, without moving the camera or the joints */
  get section() { return !!this.last?.section; }
  async setSection(on) { const l = this.last; if (!l || !!on === l.section) return false; const ok = await this.showParts(l.parts, l.joints, l.url, { section: !!on }); this.framed = true; this.draw(); return ok; }
  /** the new shape while a number is being changed, over an outline of the last finished one. The camera stays. */
  preview(parts, { joints, url, ghost = true } = {}) { return this.showParts(parts, joints || this.joints, url, { ghost }); }
  keepGhost() {
    if (this.ghosted || !this.solid) return; this.ghosted = true; // one old shape: the finished one, not the last guess
    const g = new Group(); g.name = 'ghost';
    for (const p of this.parts.values()) if (!p.userData.context && !p.userData.body) for (const c of p.children) if (c.userData.edge) { const l = new LineSegments(c.userData.edge, new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: c.userData.edge.getAttribute('position').count > 1800 ? 0.12 : 0.42, depthWrite: false })); l.matrixAutoUpdate = false; l.matrix.copy(p.matrix); g.add(l); }
    this.extra.add(g);
  }
  clearGhost() { this.ghosted = false; this.wipe('ghost'); this.draw(); }
  wipe(name) { for (const g of [...this.extra.children]) if (g.name === name) { g.traverse((x) => { x.material?.dispose?.(); if (name !== 'ghost') x.geometry?.dispose?.(); }); this.extra.remove(g); } }

  /** look at some parts with the rest out of the way; null brings everything back */
  hideOthers(ids) { const keep = ids && new Set(ids); for (const [id, g] of this.parts) g.visible = !keep || keep.has(id); this.dirtyShadow = true; this.draw(); }

  home(glide = true) { if (glide) this.orbit.reset(); else if (this.orbit.home) this.orbit.set({ ...this.orbit.home, target: this.orbit.home.target }, false); }
  get moved() { return this.orbit.moved; }
  on(what, f) { if (what === 'frame') { this.subs.add(f); return () => this.subs.delete(f); } this.canvas.addEventListener(what, f); return () => this.canvas.removeEventListener(what, f); }

  /** one pass through the travel and back to where it stood, one joint after another */
  play(id = null, { passes = 1, onvalue, onend } = {}) {
    this.pause();
    const list = this.joints.filter((j) => !j.ratio_of && (!id || j.id === id)); if (!list.length) { onend?.(); return; }
    let k = 0, t = 0, n = 0, last = performance.now(); const me = this.playing = {}, from = new Map(list.map((j) => [j.id, this.values[j.id] ?? j.value]));
    const step = (now) => {
      if (this.playing !== me) return;
      const j = list[k], v0 = from.get(j.id), u = (v0 - j.min) / (j.max - j.min || 1), T = j.kind === 'revolute' ? 7 : 5.5; t += Math.min(0.05, (now - last) / 1000) / T; last = now;
      // starts and ends at rest at v0, and touches both ends of the travel (or only the far one when it stands at an end)
      const q = Math.min(1, t), edge = u < 0.02 || u > 0.98, w = edge ? (1 - Math.cos(2 * Math.PI * q)) / 2 : 0, x = edge ? (u < 0.5 ? w : 1 - w) : threePoint(q, u);
      const v = q >= 1 ? v0 : j.min + x * (j.max - j.min); this.setJoint(j.id, v); onvalue?.(j.id, v);
      if (q >= 1) { t = 0; if (++k >= list.length) { k = 0; if (++n >= passes) { this.playing = null; onend?.(); return; } } }
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  pause() { this.playing = null; }

  /** the grain of leather or the weave of cloth, at its true size */
  weave(mat, m, url) {
    if (!m?.normal_map || m.id === 'leather') return mat; // leather is worked out in the shader
    new TextureLoader().load(url(m.normal_map), (t) => { t.wrapS = t.wrapT = RepeatWrapping; t.repeat.setScalar(1 / (m.tile_mm || 40)); t.anisotropy = 8; mat.normalMap = t; mat.needsUpdate = true; this.draw(); }, undefined, () => {});
    return mat;
  }

  /** what the form stands on: a turned cap on the neck, a steel post and a heavy round foot just under the lowest hem */
  stand() {
    const body = this.parts.get('body'); if (!body) return; this.dressed = true;
    const geo = body.children[0].geometry, b = boxOf([geo]), low = new Box3(); for (const g of this.parts.values()) low.union(boxOf(g.children.filter(solid).map((m) => m.geometry)));
    const P = geo.getAttribute('position').array, top = new Box3(), v = new Vector3(); for (let i = 0; i < P.length; i += 3) if (P[i + 2] > b.max.z - 14) top.expandByPoint(v.set(P[i], P[i + 1], P[i + 2]));
    const c = top.getCenter(new Vector3()), r = top.getSize(new Vector3()), turned = (pts) => { const g = new LatheGeometry(pts.map(([x, y]) => new Vector2(x, y)), 72); g.rotateX(Math.PI / 2); return g; };
    const wood = surface({ color: [0.040, 0.029, 0.022], metalness: 0, roughness: 0.36 }), steel = surface({ color: [0.42, 0.42, 0.43], metalness: 1, roughness: 0.3 }), iron = surface({ color: [0.03, 0.03, 0.031], metalness: 0.4, roughness: 0.42 });
    const cap = turned([[0, -4], [0.985, -4], [1.03, -1], [1.045, 3], [1.03, 7], [0.95, 10], [0.6, 13], [0.34, 15]].map(([x, y]) => [x * r.x / 2, y])); cap.scale(1, r.y / r.x, 1); cap.translate(c.x, c.y, b.max.z);
    const k = r.x / 112, knob = turned([[19, 12], [12, 16], [8.5, 22], [9, 27], [15, 33], [18.5, 41], [17.5, 50], [11, 57], [0, 59.5]].map(([x, y]) => [x * k, y * k])); knob.translate(c.x, c.y, b.max.z);
    const foot = low.min.z - 62, post = turned([[13, 0], [13, b.min.z + 30 - foot]]), x = (b.min.x + b.max.x) / 2, y = (b.min.y + b.max.y) / 2, R = 128; post.translate(x, y, foot);
    const base = turned([[0, -16], [R - 1, -16], [R, -15], [R, -5], [R - 3, -2], [R - 12, 0], [30, 2.5], [22, 5], [19, 12], [13.5, 15]]); base.translate(x, y, foot);
    for (const [id, gs, m] of [['stand-cap', [cap, knob], wood], ['stand-post', [post], steel], ['stand-base', [base], iron]]) { const g = this.add(id, gs, m, null, { edges: 0 }); g.userData.body = true; g.children.forEach((q) => { q.userData.own = true; }); }
  }

  /** a clamp frame at the sizes the search is trying right now, so the search can be watched */
  showFrame({ O, T, a, t }) {
    const key = [O, T, a, t].join(); if (key === this.frameKey && this.parts.has('trial')) return;
    this.seq++; const fresh = !this.parts.has('trial'); this.clear(); this.frameKey = key; this.spread = null;
    const W = T + 2 * a, H = O + 2 * a, s = new Shape(); s.moveTo(0, 0); for (const [x, y] of [[W, 0], [W, a], [a, a], [a, a + O], [W, a + O], [W, H], [0, H]]) s.lineTo(x, y); s.closePath();
    const g = new ExtrudeGeometry(s, { depth: t, bevelEnabled: false }); const grp = this.add('trial', [g], surface({ color: [0.78, 0.79, 0.8], metalness: 1 }, false, finishOf({ finish: 'plate', grain: [0, 1, 0] }, new Box3(new Vector3(), new Vector3(W, H, t))))); this.clearGhost(); this.solid = false; grp.children[0].userData.own = true;
    this.move(); this.measure(); if (fresh) return true; this.draw();
  }

  /** stress on one part, its unbent outline kept as a faint line, the parts round it see-through */
  async showStress(sim, url, pose, { parts = null } = {}) {
    const n = ++this.seq, near = (parts || this.around?.(url) || []).filter((p) => p.id !== sim.part && !p.context);
    const [geos, ...rest] = await Promise.all([loadGLB(url(sim.glb)).catch(() => null), ...near.map((p) => loadGLB(url(p.glb)).catch(() => null))]);
    if (n !== this.seq) return false;
    if (!geos) return null;
    this.clearGhost(); this.clear(); this.solid = false; this.joints = []; this.sim = sim;
    const mat = stressSurface(sim.max_mpa, sim.yield_mpa);
    for (const g of geos) {
      const c = g.getAttribute('position').count;
      if (!g.getAttribute('_von_mises')) g.setAttribute('_von_mises', new BufferAttribute(new Float32Array(c), 1));
      if (!g.getAttribute('_disp')) g.setAttribute('_disp', new BufferAttribute(new Float32Array(c * 3), 3));
    }
    const grp = this.add(sim.part || 'part', geos.map(smoothStress), mat, pose, { edges: 0.8 });
    grp.children.forEach((x) => { if (solid(x)) { x.castShadow = false; x.receiveShadow = false; } });
    this.stress = mat.userData.u; this.move(); this.measure(); // framed on the part under load, not on what stands beside it
    near.forEach((p, i) => { if (!rest[i]) return; const g = this.add(p.id, rest[i], new MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.035, depthWrite: false }), p.pose, { edges: 0.9 }); g.userData.context = true; g.children.forEach((x) => { x.castShadow = x.receiveShadow = false; x.renderOrder = 3; x.userData.noShadow = true; }); });
    this.move(); this.root.updateMatrixWorld(true);
    this.bend = sim.max_disp_mm > 0 ? Math.min(2000, (this.size * 0.045) / sim.max_disp_mm) : 0;
    this.bend = this.bend > 10 ? Math.round(this.bend / 5) * 5 : Math.max(1, Math.round(this.bend)); this.stress.uBend.value = sim.max_disp_mm > 0 ? this.bend : 0;
    this.stressScale(this.scale); this.arrows(sim, pose);
    return true;
  }
  /** 'yield': the same colours on every part, straw at the point where it bends for good. 'part': spread over what this part sees. */
  stressScale(kind) {
    const s = this.sim, y = s?.yield_mpa; this.scale = kind; if (!this.stress) return;
    const own = kind === 'part' || !y; this.scaleTop = own ? s.max_mpa : Math.max(y * 1.25, Math.min(s.max_mpa, y * 2)); this.yieldAt = y && y < this.scaleTop ? y / this.scaleTop : null;
    this.stress.uSpan.value = own ? Math.min(s.max_mpa, y || 1e9) : y; this.draw();
  }
  rampCSS() { return rampCSS(this.yieldAt); }
  /** the stress under a point of the picture (canvas pixels), or null off the part */
  stressAt(x, y) {
    const g = this.stress && this.parts.get(this.sim.part || 'part'); if (!g) return null;
    const ray = (this._ray ||= new Raycaster()); ray.setFromCamera({ x: (x / this.w) * 2 - 1, y: 1 - (y / this.h) * 2 }, this.cam);
    const u = this.stress, k = u.uBend.value * u.uLoad.value; let hit = null, geo = null;
    for (const m of g.children) if (solid(m)) { const q = bentCopy(m.geometry, k); (this._pick ||= new Mesh(undefined, new MeshBasicMaterial())).geometry = q; this._pick.matrixWorld.copy(m.matrixWorld); const h = ray.intersectObject(this._pick, false)[0]; if (h && (!hit || h.distance < hit.distance)) { hit = h; geo = m.geometry; } } // the bent shape, as it is drawn
    if (!hit) return null; const f = hit.face.a, p = this._pickAt(hit, g);
    return { mpa: smoothAt(geo, f, p.w) * u.uLoad.value, at: p.at };
  }
  /** where a hit on the bent shape sits in its triangle, and the same place on the part as it was made */
  _pickAt(hit, g) {
    const geo = hit.object.geometry, P = geo.getAttribute('position'), S = geo.userData.from.getAttribute('position'), i = hit.face.a, V = (a, k) => new Vector3().fromBufferAttribute(a, i + k), A = V(P, 0), B = V(P, 1), C = V(P, 2), q = hit.point.clone().applyMatrix4(hit.object.matrixWorld.clone().invert()), all = B.clone().sub(A).cross(C.clone().sub(A)).length() || 1;
    const a = B.clone().sub(q).cross(C.clone().sub(q)).length() / all, b = C.clone().sub(q).cross(A.clone().sub(q)).length() / all, c = Math.max(0, 1 - a - b), m = g.children.find((x) => solid(x));
    return { w: [a, b, c], at: V(S, 0).multiplyScalar(a).add(V(S, 1).multiplyScalar(b)).add(V(S, 2).multiplyScalar(c)).applyMatrix4(m.matrixWorld).toArray() };
  }
  /** loads as arrows with a real length, holds as small rings. Labels hang on viewer.loads. */
  arrows(sim, pose) {
    this.wipe('arrows'); const g = new Group(), M = pose ? new Matrix4().set(...pose) : new Matrix4(), L = this.size * 0.17, r = this.size * 0.0042; g.name = 'arrows'; this.loads = [];
    let own = g; const mat = new MeshBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, toneMapped: false }), put = (geo, at, dir) => { const m = new Mesh(geo, mat); m.position.copy(at); if (dir) m.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), dir); m.renderOrder = 9; own.add(m); return m; };
    const skin = this.parts.get(sim.part || 'part')?.children.filter((m) => solid(m)).map((m) => m.geometry) || [], moves = (p) => { let d0 = Infinity, u = [0, 0, 0]; for (const q of skin) { const a = q.getAttribute('position').array, d = q.getAttribute('_disp'); for (let i = 0; i < a.length; i += 3) { const e = (a[i] - p[0]) ** 2 + (a[i + 1] - p[1]) ** 2 + (a[i + 2] - p[2]) ** 2; if (e < d0) { d0 = e; u = [d.getX(i / 3), d.getY(i / 3), d.getZ(i / 3)]; } } } const w = new Vector3(...u), len = w.length(); return len ? w.transformDirection(M).multiplyScalar(len).toArray() : [0, 0, 0]; };
    const begin = (l) => { own = new Group(); g.add(own); return { g: own, u: moves(l.at) }; };
    const arrow = (tip, dir, len) => { const head = len * 0.24; put(new CylinderGeometry(r, r, len - head, 12), tip.clone().addScaledVector(dir, -(len + head) / 2), dir); put(new ConeGeometry(head * 0.36, head, 20), tip.clone().addScaledVector(dir, -head / 2), dir); return tip.clone().addScaledVector(dir, -len); };
    for (const l of sim.loads || []) {
      const mine = begin(l);
      const at = new Vector3(...l.at).applyMatrix4(M), d = new Vector3(...(l.vec || [0, 0, 0])).transformDirection(M); let hang = at;
      if (l.kind === 'torque' && d.lengthSq()) { const R = this.size * 0.075, ring = new TorusGeometry(R, r, 8, 48, Math.PI * 1.5), m = put(ring, at); m.quaternion.setFromUnitVectors(new Vector3(0, 0, 1), d); const e = new Vector3(0, -R, 0).applyQuaternion(m.quaternion).add(at), t = new Vector3(1, 0, 0).applyQuaternion(m.quaternion); put(new ConeGeometry(R * 0.2, R * 0.5, 20), e.clone().addScaledVector(t, R * 0.2), t); hang = new Vector3(-R, 0, 0).applyQuaternion(m.quaternion).add(at); }
      else if (l.kind === 'pressure' && d.lengthSq()) { // a row of short arrows pushing on the face
        const side = Math.abs(d.z) > 0.9 ? new Vector3(1, 0, 0) : new Vector3(0, 0, 1), gap = this.size * 0.09; for (const k of [-2, -1, 0, 1, 2]) { const tail = arrow(at.clone().addScaledVector(side, k * gap), d, L * 0.45); if (!k) hang = tail; }
      } else if (d.lengthSq()) hang = arrow(at, d, L);
      this.loads.push({ ...mine, text: l.label, kind: 'load', from: hang.toArray(), at: hang.toArray(), dir: d.lengthSq() ? d.toArray() : null });
    }
    for (const l of sim.fixed || []) { const mine = begin(l), at = new Vector3(...l.at).applyMatrix4(M); put(new SphereGeometry(r * 2.2, 20, 14), at); this.loads.push({ ...mine, text: l.label, kind: 'fixed', from: at.toArray(), at: at.toArray(), dir: null }); }
    this.extra.add(g); this.sway(this.stress?.uLoad.value ?? 1);
  }
  /** where each label hangs, in pixels: on the tail of its arrow, on the side away from the head */
  hang() { for (const l of this.loads) { const p = this.project(l.at); l.x = p[0]; l.y = p[1]; l.visible = p.visible; if (l.dir) { const q = this.project(l.at.map((x, k) => x + l.dir[k] * this.size * 0.1)), dx = p[0] - q[0], dy = p[1] - q[1]; l.side = Math.abs(dx) > Math.abs(dy) ? (dx < 0 ? 'left' : 'right') : dy < 0 ? 'top' : 'bottom'; } else l.side = 'right'; } }
  load(k) { if (this.stress) { this.stress.uLoad.value = k; this.sway(k); this.draw(); } }
  /** arrows and marks go where the bent metal goes */
  sway(k) { const b = this.stress?.uBend.value || 0; for (const l of this.loads) if (l.u) { l.at = l.from.map((x, i) => x + l.u[i] * b * k); l.g.position.set(...l.u).multiplyScalar(b * k); } }

  /** cloth on a body: every frame is the cloth's own solved positions. The stitches and the zip ride on the cloth they are sewn to. */
  async showDrape(sim, url) {
    const n = ++this.seq, kit = this.kit?.at === url('') ? this.kit.parts : [];
    const [body, cloth, ...trim] = await Promise.all([sim.body_glb ? loadGLB(url(sim.body_glb)).catch(() => null) : null, loadGLB(url(sim.glb)).catch(() => null), ...kit.map((p) => loadGLB(url(p.glb)).catch(() => null))]);
    if (n !== this.seq) return false;
    if (!cloth) return null;
    this.clearGhost(); this.clear(); this.solid = false;
    if (body) { const g = this.add('body', body, linen(formOf(body)), null, { edges: 0 }); g.userData.body = true; }
    const own = cloth.map(copy);
    this.cloth = own;
    own.forEach((g, i) => { const col = cloth[i].userData.color; const grp = this.add(`cloth${i}`, [g], this.weave(surface(sim.material || { color: col ? col.toArray() : [0.62, 0.61, 0.59] }, true), sim.material, url), null, { edges: 0 }); grp.children[0].userData.own = true; });
    this.stand(); this.trim = kit.flatMap((p, i) => (trim[i] || []).map((geo) => { const g = copy(geo), grp = this.add(`${p.id}-trim`, [g], p.material.metalness ? surface(p.material, false, finishOf(p, boxOf([geo]))) : surface(p.material, true), null, { edges: 0 }); grp.children[0].userData.own = true; return bindTrim(g, own); }));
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
    for (const t of this.trim || []) t();
    this.dirtyShadow = true; this.draw();
  }

  /** the flat pieces laid out in the real material, seen from above, as they will be cut. Returns where to write each name. */
  async showPattern(pattern, { material, url } = {}) {
    ++this.seq; this.clearGhost(); this.clear(); this.solid = false; this.spread = null; this.setUp(null); this.floor.group.visible = false; // laid out on nothing: no shadow to catch
    const pcs = (pattern?.pieces || []).filter((p) => p.outline?.length > 2).map((p) => { const xs = p.outline.map((q) => q[0]), ys = p.outline.map((q) => q[1]); return { p, x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys) }; });
    if (!pcs.length) return [];
    // shelves, tallest first, filling a sheet about as wide as the picture
    const gap = 0.07 * Math.max(...pcs.map((q) => Math.max(q.w, q.h))), aspect = Math.max(0.6, (this.w || 1400) / (this.h || 800)) * 1.15, lay = (W) => { let x = 0, y = 0, row = 0, far = 0; for (const q of [...pcs].sort((a, b) => b.h - a.h)) { if (x && x + q.w > W) { x = 0; y += row + gap * 1.7; row = 0; } q.X = x; q.Y = y; x += q.w + gap; row = Math.max(row, q.h); far = Math.max(far, x - gap); } return [far, y + row]; };
    let best = null; const sum = pcs.reduce((a, q) => a + q.w + gap, 0); for (let k = 1; k <= 24; k++) { const W = (sum * k) / 24; if (W < Math.max(...pcs.map((q) => q.w))) continue; const [w, h] = lay(W), s = Math.max(w / aspect, h); if (!best || s < best.s) best = { s, W }; } const [, H] = lay(best.W);
    const thick = pattern.thickness_mm || 1.2, out = [];
    pcs.forEach((q, i) => {
      const dx = q.X - q.x, dy = H - q.Y - q.h - q.y, pts = q.p.outline, s = new Shape(); pts.forEach(([x, y], k) => (k ? s.lineTo(x, y) : s.moveTo(x, y))); s.closePath();
      const geo = new ExtrudeGeometry(s, { depth: thick, bevelEnabled: false }); const mat = this.weave(surface(material || { color: [0.3, 0.3, 0.3], metalness: 0, roughness: 0.8 }, true), material, url);
      const pose = [1, 0, 0, dx, 0, 1, 0, dy, 0, 0, 1, 0, 0, 0, 0, 1], grp = this.add(`piece${i}`, [geo], mat, pose, { edges: 0 }); grp.children[0].userData.own = true;
      const line = (P, closed, op, lift = thick + 0.3) => { const a = []; for (let k = 0; k + (closed ? 0 : 1) < P.length; k++) { const u = P[k], w = P[(k + 1) % P.length]; a.push(u[0], u[1], lift, w[0], w[1], lift); } const g = new BufferGeometry(); g.setAttribute('position', new BufferAttribute(new Float32Array(a), 3)); const l = new LineSegments(g, new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: op, depthWrite: false, depthTest: false, toneMapped: false })); l.renderOrder = 4; l.userData.own = true; l.userData.noShadow = true; grp.add(l); };
      line(pts, true, 0.75);
      if (q.p.seam?.length > 2) { const g = new BufferGeometry(), a = stitches(q.p.seam, 5).flatMap(([x, y]) => [x, y, thick + 0.35]); g.setAttribute('position', new BufferAttribute(new Float32Array(a), 3)); const l = new LineSegments(g, new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.5, depthWrite: false, depthTest: false, toneMapped: false })); l.renderOrder = 4; l.userData.own = true; l.userData.noShadow = true; grp.add(l); }
      if (q.p.grain?.length === 2) { const [a, b] = q.p.grain, L = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, u = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], t = Math.min(14, L * 0.06); const V = [a, b, b, [b[0] - u[0] * t + u[1] * t * 0.4, b[1] - u[1] * t - u[0] * t * 0.4], b, [b[0] - u[0] * t - u[1] * t * 0.4, b[1] - u[1] * t + u[0] * t * 0.4]].flatMap(([x, y]) => [x, y, thick + 0.4]); const g = new BufferGeometry(); g.setAttribute('position', new BufferAttribute(new Float32Array(V), 3)); const l = new LineSegments(g, new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.45, depthWrite: false, depthTest: false, toneMapped: false })); l.renderOrder = 4; l.userData.own = true; l.userData.noShadow = true; grp.add(l); }
      out.push({ name: q.p.name, size: q.p.size || [q.w, q.h], at: [q.X + q.w / 2, H - q.Y - q.h - gap * 0.45, 0], box: [q.X, H - q.Y - q.h, q.X + q.w, H - q.Y] });
    });
    this.move(); this.measure(); this.fit(out.map((o) => o.at), { az: -Math.PI / 2, elev: 1.5 }, false); this.draw();
    return out;
  }

  setJoint(id, v) { this.values[id] = v; this.move(); this.dirtyShadow = true; this.draw(); }
  move() {
    const by = new Map(this.joints.map((j) => [j.child, j])), memo = new Map();
    const motion = (id, depth = 0) => {
      if (memo.has(id)) return memo.get(id);
      const j = by.get(id), m = new Matrix4();
      if (j && depth < 20) {
        if (j.blend) return m;
        const a = new Vector3(...j.axis).normalize(), d = (this.turns?.get(j.id)?.at ?? this.valueOf_(j)) - j.value;
        if (j.kind === 'prismatic') m.makeTranslation(a.x * d, a.y * d, a.z * d);
        else { const o = new Vector3(...j.origin); m.makeTranslation(o.x, o.y, o.z).multiply(new Matrix4().makeRotationAxis(a, (d * Math.PI) / 180)).multiply(new Matrix4().makeTranslation(-o.x, -o.y, -o.z)); }
        if (j.parent) m.premultiply(motion(j.parent, depth + 1));
      }
      memo.set(id, m); return m;
    };
    for (const [id, g] of this.parts) { g.matrix.multiplyMatrices(motion(id), g.userData.base); g.matrixWorldNeedsUpdate = true; this.flex(g); }
  }
  /** a screw driven along its travel can turn fifty times a second, which a screen shows as flicker. Past 1.5 turns a second it is drawn turning at that speed, and it settles on its true angle when the travel stops. */
  spin() {
    const now = performance.now(), dt = Math.min(0.05, (now - (this.spun || now)) / 1000), most = 540 * dt; let busy = false, any = false; this.spun = now;
    for (const j of this.joints) {
      if (j.kind !== 'revolute' || !j.ratio_of || this.joints.find((x) => x.id === j.ratio_of.joint)?.kind !== 'prismatic') continue; any = true;
      const to = this.valueOf_(j), t = this.turns.get(j.id) || { at: to, to }, went = to - t.to; let d = to - t.at;
      if (Math.abs(d) <= Math.max(most, 1e-6)) t.at = to; else { d %= 360; if (!went && Math.abs(d) > 180) d -= 360 * Math.sign(d); const step = went ? Math.sign(went) * most : Math.sign(d) * Math.min(Math.abs(d), most); t.at = to - d + step; busy = true; }
      t.to = to; this.turns.set(j.id, t);
    }
    if (any) this.move(); if (!busy) this.spun = 0; return busy;
  }
  valueOf_(j) { if (!j.ratio_of) return this.values[j.id] ?? j.value; const q = this.joints.find((x) => x.id === j.ratio_of.joint); return q ? j.value + (this.valueOf_(q) - q.value) * j.ratio_of.ratio : j.value; }
  /** a part that bends rather than moves: its solved shape at one end of the travel, blended towards the other */
  flex(g) {
    const f = g.userData.bend; if (!f) return;
    const j = f.joint, k = (this.valueOf_(j) - j.min) / (j.max - j.min || 1); if (f.at === k) return; f.at = k;
    g.children.filter((x) => solid(x)).forEach((m, i) => { const p = m.geometry.getAttribute('position'), a = f.a[i], b = f.b[i]; if (!b || b.length !== a.length) return; for (let n = 0; n < a.length; n++) p.array[n] = a[n] + (b[n] - a[n]) * k; p.needsUpdate = true; m.geometry.computeVertexNormals(); });
  }

  measure() {
    this.root.updateMatrixWorld(true); this.extra.matrix.copy(this.root.matrix); this.extra.updateMatrixWorld(true);
    this.hull = this.corners(); const b = this.box = new Box3().setFromPoints([...this.hull.values()].flat());
    if (b.isEmpty()) b.set(new Vector3(-1, -1, -1), new Vector3(1, 1, 1));
    this.mid = b.getCenter(new Vector3()); this.ext = b.getSize(new Vector3()); this.size = Math.max(this.ext.x, this.ext.y, this.ext.z) || 1;
    NEAR.uMidW.value.copy(this.mid); NEAR.uInv.value = 0.75 / this.size;
    this.floor.place(this.mid, b.min.z, Math.max(this.ext.x, this.ext.y, this.size * 0.5)); this.dirtyShadow = true;
  }
  /** the outermost points of each part in a few dozen directions: enough to frame it closely and to keep labels off it */
  corners() {
    const out = new Map();
    for (const [id, g] of this.parts) {
      const pts = []; for (const m of g.children) if (solid(m)) { m.geometry.userData.far ||= farPoints(m.geometry); for (const p of m.geometry.userData.far) pts.push(p.clone().applyMatrix4(m.matrixWorld)); }
      out.set(id, pts);
    }
    return out;
  }
  /** which way is up for this kind of thing: a clamp is drawn lying down in its own file and stands when it is used */
  setUp(up) { if (this.up === up) return false; this.up = up; this.root.matrix.identity(); if (up === 'y') this.root.matrix.makeRotationX(Math.PI / 2); this.root.matrixWorldNeedsUpdate = true; return true; }

  /** frame everything, leaving room at the edges for the dimensions */
  fit(points, view, glide, { travel = false, panel = null } = {}) {
    if (!this.size) return;
    if (this.setUp(view.up || null)) this.measure();
    if (panel) this.pad = { l: panel.left ?? 64, r: panel.right ?? 64, t: panel.top ?? 30, b: panel.bottom ?? 84 };
    this.framed = true;
    if (!this.w) return;
    const P = points.map((p) => new Vector3(...p).applyMatrix4(this.root.matrix)), some = [...this.hull].filter(([id]) => !(this.stress && this.parts.get(id)?.userData.context)).flatMap(([, p]) => p); P.push(...some);
    if (travel && this.joints.length) { const was = { ...this.values }; for (const j of this.joints.filter((j) => !j.ratio_of)) for (const v of [j.min, j.max]) { this.values[j.id] = v; this.move(); this.root.updateMatrixWorld(true); P.push(...[...this.corners().values()].flat()); this.values[j.id] = was[j.id]; } this.values = was; this.move(); this.root.updateMatrixWorld(true); }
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
    // tool marks as fine as this picture can carry at its first distance; zooming in then shows them larger, as it would
    const mark = (s * this.r.getPixelRatio()) * 0.017; this.root.traverse((x) => { if (x.material?.userData.grain) x.material.userData.grain.value = mark; });
    this.orbit.set({ az, elev, dist, target: t }, glide);
  }

  /** point -> [x, y, z] in pixels of the picture, z > 1 behind the camera; also .x .y .visible. With a part's id the point travels with that part. */
  project(at, part) {
    const v = (this._v ||= new Vector3()).set(...at), g = part && this.parts.get(part);
    if (g) v.applyMatrix4((this._m ||= new Matrix4()).copy(g.userData.base).invert()).applyMatrix4(g.matrix);
    v.applyMatrix4(this.root.matrix).project(this.cam);
    const out = [((v.x + 1) / 2) * this.w, ((1 - v.y) / 2) * this.h, v.z]; out.x = out[0]; out.y = out[1]; out.visible = v.z < 1 && v.x > -1 && v.x < 1 && v.y > -1 && v.y < 1; return out;
  }
  /** is there metal between the camera and this point? */
  hidden(at) {
    const p = new Vector3(...at).applyMatrix4(this.root.matrix), d = p.clone().sub(this.cam.position), ray = (this._ray ||= new Raycaster()), far = d.length(), ms = []; for (const g of this.parts.values()) for (const m of g.children) if (solid(m)) ms.push(m);
    ray.set(this.cam.position, d.normalize()); ray.far = far - this.size * 0.02; const hit = ray.intersectObjects(ms, false).length > 0; ray.far = Infinity; return hit;
  }
  /** each part's outline on screen, as a convex polygon */
  outlines() { const out = []; for (const pts of this.hull?.values() || []) { const q = pts.map((p) => { const v = (this._v ||= new Vector3()).copy(p).project(this.cam); return [((v.x + 1) / 2) * this.w, ((1 - v.y) / 2) * this.h]; }); if (q.length > 2) out.push(hull2(q)); } return out; }
  /** the part's outline box on screen, for keeping labels off it */
  screenBox() {
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for (const poly of this.outlines()) for (const [u, w] of poly) { x0 = Math.min(x0, u); x1 = Math.max(x1, u); y0 = Math.min(y0, w); y1 = Math.max(y1, w); }
    return [x0, y0, x1, y1];
  }
}

const TRIM = ['thread', 'nickel']; // sewn on, so they follow the cloth
const boxOf = (geos) => { const b = new Box3(); for (const g of geos) { g.boundingBox || g.computeBoundingBox(); b.union(g.boundingBox); } return b; };
/** where a tailor's form has its seams: its axis and its waist */
function formOf(geos) {
  const b = boxOf(geos), P = geos[0].getAttribute('position').array, h = b.max.z - b.min.z, w = new Float32Array(40); let at = 20;
  for (let i = 0; i < P.length; i += 3) { const k = Math.min(39, Math.floor(((P[i + 2] - b.min.z) / h) * 40)); w[k] = Math.max(w[k], Math.abs(P[i])); }
  for (let k = 8; k < 26; k++) if (w[k] && w[k] < w[at]) at = k;
  return { mid: [(b.min.x + b.max.x) / 2, (b.min.y + b.max.y) / 2], waist: b.min.z + ((at + 0.5) / 40) * h };
}
/** from u to one end, to the other end, and back to u, easing at each turn; q runs 0 to 1 */
function threePoint(q, u) { const stops = [u, 1, 0, u], len = [1 - u, 1, u], t = q; let a = 0; for (let k = 0; k < 3; k++) { if (t <= a + len[k] / 2 || k === 2) { const s = Math.min(1, Math.max(0, (t - a) / (len[k] / 2 || 1))), e = (1 - Math.cos(Math.PI * s)) / 2; return stops[k] + (stops[k + 1] - stops[k]) * e; } a += len[k] / 2; } return u; }
/** the line broken into stitches, as pairs of points */
function stitches(P, step) { const out = []; let on = true, left = step; for (let k = 0; k + 1 < P.length; k++) { let [x, y] = P[k]; const [X, Y] = P[k + 1]; let L = Math.hypot(X - x, Y - y); while (L > 1e-6) { const d = Math.min(L, left), nx = x + ((X - x) * d) / L, ny = y + ((Y - y) * d) / L; if (on) out.push([x, y], [nx, ny]); x = nx; y = ny; L -= d; left -= d; if (left <= 1e-6) { on = !on; left = on ? step : step * 0.7; } } } return out; }
const DIRS = (() => { const d = []; for (let i = 0; i < 60; i++) { const z = 1 - (2 * i + 1) / 60, r = Math.sqrt(1 - z * z), a = i * 2.399963; d.push([r * Math.cos(a), r * Math.sin(a), z]); } for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) d.push([x, y, z]); return d; })();
function farPoints(geo) {
  const p = geo.getAttribute('position').array, n = p.length / 3, best = new Float64Array(DIRS.length).fill(-Infinity), at = new Int32Array(DIRS.length), step = n > 60000 ? 3 : 1;
  for (let i = 0; i < n; i += step) { const x = p[3 * i], y = p[3 * i + 1], z = p[3 * i + 2]; for (let k = 0; k < DIRS.length; k++) { const d = DIRS[k], v = x * d[0] + y * d[1] + z * d[2]; if (v > best[k]) { best[k] = v; at[k] = i; } } }
  return [...new Set(at)].map((i) => new Vector3(p[3 * i], p[3 * i + 1], p[3 * i + 2]));
}
function hull2(P) { P.sort((a, b) => a[0] - b[0] || a[1] - b[1]); const half = (L) => { const h = []; for (const p of L) { while (h.length > 1 && (h[h.length - 1][0] - h[h.length - 2][0]) * (p[1] - h[h.length - 2][1]) - (h[h.length - 1][1] - h[h.length - 2][1]) * (p[0] - h[h.length - 2][0]) <= 0) h.pop(); h.push(p); } h.pop(); return h; }; return [...half(P), ...half([...P].reverse())]; }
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
  const V = { clamp: { az: -Math.PI / 2 - 0.5, elev: 0.2, up: 'y' }, stage: { az: -2.15, elev: 0.48 }, drape: { az: Math.PI / 2 - 0.42, elev: 0.06 } }[['vest', 'skirt'].includes(verb) ? 'drape' : verb];
  if (V) return V;
  const flat = ext.z < 0.4 * Math.max(ext.x, ext.y);
  return flat ? { az: -2.0, elev: 0.75 } : { az: -2.0, elev: 0.32 };
}
export function webglWorks() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2')); } catch { return false; }
}
