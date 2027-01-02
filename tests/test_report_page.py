"""The evidence page and the setting of its formulas: what a reader sees, with and without the app beside it."""
import html
import re

from phlasma.assure import report as R, seal as S, typeset as T


def texts(w, kind):
    return [p["text"] for p in w["pieces"] if p["kind"] == kind]


def test_formula_from_an_expression_with_the_runs_numbers():
    w = T.working("Sy_frame * t * a ** 2 / (6 * F * (T - 1)) (cantilever from the spine)", {"Sy_frame": 276, "t": 12.5, "a": 23.5, "F": 2000, "T": 60}, 2.691, "x")
    assert texts(w, "formula") == ["S_y t a\u00b2 / (6 F (T \u2212 1))"]
    assert texts(w, "numbers") == ["276 \u00d7 12.5 \u00d7 23.5\u00b2 / (6 \u00d7 2000 \u00d7 (60 \u2212 1)) = 2.691"]
    assert texts(w, "text") == ["Cantilever from the spine."]
    assert '<span class="frac">' in T.to_html(w) and "<sub>y</sub>" in T.to_html(w)


def test_formula_written_in_words_units_and_a_named_link():
    m = "sigma = F/A + M c/I on the frame section y = 63.50 mm (A 293.7 mm2, I 13519 mm4, c 11.75 mm); n = Sy/sigma; material data: Aluminum Association typical values as printed in https://www.example.com/x/6061.pdf (fatigue 96.5 MPa at 5e8 cycles)"
    w = T.working(m, {"F": 2000, "M": 143500, "Sy": 276})
    assert texts(w, "formula") == ["\u03c3 = F / A + M c / I", "n = S_y / \u03c3"]
    assert texts(w, "numbers") == ["\u03c3 = 2000 / 293.7 + 143500 \u00d7 11.75 / 13519 = 131.5 MPa", "n = 276 / 131.5 = 2.098"]
    link = [p for p in w["pieces"] if p["kind"] == "link"]
    assert [(p["text"], p["url"]) for p in link] == [("Aluminum Association typical values, example.com", "https://www.example.com/x/6061.pdf")]
    page = re.sub(r"<[^>]+>", "", T.to_html(w))
    assert "mm\u00b2" in page and "mm\u2074" in page and "http" not in page and "sigma" not in page and "mm2" not in page


def test_numbers_are_left_out_when_one_is_unknown_and_brackets_keep_their_meaning():
    assert texts(T.working("F / (A * b) (x)", {"F": 1, "A": 2}), "numbers") == []
    for e in ("a - (b - c)", "a / (b / c)", "(a + b) ** 2", "-(a + b)", "a * (b + c) / d", "(a / b) ** 2", "a / (b * c)", "a - b + c", "sqrt(a ** 2 + 3 * b ** 2)"):
        v = {"a": 7.0, "b": 2.0, "c": 3.0, "d": 5.0}
        said = T.formula(e, v)[3].replace("\u2212", "-").replace("\u00d7", "*").replace("\u221a", "sqrt").replace("\u00b2", "**2")
        assert abs(eval(said, {"sqrt": lambda x: x ** 0.5}) - T._value(T._tree(e), v)) < 1e-9, (e, said)          # noqa: S307 - the strings above


def test_nothing_in_a_record_reaches_the_page_as_markup():
    w = T.working("<script>alert(1)</script> = a_<b> / c; see javascript:alert(1) and http://plain.example/x\" onload=1", {}, source="<img src=x>")
    assert "<script" not in T.to_html(w) and "<img" not in T.to_html(w) and "href=\"http:" not in T.to_html(w) and "javascript:alert(1)\"" not in T.to_html(w)
    page = R.to_html({"design": {"name": "<b>x</b>", "revision": "r1"}, "requirements": [{"id": "R1", "text": "<i>t</i>", "status": "unverified", "result": {"why": "<u>w</u>"}}]})
    assert "<b>x" not in page and "<i>t" not in page and "<u>w" not in page


REC = {"schema": 1, "design": {"name": "bracket", "revision": "r2", "date": "2027-01-01", "sentence": "A bracket for 50 kg"}, "status": "failed", "counts": {}, "requirements": [
    {"id": "R1", "text": "Bending stress: 90 MPa <= 138", "plain": "Is it strong enough?", "status": "verified_imported", "method": "sigma = 6 F L / (b t^2)", "result": {"value": 90.0, "limit": 138.0, "op": "<=", "unit": "MPa", "assumes": "half of a symmetric part"}},
    {"id": "R2", "text": "Sag: 2 mm <= 1; WARNING: modes across the cut are not found", "status": "failed", "method": "", "result": {"value": 2.0, "limit": 1.0, "op": "<=", "unit": "mm"}},
    {"id": "R3", "text": "Lasts ten years", "status": "unverified", "result": {"why": "needs a bench test"}}], "limits_of_this_record": ["Nothing here replaces a bench test."]}


def test_page_outside_the_app():
    page = R.to_html(S.seal(REC), [{"ok": True, "text": "digest matches"}])
    plain = html.unescape(re.sub(r"(?s)<style>.*?</style>|<[^>]+>", " ", page))
    assert "1 check of 2 fails" in plain and "90 MPa, at most 138 MPa allowed" in plain and "half of a symmetric part" in plain and "modes across the cut" in plain
    assert "Still open" in plain and "needs a bench test" in plain and "Evidence record" in plain
    digest = S.seal(REC)["seal"]["digest"]
    assert digest not in page and " ".join(plain.split()).endswith(f"Seal {digest[:12]}, in full in sealed_record.json")          # the seal is the last thing on the page; the whole of it is in the record's file
    assert page.count(":root{--bg:#fff") == 2 and "--bg:#000" not in page and not re.search(r'(?:src|href)="https?:', page) and "r2" not in plain.split("Evidence record")[0]


def test_page_of_a_run_says_what_the_window_says(tmp_path):
    """same names, same count, same answers as phlasma.app.checks gives the window for the same folder"""
    import json
    import pytest
    C = pytest.importorskip("phlasma.app.checks")
    passed = {"value": 1.0, "limit": 1.0, "op": ">=", "unit": "pass"}
    rec = S.seal({**REC, "design": {"name": "c_clamp", "revision": "r1"}, "status": "verified", "requirements": [
        {"id": "R1", "text": "Mechanism check 'mobility' passes", "status": "verified_imported", "method": "sweep", "result": passed},
        {"id": "R2", "text": "Mechanism check 'walls' passes", "status": "verified_imported", "method": "sweep", "result": passed},
        {"id": "R3", "text": "hand torque makes the force wanted: 4167 N >= 2000", "status": "verified_imported", "method": "Th / (0.2 * d) (Shigley 10th ed. eq. 8-27)", "result": {"value": 4166.7, "limit": 2000.0, "op": ">=", "unit": "N"}}]})
    for f, d in (("verify/seal/sealed_record.json", rec), ("verify/work/clash.json", {"checks": {"walls": {"parts": []}}}), ("c_clamp.design.json", {"params": {"Th": 5000.0, "d": 6.0}})):
        (tmp_path / "out" / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "out" / f).write_text(json.dumps(d))
    (tmp_path / "app.json").write_text(json.dumps({"title": "C-clamp", "request": "A clamp"}))
    run = str(tmp_path / "out")
    rows, info = C.load(run, "clamp", {})
    plain = html.unescape(re.sub(r"(?s)<style>.*?</style>|<[^>]+>", " ", R.to_html(rec, run=run)))
    assert len(rows) == 2 and f"{len(rows)} checks" in plain and f"All {len(rows)} checks pass." in plain and info["skipped"] == ["No wall too thin"]
    for c in rows:
        assert c["name"] in plain and c["question"] in plain
    assert plain.split()[0] == "C-clamp:" and "Does the mechanism pass its" not in plain and "= 4167 N" in re.sub(r"\s+", " ", plain)


def test_a_requested_part_names_the_formula_and_not_who_set_the_limit():
    rows = [("strength (main)", "assumed", "FEA, 900 tets: highest von Mises 103.65 MPa outside the support zones at (0, 0, 0) against 276 MPa"), ("wall: bolt tear-out", "assumed", "two shear planes 24.43 mm long (clear distance to the edge, as AISC's tear-out measures it) x 3.00 mm: 1.4 MPa against 0.577 x 276; case main"),
            ("wall: screw strength", "assumed", "M6: 1247 N pull and 206 N shear on 20.1 mm2 = 64 MPa von Mises against class 8.8 yield 640; case main"), ("one valid body", "rule", "1 bodies"), ("mesh convergence (strength)", "rule", "largest change from 10 to 20 tets; limit MY CHOICE"),
            ("wall: holes found", "stated", "round holes that open on the contact face")]
    said = {"stated": "what you asked for", "assumed": "assumed, not asked for", "rule": "a design rule"}
    rec = {"design": {"name": "make"}, "data_handling": {"declared_class": "public-unclassified"}, "traceability": {"input_sha256": {"judge.json": "ab" * 32}}, "status": "verified",
           "requirements": [{"id": f"R{i}", "text": n, "status": "verified_imported", "result": {"value": 2, "limit": 1, "op": ">=", "assumes": "factor 2 is the checks's default for this material" if i == 0 else ""}} for i, (n, _, _) in enumerate(rows)]}
    checks = [{"id": f"R{i}", "name": n, "question": "", "status": "pass", "value": 2, "limit": 1, "op": ">=", "unit": "x", "value_text": "2", "limit_text": "at least 1", "method": m, "source": said[s], "told": {"method": "How it was done.", "sources": [], "assumes": ""}} for i, (n, s, m) in enumerate(rows)]
    page = R.to_html(S.seal(rec), rows=checks, about=("Bracket", ""))
    plain = " ".join(html.unescape(re.sub(r"(?s)<style>.*?</style>|<[^>]+>", " ", page)).split())
    for bad in ("a design rule", "not asked for", "checks's", "public-unclassified", "ab" * 32, "MY CHOICE", "; case"):
        assert bad not in plain, bad
    for good in ("Shigley ch. 5", "AISC", "ISO 898-1", "factor 2 is our usual one", "The limit is our own; no standard sets one.", "The limit is what you asked for.", "1247 N pull and 206 N shear on 20.1 mm\u00b2 = 64 MPa von Mises, against 640 MPa", "Two shear planes 24.43 mm long \u00d7 3.00 mm: 1.4 MPa, against 0.577 \u00d7 276 MPa"):
        assert good in plain, (good, plain)


def test_a_number_keeps_its_comma_and_stays_with_its_fraction_and_unit():
    assert R.readable("It holds 2000 N.") == "It holds 2,000\u00a0N."
    assert R.readable("a 1 1/4 in hole, 25 kg") == "a 1\u00a01/4\u00a0in hole, 25\u00a0kg"
    assert R.readable("ISO 2768-m, 2 Jan 2027, A-1000 N") == "ISO 2768-m, 2 Jan 2027, A-1000\u00a0N"          # names and years are no amounts
