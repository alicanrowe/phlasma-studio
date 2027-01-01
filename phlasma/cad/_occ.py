"""Package-wide OpenCascade bindings by module name. build123d up to 0.14 brings them as `OCP`; 0.15 replaced that package with `nanocct` (same module, class
and `_s` static names for everything used through here). occ("gp") returns the one build123d itself uses, so its shapes are accepted."""
import functools
import importlib


@functools.lru_cache(None)
def _root():
    from build123d import Solid
    return "nanocct" if "nanocct" in type(Solid.make_box(1, 1, 1).wrapped).__module__ else "OCP"


def occ(name):
    return importlib.import_module(f"{_root()}.{name}")
