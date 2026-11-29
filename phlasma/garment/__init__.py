"""Garment module: 2D patterns sewn and draped on a mannequin or a hand form. Verbs: drape, glove."""


def _drape(job, out, log, **o):
    from .drape import drape
    return drape(job, out, log, **o)


def _glove(job, out, log, **o):
    from .glove import glove
    return glove(job, out, log, **o)


VERBS = {"drape": _drape, "glove": _glove}
