// Turn, zoom and slide the view: pointer, wheel, touch and keyboard. Only moves when asked to.
// The part is always framed in the free part of the window: turning it never pushes it aside, and sliding stops before it is lost.
import { Vector3 } from '/vendor/three.module.js';
import { calm } from '../dom.js';

const clamp = (x, a, b) => Math.min(b, Math.max(a, x)), ease = (q) => 1 - (1 - clamp(q, 0, 1)) ** 3, GLIDE = 650, REST = 170;

export class Orbit {
  /** frame(az, elev) -> {dist, target, x, y, w, h, W, H}: where the camera stands to show the whole part from there, where its middle goes (pixels
   *  from the middle of the picture), how large the part then is, and the room it has. rest: called once each time the view has come to a stand after someone moved it */
  constructor(el, cam, { change, frame, rest }) {
    Object.assign(this, { el, cam, change, frame, rest, target: new Vector3(), az: -1, elev: 0.5, zoom_: 1, slid: [0, 0], dist: 100, home: null, vel: [0, 0], moved: false, pts: new Map() });
    const pts = this.pts;
    let pinch = 0, lastT = 0;
    const at = (e) => { const r = el.getBoundingClientRect(); return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2]; };
    el.addEventListener('pointerdown', (e) => {
      if (e.button > 2) return;
      el.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]); this.vel = [0, 0]; this.fly = null; this.slide = e.button === 2 || e.button === 1 || e.shiftKey; pinch = 0;
    });
    el.addEventListener('pointermove', (e) => {
      const p = pts.get(e.pointerId);
      if (!p) return;
      const dx = e.clientX - p[0], dy = e.clientY - p[1]; if (!dx && !dy) return;
      pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pts.size === 2) {
        const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch) this.zoom(pinch / d, at({ clientX: (a[0] + b[0]) / 2, clientY: (a[1] + b[1]) / 2 }));
        pinch = d; this.pan(dx / 2, dy / 2);
      } else if (this.slide) this.pan(dx, dy);
      else { this.vel = [-dx * 0.0062, dy * 0.0062]; lastT = performance.now(); this.turn(...this.vel); }
    });
    const up = (e) => { if (!pts.delete(e.pointerId)) return; pinch = 0; if (!pts.size && !this.slide && !calm.matches && performance.now() - lastT < 60) this.coast(); this.settle(); };
    el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
    el.addEventListener('contextmenu', (e) => e.preventDefault());
    el.addEventListener('wheel', (e) => { e.preventDefault(); this.zoom(Math.exp(clamp(e.deltaY, -120, 120) * 0.0016), at(e)); }, { passive: false });
    el.addEventListener('dblclick', () => this.reset());
    el.addEventListener('keydown', (e) => {
      const s = 0.12, k = { ArrowLeft: () => this.turn(-s, 0), ArrowRight: () => this.turn(s, 0), ArrowUp: () => this.turn(0, s), ArrowDown: () => this.turn(0, -s), '+': () => this.zoom(0.88), '=': () => this.zoom(0.88), '-': () => this.zoom(1.14), 0: () => this.reset(), Home: () => this.reset() }[e.key];
      if (k && !e.metaKey && !e.ctrlKey) { e.preventDefault(); k(); }
    });
  }
  /** the view is being turned, or is still on its way */
  get busy() { return !!this.stir; }
  settle() { this.stir ||= 1; clearTimeout(this.calm); this.calm = setTimeout(() => { if (this.pts.size || this.fly || this.ebb) return this.settle(); this.stir = 0; const by = this.fresh; this.fresh = false; if (by) this.rest?.(); this.change(); }, REST); }

  /** how far it may slide: to the edge of its room while it fits, and when it is larger until its own edge comes in by a third of the room */
  hold(f) { const go = (b, W) => { const B = b / this.zoom_; return B <= W ? (W - B) / 2 : (B - W) / 2 + Math.min(B - W, W * 0.3); }, x = go(f.w, f.W), y = go(f.h, f.H); this.slid = [clamp(this.slid[0], -x, x), clamp(this.slid[1], -y, y)]; }
  apply() {
    const f = this.frame?.(this.az, this.elev); if (!f) return; this.hold(f);
    let dist = f.dist * this.zoom_, x = f.x + this.slid[0], y = f.y + this.slid[1]; this.target.copy(f.target);
    if (this.ebb) { // what is left of the last framing, going out
      const e = this.ebb, k = 1 - ease((performance.now() - e.t0) / GLIDE); if (k <= 0) this.ebb = null; else { dist *= Math.exp(e.d * k); x += e.x * k; y += e.y * k; this.target.addScaledVector(e.t, k); requestAnimationFrame(() => this.change()); }
    }
    this.dist = dist; this.x = x; this.y = y;
    const c = Math.cos(this.elev), cam = this.cam, { w, h } = f.view;
    cam.position.set(this.target.x + dist * c * Math.cos(this.az), this.target.y + dist * c * Math.sin(this.az), this.target.z + dist * Math.sin(this.elev));
    cam.up.set(0, 0, 1); cam.lookAt(this.target); cam.setViewOffset(w, h, -x, -y, w, h); cam.updateMatrixWorld();
  }
  /** where the camera is now, to ease from after the framing has changed */
  get pose() { return { dist: this.dist, target: this.target.clone(), x: this.x || 0, y: this.y || 0 }; }
  easeFrom(p) {
    this.ebb = null; if (calm.matches) return; this.apply(); const q = this.pose; if (Math.abs(Math.log(p.dist / q.dist)) < 1e-3 && p.target.distanceTo(q.target) < q.dist * 1e-4 && Math.hypot(p.x - q.x, p.y - q.y) < 0.5) return;
    this.ebb = { t0: performance.now(), d: Math.log(p.dist / q.dist), t: p.target.clone().sub(q.target), x: p.x - q.x, y: p.y - q.y }; this.settle();
  }
  touch() { this.moved = this.fresh = true; this.settle(); this.change(); }
  turn(a, e) { this.az += a; this.elev = clamp(this.elev + e, -0.35, 1.5); this.touch(); }
  /** f < 1 comes closer. to: the place under the pointer, which stays where it is */
  zoom(f, to = null) { const was = this.zoom_; this.zoom_ = clamp(was * f, 0.16, 1.6); if (to) { const r = was / this.zoom_, g = this.frame?.(this.az, this.elev) || { x: 0, y: 0 }; [g.x, g.y].forEach((c, k) => { const p = to[k] - c; this.slid[k] = p - (p - this.slid[k]) * r; }); } this.touch(); }
  pan(dx, dy) { this.slid[0] += dx; this.slid[1] += dy; this.touch(); }
  coast() {
    const step = () => { if (Math.hypot(...this.vel) < 0.0004) return; this.vel = this.vel.map((v) => v * 0.9); this.turn(...this.vel); this.raf = requestAnimationFrame(step); };
    cancelAnimationFrame(this.raf); this.raf = requestAnimationFrame(step);
  }
  /** look from here, whole and in the middle. from: the pose to leave, when the framing was changed as well */
  set(v, glide, from = null) {
    this.vel = [0, 0]; this.home = { az: v.az, elev: v.elev }; this.moved = false; this.fly = null;
    if (!glide || calm.matches) { this.ebb = null; this.stir = 0; Object.assign(this, { az: v.az, elev: v.elev, zoom_: 1, slid: [0, 0] }); this.apply(); this.change(); return; }
    if (from) this.easeFrom(from);
    const s = { az: this.az, elev: this.elev, z: Math.log(this.zoom_), x: this.slid[0], y: this.slid[1] }, t0 = performance.now(), me = {}; s.az = v.az + Math.atan2(Math.sin(s.az - v.az), Math.cos(s.az - v.az)); this.fly = me; this.settle();
    const step = (t) => {
      if (this.fly !== me) return;
      const k = ease((t - t0) / GLIDE), m = (a, b) => a + (b - a) * k;
      this.az = m(s.az, v.az); this.elev = m(s.elev, v.elev); this.zoom_ = Math.exp(m(s.z, 0)); this.slid = [m(s.x, 0), m(s.y, 0)]; if (k >= 1) this.fly = null; else requestAnimationFrame(step);
      this.change();
    };
    requestAnimationFrame(step);
  }
  reset() { if (this.home) { this.set(this.home, true); this.fresh = true; } } // the marks are placed again once it stands
}
