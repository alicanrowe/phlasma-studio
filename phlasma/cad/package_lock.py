"""An order package is only good for the CAD it was made from. `write` puts package_lock.json in the package: a hash of every CAD source file the exporters
read and of every file the shop, the printer or the builder gets. `check` refuses the package when one of them differs, is gone, or is new.

python -m phlasma.cad.package_lock PACKAGE [--cad DIR]     exit 1 and one line per reason when the package must not be ordered from
The hash is of the whole source file, so a changed comment also asks for a new package: making one again is cheap, a wrong plate is not."""
import ast
import hashlib
import json
import os
import sys
from pathlib import Path

NAME = "package_lock.json"
DATA = (".json", ".csv", ".brep", ".step", ".stl")


def digest(path):
    """sha256; line ends of text do not count, so a checkout on another system gives the same value"""
    b = Path(path).read_bytes()
    return hashlib.sha256(b if b"\0" in b else b.replace(b"\r\n", b"\n")).hexdigest()


def sources(cad, entries, path=("kit",)):
    """every file under cad that the entry scripts import (also through each other, also inside functions), and the data files they name"""
    cad = Path(cad)
    roots, todo, seen = [cad, *[cad / p for p in path]], [cad / e for e in entries], {}
    while todo:
        f = todo.pop()
        rel = f.relative_to(cad).as_posix()
        if rel in seen:
            continue
        if not f.is_file():
            raise FileNotFoundError(f"CAD source {rel} is not in {cad}")
        seen[rel] = digest(f)
        if f.suffix != ".py":
            continue
        for n in ast.walk(ast.parse(f.read_text())):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
            if isinstance(n, ast.ImportFrom) and n.module:
                names += [f"{n.module}.{a.name}" for a in n.names]
            for m in names:
                for r in roots:
                    for c in (r / (m.replace(".", "/") + ".py"), r / m.replace(".", "/") / "__init__.py"):
                        if c.is_file():
                            todo.append(c)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.endswith(DATA) and "\n" not in n.value and len(n.value) < 200:
                todo += [c for c in (f.parent / n.value, cad / n.value) if c.is_file()][:1]
    return dict(sorted(seen.items()))


def contents(package, watch):
    """{path: hash} of every file in the watched folders and of the watched files"""
    package, out = Path(package), {}
    for w in watch:
        p = package / w
        fs = [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file() and "superseded" not in x.relative_to(package).parts and "__pycache__" not in x.parts)
        out.update({f.relative_to(package).as_posix(): digest(f) for f in fs})
    return out


def write(package, cad, entries, watch, path=("kit",), cad_sources=None, **note):
    """cad_sources: hashes taken before the export began, when the CAD folder may have moved on since. note may hold failed=[checks that did not pass], which makes check refuse
    the package, and leave_out=[names of files the exporters themselves write into the CAD folder]: those are results, not sources"""
    missing = [w for w in watch if not (Path(package) / w).exists()]
    if missing:
        raise FileNotFoundError(f"not in the package: {', '.join(missing)}")
    d = dict(what="what this order package was made from; python -m phlasma.cad.package_lock refuses it when anything differs", **note, entries=list(entries), path=list(path), watch=list(watch),
             cad=cad_sources or sources(cad, entries, path), files=contents(package, watch))
    (Path(package) / NAME).write_text(json.dumps(d, indent=1) + "\n")
    return d


def _diff(was, now, old, new, gone):
    return [f"{k}: {old}" for k in was if k in now and now[k] != was[k]] + [f"{k}: {gone}" for k in was if k not in now] + [f"{k}: {new}" for k in now if k not in was]


def check(package, cad=None):
    """[reason] why the package must not be used; empty when it is the package of this CAD. Without cad only the package's own files are compared, and that is said by the caller"""
    f = Path(package) / NAME
    if not f.is_file():
        return [f"{NAME}: missing, so nobody can tell which CAD this package was made from"]
    d = json.loads(f.read_text())
    if not d.get("cad") or not d.get("files"):
        return [f"{NAME}: names no CAD sources or no files"]
    out = _diff(d["files"], contents(package, [w for w in d["watch"] if (Path(package) / w).exists()]), "changed after the package was made", "not made with the package", "is missing from the package")
    if cad is not None:
        try:
            now = {k: v for k, v in sources(cad, d["entries"], d["path"]).items() if Path(k).name not in d.get("leave_out", ())}
        except (FileNotFoundError, SyntaxError) as e:
            return out + [f"CAD cannot be compared: {e}"]
        out += _diff(d["cad"], now, "CAD changed since the package was made", "CAD now also uses this file", "CAD no longer uses this file")
    return out + [f"made with open failures: {x}" for x in d.get("failed", [])]


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="phlasma.cad.package_lock")
    ap.add_argument("package")
    ap.add_argument("--cad")
    a = ap.parse_args(argv)
    bad = check(a.package, a.cad and os.path.abspath(a.cad))
    for b in bad:
        print("REFUSED", b)
    print(f"{len(bad)} reason(s) not to order from {a.package}" if bad else f"package matches {'its CAD' if a.cad else 'its own lock; the CAD was NOT compared (give --cad)'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
