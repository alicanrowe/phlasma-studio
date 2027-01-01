import numpy as np
import pytest
from phlasma.garment import dress, pattern


def rect(name, base, x0, y0, x1, y1, **k):
    return dict(name=name, base=base, side="L", points=[[x0, y0, 0], [x1, y0, 0], [x1, y1, 0], [x0, y1, 0]], **k)


def flat(job, **k):
    G = pattern.build(job, h=0.012, log=lambda *a, **k: None)
    X = np.vstack([np.c_[M["uv"][:, 0], np.full(len(M["uv"]), 0.1), M["uv"][:, 1]] for M in G["meshes"]])
    tris = np.vstack([M["tris"] + M["offset"] for M in G["meshes"]])
    pid = np.concatenate([np.full(len(M["uv"]), i) for i, M in enumerate(G["meshes"])])
    g = np.linspace(-0.1, 0.5, 30)
    body = np.array([[x, 0.0, z] for x in g for z in g])
    items, sk = dress.dress(job, G, X, tris, pid, 0.0013, body, (0.01,) * 3, "leather", **k)
    return {it["name"]: it for it in items}, sk


@pytest.fixture(scope="module")
def dressed():
    """a flat 300 x 400 mm front with a 90 x 90 mm pocket on it, facing +Y in front of a body plane"""
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400), rect("pocket_L", "pocket", 100, 100, 190, 190, layer=1)], seams=[],
               hardware=[dict(kind="zip", piece="front_main", side="L", pts=[[145, 20], [145, 380]]),
                         dict(kind="snap", piece="front_main", side="L", pts=[[120, 150]])],
               lines=[dict(piece="front_main", side="L", pts=[[200, 300], [260, 300], [420, 300]], rows=[0.0])])
    return {k: np.asarray(it["V"]) for k, it in flat(job, stitch=(0, 0.1, 0.1))[0].items()}


def test_zip_stops_where_the_pocket_covers_it(dressed):
    z = next(v for k, v in dressed.items() if k.startswith("zip") and k.endswith("teeth"))[:, 2]
    assert z.min() > 0.188 and z.max() > 0.37


def test_snap_sits_on_the_pocket_not_under_it(dressed):
    s = next(v for k, v in dressed.items() if k.startswith("snap"))
    assert s[:, 1].max() > 0.1 + 2 * 0.0013 + 0.001


def test_lines_past_the_cut_edge_are_clipped(dressed):
    s = next(v for k, v in dressed.items() if k.startswith("lstitch"))
    assert s[:, 0].max() < 0.302


def test_can_dress():
    assert dress.can_dress({"hardware": [1]}) and not dress.can_dress({"belts": [1]})


def test_finish_rolls_the_edges_and_replaces_the_jobs_own_edge_row():
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400), rect("pocket_L", "pocket", 100, 100, 190, 190, layer=1)], seams=[],
               lines=[dict(piece="pocket", side="L", pts=[[105, 105], [185, 105]], rows=[0.0]), dict(piece="pocket", side="L", pts=[[120, 145], [170, 145]], rows=[0.0])],
               finish=dict(stitch="#24766b", edges=dict(front_main=dict(bead=5, height=0.9, bound=True, rows=[6.5]), pocket=dict(bead=4, height=0.9, rows=[6, 9]))))
    got, _ = flat(job, rgb=lambda c: (0, 0.1, 0.1))
    b, p = (np.asarray(got[k]["V"]) for k in ("bead_front_L_0", "bead_pocket_L_0"))
    face = 0.1 + 0.0013
    assert b[:, 1].max() == pytest.approx(face + 0.0009, abs=3e-4) and b[:, 1].min() == pytest.approx(0.1 - 0.0009, abs=3e-4)  # proud both sides
    assert p[:, 1].min() > face - 2e-4  # a turned edge sits on the front, not through it
    assert -0.001 < b[:, 0].min() < 0 and 0.3 < b[:, 0].max() < 0.301
    V, F = b, np.asarray(got["bead_front_L_0"]["F"])
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    top = V[F][:, :, 1].min(1) > face + 1e-4
    assert (n[top, 1] > -1e-12).mean() > 0.98  # faces look out
    assert len([k for k in got if k.startswith("edgestitch_pocket")]) == 8 and len([k for k in got if k.startswith("lstitch")]) == 1


def test_bead_stops_under_a_patch_laid_over_the_edge():
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400), rect("pocket_L", "pocket", 200, 150, 299, 250, layer=1)], seams=[],
               finish=dict(edges=dict(front_main=dict(bead=5, height=0.9))))
    got, _ = flat(job)
    V = np.vstack([it["V"] for k, it in got.items() if k.startswith("bead_front")])
    assert not ((V[:, 0] > 0.29) & (abs(V[:, 2] - 0.2) < 0.04)).any() and ((V[:, 0] > 0.29) & (V[:, 2] > 0.27)).any()


def test_a_tie_is_not_taken_for_a_seam_between_outlines():
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 100, 200), rect("front_R", "front_main", 0, 0, 100, 200)], seams=[],
               ties=[dict(a=0, la=1, a0=0.0, a1=1.0, b=1, pts=[[40, 5], [40, 195]])])
    _, sk = flat(job)
    assert sk.seams == [] and sk.report["seams"]["open_pct"] == 0


def test_stitch_rows_round_a_zip_are_not_drawn_as_a_pocket_mouth():
    line = dict(piece="front_main", side="L", pts=[[100, 100], [100, 300]], rows=[-0.003, 0.003])
    names = lambda n: " ".join(flat(dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400)], seams=[], lines=[dict(line, name=n)]), stitch=(0, 0.1, 0.1))[0])
    assert "welt" not in names("stitch_zip_front") and "lstitch" in names("stitch_zip_front") and "welt" in names("slit")


def test_closeup_follows_the_piece():
    from phlasma.garment.drape import _closeup
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400), rect("pocket_L", "pocket", 100, 100, 190, 190, layer=1)], seams=[])
    _, sk = flat(job)
    G = pattern.build(job, h=0.012, log=lambda *a, **k: None)
    box, size = _closeup(dict(pieces=["pocket"], pad=0), G["meshes"], sk, (0.15, 0.1, 0.2), 0.42, (800, 1000), 85, 900)
    # 0.5 m frame height, 0.4 m wide; the camera looks from +Y, so pattern x runs right to left
    assert box == pytest.approx((0.5 - 0.04 / 0.4, 0.5 + 0.01 / 0.5, 0.5 + 0.05 / 0.4, 0.5 + 0.10 / 0.5), abs=2e-3)
    assert max((box[2] - box[0]) * size[0], (box[3] - box[1]) * size[1]) == pytest.approx(900, abs=2)


def test_edge_shorter_than_the_inset_has_no_row():
    clip = dict(rect("front_L", "front_main", 0, 0, 300, 400), points=[[0, 0, 0], [300, 0, 0], [300, 398, 0], [298, 400, 0], [0, 400, 0]])
    got, _ = flat(dict(patterns=[clip], seams=[], finish=dict(edges=dict(front_main=dict(bead=5, rows=[6.5, 11])))), stitch=(0, 0.1, 0.1))
    assert len([k for k in got if k.startswith("edgestitch")]) >= 8


def test_loose_stitch_sides_round_a_zip_become_closed_boxes():
    zp = [[100, 100], [100, 300]]
    side = lambda n, a, b: dict(piece="front_main", side="L", name=f"stitch_dz_{n}", pts=[a, b], rows=[-0.003, 0.003])
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400)], seams=[], hardware=[dict(kind="zip", piece="front_main", side="L", pts=zp, name="dz")],
               lines=[side("left", [88, 93], [88, 307]), side("top", [88, 307], [112, 307]), side("right", [112, 307], [112, 93])])
    got, _ = flat(job, stitch=(0, 0.1, 0.1))
    box = [np.asarray(v["V"]) for k, v in got.items() if k.startswith("zip0") and "_stitch" in k]
    assert len(box) == 2 and not any(k.startswith("lstitch") for k in got)
    (a, b) = sorted(box, key=lambda v: np.ptp(v[:, 0]))
    assert (a.min(0)[[0, 2]] > b.min(0)[[0, 2]] + 0.002).all() and (a.max(0)[[0, 2]] < b.max(0)[[0, 2]] - 0.002).all()  # one inside the other


def test_a_coat_is_drawn_finished_without_asking_and_the_job_wins():
    from phlasma.garment.looks import look
    job = dict(kind="coat", patterns=[dict(name="front_L", base="front_main")])
    L = look(job, dict(gpu=True))
    assert L["finish"]["stitch"] and L["fit"] and list(L["closeups"]) == ["hem"]
    assert look(job, {})["closeups"] == {} and "finish" not in look(dict(job, finish={}, ), dict(material="denim"))
    assert "finish" not in look(dict(job, finish=dict(stitch="#fff")), {}) and "fit" not in look(job, dict(frame="full"))
    assert look(dict(job, kind="glove"), {}) == {}


def test_a_turned_lapel_is_finished_on_the_face_that_shows():
    """spec under_lines and job "face": "under": edge, stitches, zip and snap go on the inner face, out of the leather there"""
    job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400, under_lines=[1])], seams=[],
               hardware=[dict(kind="zip", piece="front_main", side="L", pts=[[250, 100], [250, 300]], face="under"),
                         dict(kind="snap", piece="front_main", side="L", pts=[[200, 200]], face="under")],
               finish=dict(stitch="#24766b", edges=dict(front_main=dict(bead=5, height=0.9, rows=[6.5]))))
    got, _ = flat(job, rgb=lambda c: (0, 0.1, 0.1))
    y = {k: np.asarray(it["V"])[:, 1] for k, it in got.items()}
    assert y["bead_front_L_u0"].min() < 0.1 - 7e-4 and y["bead_front_L_0"].max() > 0.1013 + 7e-4
    x = np.asarray(got["bead_front_L_0"]["V"])[:, 0]
    assert x.min() < 0.001 and not ((x > 0.2995) & (np.asarray(got["bead_front_L_0"]["V"])[:, 2] > 0.02) & (np.asarray(got["bead_front_L_0"]["V"])[:, 2] < 0.38)).any()
    assert y["edgestitch_front_L_1_6.5"].min() < 0.0998 and y["edgestitch_front_L_3_6.5"].max() > 0.1015
    assert y["zip0_front_L_teeth"].max() < 0.1002 and y["snap1_front_L"].min() < 0.1 - 0.001
    for k in ("bead_front_L_u0",):
        V, F = np.asarray(got[k]["V"]), np.asarray(got[k]["F"])
        n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        proud = V[F][:, :, 1].max(1) < 0.1 - 2e-4
        assert (n[proud, 1] < 1e-12).mean() > 0.95  # faces look out on that side


def test_a_saved_drape_brings_its_own_inner_points():
    job = dict(patterns=[rect("a", "front", 0, 0, 100, 100), rect("b", "front", 200, 0, 300, 100)], seams=[])
    b = lambda: pattern.build(job, h=0.012, log=lambda *a, **k: None)
    G = b()
    from phlasma.cad.mesh2d import mesh_ring
    off, uv, tris, piece = 0, [], [], []
    for i, M in enumerate(G["meshes"]):
        q, t = mesh_ring(M["uv"][:M["nb"]], 0.020 if i == 0 else 0.012)  # other inner points, same outline
        uv, tris, piece = uv + [q], tris + [t + off], piece + [np.full(len(q), i)]
        off += len(q)
    S = dict(uv=np.vstack(uv), tris=np.vstack(tris), piece=np.concatenate(piece), pairs=G["pairs"])
    assert len(S["uv"]) != sum(len(M["uv"]) for M in G["meshes"])
    H = pattern.adopt(b(), S)
    assert [M["offset"] for M in H["meshes"]] == [0, len(uv[0])] and all(M["tris"].max() == len(M["uv"]) - 1 for M in H["meshes"])
    S["uv"] = S["uv"] + [0.001, 0]
    with pytest.raises(ValueError, match="outline of a"):
        pattern.adopt(b(), S)


def test_a_saved_drape_is_adopted_when_only_the_places_differ(tmp_path):
    """same number of inner points, one of them elsewhere: still the saved drape's own mesh that is drawn"""
    from phlasma.garment import drape
    job = dict(patterns=[rect("front_L", "front", -60, -60, 60, 60)], seams=[])
    G = pattern.build(job, h=0.03, log=lambda *a, **k: None)
    M = G["meshes"][0]
    uv = M["uv"].copy()
    uv[M["nb"]] += [0.001, 0]
    X = np.c_[uv[:, 0], np.full(len(uv), 0.3), 1.2 + uv[:, 1]]
    np.savez(tmp_path / "s.npz", X=X, uv=uv, tris=M["tris"], piece=np.zeros(len(uv), int), pairs=G["pairs"])
    log = []
    drape.drape(job, str(tmp_path / "o"), lambda e, *a, **k: log.append(e), from_state=str(tmp_path / "s.npz"), h=0.03, render=False, device="cpu")
    assert "mesh_from_state" in log and np.allclose(np.load(tmp_path / "o" / "garment_state.npz")["uv"], uv)


def test_a_slider_just_under_an_edge_is_drawn_where_the_zip_comes_out():
    """covered by 20 mm the slider shows at the edge of the cover; covered by 80 mm it is really under it"""
    def metal(y0):
        job = dict(patterns=[rect("front_L", "front_main", 0, 0, 300, 400), rect("pocket_L", "pocket", 100, 100, 190, 190, layer=1)], seams=[],
                   hardware=[dict(kind="zip", piece="front_main", side="L", pts=[[145, y0], [145, 350]], pull="start")])
        return flat(job, rgb=lambda c: (0.5, 0.5, 0.5))[0]
    near, deep = metal(170), metal(110)
    size = lambda d: sum(len(it["V"]) for n, it in d.items() if n.startswith("zip0"))
    assert size(near) > size(deep) * 1.1
