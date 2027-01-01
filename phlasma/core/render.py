"""Shared studio renderer (Blender as a Python module, Cycles). Headless, no GUI, GPU when present.

render_views(items, out_dir, views=("front","back","side","34"), ...) where items are dicts:
  {"name", "V": (n,3) m, "F": (m,3), "mat": "leather"|"denim"|"mannequin"|"clay"|"metal", "color": (r,g,b) linear,
   "smooth": True, "thick": 0.0013 (solidify, m)}
or trimesh objects (rendered as clay). Z up, the subject faces +Y. Output: PNGs composited on white + run metadata.

style="dark_product": black goods on a black ground. Black world, the light rig of phlasma.render.rig (soft key, rim strips,
top strip, graded card), quiet mannequin, AgX. mat="steerhide": oiled black steer; its pebble grain follows the item's "uv"
(pattern METRES, per vertex (n,2) or per face corner (m,3,2)) when present, else object space.
"""
import math
import os
import time

import numpy as np

VIEWS = {"front": 0.0, "34": 35.0, "side": 90.0, "back": 180.0}


def _bpy():
    import bpy  # noqa: imported lazily so modules that never render don't pay for it
    return bpy


def _mat(bpy, kind, color):
    m = bpy.data.materials.new(kind)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    if kind == "mannequin":
        bsdf.inputs["Base Color"].default_value = (*color, 1) if color else (0.9, 0.9, 0.89, 1)
        bsdf.inputs["Roughness"].default_value = 0.6
        return m
    if kind == "clay":
        bsdf.inputs["Base Color"].default_value = (*color, 1) if color else (0.6, 0.6, 0.6, 1)
        bsdf.inputs["Roughness"].default_value = 0.7
        return m
    if kind == "wood":  # oiled / lacquered hardwood: the texture gives the grain, a thin coat gives the finish
        bsdf.inputs["Base Color"].default_value = (*color, 1) if color else (0.35, 0.18, 0.1, 1)
        bsdf.inputs["Roughness"].default_value = 0.5
        bsdf.inputs["Coat Weight"].default_value = 0.35
        bsdf.inputs["Coat Roughness"].default_value = 0.25
        return m
    if kind == "metal":
        bsdf.inputs["Base Color"].default_value = (*color, 1) if color else (0.9, 0.75, 0.45, 1)
        bsdf.inputs["Metallic"].default_value = 1.0
        bsdf.inputs["Roughness"].default_value = 0.25
        return m
    if kind in ("form", "nickel"):  # dark_product's mannequin and metal parts
        from phlasma.render.scene import material
        q = material(kind, color)
        for n, v in (("Base Color", (*map(float, q[:3]), 1)), ("Roughness", q[3]), ("Metallic", q[4]), ("Specular IOR Level", q[7])):
            bsdf.inputs[n].default_value = v
        return m
    if kind == "denim":
        _denim(nt, bsdf, color or (0.045, 0.054, 0.080))
        return m
    if kind == "steerhide":
        _steerhide(nt, bsdf, color or STEER)
        return m
    # leather: cloudy hand-dye colour, grain bump, waxy (not lacquer) sheen
    c = color or (0.16, 0.022, 0.026)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n1 = nt.nodes.new("ShaderNodeTexNoise")
    n1.inputs["Scale"].default_value = 6.0
    n1.inputs["Detail"].default_value = 3.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (c[0] * 0.65, c[1] * 0.65, c[2] * 0.65, 1)
    ramp.color_ramp.elements[1].color = (min(1, c[0] * 1.35), min(1, c[1] * 1.35), min(1, c[2] * 1.35), 1)
    nt.links.new(tc.outputs["Object"], n1.inputs["Vector"])
    nt.links.new(n1.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    grain = nt.nodes.new("ShaderNodeTexVoronoi")
    grain.inputs["Scale"].default_value = 900.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.18
    bump.inputs["Distance"].default_value = 0.0004
    nt.links.new(tc.outputs["Object"], grain.inputs["Vector"])
    nt.links.new(grain.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    rough = nt.nodes.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value = 0.52
    rough.inputs["To Max"].default_value = 0.78
    nt.links.new(n1.outputs["Fac"], rough.inputs["Value"])
    nt.links.new(rough.outputs["Result"], bsdf.inputs["Roughness"])
    bsdf.inputs["Coat Weight"].default_value = 0.04  # waxy pull-up, not lacquer
    bsdf.inputs["Coat Roughness"].default_value = 0.5
    bsdf.inputs["Specular IOR Level"].default_value = 0.35
    return m


STEER = (0.0130, 0.0140, 0.0155)  # black aniline dye, a touch cool
CUT_EDGE = 2.2  # a raw cut edge shows undyed fibre: this much lighter than the face


def _steerhide(nt, bsdf, c):
    """Oiled black steer. Nearly all the light comes back as specular: a dielectric (IOR 1.5) face of medium roughness
    under a partial, smoother oil/wax film. Grain: the height tile of phlasma.render.grain, in metres, as bump."""
    bpy = _bpy()
    from phlasma.render import grain
    from phlasma.render.scene import STEERHIDE_P as Q
    N, ln = nt.nodes.new, nt.links.new
    co = N("ShaderNodeVectorMath")  # metres -> tiles; _grain_uv swaps object space for the item's pattern coordinates
    co.name, co.operation = "grain_co", "SCALE"
    co.inputs["Scale"].default_value = 1.0 / grain.TILE
    obj = N("ShaderNodeTexCoord").outputs["Object"]
    ln(obj, co.inputs[0])
    cloud = N("ShaderNodeTexNoise")
    cloud.inputs["Scale"].default_value = Q["cloud"]
    cloud.inputs["Detail"].default_value = 2.0
    ln(obj, cloud.inputs["Vector"])
    tint = N("ShaderNodeValToRGB")
    for el, k in zip(tint.color_ramp.elements, (1 - Q["var"], 1 + Q["var"])):
        el.color = (*(min(1.0, x * k) for x in c), 1)
    ln(cloud.outputs[0], tint.inputs[0])
    ln(tint.outputs[0], bsdf.inputs["Base Color"])
    rough = N("ShaderNodeMapRange")
    for k, v in zip(("From Min", "From Max", "To Min", "To Max"), (0.3, 0.7, *Q["rough"])):
        rough.inputs[k].default_value = v
    ln(cloud.outputs[0], rough.inputs["Value"])
    ln(rough.outputs["Result"], bsdf.inputs["Roughness"])
    tex = N("ShaderNodeTexImage")
    tex.name, tex.projection, tex.projection_blend = "grain_tex", "BOX", 0.3
    H = grain.height()
    im = bpy.data.images.get("steer_grain")
    if im is None:
        im = bpy.data.images.new("steer_grain", H.shape[1], H.shape[0], float_buffer=True, is_data=True)
        px = np.ones((H.size, 4), np.float32)
        px[:, :3] = (H.reshape(-1, 1) / GRAIN_H)
        im.pixels.foreach_set(px.ravel())
        im.pack()
    tex.image = im
    ln(co.outputs[0], tex.inputs[0])
    bump = N("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 1.0
    bump.inputs["Distance"].default_value = GRAIN_H * Q["grain"]
    ln(tex.outputs["Color"], bump.inputs["Height"])
    # break: the soft creasing of worn hide, 1 to 3 cm apart, in patches. Material relief in the shading only: it never moves
    # the cloth, and at 0.3 mm it is far below a drape fold
    fine, patch = N("ShaderNodeTexNoise"), N("ShaderNodeTexNoise")
    for t, wave, det, dist in ((fine, Q["crease_wave"], 2.0, 1.2), (patch, 0.11, 1.0, 0.0)):
        t.inputs["Scale"].default_value, t.inputs["Detail"].default_value, t.inputs["Distortion"].default_value = grain.TILE / wave, det, dist
        ln(co.outputs[0], t.inputs["Vector"])
    vee = N("ShaderNodeMapRange")  # |noise - 1/2|: narrow valleys between soft pillows
    ab, mn, mul = N("ShaderNodeMath"), N("ShaderNodeMath"), N("ShaderNodeMath")
    mn.operation, ab.operation, mul.operation = "SUBTRACT", "ABSOLUTE", "MULTIPLY"
    mn.inputs[1].default_value = 0.5
    ln(fine.outputs[0], mn.inputs[0]), ln(mn.outputs[0], ab.inputs[0]), ln(ab.outputs[0], vee.inputs["Value"])
    vee.interpolation_type = "SMOOTHSTEP"
    vee.inputs["From Max"].default_value = 0.12
    where = N("ShaderNodeMapRange")
    where.inputs["From Min"].default_value, where.inputs["From Max"].default_value, where.inputs["To Min"].default_value = 0.40, 0.62, 0.25
    ln(patch.outputs[0], where.inputs["Value"])
    ln(vee.outputs["Result"], mul.inputs[0]), ln(where.outputs["Result"], mul.inputs[1])
    crease = N("ShaderNodeBump")
    crease.name = "crease"
    crease.inputs["Distance"].default_value = Q["crease"]
    ln(mul.outputs[0], crease.inputs["Height"])
    ln(crease.outputs["Normal"], bump.inputs["Normal"])
    ln(bump.outputs["Normal"], bsdf.inputs["Normal"])
    ln(bump.outputs["Normal"], bsdf.inputs["Coat Normal"])
    bsdf.inputs["Specular IOR Level"].default_value = 0.5
    bsdf.inputs["Coat Weight"].default_value = Q["coat"]
    bsdf.inputs["Coat Roughness"].default_value = Q["coat_rough"]
    bsdf.inputs["Coat IOR"].default_value = 1.5


GRAIN_H = 2e-4  # the tile is stored as height / GRAIN_H


def _grain_uv(me, mats, uv):
    """Pattern coordinates (metres) -> the steerhide grain. uv: per vertex (n,2) or per face corner (m,3,2)."""
    uv = np.asarray(uv, float)
    if uv.ndim == 2:
        vi = np.zeros(len(me.loops), int)
        me.loops.foreach_get("vertex_index", vi)
        uv = uv[vi]
    me.uv_layers.new(name="grain").data.foreach_set("uv", uv.reshape(-1))
    for m in mats:
        nt = m.node_tree
        u = nt.nodes.new("ShaderNodeUVMap")
        u.uv_map = "grain"
        nt.links.new(u.outputs[0], nt.nodes["grain_co"].inputs[0])
        nt.nodes["grain_tex"].projection = "FLAT"


def _denim(nt, bsdf, c):
    """Rigid twill: diagonal wale bump, warp/weft speckle, soft wash variation, matte with a little sheen."""
    tc = nt.nodes.new("ShaderNodeTexCoord")
    wash = nt.nodes.new("ShaderNodeTexNoise")
    wash.inputs["Scale"].default_value = 9.0
    wash.inputs["Detail"].default_value = 4.0
    fleck = nt.nodes.new("ShaderNodeTexNoise")
    fleck.inputs["Scale"].default_value = 2600.0
    fleck.inputs["Detail"].default_value = 1.0
    nt.links.new(tc.outputs["Object"], wash.inputs["Vector"])
    nt.links.new(tc.outputs["Object"], fleck.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (c[0] * 0.82, c[1] * 0.82, c[2] * 0.82, 1)
    ramp.color_ramp.elements[1].color = (min(1, c[0] * 1.18), min(1, c[1] * 1.18), min(1, c[2] * 1.18), 1)
    nt.links.new(wash.outputs["Fac"], ramp.inputs["Fac"])
    lum = 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    weft = (0.55, 0.55, 0.53) if lum < 0.2 else (c[0] * 0.8, c[1] * 0.8, c[2] * 0.78)
    fr = nt.nodes.new("ShaderNodeMapRange")
    fr.inputs["From Min"].default_value = 0.58
    fr.inputs["From Max"].default_value = 0.75
    fr.inputs["To Max"].default_value = 0.22
    nt.links.new(fleck.outputs["Fac"], fr.inputs["Value"])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    nt.links.new(fr.outputs["Result"], mix.inputs["Factor"])
    nt.links.new(ramp.outputs["Color"], mix.inputs[6])
    mix.inputs[7].default_value = (*weft, 1)
    nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.bands_direction = "DIAGONAL"
    wave.inputs["Scale"].default_value = 260.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.0003
    nt.links.new(tc.outputs["Object"], wave.inputs["Vector"])
    nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    bsdf.inputs["Roughness"].default_value = 0.88
    bsdf.inputs["Specular IOR Level"].default_value = 0.25
    try:
        bsdf.inputs["Sheen Weight"].default_value = 0.35
        bsdf.inputs["Sheen Roughness"].default_value = 0.5
    except KeyError:
        pass


def _add_curve(bpy, it):
    cu = bpy.data.curves.new(it.get("name", "curve"), "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = it.get("radius", 0.001)
    cu.bevel_resolution = 2
    polys = it["curve"] if isinstance(it["curve"], (list, tuple)) else [it["curve"]]
    for P in polys:
        P = np.asarray(P, float)
        if len(P) < 2:
            continue
        sp = cu.splines.new("POLY")
        sp.points.add(len(P) - 1)
        for p, q in zip(sp.points, P):
            p.co = (q[0], q[1], q[2], 1.0)
    ob = bpy.data.objects.new(it.get("name", "curve"), cu)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(_mat(bpy, it.get("mat", "clay"), it.get("color")))
    return ob


def _resnap(bpy, items, obs, log=print):
    """Curves that carry "surf_lift" (stitch rows, seam ridges) are put back on the surface Blender actually renders:
    the subdivided, solidified hide. Snapping to a numpy stand-in for subsurf left them up to ~1 mm off, enough to
    sink a 0.45 mm stitch in places and float it in others. A short polyline (one stitch dash) moves as one piece."""
    from mathutils.bvhtree import BVHTree
    from scipy.spatial import cKDTree
    dg = bpy.context.evaluated_depsgraph_get()
    grp = lambda nm: nm.rsplit(":", 1)[0] if ":" in nm else ""  # layered fits: "<garment>:<item>", own hide only
    geo = {}
    for ob, it in zip(obs, items):
        nm = str(it.get("name", "")) if isinstance(it, dict) else ""
        if ob is None or not nm.split(":")[-1].startswith("garment"):
            continue
        vs, ps = geo.setdefault(grp(nm), ([], []))
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        o = len(vs)
        vs += [tuple(eo.matrix_world @ v.co) for v in me.vertices]
        ps += [tuple(i + o for i in p_.vertices) for p_ in me.polygons]
        eo.to_mesh_clear()
    body = [it for it in items if isinstance(it, dict) and it.get("name") == "mannequin" and "V" in it]
    if not geo or not body:
        return
    bvhs = {g: BVHTree.FromPolygons(vs, ps) for g, (vs, ps) in geo.items() if ps}
    bt, bV = cKDTree(np.asarray(body[0]["V"])), np.asarray(body[0]["V"])
    n_moved = 0
    for it in items:
        if not (isinstance(it, dict) and it.get("surf_lift") and "curve" in it):
            continue
        bvh = bvhs.get(grp(str(it.get("name", ""))))
        if bvh is None:
            continue
        lift = float(it["surf_lift"])
        polys = it["curve"] if isinstance(it["curve"], (list, tuple)) else [it["curve"]]
        out = []
        for P in polys:
            P = np.asarray(P, float)
            Q = P.copy()
            ok = np.zeros(len(P), bool)
            for k, q in enumerate(P):
                loc, nrm, _, dist = bvh.find_nearest(tuple(q), 0.004)
                if loc is None:
                    continue
                loc, nrm = np.array(loc), np.array(nrm)
                away = loc - bV[bt.query(loc)[1]]
                if nrm @ away < 0:
                    nrm = -nrm
                # in and out only, along the normal: a nearest-point snap slid rows sideways into the CF weld groove
                hit, _, _, _ = bvh.ray_cast(tuple(q + nrm * 0.004), tuple(-nrm), 0.008)
                if hit is None:
                    continue
                Q[k] = np.array(hit) + nrm * lift
                ok[k] = True
            if len(P) <= 6 and ok.any():
                Q = P + np.median((Q - P)[ok], axis=0)
            n_moved += int(ok.sum())
            out.append(Q)
        it["curve"] = out if isinstance(it["curve"], (list, tuple)) else out[0]
    log("resnap", points=n_moved)


def _add_mesh(bpy, it):
    if isinstance(it, dict) and "curve" in it:
        return _add_curve(bpy, it)
    if not isinstance(it, dict):  # trimesh
        it = {"name": "mesh", "V": np.asarray(it.vertices), "F": np.asarray(it.faces), "mat": "clay"}
    me = bpy.data.meshes.new(it.get("name", "mesh"))
    me.from_pydata(np.asarray(it["V"], float).tolist(), [], np.asarray(it["F"], int).tolist())
    me.update()
    ob = bpy.data.objects.new(it.get("name", "mesh"), me)
    bpy.context.scene.collection.objects.link(ob)
    if it.get("smooth", True):
        for p in me.polygons:
            p.use_smooth = True
    if it.get("thick"):
        mod = ob.modifiers.new("solid", "SOLIDIFY")
        mod.thickness = it["thick"]
        mod.offset = 1.0
        if it.get("rim_color"):  # raw cut edge: the rim of the solidified hide gets its own (burnished) colour
            mod.material_offset_rim = 1
    if it.get("subsurf"):
        # keep cut outlines crisp: crease every open (boundary) edge so subdivision smooths the hide, not its edges
        from collections import Counter
        cnt = Counter()
        for p_ in me.polygons:
            vs = list(p_.vertices)
            for a_, b_ in zip(vs, vs[1:] + vs[:1]):
                cnt[(min(a_, b_), max(a_, b_))] += 1
        try:
            cr = me.attributes.get("crease_edge") or me.attributes.new("crease_edge", "FLOAT", "EDGE")
            for e in me.edges:
                v0, v1 = e.vertices
                cr.data[e.index].value = 1.0 if cnt[(min(v0, v1), max(v0, v1))] == 1 else 0.0
        except Exception:
            pass
        mod = ob.modifiers.new("sub", "SUBSURF")
        mod.levels = mod.render_levels = it["subsurf"]
        if it.get("limit_surface") is False:  # plain subdivision: same look, and 44k vertices take 0.4 GB, not over 6
            mod.use_limit_surface = False
    ob.data.materials.append(_mat(bpy, it.get("mat", "clay"), it.get("color")))
    if it.get("image") and it.get("uv") is not None:
        # a CAD part's own texture (wood grain, etched graduations, decals): per-vertex UVs + image into Base Color
        uv = np.asarray(it["uv"], float)
        lay = me.uv_layers.new(name="UVMap")
        vi = np.zeros(len(me.loops), int)
        me.loops.foreach_get("vertex_index", vi)
        lay.data.foreach_set("uv", uv[vi].ravel())
        m = ob.data.materials[0]
        nt = m.node_tree
        bsdf = nt.nodes["Principled BSDF"]
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(it["image"])
        tex.interpolation = "Cubic"
        if it.get("tex_gamma"):  # deepen a photo texture shot under bright light
            gm = nt.nodes.new("ShaderNodeGamma")
            gm.inputs["Gamma"].default_value = float(it["tex_gamma"])
            nt.links.new(tex.outputs["Color"], gm.inputs["Color"])
            nt.links.new(gm.outputs["Color"], bsdf.inputs["Base Color"])
        else:
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if it.get("rim_color"):
        rim = _mat(bpy, it.get("mat", "clay"), it["rim_color"])
        rim.node_tree.nodes["Principled BSDF"].inputs["Coat Weight"].default_value = 0.25  # burnished edge
        ob.data.materials.append(rim)
    if it.get("mat") == "steerhide" and it.get("uv") is not None and not it.get("image"):
        _grain_uv(me, ob.data.materials, it["uv"])
    if it.get("woodlib"):  # an external wood library's material (e.g. a hardwood skill's woodlib_bl.apply)
        _woodlib(ob, it["woodlib"])
    return ob


def _woodlib(ob, spec):
    """spec: {"species", "cut", "grain", "finish", "seed", "sap"}; the library is found via $PHLASMA_WOODLIB
    (the directory holding woodlib.py with blender/woodlib_bl.py under it). Replaces the part's material."""
    import os
    import sys
    root = os.environ.get("PHLASMA_WOODLIB")
    if not root:
        raise RuntimeError("item asks for woodlib but PHLASMA_WOODLIB is not set")
    for p in (root, os.path.join(root, "blender")):
        if p not in sys.path:
            sys.path.insert(0, p)
    import woodlib_bl as WB
    spec = dict(spec)
    sp = spec.pop("species")
    WB.apply(ob, sp, **spec)


def frame_box(P, view, target, height, size, lens=85, pad=0.0):
    """Where points P land in a render_views frame (elev 0): (x0, y0, x1, y1) fractions, origin top left, grown by `pad` of the
    larger side each way and kept inside the frame. Feed it to `crop` for a close-up of those points."""
    a = math.radians(VIEWS.get(view, float(view) if str(view).replace(".", "").isdigit() else 0))
    W, H = size
    fh = height / 0.84 if H > W else height / 0.84 * H / W
    sensor = 36.0 * H / W if H > W else 36.0
    dist = (height / 0.84) / 2 / (sensor / 2 / lens)
    d = np.asarray(P, float) - np.asarray(target, float)
    k = dist / (dist - d @ np.array([math.sin(a), math.cos(a), 0.0]))
    u = 0.5 + d @ np.array([-math.cos(a), math.sin(a), 0.0]) * k / (fh * W / H)
    v = 0.5 - d[:, 2] * k / fh
    g = pad * max((u.max() - u.min()) * W, (v.max() - v.min()) * H)
    return tuple(float(np.clip(q, 0, 1)) for q in (u.min() - g / W, v.min() - g / H, u.max() + g / W, v.max() + g / H))


def render_views(items, out_dir, views=("front", "back", "side", "34"), size=(1080, 1350), samples=96,
                 target=None, height=None, device=None, log=print, prefix="view", floor=None, elev=0.0, lens=85, ground=None,
                 style="studio", exposure=0.0, mats=None, mask=False, crop=None):
    """style "studio" (default) | "dark_product" (ground #000000, no floor). mats: {"leather": "steerhide"} swaps materials
    by kind. exposure: stops. mask=True also writes <prefix>_<view>_mask.png (R hide, G metal, B mannequin) for
    phlasma.render.measure. crop: (x0, y0, x1, y1) fractions of the frame, origin top left: that part only, at full scale."""
    if style not in ("studio", "dark_product"):
        raise ValueError(f"unknown style {style!r}")
    dark = style == "dark_product"
    floor = (not dark) if floor is None else floor
    ground = ground or ("#000000" if dark else "#ffffff")
    if dark or mats:
        from phlasma.render.scene import restyle
        items = restyle(items, style, mats)
    bpy = _bpy()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    if dark:  # convex dark goods: light past the third bounce is under a display step; adaptive sampling stops lit-flat areas early
        cy = sc.cycles
        cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces, cy.adaptive_threshold = 4, 2, 3, 0.02
        cy.caustics_reflective = cy.caustics_refractive = False
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = "OPTIX"
        prefs.get_devices()
        gpu = any(d.type in ("OPTIX", "CUDA") for d in prefs.devices)
        for d in prefs.devices:
            d.use = True
        sc.cycles.device = "GPU" if gpu and device != "cpu" else "CPU"
    except Exception:
        sc.cycles.device = "CPU"
    sc.render.resolution_x, sc.render.resolution_y = size
    if crop:
        r = sc.render
        r.use_border = r.use_crop_to_border = True
        r.border_min_x, r.border_max_x, r.border_min_y, r.border_max_y = crop[0], crop[2], 1 - crop[3], 1 - crop[1]
    sc.render.film_transparent = True
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Base Contrast"
    except TypeError:
        pass
    obs = [None if (isinstance(it, dict) and "curve" in it) else _add_mesh(bpy, it) for it in items]
    if any(isinstance(it, dict) and it.get("surf_lift") for it in items):
        _resnap(bpy, items, obs, log)
    obs = [ob if ob is not None else _add_curve(bpy, it) for ob, it in zip(obs, items)]
    allV = np.vstack([np.asarray(it["V"] if isinstance(it, dict) else it.vertices) for it in items
                      if not (isinstance(it, dict) and (it.get("frame") is False or "curve" in it))])
    lo, hi = allV.min(0), allV.max(0)
    ctr = (lo + hi) / 2 if target is None else np.asarray(target, float)
    h = (hi - lo).max() if height is None else height
    # world: neutral grey studio (dark_product: black, so every reflection is one of the rig's lights)
    w = bpy.data.worlds.new("studio")
    sc.world = w
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.55, 0.55, 0.55, 1)
    w.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0 if dark else 0.55
    sc.view_settings.exposure = exposure
    # key: big soft source front-above; fill from camera side; floor catcher for a contact shadow
    def area(name, loc, rot, size_, power):
        L = bpy.data.lights.new(name, "AREA")
        L.size = size_
        L.energy = power
        o = bpy.data.objects.new(name, L)
        o.location = loc
        o.rotation_euler = rot
        sc.collection.objects.link(o)
        return o
    rig = bpy.data.objects.new("rig", None)
    sc.collection.objects.link(rig)
    rig.location = (ctr[0], ctr[1], 0)
    if dark:
        from mathutils import Matrix
        from phlasma.render import rig as _rig
        ls = [_area(bpy, f"L{i}", L) for i, L in enumerate(_rig(ctr, h, np.array([0.0, 1.0, 0.0]), style))]
    else:
        k = area("key", (ctr[0] + 1.2, ctr[1] + 2.2, ctr[2] + 2.0), (math.radians(-50), 0, math.radians(150)), 2.5, 900)
        f = area("fill", (ctr[0] - 2.2, ctr[1] + 1.8, ctr[2] + 0.3), (math.radians(-80), 0, math.radians(-130)), 3.0, 350)
        b = area("top", (ctr[0], ctr[1] - 0.5, ctr[2] + 2.6), (0, 0, 0), 3.0, 300)
        ls = (k, f, b)
    for o in ls:
        o.parent = rig
        o.matrix_parent_inverse = rig.matrix_world.inverted()
        if dark:  # matrix_world is stale here (identity): the studio look depends on that, an off-centre subject must not
            o.matrix_parent_inverse = Matrix.Translation(-rig.location)
    if floor:  # contact shadow for things that stand (boots, bags); off for jackets on a form
        bpy.ops.mesh.primitive_plane_add(size=20, location=(ctr[0], ctr[1], lo[2]))
        bpy.context.active_object.is_shadow_catcher = True
    cam_d = bpy.data.cameras.new("cam")
    cam_d.lens = lens
    cam = bpy.data.objects.new("cam", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam
    # distance so the subject height fills ~84% of the frame
    sensor_h = 36.0 * size[1] / size[0] if size[1] > size[0] else 36.0
    cam_d.sensor_fit = "VERTICAL" if size[1] > size[0] else "HORIZONTAL"
    cam_d.sensor_height = sensor_h
    fov = 2 * math.atan(sensor_h / 2 / cam_d.lens)
    dist = (h / 0.84) / 2 / math.tan(fov / 2)
    outs = []
    os.makedirs(out_dir, exist_ok=True)
    for v in views:
        ang = math.radians(VIEWS.get(v, float(v) if str(v).replace(".", "").isdigit() else 0))
        # camera orbits the subject; the light rig turns with it so every view is lit the same
        el = math.radians(elev)  # camera elevation above the target (degrees), for things seen from above
        cam.location = (ctr[0] + dist * math.cos(el) * math.sin(ang), ctr[1] + dist * math.cos(el) * math.cos(ang),
                        ctr[2] + dist * math.sin(el))
        cam.rotation_euler = (math.radians(90) - el, 0, math.radians(180) + ang * -1)
        rig.rotation_euler = (0, 0, -ang)
        raw = os.path.join(out_dir, f"_{prefix}_{v}_rgba.png")
        sc.render.filepath = raw
        t0 = time.time()
        bpy.ops.render.render(write_still=True)
        secs = round(time.time() - t0, 1)
        final = os.path.join(out_dir, f"{prefix}_{v}.png")
        _on_white(raw, final, ground)
        os.remove(raw)
        if mask:
            _mask(bpy, sc, os.path.join(out_dir, f"{prefix}_{v}_mask.png"))
        outs.append(final)
        log("render", view=v, file=final, seconds=secs)
    return outs


def _area(bpy, name, L):
    """A phlasma.render rect light (centre, half-sides, radiance) as a Blender area light of the same radiance."""
    from mathutils import Matrix
    hu, hv, rgb = (np.asarray(L[k], float) for k in ("hu", "hv", "rgb"))
    w, hh = 2 * np.linalg.norm(hu), 2 * np.linalg.norm(hv)
    d = bpy.data.lights.new(name, "AREA")
    d.shape, d.size, d.size_y = "RECTANGLE", w, hh
    d.color = rgb / rgb.max()
    d.energy = WATT * rgb.max() * w * hh
    o = bpy.data.objects.new(name, d)
    z = np.cross(hu, hv)  # rig lights emit along hu x hv, Blender's along -Z
    M = np.eye(4)
    M[:3, :3] = np.c_[hu / np.linalg.norm(hu), -hv / np.linalg.norm(hv), -z / np.linalg.norm(z)]
    M[:3, 3] = L["center"]
    o.matrix_world = Matrix(M.tolist())
    o.visible_camera = False
    bpy.context.scene.collection.objects.link(o)
    return o


WATT = math.pi  # Blender area light: radiance = watts / (pi * area)


def _mask(bpy, sc, path):
    """What is hide (R), metal (G), mannequin (B) in the shot just rendered: flat emission, a few samples, then put back."""
    flat = {}
    for k, c in {"hide": (1, 0, 0), "metal": (0, 1, 0), "mannequin": (0, 0, 1), "other": (0, 0, 0)}.items():
        m = flat[k] = bpy.data.materials.new("mask_" + k)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (0, 0, 0, 1)
        b.inputs["Specular IOR Level"].default_value = 0.0
        b.inputs["Emission Color"].default_value = (*c, 1)
        b.inputs["Emission Strength"].default_value = 1.0
    old = []
    for ob in sc.objects:
        for sl in getattr(ob, "material_slots", []):
            k = sl.material.name.split(".")[0] if sl.material else ""
            old.append((sl, sl.material))
            sl.material = flat[{"leather": "hide", "steerhide": "hide", "nickel": "metal", "form": "mannequin"}.get(k, k if k in flat else "other")]
    vs, cy, r = sc.view_settings, sc.cycles, sc.render
    keep = vs.view_transform, vs.look, vs.exposure, cy.samples, cy.use_denoising, r.filepath
    vs.view_transform, vs.exposure, cy.samples, cy.use_denoising, r.filepath = "Standard", 0.0, 8, False, path
    lights = [o for o in sc.objects if o.type == "LIGHT"]
    for o in lights:
        o.hide_render = True
    bpy.ops.render.render(write_still=True)
    for o in lights:
        o.hide_render = False
    vs.view_transform, vs.look, vs.exposure, cy.samples, cy.use_denoising, r.filepath = keep
    for sl, m in old:
        sl.material = m


def _on_white(src, dst, ground="#ffffff"):
    from PIL import Image, ImageColor
    im = Image.open(src).convert("RGBA")
    bg = Image.new("RGBA", im.size, (*ImageColor.getrgb(ground), 255))
    Image.alpha_composite(bg, im).convert("RGB").save(dst)
