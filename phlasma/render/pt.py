"""PHLASMA path tracer: NVIDIA Warp kernels (CUDA on the tower's RTX 4090, same code on CPU). No Blender.

Unidirectional path tracing with next-event estimation on rectangular area lights and MIS against GGX BSDF sampling.
Material model: Lambert diffuse + GGX specular (dielectric Schlick or metal) + a GGX clear coat, with procedural leather
(cloudy dye, grain bump, roughness variation) and denim twill. Black world: the only light is the rig's area lights.
Outputs linear radiance + albedo / normal / depth / alpha AOVs for the denoiser.
"""
import numpy as np
import warp as wp

from .grain import TILE, height

PI = wp.constant(3.14159265358979)
MAXB = wp.constant(6)


@wp.func
def _tbn(n: wp.vec3):
    s = wp.where(n[2] >= 0.0, 1.0, -1.0)
    a = -1.0 / (s + n[2])
    b = n[0] * n[1] * a
    t = wp.vec3(1.0 + s * n[0] * n[0] * a, s * b, -s * n[0])
    bt = wp.vec3(b, s + n[1] * n[1] * a, -n[1])
    return t, bt


@wp.func
def _lum(c: wp.vec3):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


@wp.func
def _D(nh: float, a: float):
    a2 = a * a
    d = nh * nh * (a2 - 1.0) + 1.0
    return a2 / (PI * d * d + 1.0e-12)


@wp.func
def _G1(nx: float, a: float):
    a2 = a * a
    return 2.0 * nx / (nx + wp.sqrt(a2 + (1.0 - a2) * nx * nx) + 1.0e-12)


@wp.func
def _fres(f0: wp.vec3, c: float):
    k = wp.pow(wp.clamp(1.0 - c, 0.0, 1.0), 5.0)
    return f0 + (wp.vec3(1.0, 1.0, 1.0) - f0) * k


@wp.func
def _fbm(seed: wp.uint32, p: wp.vec3):
    return 0.5 * wp.noise(seed, p) + 0.25 * wp.noise(seed, p * 2.03 + wp.vec3(5.2, 1.3, 9.1)) \
        + 0.125 * wp.noise(seed, p * 4.1 + wp.vec3(2.7, 8.3, 3.3))


@wp.func
def _surface(mats: wp.array2d(dtype=float), mi: int, p: wp.vec3, n: wp.vec3):
    """-> base colour, roughness, shading normal after bump. Object-space procedural coords = world coords (metres)."""
    c = wp.vec3(mats[mi, 0], mats[mi, 1], mats[mi, 2])
    rough = mats[mi, 3]
    kind = int(mats[mi, 8])
    nn = n
    if kind == 4:  # steerhide: colour and roughness here, the grain normal needs the triangle (_hide_n)
        cl = wp.clamp(_fbm(wp.uint32(11), p * mats[mi, 9]) + 0.5, 0.0, 1.0)
        c = c * (1.0 - mats[mi, 12] + 2.0 * mats[mi, 12] * cl)
        rough = mats[mi, 13] + (mats[mi, 14] - mats[mi, 13]) * cl
    if kind == 1 or kind == 2:
        cs = mats[mi, 9]
        cl = _fbm(wp.uint32(11), p * cs) + 0.5          # ~0..1 cloud
        cl = wp.clamp(cl, 0.0, 1.0)
        var = mats[mi, 12]
        c = c * (1.0 - var + 2.0 * var * cl) if kind == 1 else c * (1.0 - var + 2.0 * var * cl)
        if kind == 1:
            rough = mats[mi, 13] + (mats[mi, 14] - mats[mi, 13]) * cl
        gs = mats[mi, 10]
        e = 0.35 / gs
        h0 = wp.noise(wp.uint32(31), p * gs) + 0.5 * wp.noise(wp.uint32(32), p * gs * 2.3)
        hx = wp.noise(wp.uint32(31), (p + wp.vec3(e, 0.0, 0.0)) * gs) + 0.5 * wp.noise(wp.uint32(32), (p + wp.vec3(e, 0.0, 0.0)) * gs * 2.3)
        hy = wp.noise(wp.uint32(31), (p + wp.vec3(0.0, e, 0.0)) * gs) + 0.5 * wp.noise(wp.uint32(32), (p + wp.vec3(0.0, e, 0.0)) * gs * 2.3)
        hz = wp.noise(wp.uint32(31), (p + wp.vec3(0.0, 0.0, e)) * gs) + 0.5 * wp.noise(wp.uint32(32), (p + wp.vec3(0.0, 0.0, e)) * gs * 2.3)
        g = wp.vec3(hx - h0, hy - h0, hz - h0) * (mats[mi, 11] / e)
        g = g - n * wp.dot(g, n)
        nn = wp.normalize(n - g * 1.0)
    return c, rough, nn


@wp.func
def _tile(H: wp.array2d(dtype=float), x: float, y: float):
    """Bilinear, periodic lookup of the grain tile; x, y in tiles."""
    n = H.shape[0]
    fx = (x - wp.floor(x)) * float(n) - 0.5
    fy = (y - wp.floor(y)) * float(n) - 0.5
    i = int(wp.floor(fx))
    j = int(wp.floor(fy))
    a = fx - float(i)
    b = fy - float(j)
    i0 = (i + n) % n
    i1 = (i + 1) % n
    j0 = (j + n) % n
    j1 = (j + 1) % n
    return (H[j0, i0] * (1.0 - a) + H[j0, i1] * a) * (1.0 - b) + (H[j1, i0] * (1.0 - a) + H[j1, i1] * a) * b


@wp.func
def _tile_grad(H: wp.array2d(dtype=float), size: float, x: float, y: float):
    e = 1.0 / float(H.shape[0])
    u = x / size
    v = y / size
    h0 = _tile(H, u, v)
    return wp.vec2(_tile(H, u + e, v) - h0, _tile(H, u, v + e) - h0) / (e * size)


@wp.func
def _hide_n(H: wp.array2d(dtype=float), size: float, n: wp.vec3, q: wp.vec3, e1: wp.vec3, e2: wp.vec3, q1: wp.vec3, q2: wp.vec3):
    """Bump normal. Height lives in grain coordinates q (metres), linear over the triangle (edges e1,e2 <-> q1,q2): pattern
    uv, or the position, for which the tile is projected along the three axes and blended."""
    g = wp.vec3(0.0, 0.0, 0.0)
    if q[2] > 1.0e5:
        t = _tile_grad(H, size, q[0], q[1])
        g = wp.vec3(t[0], t[1], 0.0)
    else:
        w = wp.vec3(wp.pow(wp.abs(n[0]), 4.0), wp.pow(wp.abs(n[1]), 4.0), wp.pow(wp.abs(n[2]), 4.0))
        w = w / (w[0] + w[1] + w[2])
        a = _tile_grad(H, size, q[1], q[2]) * w[0]
        b = _tile_grad(H, size, q[0], q[2]) * w[1]
        c = _tile_grad(H, size, q[0], q[1]) * w[2]
        g = wp.vec3(b[0] + c[0], a[0] + c[1], a[1] + b[1])
    m = wp.cross(e1, e2)
    d = wp.max(wp.dot(m, m), 1.0e-24)
    gp = (wp.cross(e2, m) * wp.dot(q1, g) + wp.cross(m, e1) * wp.dot(q2, g)) / d
    return wp.normalize(n - gp + n * wp.dot(gp, n))


@wp.func
def _lobes(mats: wp.array2d(dtype=float), mi: int, c: wp.vec3):
    metal = mats[mi, 4]
    sl = mats[mi, 7]
    f0d = 0.08 * sl
    f0 = wp.vec3(f0d, f0d, f0d) * (1.0 - metal) + c * metal
    kd = c * (1.0 - metal)
    return kd, f0


@wp.func
def _probs(kd: wp.vec3, f0: wp.vec3, coat: float):
    wd = _lum(kd)
    ws = _lum(f0) + 0.02
    wc = coat * 0.04 + 1.0e-4
    tot = wd + ws + wc
    return wd / tot, ws / tot, wc / tot


@wp.func
def _spec_eval(n: wp.vec3, v: wp.vec3, l: wp.vec3, a: float, f0: wp.vec3):
    """f * cos for a GGX lobe, and its pdf for half-vector sampling."""
    h = wp.normalize(v + l)
    nl = wp.dot(n, l)
    nv = wp.dot(n, v)
    nh = wp.dot(n, h)
    vh = wp.dot(v, h)
    if nl <= 0.0 or nv <= 0.0 or nh <= 0.0 or vh <= 0.0:
        return wp.vec3(0.0, 0.0, 0.0), 0.0
    d = _D(nh, a)
    g = _G1(nl, a) * _G1(nv, a)
    f = _fres(f0, vh)
    val = f * (d * g / (4.0 * nv * nl)) * nl
    pdf = d * nh / (4.0 * vh)
    return val, pdf


@wp.func
def _eval_all(n: wp.vec3, v: wp.vec3, l: wp.vec3, kd: wp.vec3, f0: wp.vec3, a: float, coat: float, ac: float):
    pd, ps, pc = _probs(kd, f0, coat)
    nl = wp.dot(n, l)
    if nl <= 0.0 or wp.dot(n, v) <= 0.0:
        return wp.vec3(0.0, 0.0, 0.0), 0.0
    fd = kd * (nl / PI)
    pdfd = nl / PI
    fs, pdfs = _spec_eval(n, v, l, a, f0)
    fc, pdfc = _spec_eval(n, v, l, ac, wp.vec3(0.04, 0.04, 0.04))
    att = 1.0 - coat * 0.04  # the clear coat sits on top of the base
    f = (fd + fs) * att + fc * coat
    pdf = pd * pdfd + ps * pdfs + pc * pdfc
    return f, pdf


@wp.func
def _sample_ggx(n: wp.vec3, v: wp.vec3, a: float, u1: float, u2: float):
    t, bt = _tbn(n)
    a2 = a * a
    ct = wp.sqrt((1.0 - u2) / (1.0 + (a2 - 1.0) * u2))
    st = wp.sqrt(wp.max(0.0, 1.0 - ct * ct))
    ph = 2.0 * PI * u1
    h = t * (st * wp.cos(ph)) + bt * (st * wp.sin(ph)) + n * ct
    return wp.normalize(h * (2.0 * wp.dot(v, h)) - v)


@wp.func
def _sample_cos(n: wp.vec3, u1: float, u2: float):
    t, bt = _tbn(n)
    r = wp.sqrt(u1)
    ph = 2.0 * PI * u2
    return wp.normalize(t * (r * wp.cos(ph)) + bt * (r * wp.sin(ph)) + n * wp.sqrt(wp.max(0.0, 1.0 - u1)))


@wp.func
def _light_hit(lc: wp.array(dtype=wp.vec3), li: int, ro: wp.vec3, rd: wp.vec3):
    """Analytic hit on rect light li (centre, half-u, half-v, emission rgb in lc[li*4 .. +3]). -> t (or -1)."""
    c = lc[li * 4 + 0]
    hu = lc[li * 4 + 1]
    hv = lc[li * 4 + 2]
    nrm = wp.normalize(wp.cross(hu, hv))
    dn = wp.dot(rd, nrm)
    if dn >= -1.0e-6:  # one-sided, emits towards -rd ... i.e. rd must oppose the light normal
        return -1.0
    t = wp.dot(c - ro, nrm) / dn
    if t <= 1.0e-4:
        return -1.0
    q = ro + rd * t - c
    u = wp.dot(q, hu) / wp.dot(hu, hu)
    w = wp.dot(q, hv) / wp.dot(hv, hv)
    if wp.abs(u) > 1.0 or wp.abs(w) > 1.0:
        return -1.0
    return t


@wp.kernel
def render_kernel(mesh: wp.uint64, P: wp.array(dtype=wp.vec3), N: wp.array(dtype=wp.vec3), T: wp.array(dtype=wp.vec3), H: wp.array2d(dtype=float), hsize: float, Fi: wp.array(dtype=wp.int32),
                  tri_mat: wp.array(dtype=wp.int32), tri_smooth: wp.array(dtype=wp.int32), tri_obj: wp.array(dtype=wp.int32),
                  mats: wp.array2d(dtype=float), lc: wp.array(dtype=wp.vec3), nl_: int, every: int, amb: wp.vec3,
                  cam_pos: wp.vec3, cam_r: wp.vec3, cam_u: wp.vec3, cam_f: wp.vec3, tx: float, ty: float,
                  aperture: float, focus: float, width: int, height: int, spp: int, seed: int, clampv: float,
                  out_rgb: wp.array(dtype=wp.vec3), out_alb: wp.array(dtype=wp.vec3), out_n: wp.array(dtype=wp.vec3),
                  out_z: wp.array(dtype=float), out_a: wp.array(dtype=float), out_id: wp.array(dtype=float)):
    tid = wp.tid()
    px = tid % width
    py = tid // width
    acc = wp.vec3(0.0, 0.0, 0.0)
    alb = wp.vec3(0.0, 0.0, 0.0)
    nacc = wp.vec3(0.0, 0.0, 0.0)
    zacc = float(0.0)
    aacc = float(0.0)
    idv = float(-1.0)
    for s in range(spp):
        st = wp.rand_init(seed, tid * spp + s)
        sx = (float(px) + wp.randf(st)) / float(width) * 2.0 - 1.0
        sy = 1.0 - (float(py) + wp.randf(st)) / float(height) * 2.0
        rd = wp.normalize(cam_f + cam_r * (sx * tx) + cam_u * (sy * ty))
        ro = cam_pos
        if aperture > 0.0:
            fp = ro + rd * (focus / wp.dot(rd, cam_f))
            rr = aperture * wp.sqrt(wp.randf(st))
            ang = 2.0 * PI * wp.randf(st)
            ro = cam_pos + cam_r * (rr * wp.cos(ang)) + cam_u * (rr * wp.sin(ang))
            rd = wp.normalize(fp - ro)
        thr = wp.vec3(1.0, 1.0, 1.0)
        L = wp.vec3(0.0, 0.0, 0.0)
        prev_pdf = float(0.0)
        for b in range(MAXB):
            q = wp.mesh_query_ray(mesh, ro, rd, 1.0e6)
            tmesh = float(1.0e9)
            if q.result:
                tmesh = q.t
            # lights seen by BSDF-sampled rays (never by the camera: studio lights are not in frame)
            if b > 0:
                for li in range(nl_):
                    tl = _light_hit(lc, li, ro, rd)
                    if tl > 0.0 and tl < tmesh:
                        hu = lc[li * 4 + 1]
                        hv = lc[li * 4 + 2]
                        area = 4.0 * wp.length(wp.cross(hu, hv))
                        nrm = wp.normalize(wp.cross(hu, hv))
                        pick = wp.where(every == 1 and b == 1, 1.0, 1.0 / float(nl_))
                        pl = pick * tl * tl / (area * wp.abs(wp.dot(rd, nrm)))
                        w = prev_pdf / (prev_pdf + pl)
                        L += wp.cw_mul(thr, lc[li * 4 + 3]) * w
            if not q.result:
                if b > 0:  # the sky lights the scene but is not in frame: the ground colour is composited later
                    L += wp.cw_mul(thr, amb)
                break
            f = q.face
            i0 = Fi[f * 3 + 0]
            i1 = Fi[f * 3 + 1]
            i2 = Fi[f * 3 + 2]
            p0 = P[i0]
            p1 = P[i1]
            p2 = P[i2]
            ng = wp.normalize(wp.cross(p1 - p0, p2 - p0))
            u = q.u
            v_ = q.v
            hp = ro + rd * q.t
            ns = ng
            if tri_smooth[f] == 1:
                ns = wp.normalize(N[i0] * (1.0 - u - v_) + N[i1] * u + N[i2] * v_)
            if wp.dot(ng, rd) > 0.0:  # back face: both normals flip together
                ng = -ng
                ns = -ns
            mi = tri_mat[f]
            col, rough, nb = _surface(mats, mi, hp, ns)
            if int(mats[mi, 8]) == 4 and b < 2:
                t0 = T[i0]
                t1 = T[i1]
                t2 = T[i2]
                nb = _hide_n(H, hsize, ns, t0 * (1.0 - u - v_) + t1 * u + t2 * v_, p1 - p0, p2 - p0, t1 - t0, t2 - t0)
                back = wp.dot(nb, -rd)
                if back < 0.05:  # a grain facet cannot face away from the eye: tip it back into view
                    nb = wp.normalize(nb - rd * (0.05 - back))
            if wp.dot(nb, ng) < 0.0:
                nb = ns
            if b == 0:
                alb += col
                nacc += nb
                zacc += q.t
                aacc += 1.0
                if s == 0:
                    idv = float(tri_obj[f])
            wo = -rd
            kd, f0 = _lobes(mats, mi, col)
            a = wp.max(rough * rough, 0.002)
            coat = mats[mi, 5]
            ac = wp.max(mats[mi, 6] * mats[mi, 6], 0.002)
            pd, ps, pc = _probs(kd, f0, coat)
            org = hp + ng * 1.0e-5 + ng * (2.0e-5 * q.t)
            # --- next-event estimation: one rect light (every = 1: each light once at the first hit, for rigs of many lights)
            n_nee = wp.where(nl_ > 0, 1, 0)
            pick2 = 1.0 / float(wp.max(nl_, 1))
            if every == 1 and b == 0:
                n_nee = nl_
                pick2 = 1.0
            for k in range(n_nee):
                li = k
                if n_nee == 1:
                    li = wp.min(int(wp.randf(st) * float(nl_)), nl_ - 1)
                lcen = lc[li * 4 + 0]
                hu = lc[li * 4 + 1]
                hv = lc[li * 4 + 2]
                lp = lcen + hu * (2.0 * wp.randf(st) - 1.0) + hv * (2.0 * wp.randf(st) - 1.0)
                dl = lp - org
                dist = wp.length(dl)
                wi = dl / dist
                lnrm = wp.normalize(wp.cross(hu, hv))
                cl = -wp.dot(wi, lnrm)
                if cl > 0.0 and wp.dot(wi, ng) > 0.0:
                    area = 4.0 * wp.length(wp.cross(hu, hv))
                    pl = pick2 * dist * dist / (area * cl)
                    fe, pb = _eval_all(nb, wo, wi, kd, f0, a, coat, ac)
                    if pb > 0.0:
                        sh = wp.mesh_query_ray(mesh, org, wi, dist - 2.0e-4)
                        if not sh.result:
                            w = pl / (pl + pb)
                            L += wp.cw_mul(thr, wp.cw_mul(fe, lc[li * 4 + 3])) * (w / pl)
            # --- continue the path: pick a lobe
            r = wp.randf(st)
            wi2 = wp.vec3(0.0, 0.0, 1.0)
            if r < pd:
                wi2 = _sample_cos(nb, wp.randf(st), wp.randf(st))
            elif r < pd + ps:
                wi2 = _sample_ggx(nb, wo, a, wp.randf(st), wp.randf(st))
            else:
                wi2 = _sample_ggx(nb, wo, ac, wp.randf(st), wp.randf(st))
            if wp.dot(wi2, ng) <= 0.0:
                break
            fe2, pb2 = _eval_all(nb, wo, wi2, kd, f0, a, coat, ac)
            if pb2 <= 1.0e-9:
                break
            thr = wp.cw_mul(thr, fe2 / pb2)
            prev_pdf = pb2
            if b >= 3:  # Russian roulette
                pr = wp.clamp(wp.max(thr[0], wp.max(thr[1], thr[2])), 0.05, 0.95)
                if wp.randf(st) > pr:
                    break
                thr = thr / pr
            ro = org
            rd = wi2
        lm = wp.max(L[0], wp.max(L[1], L[2]))
        if lm > clampv:
            L = L * (clampv / lm)
        acc += L
    inv = 1.0 / float(spp)
    out_rgb[tid] = acc * inv
    out_alb[tid] = alb * inv
    out_n[tid] = nacc * inv
    out_z[tid] = zacc * inv
    out_a[tid] = aacc * inv
    out_id[tid] = idv


class Tracer:
    def __init__(self, sc, device=None):
        self.dev = device or ("cuda:0" if wp.get_cuda_device_count() else "cpu")
        self.P = wp.array(sc["P"], dtype=wp.vec3, device=self.dev)
        self.N = wp.array(sc["N"], dtype=wp.vec3, device=self.dev)
        self.T = wp.array(sc.get("T", sc["P"]), dtype=wp.vec3, device=self.dev)
        self.H = wp.array(height() if (sc["mats"][:, 8] == 4).any() else np.zeros((1, 1), np.float32), dtype=float, device=self.dev)
        self.F = wp.array(sc["F"].reshape(-1), dtype=wp.int32, device=self.dev)
        self.tm = wp.array(sc["mat_id"], dtype=wp.int32, device=self.dev)
        self.ts = wp.array(sc["smooth"], dtype=wp.int32, device=self.dev)
        self.to = wp.array(sc["obj"], dtype=wp.int32, device=self.dev)
        self.mats = wp.array(sc["mats"], dtype=float, device=self.dev)
        self.mesh = wp.Mesh(points=self.P, indices=self.F, support_winding_number=False)

    def render(self, cam, lights, size, spp=64, seed=1, ambient=(0, 0, 0), clamp=12.0, chunk_spp=16, aperture=0.0, focus=1.0, every=False,
               on_progress=None):
        W, H = size
        lc = []
        for Lg in lights:
            lc += [wp.vec3(*Lg["center"]), wp.vec3(*Lg["hu"]), wp.vec3(*Lg["hv"]), wp.vec3(*Lg["rgb"])]
        lcw = wp.array(lc or [wp.vec3(0, 0, 0)], dtype=wp.vec3, device=self.dev)
        n = W * H
        outs = [wp.zeros(n, dtype=wp.vec3, device=self.dev) for _ in range(3)] + [wp.zeros(n, dtype=float, device=self.dev) for _ in range(3)]
        rgb = np.zeros((n, 3), np.float64)
        alb = np.zeros((n, 3)); nrm = np.zeros((n, 3)); z = np.zeros(n); al = np.zeros(n); ids = None
        done, k = 0, 0
        while done < spp:
            c = min(chunk_spp, spp - done)
            wp.launch(render_kernel, dim=n, inputs=[self.mesh.id, self.P, self.N, self.T, self.H, TILE, self.F, self.tm, self.ts, self.to, self.mats, lcw,
                                                    len(lights), int(every), wp.vec3(*ambient), wp.vec3(*cam["pos"]), wp.vec3(*cam["right"]),
                                                    wp.vec3(*cam["up"]), wp.vec3(*cam["fwd"]), float(cam["tx"]), float(cam["ty"]),
                                                    float(aperture), float(focus), W, H, c, seed + 7919 * k, float(clamp)],
                      outputs=outs, device=self.dev)
            wp.synchronize()
            r = [o.numpy() for o in outs]
            w = c / spp
            if ids is None:
                ids = r[5]  # object id of the first sample's primary hit
            rgb += r[0] * w; alb += r[1] * w; nrm += r[2] * w; z += r[3] * w; al += r[4] * w
            done += c
            k += 1
            if on_progress:
                on_progress(done / spp)
        return {"rgb": rgb.reshape(H, W, 3), "albedo": alb.reshape(H, W, 3), "normal": nrm.reshape(H, W, 3),
                "depth": z.reshape(H, W), "alpha": al.reshape(H, W), "id": ids.reshape(H, W)}
