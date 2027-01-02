"""Part families. Each module here has match(spec) -> None | reason and make(spec) -> [Candidate]; see ../CONTRACT.md section 3."""
import importlib
import pkgutil
import re


def families():
    return [importlib.import_module(f"{__name__}.{m.name}") for m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name) if not m.name.startswith("_")]


def candidates(spec):
    out = []
    for f in families():
        if f.match(spec) is None:
            out += f.make(spec)
    if any((spec.get("size_mm") or {}).get(a, {}).get("eq") for a in "xyz") and re.search(r"plate|disc|disk|lid|cover|panel", str(spec.get("name") or "")):
        out = [c for c in out if c["id"] != "round_flanged"] or out          # "a plate 5 mm thick" is 5 mm thick all over: a thin disc whose hub alone is 5 mm high is not what was asked for
    return out


def why_none(spec):
    return "; ".join(f"{f.__name__.rsplit('.', 1)[1]}: {f.match(spec)}" for f in families() if f.match(spec) is not None) or "no part families are installed"
