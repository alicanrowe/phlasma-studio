"""Reproduces the comparison quoted in docs/ALGORITHMS.md: Roark/Pilkey shoulder-fillet fits against the Noda, Takase and Monda (1997) body force tables.
Usage: PYTHONPATH=. python tools/kt_noda_compare.py
Prints, for bending and torsion, how many grid geometries both sources cover and the range of (Noda / handbook - 1) in percent."""
from phlasma.cad import stress_concentration as S


def compare(table, handbook):
    out = []
    for i, eta in enumerate(S.NODA_ETA):
        for j, xi in enumerate(S.NODA_XI):
            D, d, r = 1.0, 1.0 - eta, xi / 2.0
            try:
                h = handbook(D, d, r)
            except ValueError:
                continue
            out.append(((table[i][j] / h - 1.0) * 100.0, eta, xi))
    return sorted(out)


if __name__ == "__main__":
    for name, table, hb in (("bending", S.NODA_KT, lambda D, d, r: S.kt_shoulder_bending_band(D, d, r)[1]),
                            ("torsion", S.NODA_KT_TORSION, S.kt_shoulder_torsion_handbook)):
        c = compare(table, hb)
        print(f"{name}: {len(c)} geometries, Noda / handbook - 1 from {c[0][0]:+.1f} % (2h/D {c[0][1]}, 2r/D {c[0][2]}) to {c[-1][0]:+.1f} % (2h/D {c[-1][1]}, 2r/D {c[-1][2]})")
