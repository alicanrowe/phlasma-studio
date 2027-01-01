"""Post-processors for cam.Program: GRBL 1.1, grblHAL, FluidNC, LinuxCNC, Tormach PathPilot, Mach3, Mach4, FANUC style, Haas NGC, SINUMERIK 840D sl/828D,
HEIDENHAIN Klartext, Marlin. Implementation in phlasma/cad/posts/. NOT RUN ON ANY MACHINE: every file says so in its header.

    post(prog, "haas", stock=(-40, -25, -6, 40, 25, 0))      text, or PostError
    post_files(prog, "grbl")                                 {name: text}, one file per tool where the control has no tool change
    validate(text, "haas")                                   [{"line", "code", "msg"}]
    same_program(prog, files, "haas")                        the same list: where the text is not the planned program (feeds and speeds included)
    read_back(text, "haas")                                  {"moves", "tools", "errors", "events"} as cam.parse_gcode gives
    CONTROLLERS["haas"]["facts"]                             rule, verified or not, source

Limits: 3 axes, mm, XY-plane arcs, spindle clockwise, G81/G83 drilling only. A control's machine settings (G28/G53 zero, M6 macro, arc tolerance parameter, peck
clearance) are not visible from here; fields the maker's text could not be opened for are listed as UNVERIFIED in the file header."""
from .posts.check import CODES, same_program, validate
from .posts.facts import ALIASES, ARC_BUDGET, CONTROLLERS, FIELDS, Fact, arc_limit, facts_markdown, resolve, unverified
from .posts.read import program_moves, read_back
from .posts.write import DEFAULTS, DISCLAIMER, PostError, post, post_ex, post_files, split_tools

__all__ = ["ALIASES", "ARC_BUDGET", "CODES", "CONTROLLERS", "DEFAULTS", "DISCLAIMER", "FIELDS", "Fact", "PostError", "arc_limit", "facts_markdown", "post",
           "post_ex", "post_files", "program_moves", "read_back", "resolve", "same_program", "split_tools", "unverified", "validate"]
