"""Finite-element stress runs for airframe members: 3D linear elasticity on quadratic tetrahedra.

Open-source stack only: build123d/OpenCascade for the geometry, gmsh for the tetrahedral mesh, scikit-fem for the solve.
A member is an OpenCascade solid with its long axis along +X, clamped at x = 0 and loaded at the free end (x = L) or by
extra point/line loads. The run returns real numbers: peak von Mises stress, margin against the allowable, tip deflection.

How to read the numbers
  * Loads are ultimate loads: the limit load times the 1.5 ultimate factor, exactly the loads structures.py uses, so a
    FEA margin and a hand-calculation margin are comparable.
  * The clamp is a rigid plane, which produces a stress spike that is the clamp and not the member. The peak is read
    from elements at least half a section height away from the clamp and scaled back to the clamp section with the
    cantilever moment gradient L / (L - x0). The raw clamp-face peak is returned too (peak_at_clamp_mpa), not used.
  * Material data are the same public allowables as structures.py (yield, modulus); Poisson's ratio from the same
    data sheets. Linear elastic only: nothing here predicts buckling, fatigue, bolt bearing or delamination.
"""
import math
import os
import tempfile

import numpy as np

# E in MPa, nu, allow in MPa (yield with the usual knock-downs, see structures.py), density kg/m3
MATERIALS = {
    "aluminium_printed": {"e_mpa": 70000.0, "nu": 0.33, "allow_mpa": 230.0, "source": "AlSi10Mg stress-relieved, EOS/Protolabs data sheets: yield 230 MPa, E 70 GPa"},
    "carbon_ud_cap": {"e_mpa": 120000.0, "nu": 0.30, "allow_mpa": 600.0, "source": "carbon/epoxy UD, about half of coupon strength as design allowable, E 120 GPa"},
    "carbon_fabric_web": {"e_mpa": 50000.0, "nu": 0.30, "allow_mpa": 250.0, "source": "twill carbon/epoxy shear web, design allowable well under coupon strength, E 50 GPa"},
}


def _tet_mesh(solid, h_max, h_min=None):
    """mesh an OpenCascade solid with quadratic tetrahedra; returns a scikit-fem MeshTet2."""
    import gmsh
    from build123d import export_step
    import skfem
    d = tempfile.mkdtemp(prefix="fea_")
    step = os.path.join(d, "m.step")
    export_step(solid, step)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("m")
        gmsh.model.occ.importShapes(step)
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", h_max)
        gmsh.option.setNumber("Mesh.MeshSizeMin", h_min or h_max / 3.0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 12)
        gmsh.option.setNumber("Mesh.ElementOrder", 2)
        gmsh.option.setNumber("Mesh.HighOrderOptimize", 0)
        gmsh.option.setNumber("Mesh.Algorithm3D", 1)
        gmsh.model.mesh.generate(3)
        msh = os.path.join(d, "m.msh")
        gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
        gmsh.write(msh)
    finally:
        gmsh.finalize()
    mesh = skfem.Mesh.load(msh)
    if not isinstance(mesh, skfem.MeshTet2):
        mesh = skfem.MeshTet2(mesh.p, mesh.t) if mesh.t.shape[0] == 10 else mesh
    return mesh


def solve(solid, material, fixed_x=0.0, end_force=None, end_x=None, point_loads=(), end_moment=None, h_max=2.0, axis_len=None, section_h=None,
          moment_gradient=True, mesh=None, scale_fn=None, zones=None):
    """clamp the solid at x = fixed_x and load it. Units: mm, N, MPa.
      end_force   (Fx, Fy, Fz) in N spread uniformly over the facets lying in the plane x = end_x
      point_loads [(x, y, z, (Fx, Fy, Fz))] spread over the nodes within 1.5 mesh sizes of the point (a bolt or a mass mount)
      end_moment  bending moment My in N mm applied on the end plane as a linear traction (weighted by the local modulus, so
                  a composite section takes it the way a real one does)
      scale_fn    f(x, y, z) -> modulus multiplier on the base material, for sections that mix materials (spar caps and web)
      zones       f(x, y, z) -> array of labels; the peak von Mises of each label is reported in "zones"
    returns a dict of real numbers."""
    import skfem
    from skfem import Basis, ElementTetP2, ElementVector, asm, BilinearForm, LinearForm, FacetBasis, solve as sksolve, condense
    mat = MATERIALS[material] if isinstance(material, str) else material
    if mesh is None:
        mesh = _tet_mesh(solid, h_max)
    E, nu = mat["e_mpa"], mat["nu"]
    lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))
    el = ElementVector(ElementTetP2())
    basis = Basis(mesh, el, intorder=3)

    xc = mesh.p[:, mesh.t[:4]].mean(axis=1)          # element centres (corner nodes), (3, nel)
    s_el = np.ones(mesh.t.shape[1]) if scale_fn is None else np.asarray(scale_fn(xc[0], xc[1], xc[2]), float)
    nqp = basis.X.shape[1]
    S = np.repeat(s_el[:, None], nqp, axis=1)

    @BilinearForm
    def stiff(u, v, w):
        from skfem.helpers import sym_grad, trace, ddot
        eu, ev = sym_grad(u), sym_grad(v)
        return w["S"] * (lam * trace(eu) * trace(ev) + 2 * mu * ddot(eu, ev))
    K = asm(stiff, basis, S=S)
    f = np.zeros(K.shape[0])
    xs = mesh.p[0]
    tol = 1e-6 + 1e-4 * (xs.max() - xs.min())
    x_end = xs.max() if end_x is None else end_x
    if end_force is not None:
        fb = FacetBasis(mesh, el, facets=mesh.facets_satisfying(lambda x: np.abs(x[0] - x_end) < tol * 10), intorder=3)
        # area of the end plane from the scalar facet basis
        sb = FacetBasis(mesh, ElementTetP2(), facets=fb.find, intorder=3)
        area = float(asm(LinearForm(lambda v, w: v), sb).sum())
        t = np.asarray(end_force, float) / area

        @LinearForm
        def traction(v, w):
            return t[0] * v.value[0] + t[1] * v.value[1] + t[2] * v.value[2]
        f += asm(traction, fb)
    if end_moment is not None:
        fb2 = FacetBasis(mesh, el, facets=mesh.facets_satisfying(lambda x: np.abs(x[0] - x_end) < tol * 10), intorder=3)
        sb2 = FacetBasis(mesh, ElementTetP2(), facets=fb2.find, intorder=3)
        sf = (lambda x: np.ones_like(x[0])) if scale_fn is None else (lambda x: np.asarray(scale_fn(x[0], x[1], x[2]), float))
        a0 = float(asm(LinearForm(lambda v, w: sf(w.x) * v), sb2).sum())
        z0 = float(asm(LinearForm(lambda v, w: sf(w.x) * w.x[2] * v), sb2).sum()) / a0
        i0 = float(asm(LinearForm(lambda v, w: sf(w.x) * (w.x[2] - z0) ** 2 * v), sb2).sum())
        cm = end_moment / i0

        @LinearForm
        def mom(v, w):
            return cm * sf(w.x) * (w.x[2] - z0) * v.value[0]
        f += asm(mom, fb2)
    for (px, py, pz, F) in point_loads:
        vx = basis.doflocs[:, basis.nodal_dofs[0]]
        d = np.sqrt((vx[0] - px) ** 2 + (vx[1] - py) ** 2 + (vx[2] - pz) ** 2)
        near = np.where(d < 1.5 * h_max)[0]
        if not len(near):
            near = np.array([int(np.argmin(d))])
        for c in range(3):
            f[basis.nodal_dofs[c, near]] += F[c] / len(near)
    fixed = basis.get_dofs(lambda x: np.abs(x[0] - fixed_x) < tol * 10)
    x = sksolve(*condense(K, f, D=fixed))
    # stress at quadrature points
    ig = basis.interpolate(x)
    G = ig.grad                                      # (3, 3, nel, nqp)
    eps = 0.5 * (G + np.swapaxes(G, 0, 1))
    tr = eps[0, 0] + eps[1, 1] + eps[2, 2]
    sig = 2 * mu * eps
    for i in range(3):
        sig[i, i] += lam * tr
    sig = sig * s_el[None, None, :, None] if scale_fn is not None else sig
    vm = np.sqrt(0.5 * ((sig[0, 0] - sig[1, 1]) ** 2 + (sig[1, 1] - sig[2, 2]) ** 2 + (sig[2, 2] - sig[0, 0]) ** 2) + 3 * (sig[0, 1] ** 2 + sig[1, 2] ** 2 + sig[0, 2] ** 2))
    vm_el = vm.max(axis=1)
    xc_x = xc[0]
    L = (axis_len or (xs.max() - fixed_x))
    hsec = section_h or 0.0
    x0 = 0.5 * hsec
    away = (xc_x - fixed_x) >= x0
    peak_far = float(vm_el[away].max()) if away.any() else float(vm_el.max())
    corr = float(moment_gradient) if not isinstance(moment_gradient, bool) else ((L / max(L - x0, 1e-9)) if moment_gradient else 1.0)
    peak = peak_far * corr
    zone_peaks = {}
    if zones is not None:
        lab = np.asarray(zones(xc[0], xc[1], xc[2]))
        for name in sorted(set(lab.tolist())):
            sel = (lab == name) & away
            zone_peaks[str(name)] = round(float(vm_el[sel].max()) * corr, 1) if sel.any() else None
    disp = x[basis.nodal_dofs]
    vx = basis.doflocs[:, basis.nodal_dofs[0]]                      # vertex positions, in step with disp's columns
    atend = vx[0] > vx[0].max() - tol * 10
    tip = np.abs(disp[:, atend]).max(axis=1)
    return {"peak_vm_mpa": round(float(peak), 1), "peak_at_clamp_mpa": round(float(vm_el.max()), 1), "allow_mpa": mat["allow_mpa"],
            "margin": round(float(mat["allow_mpa"] / peak), 2) if peak > 0 else None,
            "tip_deflection_mm": [round(float(v), 2) for v in tip], "max_deflection_mm": round(float(np.linalg.norm(disp, axis=0).max()), 2),
            "mesh": {"tets": int(mesh.t.shape[1]), "nodes": int(mesh.p.shape[1]), "dofs": int(K.shape[0]), "size_mm": h_max, "order": 2},
            "zones_peak_vm_mpa": zone_peaks, "clamp_zone_mm": round(x0, 1), "moment_gradient_factor": round(corr, 3), "material": material if isinstance(material, str) else "custom"}


def hollow_ellipse_beam(length, a, b, wall):
    """hollow elliptical tube along +X, semi axes a (Y) and b (Z), wall in mm, as a build123d solid"""
    from build123d import Plane, Ellipse, extrude, Pos, Rot, Solid, BuildSketch, BuildPart, Mode, Axis, Location
    # profile in the YZ plane, extruded along +X
    with BuildPart() as bp:
        with BuildSketch(Plane.YZ):
            Ellipse(a, b)
            if min(a, b) > wall:
                Ellipse(a - wall, b - wall, mode=Mode.SUBTRACT)
        extrude(amount=length)
    return bp.part


def rect_tube_beam(length, w, h, wall):
    from build123d import Plane, Rectangle, extrude, BuildSketch, BuildPart, Mode
    with BuildPart() as bp:
        with BuildSketch(Plane.YZ):
            Rectangle(w, h)
            Rectangle(w - 2 * wall, h - 2 * wall, mode=Mode.SUBTRACT)
        extrude(amount=length)
    return bp.part
