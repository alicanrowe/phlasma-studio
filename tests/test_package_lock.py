"""an order package that is older than its CAD, or was touched afterwards, is refused (phlasma.cad.package_lock). The planted faults are the ones r14 shipped with."""
import os

import pytest

from phlasma.cad import package_lock as L


@pytest.fixture
def pair(tmp_path):
    cad, pkg = tmp_path / "cad", tmp_path / "pkg"
    (cad / "kit").mkdir(parents=True)
    (pkg / "scs").mkdir(parents=True)
    (cad / "export.py").write_text("import machine\n")
    (cad / "machine.py").write_text("import json\nfrom pathlib import Path\nT = json.load(open(Path(__file__).parent / 'sizes.json'))\ndef f():\n    import real\n    return real.X\n")
    (cad / "sizes.json").write_text('{"bore": 32.0}')
    (cad / "kit" / "real.py").write_text("X = 1\n")
    (cad / "unrelated.py").write_text("Y = 1\n")
    (pkg / "scs" / "arm.dxf").write_text("circle 32.0\n")
    (pkg / "bom.csv").write_text("item,qty\narm,2\n")
    L.write(pkg, cad, ["export.py"], ["scs", "bom.csv"])
    return cad, pkg


def test_fresh_package_passes_and_follows_imports(pair):
    cad, pkg = pair
    assert L.check(pkg, cad) == []
    assert set(L.sources(cad, ["export.py"])) == {"export.py", "machine.py", "sizes.json", "kit/real.py"}
    (cad / "unrelated.py").write_text("Y = 2\n")
    assert L.check(pkg, cad) == []


@pytest.mark.parametrize("f", ["machine.py", "sizes.json", "kit/real.py"])
def test_package_older_than_its_cad_is_refused(pair, f):
    """the planted fault: the bore changes in the CAD and nobody makes the package again"""
    cad, pkg = pair
    (cad / f).write_text((cad / f).read_text().replace("32.0", "32.15") + "\n")
    bad = L.check(pkg, cad)
    assert len(bad) == 1 and f in bad[0] and "CAD changed" in bad[0]
    assert L.main([str(pkg), "--cad", str(cad)]) == 1


def test_touched_missing_and_stray_files_are_refused(pair):
    cad, pkg = pair
    (pkg / "scs" / "arm.dxf").write_text("circle 30.0\n")
    (pkg / "scs" / "old_arm.dxf").write_text("circle 1\n")
    (pkg / "bom.csv").unlink()
    bad = "\n".join(L.check(pkg, cad))
    assert "scs/arm.dxf: changed" in bad and "scs/old_arm.dxf: not made with" in bad and "bom.csv: is missing" in bad
    (pkg / "scs" / "superseded").mkdir()
    os.rename(pkg / "scs" / "old_arm.dxf", pkg / "scs" / "superseded" / "old_arm.dxf")
    assert "old_arm" not in "\n".join(L.check(pkg, cad))


def test_no_lock_no_cad_or_open_failures_is_refused(pair, tmp_path):
    cad, pkg = pair
    assert "cannot be compared" in L.check(pkg, tmp_path / "nowhere")[0]
    L.write(pkg, cad, ["export.py"], ["scs", "bom.csv"], failed=["scs/arm.dxf: bridge 1.47 under 4.83"])
    assert "bridge 1.47" in L.check(pkg, cad)[0]
    (pkg / L.NAME).unlink()
    assert "missing" in L.check(pkg, cad)[0]
    with pytest.raises(FileNotFoundError):
        L.write(pkg, cad, ["export.py"], ["scs", "nothing"])
