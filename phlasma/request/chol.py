"""A sparse Cholesky solve for the judge's stiffness matrices: multifrontal, on a nested dissection of the mesh. SuperLU works column by column and keeps both L and U of a matrix that is symmetric;
here the same elimination is done in dense blocks by LAPACK, so the same answer comes out in a third to a quarter of the time (timings in fem.py). Textbook method: Duff and Reid 1983 (multifrontal),
George 1973 (nested dissection: cut the part across, number the cut last). Nothing about the physics is in here; fem.py checks the residual of every solve whatever solved it.

    f = Chol(A, X)      A symmetric positive definite (3 unknowns a node, CSC or CSR), X (nodes, 3) where the nodes are
    f.solve(B)          B (3 nodes, k)
LinAlgError when A is not positive definite; the caller then falls back on the general solver."""
import numpy as np
from scipy.linalg.blas import dgemm, dsyrk, dtrsm
from scipy.linalg.lapack import dpotrf
from scipy.sparse import csr_matrix

LEAF = 40          # nodes below which a piece is not cut again. MY CHOICE from timings, 2027-01-01: 25 to 60 are alike


def _dissect(ip, ix, X):
    """[(nodes, number of steps back to the start of its subtree)] in elimination order: every piece before the cut that parts it from the other"""
    side, out = np.zeros(len(X), np.int8), []

    def touch(a, s):
        """which of a have a neighbour on side s"""
        n = ip[a + 1] - ip[a]
        e = np.concatenate([[0], np.cumsum(n)])
        hit = side[ix[np.repeat(ip[a] - e[:-1], n) + np.arange(e[-1])]] == s
        return np.add.reduceat(hit, e[:-1]) > 0          # every node is its own neighbour, so no slice is empty

    def go(a):
        if len(a) > LEAF:
            P, best = X[a], None
            long = np.ptp(P, axis=0)
            for ax in np.argsort(-long):
                if long[ax] < 0.15 * long.max():
                    continue
                o = np.argsort(P[:, ax], kind="stable")
                for f in (0.5, 0.42, 0.58):
                    k = int(len(a) * f)
                    L, R = a[o[:k]], a[o[k:]]
                    side[L], side[R] = 1, 2
                    s, t = touch(L, 2), touch(R, 1)
                    side[a] = 0
                    for l, r, c in ((L[~s], R, L[s]), (L, R[~t], R[t])):
                        w = len(c) * (1 + 1.5 * abs(len(l) - len(r)) / len(a))
                        if len(l) and len(r) and (best is None or w < best[0]):
                            best = (w, l, r, c)
            if best:
                n = len(out)
                go(best[1])
                go(best[2])
                if len(best[3]):
                    out.append((best[3], len(out) - n))
                return
        out.append((a, 0))
    go(np.arange(len(X)))
    return out


class Chol:
    def __init__(self, A, X):
        n = A.shape[0]
        A = A.tocsr()
        G = csr_matrix((np.ones(len(A.indices), bool), A.indices // 3, A.indptr[::3].copy()), shape=(n // 3, n // 3))          # the nodes' own graph, from all three rows of each: a support that holds one direction only ties nodes together in that row alone
        G.sum_duplicates()
        tree = _dissect(G.indptr, G.indices, np.asarray(X))
        p = np.concatenate([a for a, _ in tree])
        self.perm = (3 * p[:, None] + np.arange(3)).ravel()
        A = A[self.perm][:, self.perm].tocsr()          # symmetric: a row is a column
        A.sort_indices()
        ip, ix, ax = A.indptr, A.indices, A.data
        loc, self.fronts, stack, a = np.zeros(n, np.int64), [], [], 0
        for nodes, back in tree:
            b = a + 3 * len(nodes)
            kids = []          # the pieces of this subtree not yet joined
            while back and stack and stack[-1][0] >= len(self.fronts) - back:
                kids.append(stack.pop())
            s0, s1 = ip[a], ip[b]
            rows = ix[s0:s1]
            low = rows >= a
            own = np.repeat(np.arange(b - a), np.diff(ip[a:b + 1]))[low]
            rows, vals = rows[low], ax[s0:s1][low]
            rest = np.unique(np.concatenate([rows[rows >= b], *[k[1][k[1] >= b] for k in kids]]))
            idx, m = np.concatenate([np.arange(a, b), rest]), b - a
            loc[idx] = np.arange(len(idx))
            F = np.zeros((len(idx), len(idx)), order="F")
            F[loc[rows], own] = vals
            for _, at, U in kids:
                q = loc[at]
                F.T[np.ix_(q, q)] += U.T          # the order is kept, so the lower half lands on the lower half; turned over, so memory is read in the order it lies
            L, bad = dpotrf(F[:m, :m], lower=1, clean=1)
            if bad:
                raise np.linalg.LinAlgError("the matrix is not positive definite")
            if len(rest):
                below = dtrsm(1.0, L, F[m:, :m], side=1, lower=1, trans_a=1)
                stack.append((len(self.fronts), rest, dsyrk(-1.0, below, beta=1.0, c=F[m:, m:], lower=1)))
            else:
                below = None
            self.fronts.append((a, b, rest, L, below))
            a = b

    def solve(self, B):
        X = np.asfortranarray(B[self.perm], dtype=float)
        for a, b, rest, L, below in self.fronts:
            X[a:b] = y = dtrsm(1.0, L, X[a:b], lower=1)
            if below is not None:
                X[rest] -= dgemm(1.0, below, y)
        for a, b, rest, L, below in reversed(self.fronts):
            y = X[a:b] if below is None else X[a:b] - dgemm(1.0, below, X[rest], trans_a=1)
            X[a:b] = dtrsm(1.0, L, y, lower=1, trans_a=1)
        out = np.empty_like(X)
        out[self.perm] = X
        return out
