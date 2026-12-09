"""phlasma.robot: a plain-language problem in, a buildable robot out.

    phlasma robot interview "water my 2.4 m by 1.2 m raised bed every morning, no mains power"   -> spec + open questions
    phlasma robot make job.json --out run/     problem or spec -> judged design -> CAD (STEP/STL/DXF) -> bought-parts BOM
                                               -> assembly guide -> control software -> sim run -> sealed evidence record
    phlasma robot rejudge run/ --parts new.json   re-pick parts from an updated data set and say what got better or worse
    phlasma robot parts [add file | parse text]   the open parts data set (any real part, described by performance)

Nothing is built or bench tested: the judge is a validated physics simulation plus closed-form checks, and bought parts
carry their data source and how far it was checked. See docs/robot/README.md."""
from .verbs import VERBS  # noqa: F401
