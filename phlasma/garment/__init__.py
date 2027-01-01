"""Garment module: 2D patterns sewn and draped on a mannequin or a hand form. Verbs: coat, drape, glove."""


def _drape(job, out, log, **o):
    from .drape import drape
    return drape(job, out, log, **o)


def _glove(job, out, log, **o):
    from .glove import glove
    return glove(job, out, log, **o)


def _coat(job, out, log, **o):
    from .parts.coat import coat_verb
    return coat_verb(job, out, log, **o)


VERBS = {"coat": _coat, "drape": _drape, "glove": _glove}
