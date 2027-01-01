"""Multi-threaded CPU versions of sim_xpbd's constraint kernels (numba). Warp's CPU backend runs a kernel on one thread.

Replaces, with the same float32 arithmetic in the same order, so the results are the same bits:
  * `k_dist_gs` over all colours, then fabric_calib's `k_bend_q` over all colours  -> `Native.constraints`
  * `HashGrid.build` + `k_self` + `k_apply`                                       -> `Native.self_collide`

Scheduling. A launch per colour would mean ~40 fork/joins per sweep. Gauss-Seidel only needs each constraint to run after
the earlier-coloured ones it shares a particle with, so the particles are cut into compact blocks, and every constraint
whose predecessors all lie in one block goes into that block's task (colour order kept inside). What straddles blocks goes
to a later phase, by the same rule. That leaves a handful of phases, works on a cache-sized set of particles at a time, and
does not depend on the thread count. Within one colour of one task the order is free and follows the particle index.

numba is optional: `make` returns None without it (or off the CPU), and Cloth.step then uses the Warp kernels.
Environment: PHLASMA_THREADS = number of threads (default: the cores this process may use); PHLASMA_NATIVE=0 = Warp only.
The layout (constraints, rest lengths, seam partners, pieces) is read once, at the first step; x and w are read live.
"""
import os

import numpy as np

try:
    import numba as nb
    from llvmlite import ir
    from numba import njit, prange, types
    from numba.extending import intrinsic
except Exception:  # optional dependency
    nb = None

BLOCK = 3500  # particles per block, about
SMALL = 6000  # constraints in a phase below which one thread does it all
f32 = np.float32


def default_threads():
    """PHLASMA_THREADS, else the number of cores this process may run on."""
    v = os.environ.get("PHLASMA_THREADS", "").strip()
    if v:
        return max(1, int(v))
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def available(device=None):
    """True when the native kernels can run for this Warp device."""
    return (nb is not None and os.environ.get("PHLASMA_NATIVE", "1") != "0"
            and (device is None or getattr(device, "is_cpu", str(device) == "cpu")))


def make(cloth, threads=None):
    """Native kernels for a sim_xpbd.Cloth, or None (numba missing, PHLASMA_NATIVE=0, or not on the CPU)."""
    return Native(cloth, threads) if available(cloth.dev) else None


def start_threads(threads):
    """Use this many numba threads from here on. Starts the pool, if nothing has yet, with sleeping instead of spinning
    waits: GNU OpenMP's default busy-wait costs up to 16 ms per parallel region as soon as another process wants a core
    (measured with a second drape running; 25 us with OMP_WAIT_POLICY=passive)."""
    had = os.environ.get("OMP_WAIT_POLICY")
    if had is None and "GOMP_SPINCOUNT" not in os.environ:
        os.environ["OMP_WAIT_POLICY"] = "passive"  # read when libgomp loads, i.e. inside the next call
    try:
        nb.set_num_threads(threads)
    finally:
        if had is None:
            os.environ.pop("OMP_WAIT_POLICY", None)


def _blocks(X, weight, count, leaves=32):
    """Recursive coordinate bisection into `count` compact blocks of about equal weight. Returns the block of each particle
    and the particles in order of the bisection carried on inside the blocks (neighbours in space sit close in memory)."""
    leaf = np.zeros(len(X), np.int64)

    def rec(idx, count, first):
        if count == 1 or len(idx) < 2:
            leaf[idx] = first
            return
        o = idx[np.argsort(X[idx, np.ptp(X[idx], axis=0).argmax()], kind="stable")]
        cw = np.cumsum(weight[o])
        left = count // leaves // 2 * leaves or count // 2  # whole blocks first, then the leaves of one block
        s = int(np.searchsorted(cw, cw[-1] * left / count))
        rec(o[:s], left, first)
        rec(o[s:], count - left, first + left)
    rec(np.arange(len(X)), count * leaves, 0)
    return (leaf // leaves).astype(np.int32), np.argsort(leaf, kind="stable")


if nb is not None:
    @intrinsic
    def _fetch_add(typingctx, arr, inc):
        """Atomic `old = arr[0]; arr[0] += inc` on an int64 array."""
        def codegen(context, builder, sig, args):
            a = context.make_array(sig.args[0])(context, builder, args[0])
            return builder.atomic_rmw("add", a.data, args[1], "monotonic")
        return types.int64(arr, types.int64), codegen

    @njit(cache=True)
    def _schedule(P, block):
        """Phase and owner of each constraint; P (m,4) particles in Gauss-Seidel order, -1 = unused."""
        last, own = np.zeros(len(block), np.int32), block.copy()  # of the latest constraint on each particle
        phase, owner = np.empty(len(P), np.int32), np.empty(len(P), np.int32)
        for k in range(len(P)):
            m = -1
            for q in P[k]:
                if q >= 0:
                    m = max(m, last[q])
            o = -1
            clash = False
            for q in P[k]:
                if q >= 0 and last[q] == m:
                    if o >= 0 and own[q] != o:
                        clash = True
                        o = min(o, own[q])
                    elif o < 0:
                        o = own[q]
            if clash:  # predecessors in two tasks of phase m: wait for both
                m += 1
            for q in P[k]:
                if q >= 0:
                    last[q], own[q] = m, o
            phase[k], owner[k] = m, o
        return phase, owner

    # ---- vector code. LLVM cannot prove that the constraints of a colour are independent, so the 8-wide distance step and
    # the 4-wide hinge step are spelled out. Plain IEEE float32 operations only (no fused multiply-add, no reciprocals).
    _V4, _V8, _I32 = ir.VectorType(ir.FloatType(), 4), ir.VectorType(ir.FloatType(), 8), ir.IntType(32)

    def _shuf(b, u, v, idx):
        return b.shuffle_vector(u, v, ir.Constant(ir.VectorType(_I32, len(idx)), idx))

    def _splat(b, s, vt):
        v = b.insert_element(ir.Constant(vt, ir.Undefined), s, _I32(0))
        return _shuf(b, v, v, [0] * vt.count)

    def _vptr(b, data, index, vt):
        """Pointer to the vector starting at element `index` of a float array."""
        return b.bitcast(b.gep(data, [index]), vt.as_pointer())

    def _transpose(b, r):
        """Four <8 x float> rows, each two 4-vectors: 4x4 transpose in both halves (its own inverse)."""
        t = [_shuf(b, r[0], r[1], [0, 8, 1, 9, 4, 12, 5, 13]), _shuf(b, r[2], r[3], [0, 8, 1, 9, 4, 12, 5, 13]),
             _shuf(b, r[0], r[1], [2, 10, 3, 11, 6, 14, 7, 15]), _shuf(b, r[2], r[3], [2, 10, 3, 11, 6, 14, 7, 15])]
        lo, hi = [0, 1, 8, 9, 4, 5, 12, 13], [2, 3, 10, 11, 6, 7, 14, 15]
        return [_shuf(b, t[0], t[1], lo), _shuf(b, t[0], t[1], hi), _shuf(b, t[2], t[3], lo), _shuf(b, t[2], t[3], hi)]

    def _make_dist8(kind):
        @intrinsic
        def dist8(typingctx, p, C, rest, sc, lam, k, a_s, a_b, a_m, a_c, seam_scale):
            def codegen(context, b, sig, args):
                P, C_, R, S, Lm = (context.make_array(sig.args[q])(context, b, args[q]).data for q in range(5))
                i64 = ir.IntType(64)
                k = args[5]
                a_s, a_b, a_m, a_c, seam = (_splat(b, v, _V8) for v in args[6:])
                zero, eps = ir.Constant(_V8, [0.0] * 8), _splat(b, ir.Constant(ir.FloatType(), float(f32(1e-9))), _V8)

                def col(data):
                    return b.load(_vptr(b, data, k, _V8), align=4)
                ptr, pos = [], []
                for side in (0, 1):
                    pp = []
                    for q in range(8):
                        at = b.add(b.shl(k, i64(1)), i64(2 * q + side))
                        idx = b.sext(b.load(b.gep(C_, [at])), i64)
                        pp.append(_vptr(b, P, b.shl(idx, i64(2)), _V4))
                    v = [b.load(q, align=4) for q in pp]
                    ptr.append(pp)
                    pos.append(_transpose(b, [_shuf(b, v[q], v[q + 4], list(range(8))) for q in range(4)]))
                xi, xj = pos
                ws = b.fadd(xi[3], xj[3])
                d = [b.fsub(xi[a], xj[a]) for a in range(3)]
                sq = b.fadd(b.fadd(b.fmul(d[0], d[0]), b.fmul(d[1], d[1])), b.fmul(d[2], d[2]))
                L = b.call(b.module.declare_intrinsic("llvm.sqrt.v8f32", (), ir.FunctionType(_V8, [_V8])), [sq])
                live = b.and_(b.fcmp_unordered("!=", ws, zero), b.fcmp_unordered(">=", L, eps))
                r = col(R)
                alpha = a_s
                if kind == 1:
                    alpha = b.fmul(a_b, col(S))
                elif kind == 2:
                    alpha, r = a_m, b.fmul(r, seam)
                elif kind == 3:
                    alpha = a_m
                c = b.fsub(L, r)
                if kind == 0:
                    alpha = b.select(b.fcmp_ordered("<", c, zero), b.fmul(a_c, col(S)), a_s)
                lm = col(Lm)
                dl = b.fdiv(b.fsub(b.fsub(zero, c), b.fmul(alpha, lm)), b.fadd(ws, alpha))
                b.store(b.select(live, b.fadd(lm, dl), lm), _vptr(b, Lm, k, _V8), align=4)
                n = [b.fdiv(v, L) for v in d]
                for pp, v, op in ((ptr[0], xi, b.fadd), (ptr[1], xj, b.fsub)):
                    f = b.fmul(dl, v[3])
                    row = _transpose(b, [b.select(live, op(v[a], b.fmul(n[a], f)), v[a]) for a in range(3)] + [v[3]])
                    for q in range(8):
                        b.store(_shuf(b, row[q % 4], row[q % 4], [q // 4 * 4 + a for a in range(4)]), pp[q], align=4)
                return context.get_dummy_value()
            fl = types.float32
            return types.void(p, C, rest, sc, lam, types.int64, fl, fl, fl, fl, fl), codegen
        return dist8

    _dist8_0, _dist8_1, _dist8_2, _dist8_3 = (_make_dist8(q) for q in range(4))

    @intrinsic
    def _bend4(typingctx, p, H, c, wc, den, alpha, lam, k):
        """k_bend_q for hinge k: the three coordinates side by side; the 4th lane of p (inverse mass) is kept."""
        def codegen(context, b, sig, args):
            P, H_, C_, WC, D, A, Lm = (context.make_array(sig.args[q])(context, b, args[q]).data for q in range(7))
            i64, k = ir.IntType(64), args[7]
            k4 = b.shl(k, i64(2))
            xyz = ir.Constant(ir.VectorType(ir.IntType(1), 4), [1, 1, 1, 0])
            ptr = [_vptr(b, P, b.shl(b.sext(b.load(b.gep(H_, [b.add(k4, i64(q))])), i64), i64(2)), _V4) for q in range(4)]
            x = [b.load(q, align=4) for q in ptr]
            cc = b.load(_vptr(b, C_, k4, _V4), align=4)
            wc = b.load(_vptr(b, WC, k4, _V4), align=4)
            K = None
            for q in range(4):
                t = b.fmul(_shuf(b, cc, cc, [q] * 4), x[q])
                K = t if K is None else b.fadd(K, t)
            lp = _vptr(b, Lm, k4, _V4)
            lm = b.load(lp, align=4)
            al, dn = _splat(b, b.load(b.gep(A, [k])), _V4), _splat(b, b.load(b.gep(D, [k])), _V4)
            dl = b.fdiv(b.fsub(b.fsub(ir.Constant(_V4, [0.0] * 4), K), b.fmul(al, lm)), dn)
            b.store(b.select(xyz, b.fadd(lm, dl), lm), lp, align=4)
            for q in range(4):
                b.store(b.select(xyz, b.fadd(x[q], b.fmul(dl, _shuf(b, wc, wc, [q] * 4))), x[q]), ptr[q], align=4)
            return context.get_dummy_value()
        return types.void(p, H, c, wc, den, alpha, lam, types.int64), codegen

    @njit(cache=True, error_model="numpy")
    def _dist1(s, e, kind, p, C, rest, sc, lam, a_s, a_b, a_m, a_c, seam_scale):
        """k_dist_gs for constraints s..e of one kind, one at a time (the tail of a run)."""
        zero, eps = f32(0.0), f32(1e-9)
        for k in range(s, e):
            i, j = C[k, 0], C[k, 1]
            wi, wj = p[i, 3], p[j, 3]
            ws = wi + wj
            if ws == zero:
                continue
            d0, d1, d2 = p[i, 0] - p[j, 0], p[i, 1] - p[j, 1], p[i, 2] - p[j, 2]
            L = np.sqrt(d0 * d0 + d1 * d1 + d2 * d2)
            if L < eps:
                continue
            r = rest[k]
            alpha = a_s
            if kind == 1:
                alpha = a_b * sc[k]
            elif kind == 2:
                alpha = a_m
                r = r * seam_scale
            elif kind == 3:
                alpha = a_m
            c = L - r
            if kind == 0 and c < zero:
                alpha = a_c * sc[k]
            dl = ((zero - c) - alpha * lam[k]) / (ws + alpha)
            lam[k] += dl
            n0, n1, n2 = d0 / L, d1 / L, d2 / L
            f = dl * wi
            p[i, 0] += n0 * f
            p[i, 1] += n1 * f
            p[i, 2] += n2 * f
            f = dl * wj
            p[j, 0] -= n0 * f
            p[j, 1] -= n1 * f
            p[j, 2] -= n2 * f

    @njit(cache=True)
    def _task(t, tseg, seg, p, C, rest, sc, lam, a_s, a_b, a_m, a_c, seam, H, c, wc, den, alpha, lamb):
        for q in range(tseg[t], tseg[t + 1]):
            kind, s, e = seg[q, 0], seg[q, 1], seg[q, 2]
            if kind == 4:
                for k in range(s, e):
                    if not den[k] <= f32(0.0):
                        _bend4(p, H, c, wc, den, alpha, lamb, k)
                continue
            v = s + (e - s) // 8 * 8
            if kind == 0:
                for k in range(s, v, 8):
                    _dist8_0(p, C, rest, sc, lam, k, a_s, a_b, a_m, a_c, seam)
            elif kind == 1:
                for k in range(s, v, 8):
                    _dist8_1(p, C, rest, sc, lam, k, a_s, a_b, a_m, a_c, seam)
            elif kind == 2:
                for k in range(s, v, 8):
                    _dist8_2(p, C, rest, sc, lam, k, a_s, a_b, a_m, a_c, seam)
            else:
                for k in range(s, v, 8):
                    _dist8_3(p, C, rest, sc, lam, k, a_s, a_b, a_m, a_c, seam)
            _dist1(v, e, kind, p, C, rest, sc, lam, a_s, a_b, a_m, a_c, seam)

    @njit(cache=True)
    def _begin(w, order, p, H, c, wc, den, alpha):
        """Inverse masses into the packed particles; the parts of the hinge step that are constant over a time step."""
        for q in range(len(order)):
            p[q, 3] = w[order[q]]
        for k in range(len(H)):
            s = f32(0.0)
            for a in range(4):
                wc[k, a] = p[H[k, a], 3] * c[k, a]
                s = wc[k, a] * c[k, a] if a == 0 else s + wc[k, a] * c[k, a]
            den[k] = s + alpha[k]

    @njit(cache=True)
    def _pack(s, e, x, order, p):
        for q in range(s, e):
            i = order[q]
            p[q, 0], p[q, 1], p[q, 2] = x[i, 0], x[i, 1], x[i, 2]

    @njit(cache=True)
    def _unpack(s, e, x, order, p):
        for q in range(s, e):
            i = order[q]
            x[i, 0], x[i, 1], x[i, 2] = p[q, 0], p[q, 1], p[q, 2]

    @njit(cache=True, parallel=True)
    def _sweep(T, todo, phase, small, x, order, own, tseg, seg, p, *a):
        nb0 = len(own)  # tasks 0..nb0 (phase 0) touch only their own block, so they load it too
        for h in range(len(phase) - 1):
            end = phase[h + 1]
            if small[h]:  # not worth waking the other threads
                for t in range(phase[h], end):
                    if h == 0:
                        _pack(own[t, 0], own[t, 1], x, order, p)
                    _task(t, tseg, seg, p, *a)
                continue
            todo[0] = phase[h]
            for _ in prange(T):
                while True:  # largest task first, next free thread takes it
                    t = _fetch_add(todo, 1)
                    if t >= end:
                        break
                    if t < nb0:
                        _pack(own[t, 0], own[t, 1], x, order, p)
                    _task(t, tseg, seg, p, *a)
        _unpack(0, len(order), x, order, p)

    @njit(cache=True, error_model="numpy")
    def _near(s, e, xs, ids, start, uv, piece, root, w, r, inv, dx):
        """k_self for the sorted particles s..e: same neighbours, visited in the same order. dx (n,4): sum and count."""
        zero, one, half, eps = f32(0.0), f32(1.0), f32(0.5), f32(1e-9)
        far2, uvmin = r * r * f32(1.001), f32(2.5) * r
        for a in range(s, e):
            i = ids[a]
            p0, p1, p2 = xs[a, 0], xs[a, 1], xs[a, 2]
            lo0, hi0 = int(np.floor((p0 - r) * inv)), int(np.floor((p0 + r) * inv))
            lo1, hi1 = int(np.floor((p1 - r) * inv)), int(np.floor((p1 + r) * inv))
            lo2, hi2 = int(np.floor((p2 - r) * inv)), int(np.floor((p2 + r) * inv))
            s0 = s1 = s2 = cnt = zero
            for cz in range(lo2, hi2 + 1):
                for cy in range(lo1, hi1 + 1):
                    row = ((cz & 63) << 12) | ((cy & 63) << 6)
                    cx = lo0
                    while cx <= hi0:  # cells that are neighbours in x are one run, unless the grid wraps
                        run = min(hi0 - cx, 63 - (cx & 63))
                        c0 = row | (cx & 63)
                        cx += run + 1
                        for b in range(start[c0], start[c0 + run + 1]):
                            d0, d1, d2 = p0 - xs[b, 0], p1 - xs[b, 1], p2 - xs[b, 2]
                            sq = d0 * d0 + d1 * d1 + d2 * d2
                            if not sq < far2 or b == a:
                                continue
                            j = ids[b]
                            if root[j] == root[i]:
                                continue
                            if piece[j] == piece[i]:
                                u, v = uv[i, 0] - uv[j, 0], uv[i, 1] - uv[j, 1]
                                if np.sqrt(u * u + v * v) < uvmin:
                                    continue
                            L = np.sqrt(sq)
                            if L < r and L > eps:
                                ws = w[i] + w[j]
                                if ws > zero:
                                    f = (r - L) * w[i] / ws
                                    s0 += d0 / L * f * half
                                    s1 += d1 / L * f * half
                                    s2 += d2 / L * f * half
                                    cnt += one
            dx[i, 0], dx[i, 1], dx[i, 2], dx[i, 3] = s0, s1, s2, cnt

    @njit(cache=True, parallel=True)
    def _self(T, todo, x, w, uv, piece, root, r, cell, start, ids, xs, dx):
        """HashGrid.build (64^3 cells of size r) + k_self + k_apply."""
        n = len(x)
        inv = f32(1.0) / r
        start[:] = 0
        for i in range(n):
            a, b, c = np.floor(x[i, 0] * inv), np.floor(x[i, 1] * inv), np.floor(x[i, 2] * inv)
            cell[i] = ((int(c) & 63) << 12) | ((int(b) & 63) << 6) | (int(a) & 63)
            start[cell[i] + 2] += 1
        for c in range(2, len(start)):
            start[c] += start[c - 1]
        for i in range(n):  # start[c + 1] runs from the beginning to the end of cell c
            q = start[cell[i] + 1]
            start[cell[i] + 1] += 1
            ids[q] = i
            xs[q, 0], xs[q, 1], xs[q, 2] = x[i, 0], x[i, 1], x[i, 2]
        todo[0] = 0
        for _ in prange(T):
            while True:
                s = _fetch_add(todo, 512)
                if s >= n:
                    break
                _near(s, min(s + 512, n), xs, ids, start, uv, piece, root, w, r, inv, dx)
        for i in range(n):
            if dx[i, 3] > f32(0.0):
                f = f32(1.0) / dx[i, 3]
                x[i, 0] += dx[i, 0] * f
                x[i, 1] += dx[i, 1] * f
                x[i, 2] += dx[i, 2] * f


class Native:
    """Use per time step: begin_step(...), then constraints() each iteration and self_collide(r) when it is due."""

    def __init__(self, cloth, threads=None):
        self.cl = cloth
        self.threads = min(threads or default_threads(), nb.config.NUMBA_NUM_THREADS)
        self._todo = np.zeros(16, np.int64)
        self._grid = None
        self._plan()

    def _plan(self):
        cl = self.cl
        self.qbend = qb = cl.qbend
        C = cl.Cc.numpy()
        H = qb.H.numpy() if qb is not None else np.zeros((0, 4), np.int32)
        m = len(C)
        P = np.full((m + len(H), 4), -1, np.int32)
        P[:m, :2], P[m:] = C, H
        kind = np.r_[cl.Ck.numpy(), np.full(len(H), 4, np.int32)]
        colour = np.empty(len(P), np.int64)
        for q, (s, c) in enumerate(cl.colour_ranges):
            colour[s:s + c] = q
        for q, (s, c) in enumerate(qb.ranges if qb is not None else ()):
            colour[m + s:m + s + c] = len(cl.colour_ranges) + q
        deg = np.bincount(P[P >= 0], minlength=cl.n)
        block, self.order = _blocks(cl.x.numpy(), deg, max(1, round(cl.n / BLOCK)))
        ph, ow = _schedule(P, block)
        new = np.empty(cl.n + 1, np.int32)  # particle -> packed position; the last entry serves the unused -1
        new[self.order], new[-1] = np.arange(cl.n), cl.n
        P = new[P]
        # tasks: by phase, the largest first; phase 0 has one per block, even if empty
        nown = int(block.max()) + 1
        key = ph.astype(np.int64) * nown + ow
        uk, task, size = np.unique(np.r_[key, np.arange(nown)], return_inverse=True, return_counts=True)
        o = np.lexsort((-size, uk // nown))
        rank = np.empty(len(o), np.int64)
        rank[o] = np.arange(len(o))
        task = rank[task.reshape(-1)[:len(key)]]
        phase = np.r_[0, np.cumsum(np.bincount(uk // nown))].astype(np.int64)
        small = (np.bincount(ph) < SMALL) | (np.diff(phase) == 1)
        cut = np.searchsorted(block[self.order], np.arange(nown + 1))
        own = np.c_[cut[:-1], cut[1:]][uk[o[:nown]]].astype(np.int64)  # packed particles of each phase 0 task
        # constraints: by task, colour, kind, then particle; a run shares the first three
        o = np.lexsort((P.min(axis=1), kind, colour, task))
        cut = np.nonzero(np.any(np.diff(np.c_[task, colour, kind][o], axis=0) != 0, axis=1))[0] + 1
        s, e = np.r_[0, cut], np.r_[cut, len(o)]
        isb = kind[o] == 4
        at = np.where(isb, np.cumsum(isb), np.cumsum(~isb)) - 1  # position in its own (distance or hinge) arrays
        seg = np.c_[kind[o][s], at[s], at[e - 1] + 1].astype(np.int64)
        tseg = np.r_[0, np.cumsum(np.bincount(task[o][s], minlength=len(uk)))].astype(np.int64)
        od, self._ob = o[~isb], o[isb] - m
        h = len(H)
        self._p = np.zeros((cl.n, 4), f32)  # packed particles: x, y, z, inverse mass
        self._lam, self._lamb = np.zeros(m, f32), np.zeros((h, 4), f32)
        self._where = (phase, small), (own, tseg, seg, self._p)
        self._dist = np.ascontiguousarray(P[od, :2]), cl.Cr.numpy()[od], cl.Cs.numpy()[od], self._lam
        c = qb.c.numpy()[self._ob] if h else np.zeros((0, 4), f32)
        self._hinge = (np.ascontiguousarray(P[m:][self._ob]), c, np.zeros((h, 4), f32), np.zeros(h, f32),
                       np.zeros(h, f32))  # particles, weights, inverse mass * weight, denominator, compliance

    def begin_step(self, a_s, a_b, a_m, a_c, seam_scale):
        """Once per time step, after cloth.qbend.reset(dt): zero the multipliers, take this step's masses, compliances."""
        cl = self.cl
        if cl.qbend is not self.qbend:
            self._plan()
        start_threads(self.threads)
        self._x, self._w = cl.x.numpy(), cl.w.numpy()  # views; Cloth.pin replaces w
        self._lam[:] = 0.0
        self._lamb[:] = 0.0
        H, c, wc, den, alpha = self._hinge
        if len(H):
            alpha[:] = self.qbend.alpha.numpy()[self._ob]
        _begin(self._w, self.order, self._p, H, c, wc, den, alpha)
        self._args = (self.threads, self._todo, *self._where[0], self._x, self.order, *self._where[1], *self._dist,
                      f32(a_s), f32(a_b), f32(a_m), f32(a_c), f32(seam_scale), *self._hinge, self._lamb)

    def constraints(self):
        """One Gauss-Seidel sweep: every distance colour, then every bend colour."""
        _sweep(*self._args)

    def self_collide(self, r):
        """Push apart particles of different layers closer than r (after begin_step)."""
        cl, n = self.cl, self.cl.n
        if self._grid is None:
            self._grid = (cl.uv.numpy(), cl.piece.numpy(), cl.root.numpy()), (
                np.empty(n, np.int64), np.empty(64 ** 3 + 2, np.int32), np.empty(n, np.int32), np.empty((n, 3), f32),
                np.empty((n, 4), f32))
        _self(self.threads, self._todo, self._x, self._w, *self._grid[0], f32(r), *self._grid[1])
