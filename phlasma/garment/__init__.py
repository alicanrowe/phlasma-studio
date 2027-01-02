"""Garment module: 2D patterns sewn and draped on a mannequin or a hand form. Verbs: coat, cut_pieces, drape, glove, and from
body measurements alone: vest, skirt (block.py)."""


def _cut_pieces(job, out, log, **o):
    from .cutready import cut_verb
    return cut_verb(job, out, log, **o)


def _drape(job, out, log, **o):
    from .drape import drape
    return drape(job, out, log, **o)


def _glove(job, out, log, **o):
    from .glove import glove
    return glove(job, out, log, **o)


def _coat(job, out, log, **o):
    from .parts.coat import coat_verb
    return coat_verb(job, out, log, **o)


def _vest(job, out, log, **o):
    from .block import vest
    return vest(job, out, log, **o)


def _skirt(job, out, log, **o):
    from .block import skirt
    return skirt(job, out, log, **o)


VERBS = {"coat": _coat, "cut_pieces": _cut_pieces, "drape": _drape, "glove": _glove, "vest": _vest, "skirt": _skirt}
