// Turn, zoom and slide the view: pointer, wheel, touch and keyboard. Only moves when asked to.
import { Vector3 } from '/vendor/three.module.js';
import { calm } from '../dom.js';

const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

export class Orbit {
  constructor(el, cam, change) {
    Object.assign(this, { el, cam, change, target: new Vector3(), az: -1, elev: 0.5, dist: 100, home: null, vel: [0, 0], moved: false });
    const pts = new Map();
    let pinch = 0, lastT = 0;
    el.addEventListener('pointerdown', (e) => {
      if (e.button > 2) return;
      el.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]); this.vel = [0, 0]; this.fly = null; this.slide = e.button === 2 || e.button === 1 || e.shiftKey; pinch = 0;
    });
    el.addEventListener('pointermove', (e) => {
      const p = pts.get(e.pointerId);
      if (!p) return;
      const dx = e.clientX - p[0], dy = e.clientY - p[1];
      pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pts.size === 2) {
        const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pinch) this.zoom(pinch / d);
        pinch = d; this.pan(dx / 2, dy / 2);
      } else if (this.slide) this.pan(dx, dy);
      else { this.vel = [-dx * 0.0062, dy * 0.0062]; lastT = performance.now(); this.turn(...this.vel); }
    });
    const up = (e) => { pts.delete(e.pointerId); pinch = 0; if (!pts.size && !this.slide && !calm.matches && performance.now() - lastT < 60) this.coast(); };
    el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
    el.addEventListener('contextmenu', (e) => e.preventDefault());
    el.addEventListener('wheel', (e) => { e.preventDefault(); this.zoom(Math.exp(clamp(e.deltaY, -120, 120) * 0.0016)); }, { passive: false });
    el.addEventListener('dblclick', () => this.reset());
    el.addEventListener('keydown', (e) => {
      const s = 0.12, k = { ArrowLeft: () => this.turn(-s, 0), ArrowRight: () => this.turn(s, 0), ArrowUp: () => this.turn(0, s), ArrowDown: () => this.turn(0, -s), '+': () => this.zoom(0.88), '=': () => this.zoom(0.88), '-': () => this.zoom(1.14), 0: () => this.reset(), Home: () => this.reset() }[e.key];
      if (k && !e.metaKey && !e.ctrlKey) { e.preventDefault(); k(); }
    });
  }
  apply() {
    const c = Math.cos(this.elev);
    this.cam.position.set(this.target.x + this.dist * c * Math.cos(this.az), this.target.y + this.dist * c * Math.sin(this.az), this.target.z + this.dist * Math.sin(this.elev));
    this.cam.up.set(0, 0, 1); this.cam.lookAt(this.target); this.cam.updateMatrixWorld();
  }
  touch() { this.moved = true; this.apply(); this.change(); }
  turn(a, e) { this.az += a; this.elev = clamp(this.elev + e, -0.35, 1.5); this.touch(); }
  zoom(f) { const h = this.home?.dist || this.dist; this.dist = clamp(this.dist * f, h * 0.18, h * 3); this.touch(); }
  pan(dx, dy) {
    const k = (2 * this.dist * Math.tan((this.cam.fov * Math.PI) / 360)) / this.el.clientHeight, e = this.cam.matrixWorld.elements;
    this.target.addScaledVector(new Vector3(e[0], e[1], e[2]), -dx * k).addScaledVector(new Vector3(e[4], e[5], e[6]), dy * k); this.touch();
  }
  coast() {
    const step = () => { if (Math.hypot(...this.vel) < 0.0004) return; this.vel = this.vel.map((v) => v * 0.9); this.turn(...this.vel); this.raf = requestAnimationFrame(step); };
    cancelAnimationFrame(this.raf); this.raf = requestAnimationFrame(step);
  }
  set(v, glide) {
    this.vel = [0, 0]; this.home = { az: v.az, elev: v.elev, dist: v.dist, target: v.target.clone() }; this.moved = false;
    if (glide && !calm.matches) return this.glide(this.home);
    this.fly = null; this.az = v.az; this.elev = v.elev; this.dist = v.dist; this.target.copy(v.target); this.apply(); this.change();
  }
  glide(to) {
    const from = { az: this.az, elev: this.elev, dist: this.dist, target: this.target.clone() }, t0 = performance.now(), me = {};
    from.az = to.az + Math.atan2(Math.sin(from.az - to.az), Math.cos(from.az - to.az));
    this.fly = me;
    const step = (t) => {
      if (this.fly !== me) return;
      const q = clamp((t - t0) / 650, 0, 1), k = 1 - (1 - q) ** 3, m = (a, b) => a + (b - a) * k;
      this.az = m(from.az, to.az); this.elev = m(from.elev, to.elev); this.dist = m(from.dist, to.dist); this.target.lerpVectors(from.target, to.target, k);
      this.apply(); this.change();
      if (q < 1) requestAnimationFrame(step); else this.fly = null;
    };
    requestAnimationFrame(step);
  }
  reset() { if (this.home) { const h = this.home; this.moved = false; this.set({ ...h, target: h.target }, true); this.change(); } }
}
