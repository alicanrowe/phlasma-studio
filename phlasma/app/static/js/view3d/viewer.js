// The photograph of the part. Draws only when something changed; text and dimensions are HTML laid over it (dims.js).
import {
  InstancedMesh, SplineCurve,
  ACESFilmicToneMapping, LatheGeometry, Vector2, ConeGeometry, CylinderGeometry, MeshBasicMaterial, RepeatWrapping, ShapeGeometry, SphereGeometry, TextureLoader, TorusGeometry, Box3, BufferAttribute, BufferGeometry, ExtrudeGeometry, Group, LineSegments, LineBasicMaterial, Matrix4, Mesh, PCFShadowMap, PerspectiveCamera, Raycaster, SRGBColorSpace, Scene, Shape, Vector3, WebGLRenderer,
} from '/vendor/three.module.js';
import { loadGLB } from './glb.js';
import { bevels, creases, rims } from './edges.js';
import { Orbit } from './orbit.js';
import { bentCopy, paintOn, smoothAt, smoothStress } from './smooth.js';
import { isWood } from './wood.js';
import { bindTrim } from './trim.js';
import { EDGE_PX, EDGE_ROT, Floor, NEAR, edgeLight, finishOf, lamps, linen, rimLamps, CALM, rampCSS, mask, outline, RAMP_CSS, TAPS, bentDepth, company, strainSurface, stressSurface, studioLight, surface, veil } from './studio.js';

/** where a part was cut open: at the plane its back half stops on, or along the middle when only the upper front quarter is gone */
const cutAt = (p, b) => (p.bbox && b.min.y < p.bbox[0][1] + 0.01 ? { ...p, cut: 0, quarter: true } : { ...p, cut: b.min.y });
/** the metal or cloth itself, not the light on its edges */
const solid = (x) => x.isMesh && !x.userData.edge;
const AZ = -Math.PI / 2; // the lights are drawn for a camera standing at -Y

export class Viewer {
  constructor(canvas, { onFrame, onFit, onRest } = {}) {
    this.canvas = canvas; this.onFrame = onFrame; this.onFit = onFit; this.onRest = onRest; this.subs = new Set(); this.loads = []; this.scale = 'part';
    const r = this.r = new WebGLRenderer({ canvas, antialias: true, stencil: true, powerPreference: 'high-performance' });
    r.setClearColor(0x000000, 1); r.toneMapping = ACESFilmicToneMapping; r.toneMappingExposure = 1.0; r.outputColorSpace = SRGBColorSpace;
    r.shadowMap.enabled = true; r.shadowMap.type = PCFShadowMap; r.shadowMap.autoUpdate = false;
    this.scene = new Scene(); this.scene.environment = studioLight(r);
    this.cam = new PerspectiveCamera(26, 1, 1, 1e5);
    this.lamps = lamps(); this.lamps.forEach((l) => this.scene.add(l, l.target)); this.rims = rimLamps(); this.rims.forEach((l) => this.scene.add(l, l.target));
    this.floor = new Floor(r); this.scene.add(this.floor.group);
    this.root = new Group(); this.root.matrixAutoUpdate = false; this.scene.add(this.root); this.extra = new Group(); this.extra.matrixAutoUpdate = false; this.scene.add(this.extra); // arrows and the old outline: drawn, never measured
    this.parts = new Map(); this.joints = []; this.values = {}; this.pad = { l: 60, r: 60, t: 40, b: 90 };
    this.orbit = new Orbit(canvas, this.cam, { change: () => this.draw(), frame: (az, elev) => this.frameAt(az, elev), rest: () => this.onRest?.() });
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
    if (this.framed && !this.orbit.moved) this.onFit?.(); this.draw();
  }

  /** pixels of the picture that lie under the page's own words. The part is framed in what is left, and the picture fades out under the type. */
  cover(c = {}) {
    const k = { left: 0, top: 0, right: 0, bottom: 0, ...c }, was = this.under; if (was && ['left', 'top', 'right', 'bottom'].every((q) => was[q] === k[q])) return; this.under = k;
    this.veiled = null; this.fade(); if (this.framed && !this.orbit.moved) this.onFit?.(); this.draw();
  }
  /** nothing is ever drawn under the page's words: black there. Where the part runs on past an edge it goes dark softly; where it stops short of one it is never dimmed */
  fade() {
    const k = this.under; if (!k) return; const b = this.w && this.size && this.hull?.size ? this.screenBox() : null, A = this.area, past = b && [A.x0 - b[0], b[2] - A.x1, A.y0 - b[1], b[3] - A.y1];
    const soft = [24, 24, 14, 14].map((s, i) => (past ? 4 * Math.round((past[i] > 0 ? Math.min(94, 4 + 1.5 * past[i]) : Math.min(s, Math.max(2, -past[i]))) / 4) : s)), sig = soft.join(); if (sig === this.veiled) return; this.veiled = sig;
    const edge = (to, px, n) => (px > 8 ? `linear-gradient(${to},#0000 ${px - 2}px,#000 ${px + n}px)` : null), M = [edge('90deg', k.left, soft[0]), edge('270deg', k.right, soft[1]), edge('180deg', k.top, soft[2]), edge('0deg', k.bottom, soft[3])].filter(Boolean).join(','), st = this.canvas.style;
    st.maskImage = M || ''; st.maskComposite = M ? 'intersect' : '';
  }
  /** is this place, in pixels, on the free part of the picture? */
  room(u, g = 2) { const A = this.area; return u[0] > A.x0 + g && u[0] < A.x1 - g && u[1] > A.y0 + g && u[1] < A.y1 - g; }
  /** the part of the picture with nothing over it */
  get area() { const c = this.under || { left: 0, top: 0, right: 0, bottom: 0 }; return { x0: c.left, y0: c.top, x1: this.w - c.right, y1: this.h - c.bottom }; }

  draw() {
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => { this.raf = 0; this.paint(); });
  }

  /** how much work a moving picture gets. A still one always gets everything. */
  pace() {
    const now = performance.now(), dt = now - (this.last_ || 0), on = dt < 400; this.last_ = now; clearTimeout(this.rest);
    if (on) { this.took = (this.took || 16) * 0.8 + dt * 0.2; this.run = (this.run || 0) + 1; } else this.run = 0;
    if (this.run > 8 && this.took > 24 && (this.tier || 0) < 3) { this.tier = (this.tier || 0) + 1; this.took = 16; this.run = 0; } // too slow: first fewer shadow samples, then fewer pixels
    const t = this.run ? this.tier || 0 : 0, full = Math.min(3, Math.max(2, devicePixelRatio || 1)), q = [full, full, Math.min(full, 1.5), 1][t]; TAPS.value = t ? 8 : 20;
    if (this.r.getPixelRatio() !== q) { this.r.setPixelRatio(q); this.r.setSize(this.w, this.h, false); }
    if (t) this.rest = setTimeout(() => { this.last_ = 0; this.draw(); }, 260);
  }

  paint() {
    if (!this.w || this.lost) return; if (!this.still) this.pace();
    const o = this.orbit, rot = o.az - AZ;
    o.apply(); this.fade(); if (this.spin()) this.draw();
    if (this.size) { const q = Math.max(this.size, this.near_ || 0); this.cam.near = Math.max(o.dist * 0.02, o.dist - q * 1.6); this.cam.far = o.dist + q * 6; this.cam.updateProjectionMatrix(); }
    this.scene.environmentRotation.set(0, 0, rot); EDGE_ROT.value = rot; EDGE_PX.value = (2 * Math.tan((this.cam.fov * Math.PI) / 360)) / this.h; this.floor.look(this.canvas.width, this.canvas.height, this.r.getPixelRatio(), this.area);
    if (this.size) for (const l of this.lamps) { // the lamps follow the camera round, like a turntable
      const d = new Vector3(...l.userData.dir).normalize().applyAxisAngle(new Vector3(0, 0, 1), rot), c = l.shadow.camera, q = this.size * 0.85;
      l.position.copy(this.mid).addScaledVector(d, this.size * 3); l.target.position.copy(this.mid); l.target.updateMatrixWorld();
      Object.assign(c, { left: -q, right: q, top: q, bottom: -q, near: this.size, far: this.size * 5 }); l.shadow.normalBias = this.size * 0.008; c.updateProjectionMatrix();
    }
    if (this.size) { const key = rot.toFixed(4) + this.size; if (this.dirtyShadow || key !== this.shadeKey) { this.shadeKey = key; this.r.shadowMap.needsUpdate = true; } }
    for (const l of this.rims) { l.visible = !!this.dressed; l.position.set(...l.userData.dir).applyAxisAngle(new Vector3(0, 0, 1), rot); } this.scene.environmentIntensity = this.dressed ? 1.15 : 1;
    if (this.dirtyShadow && this.size) { this.dirtyShadow = false; this.floor.bake(this.scene, [this.floor.group, this.extra, ...this.lines()]); }
    for (const l of this.loads) l.g?.children.forEach((m) => { if (m.userData.px) m.scale.setScalar(m.userData.px * o.dist * EDGE_PX.value); if (m.userData.flat) m.quaternion.setFromRotationMatrix(this.extra.matrixWorld).invert().multiply(this.cam.quaternion); }); // marks are the same size on a large part and a small one
    this.r.render(this.scene, this.cam); this.hang();
    if (o.moved !== this.wasMoved) { this.wasMoved = o.moved; this.canvas.dispatchEvent(new CustomEvent('moved', { detail: { moved: o.moved } })); }
    this.onFrame?.(); for (const f of this.subs) f(this);
  }

  /** what is shown, as a picture of its own size. Drawn and put back inside one turn of the page, so nothing flickers. */
  async toBlob({ w = 960, h = 600, type = 'image/webp', quality = 0.86, pad = 0.07 } = {}) {
    if (!this.size || !this.w || this.lost) return null;
    const o = this.orbit, r = this.r, was = { w: this.w, h: this.h, pad: this.pad, under: this.under, ratio: r.getPixelRatio(), mark: this.mark, wants: this.wants, cloud: this.cloud, base: this.base, o: { az: o.az, elev: o.elev, zoom_: o.zoom_, slid: [...o.slid], home: o.home, moved: o.moved, fly: o.fly, ebb: o.ebb, stir: o.stir } }, vis = this.extra.visible, out = document.createElement('canvas'); out.width = w; out.height = h;
    const set = (W, H, q) => { this.w = W; this.h = H; r.setPixelRatio(q); r.setSize(W, H, false); this.cam.aspect = W / H; this.cam.updateProjectionMatrix(); }, tell = this.onFrame, subs = this.subs, moved = this.wasMoved; this.onFrame = null; this.subs = new Set(); this.wasMoved = false; this.still = true; TAPS.value = 20; this.shadeKey = null;
    try { this.under = null; this.extra.visible = false; this.pad = { l: w * pad, r: w * pad, t: h * pad, b: h * pad }; set(w, h, 2); this.fit([], { az: o.az, elev: o.elev, up: this.up }, false); this.paint(); const c = out.getContext('2d'); c.imageSmoothingQuality = 'high'; c.drawImage(this.canvas, 0, 0, w, h); }
    finally { this.onFrame = tell; this.subs = subs; this.pad = was.pad; this.under = was.under; this.mark = was.mark; set(was.w, was.h, was.ratio); Object.assign(this, { wants: was.wants, cloud: was.cloud, base: was.base, seen: null }); Object.assign(o, was.o); this.extra.visible = vis; this.wasMoved = moved; this.grain(); this.shadeKey = null; this.paint(); this.still = false; }
    return new Promise((ok) => out.toBlob(ok, type, quality));
  }

  lines() { const out = []; this.root.traverse((x) => { if (x.isLineSegments || x.userData.noShadow) out.push(x); }); return out; }

  clear() {
    if (this.exposed != null) { this.r.toneMappingExposure = this.exposed; this.exposed = null; }
    this.glass = null; this.spotted = null; this.near_ = 0;
    this.dressed = false; this.flat = false; this.strain = null;
    this.root.traverse((x) => { x.material?.dispose?.(); if (x.userData.own) x.geometry?.dispose?.(); });
    this.floor.group.visible = true; this.pushAt = null; this.root.clear(); this.parts.clear(); this.pause(); this.loads = []; this.stress = null; this.cloth = null; this.peak = null; this.trim = []; this.wipe('arrows'); this.wipe('setting'); this.joints = []; this.values = {}; this.size = 0; this.framed = false;
  }

  add(id, geos, material, pose, { edges = 1 } = {}) {
    if (material.userData.hide) geos.forEach((q) => rims(q));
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
    if (ghost) this.keepGhost(new Map(parts.map((p, i) => [p.id, geos[i] && { geos: geos[i], B: new Matrix4().set(...p.pose) }]))); else this.clearGhost();
    const from = this.framed && this.cloud && this.orbit.home ? this.orbit.pose : null, held = { ...this.values }, same = this.last?.parts === parts; this.clear(); this.last = { parts, joints, url, section }; this.spread = spread(parts, joints); this.kit = { at: url(''), parts: parts.filter((p) => TRIM.includes(p.material?.id)), url };
    parts.forEach((p, i) => {
      if (!geos[i]) return;
      const open = cut(p) || (!!p.section_glb && p.glb === p.section_glb);
      const pose = [...p.pose];
      if (this.spread) { pose[3] += this.spread[i].x; pose[7] += this.spread[i].y; pose[11] += this.spread[i].z; }
      const k = (joints || []).findIndex((j, n) => bends[n] && j.blend.part === p.id), own = k >= 0 ? geos[i].map(copy) : geos[i];
      const see = p.context && !p.shown && !cut(p), form = p.context && p.id === 'body', cloth = !form && !!(p.material?.double_sided || p.material?.id === 'thread'), mat = form ? linen(formOf(geos[i])) : surface(p.material, cloth, form || cloth ? null : finishOf(open ? cutAt(p, boxOf(geos[i])) : p, open && p.bbox ? new Box3(new Vector3(...p.bbox[0]), new Vector3(...p.bbox[1])) : boxOf(geos[i]), geos[i])); if (!form && p.material?.normal_map) this.weave(mat, p.material, url);
      const seated = parts.find((q) => q.id === `${p.id}_key`); if (seated) mat.userData.seat?.(seated, p); // the seat a key lies in is a deep narrow slot: dark
      const g = this.add(p.id, own, mat, pose, form || p.material?.double_sided || ['thread', 'music_wire'].includes(p.material?.id) ? { edges: 0 } : see ? { edges: geos[i].length > 3 ? 0 : 0.45 } : k >= 0 ? { edges: 0 } : ['motor', 'cast_aluminium'].includes(p.material?.id) ? { edges: 0.3 } : isWood(p.material?.id) ? { edges: 0.28 } : /_key$/.test(p.id) || ['black_plastic', 'rubber'].includes(p.material?.id) ? { edges: 0.3 } : parts.length > 1 && /^(blackoxide|zinc)$/.test(finishOf(p, boxOf(geos[i]), geos[i]).id) ? { edges: 0.5 } : p.finish === 'plate' && parts.length > 1 ? { edges: 2.6 } : p.finish === 'plate' ? { edges: 1.4 } : {});
      g.userData.round = ['motor', 'cast_aluminium'].includes(p.material?.id) || !form && !cloth && (!!p.section_glb && !!open || finishOf(p, boxOf(geos[i]), geos[i]).round); if (form) g.userData.body = true; else if (open) g.children.forEach((x) => { x.castShadow = false; }); // the half that is left would keep the light off what it holds
      else if (see) { g.userData.context = true; this.faint(g, ...(p.id === 'guide_frame' ? [0.16, 0.6] : [0.07, 0.42])); }
      if (k >= 0) { g.children.forEach((x) => { if (solid(x)) x.userData.own = true; }); g.userData.bend = { joint: joints[k], a: geos[i].map((q) => q.getAttribute('position').array), b: bends[k].map((q) => q.getAttribute('position').array), at: null }; }
    });
    this.stand(); this.joints = joints || [];
    for (const j of this.joints) this.values[j.id] = same && j.id in held ? held[j.id] : j.value;
    this.turns = new Map();
    this.solid = true; this.move(); this.measure(); if (from) { this.framed = true; this.gather(); this.rebase(); this.orbit.easeFrom(from); } this.draw();
    return geos.some(Boolean);
  }
  /** what the part is fixed to, only hinted at: the screws (washer and socket head, ISO 7089 and ISO 4762 to the nearest round figure). Not measured, not part of any check */
  setting(o) { // o.load: the push it is made for, as an arrow standing on the face it lands on
    this.wipe('setting'); this.pushAt = null; const p = o && this.parts.get(o.part); if (!p) { this.draw(); return; } const g = new Group(), [lo, hi] = o.bbox; g.name = 'setting'; g.matrixAutoUpdate = false; g.matrix.copy(p.matrix);
    const put = (geo, mat, k, x, y, z) => { const m = new Mesh(geo, mat); m.rotation.y = Math.PI / 2; m.position.set(x, y, z); m.renderOrder = k; m.userData.noShadow = true; g.add(m); };
    
    if (o.load) { const L = new Vector3(...o.load.vec).normalize(), k = this.size * 0.17, w = this.size * 0.0022, h = k * 0.24, mat = new MeshBasicMaterial({ color: 0xffffff, toneMapped: false }), tip = new Vector3(...o.load.at).addScaledVector(L, o.load.hangs ? k : 0); this.pushAt = [tip.toArray(), tip.clone().addScaledVector(L, -k).toArray()]; for (const [geo, back] of [[new CylinderGeometry(w, w, k - h, 12), (k + h) / 2], [new ConeGeometry(h * 0.24, h, 24), h / 2]]) { const m = new Mesh(geo, mat); m.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), L); m.position.copy(tip).addScaledVector(L, -back); m.userData.noShadow = true; g.add(m); } }
    for (const { at: [x, y, z], d, t } of o.screws) { const w = d * 0.18, turned = (pts) => { const q = new LatheGeometry(pts.map(([a, b]) => new Vector2(a, b)), 48); q.rotateX(Math.PI / 2); return q; }, b = 0.06 * d, body = turned([[0, 0], [d, 0], [d, w], [0.77 * d, w], [0.77 * d, w + d - b], [0.77 * d - b, w + d], [0.45 * d, w + d], [0.45 * d, w + d / 2], [0, w + d / 2]]); put(body, mask(), 2, x + t, y, z); put(body, veil(0.13, 0.5), 3, x + t, y, z); }
    this.extra.add(g); this.draw();
  }
  /** the side to look at a bracket from: as high as it can be seen from with its screw holes still in sight under the arm, so its top face, its leg and its holes all show. view: the run's own */
  sideOf(view) {
    const v = viewFor(view?.verb, this.ext, view?.low); if (!view?.low || !this.size || view.verb !== 'make') return v; if (this.sided?.view === view && (this.ghosted || this.sided.size === this.size)) return this.sided.v;
    const t = (view.dims || []).filter((d) => d.kind === 'diameter' && Math.abs(d.a[0] - d.b[0]) < 1e-6 && d.b[0] > 0), x = t[0]?.a[0], holes = x == null ? [] : (view.sims || []).flatMap((q) => q.fixed || []).filter((l) => l.label === 'screwed down' && Math.abs(l.at[0]) < 0.05).map((l) => [x, l.at[1], l.at[2]]), at = holes.length ? holes : t.map((d) => d.a.map((q, i) => (q + d.b[i]) / 2)); if (!at.length) return v;
    const rim = Math.max(0.3, Math.abs(t[0].b[1] - t[0].a[1]) / 2 + Math.abs(t[0].b[2] - t[0].a[2]) / 2) * 1.15, pts = at.flatMap((p) => [[0, 0], [rim, 0], [-rim, 0], [0, rim], [0, -rim]].map(([y, z]) => new Vector3(p[0] + this.size * 1e-3, p[1] + y, p[2] + z).applyMatrix4(this.root.matrix))), ms = [...this.parts.values()].flatMap((g) => g.children.filter(solid)), ray = new Raycaster(), eye = new Vector3(), far = this.size * 3.4; let best = null;
    for (const elev of [0.42, 0.36, 0.3, 0.25, 0.2, 0.16, 0.12]) for (const az of [-0.98, -0.84, -0.7, -0.56, -0.42, -1.12, -1.22]) {
      eye.set(Math.cos(elev) * Math.cos(az), Math.cos(elev) * Math.sin(az), Math.sin(elev)).multiplyScalar(far).add(this.mid); let seen = 0; for (const q of pts) { const d = q.clone().sub(eye), L = d.length(); ray.set(eye, d.normalize()); ray.far = L - this.size * 5e-4; if (!ray.intersectObjects(ms, false).length) seen++; }
      const score = 3 * (seen / pts.length) + 1.6 * elev - 0.5 * Math.abs(az + 0.98) + 0.3 * Math.cos(az); if (!best || score > best.score) best = { score, az, elev, seen };
    }
    this.sided = { view, size: this.size, v: { ...v, az: best.az, elev: best.seen ? best.elev : 0.3 } }; return this.sided.v;
  }
  /** where something coming from outside along d first touches the part: a load is drawn on the face it pushes, whichever point of the part its sum is worked out at */
  touch(at, d, id = null) {
    const g = id ? [this.parts.get(id)].filter(Boolean) : [...this.parts.values()], ms = g.flatMap((q) => q.children.filter(solid)), L = new Vector3(...d); if (!ms.length || !L.lengthSq()) return at; L.normalize(); this.root.updateMatrixWorld(true);
    const M = this.root.matrix, P = new Vector3(...at), to = L.clone().transformDirection(M), I = M.clone().invert(), box = this.near3(), e = this.size * 2e-3, inside = new Vector3(...at.map((x, k) => Math.min(Math.max(box.min[k] + e, x), box.max[k] - e))), first = (p) => new Raycaster(p.clone().addScaledVector(L, -4 * this.size).applyMatrix4(M), to).intersectObjects(ms, false).map((q) => q.point.applyMatrix4(I)).sort((a, b) => a.distanceTo(P) - b.distanceTo(P))[0];
    const h = first(P) || first(inside); return h ? h.toArray() : at; // a load at the very end of an arm runs along its end face and misses it: asked again a hair further in; // the far side of the metal faces away from the push, so the ray, which sees front faces only, never stops there
  }
  /** turn a part into a faint solid shape: its nearest skin only, no wire */
  faint(g, face, rim, bent = null, body = 0) {
    for (const m of g.children.filter(solid)) { const d = new Mesh(m.geometry, mask(0.00002, bent)); if (bent) m.frustumCulled = d.frustumCulled = false; d.userData.edge = true; d.renderOrder = 2; d.userData.noShadow = true; g.add(d); m.material = veil(face, rim, 0, bent, body); m.renderOrder = 3; }
    g.children.forEach((x) => { x.castShadow = x.receiveShadow = false; x.userData.noShadow = true; if (!x.renderOrder) x.renderOrder = 4; });
  }
  /** open or close the parts that can be cut open, without moving the camera or the joints */
  get section() { return !!this.last?.section; }
  async setSection(on) { const l = this.last; if (!l || !!on === l.section) return false; return this.showParts(l.parts, l.joints, l.url, { section: !!on }); }
  /** the new shape while a number is being changed, over an outline of the last finished one. The camera stays. */
  preview(parts, { joints, url, ghost = true } = {}) { return this.showParts(parts, joints || this.joints, url, { ghost }); }
  /** the last finished shape (not the last guess), all of it, as one thin line round the outside: never a second solid part */
  keepGhost(now) {
    if (this.solid) { this.old = new Map(); for (const [id, p] of this.parts) if (!p.userData.context && !p.userData.body) this.old.set(id, { M: p.matrix.clone(), B: p.userData.base.clone(), geos: p.children.filter(solid).map((m) => m.geometry) }); this.oldSize = this.size; }
    this.wipe('ghost'); const g = new Group(); g.name = 'ghost'; this.ghosted = true;
    const was = [...(this.old || [])], all = was.filter(([id, o]) => { const n = now?.get(id); return !n || !same3(o, n); }).map(([, o]) => o), fresh = [...(now || [])].filter(([, n]) => n).map(([, n]) => ({ geos: n.geos, M: n.B })); this.differs = !!this.old && (all.length > 0 || [...(now?.keys() || [])].some((id) => !this.old.has(id)));
    if (all.length) for (const [k, mat, times, over] of outline(this.r)) for (const o of over ? fresh : all) for (const q of o.geos) { const x = times > 1 ? new InstancedMesh(q, mat, times) : new Mesh(q, mat); x.frustumCulled = false; x.matrixAutoUpdate = false; x.matrix.copy(o.M); x.renderOrder = 20 + k; x.userData.noShadow = true; g.add(x); }
    this.was_ = all; this.extra.add(g);
  }
  /** places on the old shape that the new one leaves bare, in pixels, the barest first: where its name can point */
  ghostSpots() {
    if (!this.ghosted || !this.was_?.length || !this.size) return []; const on = this.shape2(true), out = [], v = new Vector3();
    for (const o of this.was_) for (const g of o.geos) { const p = g.getAttribute('position').array, step = 3 * Math.max(1, Math.round(p.length / 3 / 500)); for (let i = 0; i < p.length; i += step) { v.set(p[i], p[i + 1], p[i + 2]).applyMatrix4(o.M).applyMatrix4(this.extra.matrixWorld).project(this.cam); const x = ((v.x + 1) / 2) * this.w, y = ((1 - v.y) / 2) * this.h; if (v.z < 1 && this.room([x, y], 12)) out.push([x, y]); } }
    const free = ([x, y]) => { let n = 0; for (let k = 0; k < 16; k++) for (const r of [6, 14, 24]) if (!on(x + r * Math.cos(k * Math.PI / 8), y + r * Math.sin(k * Math.PI / 8))) n++; return n; };
    const bare = out.filter((q) => !on(...q)); if (!bare.length) return out.sort((a, b) => b[0] - a[0]).filter((_, i, a) => i < 12 || i >= a.length - 12).map((q) => [...q, 0]); // the new shape covers all of it: its two sides
    return bare.map((q) => [...q, free(q)]).sort((a, b) => b[2] - a[2]);
  }
  clearGhost() { this.was_ = null; this.ghosted = false; this.old = null; this.wipe('ghost'); this.draw(); }
  wipe(name) { for (const g of [...this.extra.children]) if (g.name === name) { g.traverse((x) => { x.material?.dispose?.(); if (name !== 'ghost') x.geometry?.dispose?.(); }); this.extra.remove(g); } }

  /** look at some parts with the rest out of the way; null brings everything back */
  hideOthers(ids) { const keep = ids && new Set(ids); for (const [id, g] of this.parts) g.visible = !keep || keep.has(id); this.dirtyShadow = true; this.draw(); }

  /** show one small part that sits inside another: what it is fitted into turns to glass, so all of it can be seen. null puts the metal back */
  spot(id) {
    if (this.spotted === (id || null)) return; this.unspot(); const g = id && this.parts.get(id), host = g && this.parts.get(id.replace(/_key$/, '')); if (!host || host === g || host.userData.context) { this.draw(); return; }
    this.spotted = id; const was = [...host.children], keep = was.map((x) => ({ x, m: x.material, o: x.renderOrder, c: x.castShadow, r: x.receiveShadow, n: x.userData.noShadow }));
    this.faint(host, 0.05, 0.34); for (const x of was) if (x.userData.edge) x.visible = false;
    this.glass = () => { for (const x of [...host.children]) if (!was.includes(x)) { host.remove(x); x.material.dispose(); } for (const k of keep) { if (k.x.material !== k.m) k.x.material.dispose(); Object.assign(k.x, { material: k.m, renderOrder: k.o, castShadow: k.c, receiveShadow: k.r, visible: true }); k.x.userData.noShadow = k.n; } };
    this.dirtyShadow = true; this.draw();
  }
  unspot() { this.glass?.(); this.glass = null; this.spotted = null; this.dirtyShadow = true; }

  home(glide = true) { if (this.orbit.home) this.orbit.set(this.orbit.home, glide); }
  get moved() { return this.orbit.moved; }
  on(what, f) { if (what === 'frame') { this.subs.add(f); return () => this.subs.delete(f); } this.canvas.addEventListener(what, f); return () => this.canvas.removeEventListener(what, f); }

  /** one pass through the travel and back to where it stood, one joint after another */
  play(id = null, { passes = 1, onvalue, onend } = {}) {
    this.pause();
    const list = this.joints.filter((j) => !j.ratio_of && (!id || j.id === id)); if (!list.length) { onend?.(); return; }
    let k = 0, t = 0, n = 0, last = performance.now(); const me = this.playing = {}, from = new Map(list.map((j) => [j.id, this.values[j.id] ?? j.value]));
    const step = (now) => {
      if (this.playing !== me) return;
      const j = list[k], v0 = from.get(j.id), u = (v0 - j.min) / (j.max - j.min || 1), T = j.kind === 'revolute' ? 7 : 5.5; t += Math.max(0, Math.min(0.05, (now - last) / 1000)) / T; last = now;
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
    const k = r.x / 112, knob = turned(new SplineCurve([[19, 12], [12, 16], [8.5, 22], [9, 27], [15, 33], [18.5, 41], [17.5, 50], [11, 57], [4, 59.3], [0, 59.5]].map(([x, y]) => new Vector2(x * k, y * k))).getPoints(72).map((p) => [Math.max(0, p.x), p.y])); knob.translate(c.x, c.y, b.max.z);
    const foot = low.min.z - 62, post = turned([[13, 0], [13, b.min.z + 30 - foot]]), x = (b.min.x + b.max.x) / 2, y = (b.min.y + b.max.y) / 2, R = 128; post.translate(x, y, foot);
    const base = turned([[0, -16], [R - 1, -16], [R, -15], [R, -5], [R - 3, -2], [R - 12, 0], [30, 2.5], [22, 5], [19, 12], [13.5, 15]]); base.translate(x, y, foot);
    for (const [id, gs, m] of [['stand-cap', [cap, knob], wood], ['stand-post', [post], steel], ['stand-base', [base], iron]]) { const g = this.add(id, gs, m, null, { edges: 0 }); g.userData.body = true; g.children.forEach((q) => { q.userData.own = true; }); }
  }

  /** everything on show as a faint shape: this is roughly what is coming, and nothing about it is settled */
  mist() { for (const g of this.parts.values()) { for (const x of [...g.children]) if (x.userData.edge || x.isLineSegments) g.remove(x); g.userData.context = true; } this.exposed ??= this.r.toneMappingExposure; this.r.toneMappingExposure = this.exposed * 0.42; /* the real thing in half light, not a black slab */ this.floor.group.visible = false; this.solid = false; this.frameKey = null; this.draw(); }
  /** a clamp frame at the sizes the search is trying right now, so the search can be watched */
  showFrame({ O, T, a, t, d }) {
    const key = [O, T, a, t, d].join(); if (key === this.frameKey && this.parts.has('trial')) return;
    this.seq++; const fresh = !this.parts.has('trial'); this.clear(); this.frameKey = key; this.spread = null;
    const W = T + 2 * a, H = O + 2 * a, s = new Shape(), P = [[0, 0], [W, 0], [W, a], [a, a], [a, a + O], [W, a + O], [W, H], [0, H]]; // corners rounded as the finished frame's are
    P.forEach((p, k) => { const q = P[(k + 7) % 8], n = P[(k + 1) % 8], to = (o) => { const l = Math.hypot(o[0] - p[0], o[1] - p[1]), R = Math.min(l / 2, a * 0.42); return [p[0] + ((o[0] - p[0]) * R) / l, p[1] + ((o[1] - p[1]) * R) / l]; }, u = to(q), w = to(n), c = (i, j) => p[i] + (j[i] - p[i]) * 0.448; if (k) s.lineTo(...u); else s.moveTo(...u); s.bezierCurveTo(c(0, u), c(1, u), c(0, w), c(1, w), ...w); }); s.closePath();
    const own = (id, geos, part) => this.add(id, geos, surface(part.material, false, finishOf(part, boxOf(geos), geos)), null).children.forEach((x) => { x.userData.own = true; });
    own('trial', [new ExtrudeGeometry(s, { depth: t, bevelEnabled: false, curveSegments: 20 })], { finish: 'plate', grain: [0, 1, 0], material: { color: [0.78, 0.79, 0.8], metalness: 1 } });
    const D = d || Math.max(6, a * 0.28), y0 = a + O, top = y0 + O + a + 25, rod = (r, L, y, X = a + T, ax = 0) => { const g = new CylinderGeometry(r, r, L, 48); if (ax) g.rotateZ(Math.PI / 2); g.translate(X, y, t / 2); return g; };
    own('trial-screw', [rod(D / 2, top - y0, (top + y0) / 2)], { finish: 'blackoxide', material: {} }); const L = D * 12, ball = (x) => { const g = new SphereGeometry(D * 0.62, 32, 20); g.translate(x, top + D * 1.2, t / 2); return g; };
    own('trial-bar', [rod(D * 1.05, D * 2.4, top + D * 1.2), rod(D * 0.36, L, top + D * 1.2, a + T, 1), rod(D * 1.15, D * 0.6, y0 - D * 0.3)], { finish: 'zinc', material: {} }); own('trial-balls', [ball(a + T - L / 2), ball(a + T + L / 2)], { finish: 'painted', material: {} });
    this.clearGhost(); this.solid = false; this.move(); this.measure(); if (fresh) return true; this.draw();
  }

  /** stress on one part, under the same lights as the part itself. sim.cut: the front half is left out, so the inside shows. sim.sag: the colours are how far each place sinks (mm, along the load), with nothing else in the picture */
  async showStress(sim, url, pose, { parts = null, hot = null } = {}) {
    const n = ++this.seq, self = (parts || []).find((p) => p.id === sim.part), made = sim.solid_glb || (sim.cut && self?.section_glb) || self?.glb, [geos, shape] = await Promise.all([loadGLB(url(sim.glb)).catch(() => null), made ? loadGLB(url(made)).catch(() => null) : null]);
    if (n !== this.seq) return false;
    if (!geos) return null;
    this.clearGhost(); this.clear(); this.solid = false; this.joints = []; this.sim = sim; this.hot = hot;
    const open = sim.cut && !!self?.section_glb, mat = stressSurface(surface(self?.material, false, self ? finishOf(open ? cutAt(self, boxOf(shape || geos)) : self, open && self.bbox ? new Box3(new Vector3(...self.bbox[0]), new Vector3(...self.bbox[1])) : boxOf(shape || geos), shape || geos) : null), sim.max_mpa, sim.yield_mpa, isWood(self?.material?.id));
    for (const g of geos) {
      const c = g.getAttribute('position').count;
      if (!g.getAttribute('_von_mises')) g.setAttribute('_von_mises', new BufferAttribute(new Float32Array(c), 1));
      if (!g.getAttribute('_disp')) g.setAttribute('_disp', new BufferAttribute(new Float32Array(c * 3), 3));
      if (sim.sag) sagField(g, sim);
    }
    const grp = this.add(sim.part || 'part', geos.map((g) => paintOn(smoothStress(g), shape)), mat, pose, { edges: 0 }); this.stress = mat.userData.u;
    grp.children.forEach((x) => { if (solid(x)) { x.castShadow = !sim.cut; x.receiveShadow = !sim.cut; x.customDepthMaterial = bentDepth(this.stress); } }); // a part that is cut open has no front half to cast a true shadow
    for (const q of grp.children.filter(solid).map((x) => x.geometry)) { // the light on its edges, which bend with it
      if (!q.userData.bevel) { const P = q.getAttribute('position').array, D = q.getAttribute('_disp').array, key = (a, i) => `${Math.round(a[i] * 1e3)},${Math.round(a[i + 1] * 1e3)},${Math.round(a[i + 2] * 1e3)}`, by = new Map(); for (let i = 0; i < P.length; i += 3) by.set(key(P, i), i); q.userData.edges = creases(q, 35); q.computeBoundingSphere(); q.userData.bevel = bevels(q.userData.edges, q.boundingSphere.radius * 0.05); const a = q.userData.bevel.getAttribute('position').array, d = new Float32Array(a.length); for (let i = 0; i < a.length; i += 3) { const j = by.get(key(a, i)); if (j != null) d.set(D.subarray(j, j + 3), i); } q.userData.bevel.setAttribute('_disp', new BufferAttribute(d, 3)); }
      const m = new Mesh(q.userData.bevel, edgeLight(0.6, 0.9, this.stress)); m.userData.edge = q.userData.edges; m.userData.noShadow = true; m.frustumCulled = false; grp.add(m);
    }
    mat.polygonOffset = true; mat.polygonOffsetFactor = 1; mat.polygonOffsetUnits = 1;
    this.floor.group.visible = false; // it bends out of its place, so nothing stands under it to catch a shadow or cut it off
    this.move(); this.measure();
    let peak = 0; for (const q of geos) { const a = q.getAttribute('_von_mises').array; for (let i = 0; i < a.length; i++) if (a[i] > peak) peak = a[i]; } this.clipped = peak > sim.max_mpa * 1.02;
    this.root.updateMatrixWorld(true);
    this.bend = sim.max_disp_mm > 0 ? Math.min(2000, (this.size * (sim.cut ? 0.02 : 0.03)) / sim.max_disp_mm) : 0;
    this.bend = this.bend > 10 ? Math.round(this.bend / 5) * 5 : Math.max(1, Math.round(this.bend)); this.stress.uBend.value = sim.max_disp_mm > 0 ? this.bend : 0;
    this.most = Math.max(1, ...(sim.cases || []).map((c) => c.scale || 1)); this.allowed = null; this.stressScale(this.scale); this.arrows(sim, pose);
    if (parts?.length > 1) { // the rest of the thing, faint, so the part under load is seen in its place. A part that is cut open has its neighbours cut open with it; on one that sags, what stands on it sinks with it
      const rest = parts.filter((p) => p.id !== (sim.part || 'part') && (!sim.cut || p.section_glb)), gs = await Promise.all(rest.map((p) => loadGLB(url(sim.cut ? p.section_glb : p.glb)).catch(() => null))), sinks = sim.sag ? sinking(grp) : null; if (n !== this.seq) return false; const own = this.size;
      rest.forEach((p, i) => { if (!gs[i]) return; const own_ = sinks ? gs[i].map((q) => sinks(q, p.pose)) : gs[i], open = sim.cut && !!p.section_glb, mat = surface(p.material, false, finishOf(open ? cutAt(p, boxOf(gs[i])) : p, open && p.bbox ? new Box3(new Vector3(...p.bbox[0]), new Vector3(...p.bbox[1])) : boxOf(gs[i]), gs[i])), through = !!sinks || /^shaft/.test(sim.id);
        const g = this.add(p.id, own_, company(mat, through ? { light: 0.5, see: 0.8, bent: sinks ? this.stress : null } : {}), p.pose, { edges: 0 }); if (sinks) g.children.forEach((x) => { x.userData.own = true; }); g.userData.context = true; // in its own material, in the shade; one that stands in front of what the picture is about is looked through
        for (const x of g.children.filter(solid)) { x.castShadow = false; if (through) { const d = new Mesh(x.geometry, mask(0.00002, sinks ? this.stress : null)); d.userData.edge = true; d.userData.noShadow = true; d.renderOrder = 2; x.renderOrder = 3; if (sinks) x.frustumCulled = d.frustumCulled = false; g.add(d); } } }); this.move(); this.measure(); this.near_ = this.size; this.size = own; this.floor.group.visible = false;
    }
    return true;
  }
  /** 'allowed': the colours run up to the most this part may take and turn red there, on every part alike. 'part': the calm half of them spread over what this part sees.
   *  allowed: that limit, in the picture's own unit, for the load on show; times: that load against the one that was solved */
  stressScale(kind, allowed = this.allowed, times = 1) {
    const s = this.sim; this.scale = kind; this.allowed = allowed; if (!this.stress) return; const top = s.max_mpa * times, own = kind === 'part' || !allowed;
    this.scaleTop = own ? top : Math.max(allowed * 1.5, Math.min(top * 1.02, allowed * 4)); this.limitAt = allowed && allowed < this.scaleTop ? allowed / this.scaleTop : null; this.calmTop = own && !(allowed && top > allowed);
    this.stress.uYield.value = allowed || 1e9; this.stress.uSpan.value = this.calmTop ? top / CALM : allowed || top; this.draw();
  }
  rampCSS() { return rampCSS(this.limitAt, this.calmTop ? CALM : 1); }
  /** the stress under a point of the picture (canvas pixels), or null off the part */
  stressAt(x, y) {
    const g = this.stress && this.parts.get(this.sim.part || 'part'); if (!g) return null;
    const ray = (this._ray ||= new Raycaster()); ray.setFromCamera({ x: (x / this.w) * 2 - 1, y: 1 - (y / this.h) * 2 }, this.cam);
    const u = this.stress, k = u.uBend.value * u.uLoad.value; let hit = null, geo = null;
    for (const m of g.children) if (solid(m)) { const q = bentCopy(m.geometry, k); (this._pick ||= new Mesh(undefined, new MeshBasicMaterial())).geometry = q; this._pick.matrixWorld.copy(m.matrixWorld); const h = ray.intersectObject(this._pick, false)[0]; if (h && (!hit || h.distance < hit.distance)) { hit = h; geo = m.geometry; } } // the bent shape, as it is drawn
    if (!hit) return null; const f = hit.face.a, p = this._pickAt(hit, g);
    const Bw = geo.getAttribute('_bary'), w3 = [0, 1, 2].map((k) => p.w[0] * Bw.getComponent(f, k) + p.w[1] * Bw.getComponent(f + 1, k) + p.w[2] * Bw.getComponent(f + 2, k)), raw = smoothAt(geo, f, w3), cap = this.sim.max_mpa; return { mpa: Math.min(raw, cap) * u.uLoad.value, at: p.at, clipped: raw > cap * 1.02 };
  }
  /** where a hit on the bent shape sits in its triangle, and the same place on the part as it was made */
  _pickAt(hit, g) {
    const geo = hit.object.geometry, P = geo.getAttribute('position'), S = geo.userData.from.getAttribute('position'), i = hit.face.a, V = (a, k) => new Vector3().fromBufferAttribute(a, i + k), A = V(P, 0), B = V(P, 1), C = V(P, 2), q = hit.point.clone().applyMatrix4(hit.object.matrixWorld.clone().invert()), all = B.clone().sub(A).cross(C.clone().sub(A)).length() || 1;
    const a = B.clone().sub(q).cross(C.clone().sub(q)).length() / all, b = C.clone().sub(q).cross(A.clone().sub(q)).length() / all, c = Math.max(0, 1 - a - b), m = g.children.find((x) => solid(x));
    return { w: [a, b, c], at: V(S, 0).multiplyScalar(a).add(V(S, 1).multiplyScalar(b)).add(V(S, 2).multiplyScalar(c)).applyMatrix4(m.matrixWorld).toArray() };
  }
  /** loads as arrows with a real length, holds as small rings. Labels hang on viewer.loads. */
  arrows(sim, pose) {
    this.wipe('arrows'); const g = new Group(), M = pose ? new Matrix4().set(...pose) : new Matrix4(), L = this.size * 0.15, r = this.size * 0.0021; g.name = 'arrows'; this.loads = [];
    let own = g; const mat = new MeshBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, toneMapped: false }), dark = new MeshBasicMaterial({ color: 0x000000, depthTest: false, transparent: true, toneMapped: false }), dot = (at) => { for (const [R, mt, k] of [[4.6, dark, 8], [3, mat, 9]]) { const m = new Mesh(new SphereGeometry(1, 20, 14), mt); m.position.copy(at); m.renderOrder = k; m.userData.px = R; own.add(m); } }, ring = () => { for (const [w, mt, k] of [[0.25, dark, 8], [0.115, mat, 9]]) { const m = new Mesh(new TorusGeometry(1, w, 10, 48), mt); m.renderOrder = k; m.userData.px = 8; m.userData.flat = true; own.add(m); } }, /* round the spot, never on it */ put = (geo, at, dir) => { const m = new Mesh(geo, mat); m.position.copy(at); if (dir) m.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), dir); m.renderOrder = 9; own.add(m); return m; };
    const skin = this.parts.get(sim.part || 'part')?.children.filter((m) => solid(m)).map((m) => m.geometry) || [], moves = (p) => { let d0 = Infinity, u = [0, 0, 0]; for (const q of skin) { const a = q.getAttribute('position').array, d = q.getAttribute('_disp'); for (let i = 0; i < a.length; i += 3) { const e = (a[i] - p[0]) ** 2 + (a[i + 1] - p[1]) ** 2 + (a[i + 2] - p[2]) ** 2; if (e < d0) { d0 = e; u = [d.getX(i / 3), d.getY(i / 3), d.getZ(i / 3)]; } } } const w = new Vector3(...u), len = w.length(); return len ? w.transformDirection(M).multiplyScalar(len).toArray() : [0, 0, 0]; };
    let shafts = []; const begin = (l) => { own = new Group(); g.add(own); return { g: own, u: moves(l.at), arrows: (shafts = []) }; };
    const arrow = (tip, dir, len, k = 1) => { const head = Math.min(len * 0.3, r * 13); put(new CylinderGeometry(r * k, r * k, len - head, 12), tip.clone().addScaledVector(dir, -(len + head) / 2), dir); put(new ConeGeometry(head * 0.22, head, 20), tip.clone().addScaledVector(dir, -head / 2), dir); shafts.push([tip.toArray(), tip.clone().addScaledVector(dir, -len).toArray()]); return tip.clone().addScaledVector(dir, -len); };
    for (const l of sim.loads || []) {
      const spot = l.vec && l.kind !== 'torque' && l.kind !== 'pressure' && !sim.cut ? this.landing(l, sim, M) : l.at, mine = begin({ ...l, at: spot });
      const at = new Vector3(...spot).applyMatrix4(M), d = new Vector3(...(l.vec || [0, 0, 0])).transformDirection(M); let hang = at;
      if (l.kind === 'torque' && d.lengthSq()) { const R = this.size * 0.075, ring = new TorusGeometry(R, r, 8, 48, Math.PI * 1.5), m = put(ring, at); m.quaternion.setFromUnitVectors(new Vector3(0, 0, 1), d); const e = new Vector3(0, -R, 0).applyQuaternion(m.quaternion).add(at), t = new Vector3(1, 0, 0).applyQuaternion(m.quaternion); put(new ConeGeometry(R * 0.2, R * 0.5, 20), e.clone().addScaledVector(t, R * 0.2), t); hang = new Vector3(-R, 0, 0).applyQuaternion(m.quaternion).add(at); }
      else if (l.kind === 'pressure' && d.lengthSq()) { // a row of short arrows pushing on the face
        const side = Math.abs(d.z) > 0.9 ? new Vector3(1, 0, 0) : new Vector3(0, 0, 1), gap = this.size * 0.055, len = L * 0.5, tails = []; for (const k of [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5]) tails.push(arrow(at.clone().addScaledVector(side, k * gap), d, len, 0.8)); hang = tails[5].clone();
      } else if (d.lengthSq()) hang = arrow(at, d, L);
      this.loads.push({ ...mine, text: l.label, kind: 'load', from: hang.toArray(), at: hang.toArray(), dir: d.lengthSq() ? d.toArray() : null });
    }
    const circle = (l) => { const c = new Mesh(new TorusGeometry(l.ring / 2, this.size * 0.0011, 8, 72), new MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.8, toneMapped: false })); c.quaternion.setFromUnitVectors(new Vector3(0, 0, 1), new Vector3(...l.axis).transformDirection(M)); c.renderOrder = 5; return c; }; // round a screw, as wide as the washer or head that carries the load there
    for (const l of sim.rings || []) { const mine = begin(l), c = circle(l); c.position.set(...l.at).applyMatrix4(M).addScaledVector(new Vector3(...l.axis).transformDirection(M), this.size * 0.003); own.add(c); this.loads.push({ ...mine, text: '', kind: 'ring', from: l.at, at: l.at, dir: null }); }
    for (const l of sim.fixed || []) { const mine = begin(l), at = new Vector3(...l.at).applyMatrix4(M); dot(new Vector3()); const rim = l.ring && l.axis ? circle(l) : null; if (rim) own.add(rim); this.loads.push({ ...mine, moves, M, rim, spot: l.at, axis: l.axis, ring: l.ring, text: l.label, kind: 'fixed', from: at.toArray(), at: at.toArray(), dir: null }); }
    if (sim.max_mpa > 0) { const q = this.worst(sim); if (q) { const mine = begin({ at: q }), at = new Vector3(...q).applyMatrix4(M); ring(); this.peak = { ...mine, moves, M, text: '', kind: 'peak', from: at.toArray(), at: at.toArray(), dir: null }; this.loads.push(this.peak); } }
    this.extra.add(g); this.sway(this.stress?.uLoad.value ?? 1);
  }
  /** the face a load pushes on, in the part's own axes */
  landing(l, sim, M) { const w = new Vector3(...l.at).applyMatrix4(M).toArray(), d = new Vector3(...l.vec).transformDirection(M).toArray(); return new Vector3(...this.touch(w, d, sim.part || 'part')).applyMatrix4(M.clone().invert()).toArray(); }
  /** the place of the figure the page quotes: the hottest solved point that faces the camera and isn't a sharp corner. A symmetric part has the same figure on its far side, where a mark would point at nothing */
  worst(sim) {
    if (this.hot) { const m = this.parts.get(sim.part || 'part')?.children.find(solid), M = m?.matrixWorld, k = this.stress ? this.stress.uBend.value * this.stress.uLoad.value : 0; if (m && this.framed && this.w) { const u = this.peak?.moves?.(this.hot.at) || [0, 0, 0], q = new Vector3(...this.hot.at).applyMatrix4(M).add(new Vector3(...u).multiplyScalar(k)), n = new Vector3(...this.hot.n).transformDirection(M); this.unseen = this.cam.position.clone().sub(q).normalize().dot(n) < 0.05 || this.covered(q.clone().addScaledVector(n, this.size * 0.004), m, k); } return this.hot.at; }
    const grp = this.parts.get(sim.part || 'part'), list = [], eye = this.framed && this.w ? this.cam.position : null, n = new Vector3(), q = new Vector3(), k = this.stress ? this.stress.uBend.value * this.stress.uLoad.value : 0;
    for (const m of grp?.children.filter(solid) || []) { const g = m.geometry, c = ['_c0', '_bary', 'position', 'normal', '_disp'].map((a) => g.getAttribute(a).array); for (let i = 0; i < c[0].length; i += 3) { const j = [0, 1, 2].find((x) => c[1][i + x] > 0.999); if (j == null) continue; const v = c[0][i + j]; if (v > sim.max_mpa * 0.5 && v <= sim.max_mpa * 1.02) list.push([v, i, c, m]); } }
    list.sort((a, b) => b[0] - a[0]); const at = ([, i, c]) => [c[2][i], c[2][i + 1], c[2][i + 2]]; if (!list.length) return sim.peak_at || null; if (!eye) return at(list[0]); let tries = 0, second = null; const tried = [], round_ = [...this.parts].filter(([id, g]) => g.userData.context && id !== (sim.part || 'part')).flatMap(([, g]) => g.children.filter(solid)), behind = (p) => { const d = p.clone().sub(eye), far = d.length(), ray = new Raycaster(eye, d.normalize(), 0, far); return round_.length > 0 && ray.intersectObjects(round_, false).length > 0; }; // of several alike, the one nothing else stands in front of
    for (const o of list) { const [, i, c, m] = o; q.set(c[2][i] + c[4][i] * k, c[2][i + 1] + c[4][i + 1] * k, c[2][i + 2] + c[4][i + 2] * k).applyMatrix4(m.matrixWorld); n.set(c[3][i], c[3][i + 1], c[3][i + 2]).transformDirection(m.matrixWorld); const to = eye.clone().sub(q).normalize(); if (to.dot(n) < 0.12 || tried.some((p) => p.distanceTo(q) < this.size * 0.012)) continue; if (o[0] < 0.9 * list[0][0] || ++tries > 60) break; if (!this.covered(q.clone().addScaledVector(n, this.size * 0.002), m, k)) { if (!behind(q)) { this.unseen = false; return at(o); } second ||= o; } tried.push(q.clone()); }
    this.unseen = !second; return at(second || list[0]);
  }
  /** the one place of the highest stress, the same in every view: outside the rings round the screws, and of several within a tenth of it the one that shows from the part's own side. Worked out on the solved mesh. {at: in the part's own frame, n} or null. view: that side */
  async hottest(sim, url, pose, view) {
    const geos = await loadGLB(url(sim.glb)).catch(() => null); if (!geos || !this.size) return null; if (sim.sag) geos.forEach((g) => sagField(g, sim)); const out = ringed(sim), M = this.root.matrix.clone().multiply(pose ? new Matrix4().set(...pose) : new Matrix4()), list = [], box = new Box3(), own = geos.map((g) => { const m = new Mesh(g, new MeshBasicMaterial()); m.matrixAutoUpdate = false; m.matrixWorld.copy(M); box.union(boxOf([g]).applyMatrix4(M)); return m; });
    for (const g of geos) { const P = g.getAttribute('position').array, N = g.getAttribute('normal').array, S = g.getAttribute('_von_mises').array; for (let i = 0; i < S.length; i++) if (S[i] > 0.85 * sim.max_mpa && !out(P[3 * i], P[3 * i + 1], P[3 * i + 2])) list.push({ v: Math.min(S[i], sim.max_mpa), at: [P[3 * i], P[3 * i + 1], P[3 * i + 2]], n: [N[3 * i], N[3 * i + 1], N[3 * i + 2]] }); }
    if (!list.length) return null; list.sort((a, b) => b.v - a.v); const size = box.getSize(new Vector3()).length(), eye = box.getCenter(new Vector3()).add(new Vector3(Math.cos(view.elev) * Math.cos(view.az), Math.cos(view.elev) * Math.sin(view.az), Math.sin(view.elev)).multiplyScalar(size * 3)), ray = new Raycaster(), others = [...this.parts].filter(([id]) => id !== (sim.part || 'part')).flatMap(([, g]) => g.children.filter(solid)), p = new Vector3(), n = new Vector3(), seen = [];
    for (const h of list) { if (h.v < 0.9 * list[0].v || seen.length > 120) break; p.set(...h.at).applyMatrix4(M); if (seen.some((q) => q.distanceTo(p) < size * 0.006)) continue; n.set(...h.n).transformDirection(M); const d = p.clone().sub(eye).normalize(); if (-d.dot(n) < 0.15) continue; seen.push(p.clone()); ray.set(eye, d); ray.far = p.distanceTo(eye) - size * 0.004; if (!ray.intersectObjects([...own, ...others], false).length) return { at: h.at, n: h.n }; }
    // it lies deep in a screw's recess or on a face turned away: of the places that share the figure, the first that can be seen at all, so that turning the part does show it
    const most = []; for (const h of list) { if (h.v < 0.9 * list[0].v || most.length > 13) break; if (!most.some((q) => Math.hypot(...q.at.map((x, k) => x - h.at[k])) < size * 0.006 && q.n[0] * h.n[0] + q.n[1] * h.n[1] + q.n[2] * h.n[2] > 0.5)) most.push(h); } const mid = box.getCenter(new Vector3()); for (let t = 1; t < 12; t++) for (const elev of [0.12, 0.45]) { const turn = (t % 2 ? -1 : 1) * Math.ceil(t / 2) * Math.PI / 6; eye.set(Math.cos(elev) * Math.cos(view.az + turn), Math.cos(elev) * Math.sin(view.az + turn), Math.sin(elev)).multiplyScalar(size * 3).add(mid);
      for (const h of most) { p.set(...h.at).applyMatrix4(M); n.set(...h.n).transformDirection(M); const d = p.clone().sub(eye).normalize(); if (-d.dot(n) < 0.35) continue; ray.set(eye, d); ray.far = p.distanceTo(eye) - size * 0.004; if (!ray.intersectObjects([...own, ...others], false).length) return { at: h.at, n: h.n }; } }
    return { at: list[0].at, n: list[0].n };
  }
  /** the side to open a stress picture from: the part's own, unless its worst spot is turned away from there. Then the nearest side it can be seen from. view: the part's own side */
  facing(view) {
    const grp = this.parts.get(this.sim?.part || 'part'); if (!grp || !this.size) return view; if (this.setUp(view.up || null)) this.measure(); this.root.updateMatrixWorld(true);
    const k = this.stress.uBend.value, hot = [], eye = new Vector3(), one = this.hot && new Vector3(...this.hot.at); let most = 0;
    for (const m of grp.children.filter(solid)) { const g = m.geometry, [V, B, P, N, D] = ['_c0', '_bary', 'position', 'normal', '_disp'].map((a) => g.getAttribute(a).array); for (let i = 0; i < V.length; i += 3) { const j = B[i] > 0.5 ? 0 : B[i + 1] > 0.5 ? 1 : 2, v = Math.min(V[i + j], this.sim.max_mpa); if (v < most * 0.97) continue; most = Math.max(most, v); const f = i - (i % 9); hot.push({ v, m, c: new Vector3(...[0, 1, 2].map((a) => (P[f + a] + P[f + 3 + a] + P[f + 6 + a] + (D[f + a] + D[f + 3 + a] + D[f + 6 + a]) * k) / 3)).applyMatrix4(m.matrixWorld), p: new Vector3(P[i] + D[i] * k, P[i + 1] + D[i + 1] * k, P[i + 2] + D[i + 2] * k).applyMatrix4(m.matrixWorld), n: new Vector3(N[i], N[i + 1], N[i + 2]).transformDirection(m.matrixWorld) }); } }
    const pts = []; if (one) { const m = grp.children.find(solid), M = m.matrixWorld, n = new Vector3(...this.hot.n).transformDirection(M), P = m.geometry.getAttribute('position').array, D = m.geometry.getAttribute('_disp').array; let at = 0, d0 = Infinity; for (let i = 0; i < P.length; i += 3) { const d = (P[i] - one.x) ** 2 + (P[i + 1] - one.y) ** 2 + (P[i + 2] - one.z) ** 2; if (d < d0) { d0 = d; at = i; } } const p = new Vector3(one.x + D[at] * k, one.y + D[at + 1] * k, one.z + D[at + 2] * k).applyMatrix4(M); /* where the bending, drawn larger than life, has taken it */ hot.splice(0, hot.length, { v: most, m, c: p.clone(), p, n }); } for (const h of hot.filter((h) => h.v >= most * 0.97).sort((a, b) => b.v - a.v)) { if (!pts.some((q) => q.p.distanceTo(h.p) < this.size * 0.03 && q.n.dot(h.n) > 0.7)) pts.push(h); if (pts.length > 11) break; } if (!pts.length) return view;
    // the wall of a screw hole looks straight at its other side, and is no side to stand on: the face round it is (asked from the middle of the triangle, since a corner lies on the rim)
    const open = pts.filter((h) => !this.covered(h.c.clone().addScaledVector(h.n, this.size * 0.06), h.m, k, h.c.clone().addScaledVector(h.n, this.size * 0.002))); if (open.length) pts.splice(0, pts.length, ...open);
    const from = (az, elev) => eye.set(Math.cos(elev) * Math.cos(az), Math.cos(elev) * Math.sin(az), Math.sin(elev)).multiplyScalar(this.size * 3.4).add(this.mid), squarely = (h) => eye.clone().sub(h.p).normalize().dot(h.n), clear = (h) => !this.covered(h.p.clone().addScaledVector(h.n, this.size * 0.002), h.m, k, eye);
    this.deep = false; from(view.az, view.elev); if (pts.some((h) => squarely(h) > 0.16 && clear(h))) return view; // turned only when the worst spot can't be seen from where the person stands
    const sides = []; for (const elev of [view.elev, 0.12, 0.3, 0.55, -0.2, -0.5]) for (let t = 0; t < 24; t++) { const turn = (t / 12 - 1) * Math.PI; from(view.az + turn, elev); for (const h of pts) { const s = squarely(h); if (s > 0.16) sides.push({ h, az: view.az + turn, elev, cost: Math.abs(turn) * 0.5 + Math.abs(elev - view.elev) * 0.8 + (elev < 0 ? 0.6 : 0) - Math.min(s, 0.45) * 2.6 }); } }
    const best = sides.sort((a, b) => a.cost - b.cost).find((q) => { from(q.az, q.elev); return clear(q.h); }); // the best side first, so that few need the slow look through the metal
    this.deep = !best; // no side shows it: it lies down in a hole
    return best ? { ...view, az: best.az, elev: best.elev } : view;
  }
  /** a hold is named by the middle of its screw hole. Its mark stands in the mouth of the hole, on the side that faces the camera; null when it is no hole, {off} when metal hides it */
  mouth(l) {
    const P0 = l.spot, bore = []; let least = Infinity, m = null;
    for (const q of this.parts.get(this.sim.part || 'part')?.children.filter(solid) || []) { m ||= q; const P = q.geometry.getAttribute('position').array, N = q.geometry.getAttribute('normal').array; for (let i = 0; i < P.length; i += 3) { const d = [P[i] - P0[0], P[i + 1] - P0[1], P[i + 2] - P0[2]], r = Math.hypot(...d); if (r < this.size * (l.axis ? 0.5 : 0.2)) { least = Math.min(least, r); bore.push({ d: new Vector3(...d), r, n: new Vector3(N[i], N[i + 1], N[i + 2]) }); } } }
    if (!m || (!l.axis && least < this.size * 0.004) || !bore.length) return null;
    let ax = null; const ends = [0, 0];
    if (l.axis) { // its way through the metal is known: the wall is what stands nearest round that line
      ax = new Vector3(...l.axis).normalize(); const far = (o) => o.d.clone().addScaledVector(ax, -o.d.dot(ax)), w = bore.map((o) => ({ ...o, e: far(o) })).filter((o) => o.e.length() > 1e-3 && o.n.dot(o.e) < -0.6 * o.e.length()); if (!w.length) return null; least = w.reduce((m, o) => Math.min(m, o.e.length()), Infinity); for (const o of w) if (o.e.length() < Math.max(least * 1.15, (l.ring || 0) * 0.65)) { // a recess for the head counts as its mouth
        const t = o.d.dot(ax); ends[0] = Math.min(ends[0], t); ends[1] = Math.max(ends[1], t); }
    } else {
    const wall = bore.filter((o) => o.n.dot(o.d) < -0.6 * least && o.r < least * 6), first = wall.reduce((x, o) => (!x || o.r < x.r ? o : x), null), cross = first && wall.reduce((x, o) => { const c = new Vector3().crossVectors(first.n, o.n); return o.r < least * 2.5 && c.length() > (x?.length() || 0.5) ? c : x; }, null);
    if (!cross) return null; ax = cross.normalize(); for (const o of wall) { const t = o.d.dot(ax); if (Math.sqrt(Math.max(0, o.r * o.r - t * t)) < least * 1.15) { ends[0] = Math.min(ends[0], t); ends[1] = Math.max(ends[1], t); } } }
    const k = this.stress.uBend.value * this.stress.uLoad.value, out = ends.map((t) => { const p = new Vector3(...P0).addScaledVector(ax, t), u = l.moves(p.toArray()), q = p.clone().add(new Vector3(...u).multiplyScalar(k)).applyMatrix4(l.M); return { t, at: p.toArray(), q, n: ax.clone().multiplyScalar(Math.sign(t) || 1).transformDirection(l.M), far: q.distanceTo(this.cam.position) }; }).sort((x, y) => x.far - y.far)[0];
    if (this.covered(out.q, m, k)) return { off: true };
    return out;
  }
  /** is there bent metal between the camera and this place? */
  covered(p, m, k, eye = this.cam.position) { const ray = (this._ray2 ||= new Raycaster()), d = p.clone().sub(eye), far = d.length(); ray.set(eye, d.normalize()); ray.far = far - this.size * 0.001; (this._pick ||= new Mesh(undefined, new MeshBasicMaterial())).geometry = bentCopy(m.geometry, k); this._pick.matrixWorld.copy(m.matrixWorld); return ray.intersectObject(this._pick, false).length > 0; }
  /** put the mark where it can be seen from here. Called when the view stands still */
  spotPeak() { const l = this.peak; if (!l || !this.stress) return; this.orbit.apply(); this.cam.updateMatrixWorld(true); for (const h of this.loads) if (h.kind === 'fixed' && h.M) { const p = this.mouth(h); h.off = !!p?.off; h.g.visible = !h.off; if (p?.n && h.rim) h.rim.position.copy(p.n).multiplyScalar(this.size * 0.003); if (p?.at) { h.from = new Vector3(...p.at).applyMatrix4(h.M).toArray(); h.u = h.moves(p.at); } } const q = this.worst(this.sim); if (!q) { this.sway(this.stress.uLoad.value); return; } const at = new Vector3(...q).applyMatrix4(l.M); l.from = at.toArray(); l.u = l.moves(q); l.far = this.unseen; l.g.visible = !l.far; this.sway(this.stress.uLoad.value); const pk = this.project(l.at), held = this.loads.filter((h) => h.kind === 'fixed' && !h.off); for (const h of held) { const p = this.project(h.at); if (Math.hypot(p.x - pk.x, p.y - pk.y) < 22 && held.some((o) => o !== h && !o.off && o.text === h.text)) { h.off = true; h.g.visible = false; } } /* two marks on one hole read as a smudge: the other screw says it */ this.draw(); }
  /** the arrows as drawn, in pixels: labels and their lines keep off them */
  shafts() { const b = this.stress ? this.stress.uBend.value * this.stress.uLoad.value : 0; return this.loads.flatMap((l) => (l.arrows || []).map((a) => a.map((p) => this.project(p.map((x, i) => x + (l.u?.[i] || 0) * b))))); }
  /** where each label hangs, in pixels: on the tail of its arrow, on the side away from the head */
  hang() { for (const l of this.loads) { const p = this.project(l.at); l.x = p[0]; l.y = p[1]; l.visible = p.visible && !l.off; if (l.dir) { const q = this.project(l.at.map((x, k) => x + l.dir[k] * this.size * 0.1)), dx = p[0] - q[0], dy = p[1] - q[1]; l.side = Math.abs(dx) > Math.abs(dy) ? (dx < 0 ? 'left' : 'right') : dy < 0 ? 'top' : 'bottom'; } else l.side = 'right'; } }
  load(k) { if (this.stress) { this.stress.uLoad.value = k; this.sway(k); this.draw(); } }
  /** arrows and marks go where the bent metal goes */
  sway(k) { const b = this.stress?.uBend.value || 0; for (const l of this.loads) if (l.u) { l.at = l.from.map((x, i) => x + l.u[i] * b * k); if (l.M) l.g.position.set(...l.at); else l.g.position.set(...l.u).multiplyScalar(b * k); } }

  /** cloth on a body: every frame is the cloth's own solved positions. The stitches and the zip ride on the cloth they are sewn to. */
  async showDrape(sim, url) {
    const n = ++this.seq, kit = this.kit?.at === url('') ? this.kit.parts : [];
    const [body, cloth, ...trim] = await Promise.all([sim.body_glb ? loadGLB(url(sim.body_glb)).catch(() => null) : null, loadGLB(url(sim.glb)).catch(() => null), ...kit.map((p) => loadGLB(url(p.glb)).catch(() => null))]), rides = await Promise.all(kit.map((p) => (p.rides ? fetch(url(p.rides)).then((r) => (r.ok ? r.arrayBuffer() : null)).then((b) => b && new Uint32Array(b)).catch(() => null) : null)));
    if (n !== this.seq) return false;
    if (!cloth) return null;
    this.clearGhost(); this.clear(); this.solid = false;
    if (body) { const g = this.add('body', body, linen(formOf(body)), null, { edges: 0 }); g.userData.body = true; }
    const own = cloth.map(copy);
    this.cloth = own; this.clothOf = sim.material || { color: [0.62, 0.61, 0.59] };
    own.forEach((g, i) => { const col = cloth[i].userData.color; const grp = this.add(`cloth${i}`, [g], this.weave(surface(sim.material || { color: col ? col.toArray() : [0.62, 0.61, 0.59] }, true), sim.material, url), null, { edges: 0 }); grp.children[0].userData.own = true; });
    this.stand(); this.trim = kit.flatMap((p, i) => (trim[i] || []).map((geo) => { const g = copy(geo), grp = this.add(`${p.id}-trim`, [g], p.material.metalness ? surface(p.material, false, finishOf(p, boxOf([geo]))) : surface(p.material, true), null, { edges: 0 }); grp.children[0].userData.own = true; const ride = bindTrim(g, own, rides[i]?.length === 2 * g.getAttribute('position').count ? rides[i] : null); ride.mesh = grp.children[0]; return ride; }));
    this.move(); this.measure();
    return true;
  }
  /** colour the cloth by how far it is stretched. strain: the record the run wrote. Returns the scale to label: top (in %) sits at the warm end, over says some cloth is past it, css paints it. */
  async showStrain(strain, url) {
    const own = this.cloth, groups = [...this.parts].filter(([id]) => /^cloth\d+$/.test(id)).map(([, g]) => g.children.find(solid)); if (!own || !groups.length) return null;
    if (!strain) { for (const m of groups) if (m.userData.hide) { if (m.material !== m.userData.hide) m.material.dispose(); m.material = m.userData.hide; } this.strain = null; this.draw(); return null; }
    const buf = await fetch(url(strain.url)).then((r) => (r.ok ? r.arrayBuffer() : null)).catch(() => null), n = own.reduce((a, g) => a + g.getAttribute('position').count, 0); if (this.cloth !== own || !buf || buf.byteLength !== n * 4) return null;
    const f = new Float32Array(buf), p95 = strain.p95 ?? strain.max, top = [1, 2, 3, 5, 8, 10, 15, 20, 30, 50, 100].find((x) => x >= p95 * 1.2) || 100; let at = 0;
    groups.forEach((m, i) => { const c = own[i].getAttribute('position').count; m.geometry.setAttribute('_strain', new BufferAttribute(f.slice(at, at + c), 1)); at += c; m.userData.hide ||= m.material; if (m.material !== m.userData.hide) m.material.dispose(); m.material = strainSurface(surface(this.clothOf, true), top); });
    this.draw(); return (this.strain = { min: 0, top, max: strain.max, over: strain.max > top, unit: '%', css: RAMP_CSS, left: 'Not stretched', right: `${top}%${strain.max > top ? ' or more' : ''}`, what: 'How far the cloth is stretched' });
  }
  /** the share of the seams that are still apart, 0 to 1 */
  get apart() { return Math.max(0, ...(this.trim || []).map((t) => t.apart || 0)); }
  clothFrame(buf) {
    const f = new Float32Array(buf); let at = 0;
    for (const g of this.cloth || []) {
      const p = g.getAttribute('position');
      if (at + p.array.length > f.length) return;
      p.array.set(f.subarray(at, at + p.array.length)); at += p.array.length; p.needsUpdate = true; g.computeVertexNormals();
    }
    for (const t of this.trim || []) { const far = t(), k = Math.min(1, Math.max(0, (34 - far) / 22)), m = t.mesh.material; t.mesh.visible = k > 0.02; if (m.transparent !== k < 1) { m.transparent = k < 1; m.needsUpdate = true; } m.opacity = k; t.mesh.castShadow = k > 0.6; } // sewn once the edges have met: until then a stitch would hang in the air
    this.dirtyShadow = true; this.draw();
  }

  /** the flat pieces laid out in the real material, seen from above, as they will be cut. Returns where to write each name. */
  async showPattern(pattern, { material, url } = {}) {
    ++this.seq; this.clearGhost(); this.clear(); this.solid = false; this.spread = null; this.setUp(null); this.dressed = true; this.flat = true; this.floor.group.visible = false; // laid out on nothing: no shadow to catch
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
      if (q.p.notches?.length) { const g = new BufferGeometry(); g.setAttribute('position', new BufferAttribute(new Float32Array(q.p.notches.flatMap(([a, b]) => [a[0], a[1], thick + 0.45, b[0], b[1], thick + 0.45])), 3)); const l = new LineSegments(g, new LineBasicMaterial({ color: 0xffffff, depthWrite: false, depthTest: false, toneMapped: false })); l.renderOrder = 5; l.userData.own = true; l.userData.noShadow = true; grp.add(l); } // the little cuts that say which edges meet
      if (q.p.grain?.length === 2) { const [a, b] = q.p.grain, L = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, u = [(b[0] - a[0]) / L, (b[1] - a[1]) / L], t = Math.min(14, L * 0.06); const V = [a, b, b, [b[0] - u[0] * t + u[1] * t * 0.4, b[1] - u[1] * t - u[0] * t * 0.4], b, [b[0] - u[0] * t - u[1] * t * 0.4, b[1] - u[1] * t + u[0] * t * 0.4]].flatMap(([x, y]) => [x, y, thick + 0.4]); const g = new BufferGeometry(); g.setAttribute('position', new BufferAttribute(new Float32Array(V), 3)); const l = new LineSegments(g, new LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.45, depthWrite: false, depthTest: false, toneMapped: false })); l.renderOrder = 4; l.userData.own = true; l.userData.noShadow = true; grp.add(l); }
      out.push({ name: q.p.count > 1 ? `${q.p.name}, cut ${q.p.count}` : q.p.name, count: q.p.count || 1, size: q.p.size || [q.w, q.h], at: [q.X + q.w / 2, H - q.Y - q.h - gap * 0.45, 0], box: [q.X, H - q.Y - q.h, q.X + q.w, H - q.Y] });
    });
    this.move(); this.measure(); this.fit(out.map((o) => o.at), { az: AZ, elev: 1.5 }, false); this.draw();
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

  grain() { if (this.mark) this.root.traverse((x) => { if (x.material?.userData.grain) x.material.userData.grain.value = this.mark * (x.material.userData.fine || 1); }); }
  measure() {
    this.grain();
    this.root.updateMatrixWorld(true); this.extra.matrix.copy(this.root.matrix); this.extra.updateMatrixWorld(true);
    this.hull = this.corners(); const b = this.box = new Box3().setFromPoints([...this.hull.values()].flat());
    if (b.isEmpty()) b.set(new Vector3(-1, -1, -1), new Vector3(1, 1, 1));
    this.mid = b.getCenter(new Vector3()); this.ext = b.getSize(new Vector3()); this.size = Math.max(this.ext.x, this.ext.y, this.ext.z) || 1;
    NEAR.uMidW.value.copy(this.mid); NEAR.uInv.value = 1.2 / this.size;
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

  /** frame everything, leaving room at the edges for the dimensions. keep: from the side it is looked at now, and as close */
  fit(points, view, glide, { travel = false, panel = null, keep = false } = {}) {
    if (!this.size) return; if (this.flat) view = { ...view, az: AZ, elev: Math.PI / 2 - 4e-4 }; // a pattern is looked at straight down
    if (this.setUp(view.up || null)) this.measure();
    if (panel) this.pad = { l: panel.left ?? 64, r: panel.right ?? 64, t: panel.top ?? 30, b: panel.bottom ?? 84 };
    this.framed = true;
    if (!this.w) return;
    const from = this.orbit.pose; this.wants = { points, travel }; this.gather(); this.base = 0;
    if (!keep || !this.orbit.home) { const f = this.frameAt(view.az, view.elev); this.base = f.dist; this.seen = null; this.marks(f.dist); this.orbit.set({ az: view.az, elev: view.elev }, glide, from); return; }
    this.rebase(); if (glide) this.orbit.easeFrom(from); else this.orbit.ebb = null; this.draw();
  }
  /** tool marks as fine as this picture can carry at its first distance; zooming in then shows them larger, as it would */
  marks(dist) { this.mark = (this.h / 2 / Math.tan((this.cam.fov * Math.PI) / 360) / dist) * this.r.getPixelRatio() * 0.017; this.grain(); }
  /** try several framings without showing them: call what this returns to go to the last one tried. view: the side to go home to */
  trying() {
    const o = this.orbit, from = o.pose, s = { az: o.az, elev: o.elev, zoom_: o.zoom_, slid: [...o.slid], moved: o.moved, fly: null };
    return (glide, keep, view) => {
      if (keep) { o.home = { az: view.az, elev: view.elev }; Object.assign(o, s); this.rebase(); this.marks(this.base); if (glide) o.easeFrom(from); else o.ebb = null; } else if (glide) { Object.assign(o, s); o.set(view, true, from); }
      this.draw();
    };
  }
  /** the distance of the first view, which turning never comes closer than: a long thing seen from its end doesn't swell */
  rebase() { this.base = 0; this.seen = null; const h = this.orbit.home; if (h) this.base = this.frameAt(h.az, h.elev).dist; this.seen = null; }
  /** everything the picture has to hold, as plain numbers */
  gather() {
    const { points = [], travel = false } = this.wants || {}, put = [], add = (p) => put.push(p.x, p.y, p.z); this.seen = null;
    for (const p of points) add(new Vector3(...p).applyMatrix4(this.root.matrix));
    for (const l of this.hull.values()) l.forEach(add); for (const l of this.loads) for (const q of (l.arrows || []).flat()) add(new Vector3(...q));
    if (this.stress) for (const m of this.parts.get(this.sim.part || 'part')?.children.filter(solid) || []) { const a = m.geometry.getAttribute('position').array, d = m.geometry.getAttribute('_disp').array, b = this.stress.uBend.value * this.most, step = 3 * Math.max(1, Math.round(a.length / 3 / 400)); for (let i = 0; i < a.length; i += step) add(new Vector3(a[i] + d[i] * b, a[i + 1] + d[i + 1] * b, a[i + 2] + d[i + 2] * b).applyMatrix4(m.matrixWorld)); } // and where it bends to
    if (travel && this.joints.length) { const was = { ...this.values }; for (const j of this.joints.filter((j) => !j.ratio_of)) for (const v of [j.min, j.max]) { this.values[j.id] = v; this.move(); this.root.updateMatrixWorld(true); [...this.corners().values()].flat().forEach(add); this.values[j.id] = was[j.id]; } this.values = was; this.move(); this.root.updateMatrixWorld(true); }
    this.cloud = new Float64Array(put);
  }
  /** where the camera stands to show all of it from this side, in the middle of the room it has. The part's outline is centred at every angle, so it turns about itself. */
  frameAt(az, elev) {
    if (!this.cloud || !this.w || !this.size) return null;
    const a = this.area, d = this.pad, key = [az, elev, this.base, a.x0, a.y0, a.x1, a.y1, d.l, d.r, d.t, d.b, this.w, this.h].join(); if (this.seen?.key === key) return this.seen;
    const c = Math.cos(elev), f = new Vector3(-c * Math.cos(az), -c * Math.sin(az), -Math.sin(elev)), rt = new Vector3().crossVectors(f, new Vector3(0, 0, 1)).normalize(), up = new Vector3().crossVectors(rt, f), P = this.cloud, n = P.length / 3, m = this.mid, k = this.h / 2 / Math.tan((this.cam.fov * Math.PI) / 360);
    const l = d.l + a.x0, r = d.r + this.w - a.x1, t = d.t + a.y0, b = d.b + this.h - a.y1, W = Math.max(120, this.w - l - r), H = Math.max(120, this.h - t - b), X = new Float64Array(n), Y = new Float64Array(n), Z = new Float64Array(n);
    for (let i = 0; i < n; i++) { const x = P[3 * i] - m.x, y = P[3 * i + 1] - m.y, z = P[3 * i + 2] - m.z; X[i] = x * rt.x + y * rt.y + z * rt.z; Y[i] = x * up.x + y * up.y + z * up.z; Z[i] = x * f.x + y * f.y + z * f.z; }
    let dist = this.size * 4, tx = 0, ty = 0, w = 0, h = 0;
    for (let q = 0; q < 14; q++) {
      if (q === 9 && this.base) dist = Math.max(dist, this.base); // from here on only the middle is found
      let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9; for (let i = 0; i < n; i++) { const s = k / Math.max(dist + Z[i], dist * 0.05), x = (X[i] - tx) * s, y = (Y[i] - ty) * s; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      tx += ((x0 + x1) / 2) * dist / k; ty += ((y0 + y1) / 2) * dist / k; w = x1 - x0; h = y1 - y0; if (q < 9) dist *= Math.max(w / W, h / H) || 1;
    }
    return (this.seen = { key, dist, target: m.clone().addScaledVector(rt, tx).addScaledVector(up, ty), x: (l - r) / 2, y: (t - b) / 2, w, h, W: Math.max(W, a.x1 - a.x0 - 24), H: Math.max(H, a.y1 - a.y0 - 24), view: { w: this.w, h: this.h } });
  }

  /** point -> [x, y, z] in pixels of the picture, z > 1 behind the camera; also .x .y .visible. With a part's id the point travels with that part. */
  project(at, part) {
    const v = (this._v ||= new Vector3()).set(...at), g = part && this.parts.get(part);
    if (g) v.applyMatrix4((this._m ||= new Matrix4()).copy(g.userData.base).invert()).applyMatrix4(g.matrix);
    v.applyMatrix4(this.root.matrix).project(this.cam);
    const out = [((v.x + 1) / 2) * this.w, ((1 - v.y) / 2) * this.h, v.z]; out.x = out[0]; out.y = out[1]; out.visible = v.z < 1 && v.x > -1 && v.x < 1 && v.y > -1 && v.y < 1; return out;
  }
  /** the box round everything, in the run's own axes */
  near3() { const M = this.root.matrix.clone().invert(), b = new Box3(); for (const l of this.hull.values()) for (const p of l) b.expandByPoint(p.clone().applyMatrix4(M)); return { min: b.min.toArray(), max: b.max.toArray() }; }
  /** the arrow that stands on a part for its load, as a box in pixels with room round it: sizes keep off it */
  pushed(g = 7) { const a = this.pushAt?.map((p) => this.project(p)); return a && [Math.min(a[0].x, a[1].x) - g, Math.min(a[0].y, a[1].y) - g, Math.max(a[0].x, a[1].x) + g, Math.max(a[0].y, a[1].y) + g]; }
  /** is there metal between the camera and this point? */
  hidden(at, near = 0.02) {
    const p = new Vector3(...at).applyMatrix4(this.root.matrix), d = p.clone().sub(this.cam.position), ray = (this._ray ||= new Raycaster()), far = d.length(), ms = []; for (const g of this.parts.values()) for (const m of g.children) if (solid(m)) ms.push(m);
    ray.set(this.cam.position, d.normalize()); ray.far = far - this.size * near; const hit = ray.intersectObjects(ms, false).length > 0; ray.far = Infinity; return hit;
  }
  /** each part's outline on screen, as a convex polygon */
  outlines() { const out = []; for (const pts of this.hull?.values() || []) { const q = pts.map((p) => { const v = (this._v ||= new Vector3()).copy(p).project(this.cam); return [((v.x + 1) / 2) * this.w, ((1 - v.y) / 2) * this.h]; }); if (q.length > 2) out.push(hull2(q)); } return out; }
  /** the true shape of a stressed part on screen, as a coarse grid: (x, y) -> is there metal here? whole: of everything that is drawn, as it stands */
  shape2(whole = false) {
    const g = this.parts.get(this.sim?.part || 'part'); if (!whole && (!this.stress || !g)) return null; const c = 5, k = whole ? 0 : this.stress.uBend.value, all = whole ? [...this.parts.values()] : [g], key = [whole, all.length, all.map((q) => q.matrixWorld.elements.join()).join(), this.cam.position.toArray(), this.orbit.az, this.orbit.elev, this.orbit.x, this.orbit.y, this.w, this.h, k].join(); if (this.seen2?.key === key) return this.seen2.on;
    const W = Math.ceil(this.w / c), H = Math.ceil(this.h / c), map = new Uint8Array(W * H), v = new Vector3(), M = new Matrix4();
    for (const m of all.flatMap((q) => q.children.filter(solid))) { const ix = m.geometry.index?.array, p = m.geometry.getAttribute('position').array, d = k ? m.geometry.getAttribute('_disp').array : p, xy = new Float32Array((p.length / 3) * 2); M.multiplyMatrices(this.cam.projectionMatrix, this.cam.matrixWorldInverse).multiply(m.matrixWorld);
      for (let i = 0, j = 0; i < p.length; i += 3, j += 2) { v.set(p[i] + d[i] * k, p[i + 1] + d[i + 1] * k, p[i + 2] + d[i + 2] * k).applyMatrix4(M); xy[j] = ((v.x + 1) / 2) * this.w / c; xy[j + 1] = ((1 - v.y) / 2) * this.h / c; }
      for (let t = 0, n = ix ? ix.length : xy.length / 2; t < n; t += 3) { const [a, b, q] = ix ? [ix[t], ix[t + 1], ix[t + 2]] : [t, t + 1, t + 2], ax = xy[2 * a], ay = xy[2 * a + 1], bx = xy[2 * b], by = xy[2 * b + 1], qx = xy[2 * q], qy = xy[2 * q + 1], x0 = Math.max(0, Math.floor(Math.min(ax, bx, qx))), x1 = Math.min(W - 1, Math.floor(Math.max(ax, bx, qx))), y0 = Math.max(0, Math.floor(Math.min(ay, by, qy))), y1 = Math.min(H - 1, Math.floor(Math.max(ay, by, qy))), s = (bx - ax) * (qy - ay) - (by - ay) * (qx - ax) < 0 ? -1 : 1;
        for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) { if (map[y * W + x]) continue; const X = x + 0.5, Y = y + 0.5, e = (px, py, rx, ry) => s * ((rx - px) * (Y - py) - (ry - py) * (X - px)) > -0.7 * Math.hypot(rx - px, ry - py); if (e(ax, ay, bx, by) && e(bx, by, qx, qy) && e(qx, qy, ax, ay)) map[y * W + x] = 1; } } }
    const on = (x, y) => map[Math.floor(y / c) * W + Math.floor(x / c)] === 1; this.seen2 = { key, on }; return on;
  }
  /** outlines of the turned parts alone: on those the convex shape is the true one */
  rounds() { const all = this.outlines(), ids = [...(this.hull?.keys() || [])]; return all.length === ids.length ? all.filter((_, i) => this.parts.get(ids[i])?.userData.round) : []; }
  /** parts that can be cut open and are not: a size of the inside would point at nothing */
  get closed() { return !this.last?.section && !!this.last?.parts.some((p) => p.section_glb && p.section_glb !== p.glb); }
  /** the lowest visible point of the clothes alone */
  hem() { let y = -1e9; for (const [id, pts] of this.hull || []) if (!this.parts.get(id)?.userData.body) for (const p of pts) { const v = (this._v ||= new Vector3()).copy(p).project(this.cam); y = Math.max(y, ((1 - v.y) / 2) * this.h); } return y; }
  /** the part's outline box on screen, for keeping labels off it */
  screenBox() {
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for (const poly of this.outlines()) for (const [u, w] of poly) { x0 = Math.min(x0, u); x1 = Math.max(x1, u); y0 = Math.min(y0, w); y1 = Math.max(y1, w); }
    return [x0, y0, x1, y1];
  }
}

/** how far each point sinks along the load, in place of its stress */
function sagField(g, sim) { if (g.userData.sag) return; const d = g.getAttribute('_disp'), c = d.count, v = new Float32Array(c), L = new Vector3(...(sim.loads?.find((l) => l.vec)?.vec || [0, 0, -1])).normalize(); for (let i = 0; i < c; i++) v[i] = Math.max(0, d.getX(i) * L.x + d.getY(i) * L.y + d.getZ(i) * L.z); g.setAttribute('_von_mises', new BufferAttribute(v, 1)); g.userData.sag = true; }
/** is this place inside the ring round a screw where the judge leaves the stress out? p and the holds are in the part's own frame */
const ringed = (sim) => { const l = [...(sim.fixed || []), ...(sim.rings || [])].filter((f) => f.ring && f.axis).map((f) => ({ c: f.at, n: new Vector3(...f.axis).normalize(), r: f.ring / 2 + 1e-3 })), d = new Vector3(); return l.length ? (x, y, z) => l.some(({ c, n, r }) => d.set(x - c[0], y - c[1], z - c[2]).cross(n).length() <= r) : () => false; };
/** how far a plate has sunk under each place on it: (geometry, pose) -> the same shape with that as its own _disp, so it can be drawn standing on the bent plate instead of cutting through it */
function sinking(grp) {
  const M = grp.matrix, v = new Vector3(), d = new Vector3(), b = new Box3(), all = []; for (const m of grp.children.filter(solid)) { const P = m.geometry.getAttribute('position').array, D = m.geometry.getAttribute('_disp').array; for (let i = 0; i < P.length; i += 3) { v.set(P[i], P[i + 1], P[i + 2]).applyMatrix4(M); b.expandByPoint(v); all.push(v.x, v.y, D[i], D[i + 1], D[i + 2]); } }
  const n = 24, sum = new Float64Array(n * n * 4), cell = (x, lo, hi) => Math.min(n - 1, Math.max(0, ((x - lo) / (hi - lo || 1)) * n - 0.5)), X = (x) => cell(x, b.min.x, b.max.x), Y = (y) => cell(y, b.min.y, b.max.y);
  for (let i = 0; i < all.length; i += 5) { const k = 4 * (Math.round(Y(all[i + 1])) * n + Math.round(X(all[i]))); sum[k]++; for (let j = 0; j < 3; j++) sum[k + 1 + j] += all[i + 2 + j]; }
  const at = (x, y, j) => { const k = 4 * (y * n + x); return sum[k] ? sum[k + 1 + j] / sum[k] : 0; };
  return (geo, pose) => {
    const g = copy(geo), P = g.getAttribute('position').array, D = new Float32Array(P.length), N = new Matrix4().set(...pose), I = new Matrix4().copy(N).invert().multiply(M);
    for (let i = 0; i < P.length; i += 3) { v.set(P[i], P[i + 1], P[i + 2]).applyMatrix4(N); const x = X(v.x), y = Y(v.y), x0 = Math.floor(x), y0 = Math.floor(y), x1 = Math.min(n - 1, x0 + 1), y1 = Math.min(n - 1, y0 + 1), s = x - x0, t = y - y0, q = [0, 1, 2].map((j) => (at(x0, y0, j) * (1 - s) + at(x1, y0, j) * s) * (1 - t) + (at(x0, y1, j) * (1 - s) + at(x1, y1, j) * s) * t); d.set(...q); const l = d.length(); if (l) d.transformDirection(I).multiplyScalar(l); D.set([d.x, d.y, d.z], i); }
    g.setAttribute('_disp', new BufferAttribute(D, 3)); return g;
  };
}
/** the same solid in the same place as before */
function same3(o, n) { if (o.geos.length !== n.geos.length) return false; const A = boxOf(o.geos), B = boxOf(n.geos); return A.min.distanceTo(B.min) < 0.01 && A.max.distanceTo(B.max) < 0.01 && o.B.elements.every((x, i) => Math.abs(x - n.B.elements[i]) < 0.01) && o.geos.every((g, i) => g.getAttribute('position').count === n.geos[i].getAttribute('position').count); }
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
export function viewFor(verb, ext, low) {
  const V = { clamp: { az: -Math.PI / 2 - 0.5, elev: 0.2, up: 'y' }, stage: { az: -2.15, elev: 0.48 }, drape: { az: Math.PI / 2 - 0.42, elev: 0.06 } }[['vest', 'skirt'].includes(verb) ? 'drape' : verb];
  if (V) return V; if (verb === 'cut') return { az: -1.83, elev: 0.3 };
  const flat = ext.z < 0.4 * Math.max(ext.x, ext.y);
  if (verb === 'make') return { az: -0.98, elev: low ? -0.34 : flat ? 0.72 : 0.36 }; // low: its arm would hide the screws from above. Its wall stands at x = 0 with the part in front of it, so it is looked at from the free side
  return flat ? { az: -2.0, elev: 0.75 } : { az: -2.0, elev: 0.32 };
}
export function webglWorks() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2')); } catch { return false; }
}
