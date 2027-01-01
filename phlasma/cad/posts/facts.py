"""Controller facts for the post-processors. CONTROLLERS[id] = {"name", "family", "cfg", "facts"}:
cfg    numbers and switches the writer, reader and validator use
facts  field -> Fact(rule, verified, source, note), one per rule the post relies on. verified=True means the rule was read in the cited document on
       1 Jan 2027; False means the maker's text could not be opened (or contradicts itself), and the post prints that field in the file header.

OWN CHOICES, not maker data, are marked "own choice" in the rule text: arc budget, dwell time, smoothing tolerances, rapid feed for Marlin."""
from __future__ import annotations

from typing import NamedTuple


class Fact(NamedTuple):
    rule: str
    verified: bool
    source: str = ""
    note: str = ""


# ---------------------------------------------------------------- sources (all opened 1 Jan 2027 unless the text says otherwise)
GRBL_C = "Grbl v1.1 source, gcode.c (gnea/grbl master), https://github.com/gnea/grbl/blob/master/grbl/gcode.c"
GRBL_P = "Grbl v1.1 source, protocol.h / protocol.c, https://github.com/gnea/grbl/blob/master/grbl/protocol.h"
GRBL_A = "Grbl v1.1 source, motion_control.c (mc_arc), https://github.com/gnea/grbl/blob/master/grbl/motion_control.c"
GRBL_D = "Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md"
GRBL_J = "Grbl v1.1 Jogging, https://github.com/gnea/grbl/blob/master/doc/markdown/jogging.md"
GRBL_I = "Grbl v1.1 Interface, https://github.com/gnea/grbl/blob/master/doc/markdown/interface.md"
GRBL_S = "Grbl v1.1 Settings, https://github.com/gnea/grbl/blob/master/doc/markdown/settings.md"
HAL_R = "grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md"
HAL_C = "grblHAL core gcode.c / protocol.h, https://github.com/grblHAL/core/blob/master/gcode.c"
FLU_W = "FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes"
FLU_C = "FluidNC source GCode.cpp / Protocol.h, https://github.com/bdring/FluidNC/blob/main/FluidNC/src/GCode.cpp"
LC_G = "LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html"
LC_O = "LinuxCNC G-Code Overview (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/overview.html"
LC_M = "LinuxCNC M-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/m-code.html"
TO_F = "Tormach G-Code Formatting Reference, https://tormach.com/g-code-formatting-reference"
TO_P = "Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines"
M3 = "Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf"
M4 = "Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf"
FA_O = "FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136"
FA_P = "FANUC Series 30i/31i/32i-B Parameter Manual B-64490EN/03, SlideShare preview (pages 1-88 only), https://www.slideshare.net/slideshow/b-64490-en03/15400188"
HA_D = ("Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, "
        "https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf")
HA_W = "Haas Automation G187 page, https://www.haascnc.com/service/codes-settings.type=gcode.machine=mill.value=G187.html"
SI_F = ("SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, "
        "https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf")
SI_J = ("SINUMERIK 840D sl/828D Job Planning, Programming Manual 03/2013, 6FC5398-2BP40-3BA1, "
        "https://cache.industry.siemens.com/dl/files/038/70265038/att_80019/v1/PGAsl_0313_en_en-US.pdf")
SI_M = ("SINUMERIK Mold-Making with 3- to 5-Axis Simultaneous Milling, Manual 09/2018, "
        "https://cache.industry.siemens.com/dl/files/409/109762409/att_968156/v1/SIN_WF5_0918_en-US.pdf")
HE_K = ("HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), "
        "https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf")
HE_C = ("HEIDENHAIN TNC 640 Programming of Machining Cycles 10/2022 (34059x-17), "
        "https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/zyklen_bearbeitung/1303406-22.pdf")
MA = "Marlin G-code docs, https://marlinfw.org/docs/gcode/"
MA_C = "Marlin Configuration_adv.h (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/Configuration_adv.h"
MA_S = "Marlin G2_G3.cpp (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/src/gcode/motion/G2_G3.cpp"

ARC_BUDGET = 0.002      # mm, own choice: start/end radius mismatch the writer allows itself everywhere; equals the tightest documented limit (Mach3)


def emc_arc_limit(r):
    """Grbl and LinuxCNC family: error when the mismatch is > 0.5 mm, or > 0.005 mm and > 0.1 % of the radius"""
    return max(0.005, min(0.5, 0.001 * r))


def arc_limit(cid, r):
    """documented mismatch limit for a radius (mm), or ARC_BUDGET where no limit could be read"""
    lim = CONTROLLERS[cid]["cfg"]["arc_limit"]
    return ARC_BUDGET if lim is None else (emc_arc_limit(r) if lim == "emc" else lim)


F = Fact
V, U = True, False
_NO_UNIT = "feed in mm/min, one decimal (own choice); modal"
_BUD = f"own budget {ARC_BUDGET} mm"


def _iso(**kw):
    """defaults of the RS274-type posts"""
    c = {"dec": 4, "point": False, "two_digit": False, "line_max": 256, "comment": "()", "upper": False, "n_max": None, "percent": False, "o_digits": 0,
         "g43": True, "m6": True, "cycles": True, "ij_code": "G91.1", "arc_limit": "emc", "retract": "G53 G0 Z0", "surface": None, "flood": "M8",
         "mist": "M7", "end": "M30", "one_m": False, "lower_ok": True, "dwell": "G4 P{:g}", "peck_clear": 0.2, "count_code_only": False, "ext": ".nc"}
    c.update(kw)
    return c


_G_RS = {0, 1, 2, 3, 4, 10, 17, 18, 19, 20, 21, 28, 30, 40, 41, 42, 43, 49, 53, 54, 55, 56, 57, 58, 59, 61, 64, 73, 80, 81, 82, 83, 85, 86, 89, 90, 91,
         91.1, 90.1, 92, 92.1, 93, 94, 98, 99}
_G_GRBL = {0, 1, 2, 3, 4, 10, 17, 18, 19, 20, 21, 28, 28.1, 30, 30.1, 38.2, 38.3, 38.4, 38.5, 40, 43.1, 49, 53, 54, 55, 56, 57, 58, 59, 61, 80, 90, 91,
           91.1, 92, 92.1, 93, 94}
_M_STD = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 30}
_SPLIT = ("no tool changer code is emitted: post_files() writes one file per tool (default). tool_change='pause' writes one file with M0 stops, usable only "
          "with tools of equal preset length")

CONTROLLERS = {
    "grbl": {
        "name": "Grbl 1.1", "family": "rs274",
        "cfg": _iso(line_max=79, g43=False, m6=False, cycles=False, retract=None, count_code_only=True, n_max=10000000, g_ok=_G_GRBL, m_ok=_M_STD - {6}),
        "facts": {
            "program_frame": F("no % and no O number (both unsupported); ends M30", V, GRBL_P, "'%' feature is a TODO in protocol.c; M2/M30 in commands.md"),
            "tool_change": F("M6 is not in the supported list; " + _SPLIT, V, GRBL_D,
                             "a jog is only accepted in Idle or Jog state (jogging.md), so Z cannot be re-zeroed during an M0 stop"),
            "length_offset": F("no G43 H; only G43.1/G49 exist. Zero Z for each tool's file", V, GRBL_D),
            "cycles": F("no canned cycles: G81/G83 written out as G0/G1", V, GRBL_D, "motion modes are G0 G1 G2 G3 G38.x G80 only"),
            "arc_format": F("G2/G3 with I J incremental from the start (G91.1 is the only mode)", V, GRBL_D),
            "full_circle": F("end point = start point with I J is a full circle", V, GRBL_A),
            "helix": F("Z word on G2/G3", V, GRBL_C),
            "arc_tol": F("error 33 when |r_end - r_start| > 0.5 mm, or > 0.005 mm and > 0.1 % of r", V, GRBL_C),
            "numbers": F("decimal point optional; 4 decimals (own choice)", V, GRBL_C),
            "line": F("79 characters after spaces and comments are removed (LINE_BUFFER_SIZE 80 with terminator)", V, GRBL_P),
            "comment": F("( ) and ; are stripped before parsing; lower case is raised to upper", V, GRBL_P),
            "line_numbers": F("N up to 10,000,000, optional (off)", V, GRBL_C),
            "work_offset": F("G54 to G59", V, GRBL_D),
            "retract": F("G0 to safe Z in the work system; no G53/G28 because many Grbl machines are not homed", V, GRBL_D, "own choice; retract='machine' writes G53 G0 Z-1"),
            "coolant": F("M8 flood, M9 off; M7 mist only when compiled in (ENABLE_M7)", V, GRBL_C),
            "dwell": F("G4 P in seconds", V, GRBL_I),
            "path_mode": F("no G64; cornering is the junction deviation setting $11", V, GRBL_S),
            "feed": F(_NO_UNIT, V, GRBL_D)}},
    "linuxcnc": {
        "name": "LinuxCNC", "family": "rs274",
        "cfg": _iso(surface="g64", peck_clear=0.254, n_max=None, g_ok=_G_RS, m_ok=_M_STD | {48, 49, 60}),
        "facts": {
            "program_frame": F("M2/M30 ends the file, % lines optional (not written)", V, LC_O),
            "tool_change": F("T n M6; the spindle is stopped after M6, coolant is not, so M9 is written first", V, LC_M),
            "length_offset": F("M6 does not change the length offset: G43 H n after it", V, LC_M),
            "cycles": F("G81, G83 with R Q, G98; G83 re-enters to 0.254 mm above the last depth", V, LC_G),
            "arc_format": F("G2/G3 X Y I J, incremental centre (G91.1 written)", V, LC_G),
            "full_circle": F("end point = start point with I J", V, LC_G),
            "helix": F("Z word on G2/G3", V, LC_G),
            "arc_tol": F("error when |r_end - r_start| > 0.5 mm, or > 0.005 mm and > 0.1 % of r", V, LC_G),
            "numbers": F("decimal point optional; 4 decimals (own choice)", V, LC_O),
            "line": F("256 characters", V, LC_O),
            "comment": F("( ) or ; to the end of the line", V, LC_O),
            "line_numbers": F("optional; the manual advises against them (off)", V, LC_O),
            "work_offset": F("G54 to G59.3", V, LC_G),
            "retract": F("G53 G0 Z0: machine zero, so the machine must be homed with Z0 at the top", V, LC_G),
            "coolant": F("M7 mist, M8 flood, M9 off", V, LC_M),
            "dwell": F("G4 P in seconds", V, LC_G),
            "path_mode": F("G64 P- Q-: P max deviation, Q collinear merge, in program units", V, LC_G, "values are own choice"),
            "feed": F(_NO_UNIT, V, LC_G)}},
    "pathpilot": {
        "name": "Tormach PathPilot (mill)", "family": "rs274",
        "cfg": _iso(surface="g64_inch", n_max=99999999, no_percent=True, no_semicolon=True, g_ok=_G_RS | {37, 54.1, 59.1, 59.2, 59.3},
                    m_ok=_M_STD | {48, 49, 60}),
        "facts": {
            "program_frame": F("no $ or % at the beginning or end; ends M30", V, TO_P),
            "tool_change": F("T n M06 on one line", V, TO_P, "the page recommends a G30 before the change; not written because G30 moves all axes: G53 G0 Z0 instead"),
            "length_offset": F("G43 H n", V, TO_P),
            "cycles": F("G81, G83 (retract to R), G98; G80 also cancels the motion mode, so G0/G1 is written again", V, TO_P),
            "arc_format": F("G2/G3 X Y I J, G91.1 written", V, TO_P),
            "full_circle": F("end point = start point with I J", U, LC_G, "LinuxCNC rule; Tormach says it shares LinuxCNC code but the G02 page does not say it"),
            "helix": F("Z word on G2/G3 ('circular or helical arc')", V, TO_P),
            "arc_tol": F("LinuxCNC limit assumed: 0.5 mm, or 0.005 mm and 0.1 % of r", U, LC_G, "no tolerance on Tormach's own G02/G03 page"),
            "numbers": F("decimal point optional; 4 decimals (own choice)", V, TO_F),
            "line": F("256 characters, program up to 999,999 lines", V, TO_F),
            "comment": F("( ); the end-of-block character ; should not be used", V, TO_P),
            "line_numbers": F("N 0 to 99,999,999, optional (off)", V, TO_F),
            "work_offset": F("G54 to G59.3, G54.1 P1 to P500", V, TO_P),
            "retract": F("G53 G0 Z0", V, TO_P),
            "coolant": F("M7 mist, M8 flood, M9 off", V, TO_P),
            "dwell": F("G4 P in seconds", V, TO_P),
            "path_mode": F("G64 P Q, which must be specified in inch units: written between G20 and G21 at the start", V, TO_P, "values are own choice"),
            "feed": F(_NO_UNIT, V, TO_P)}},
    "mach3": {
        "name": "Mach3 Mill", "family": "rs274",
        "cfg": _iso(arc_limit=0.002, surface="g64_plain", n_max=99999, g_ok=_G_RS | {68, 69}, m_ok=_M_STD | {48, 49, 98, 99}),
        "facts": {
            "program_frame": F("no frame needed (% starts a comment line); ends M30", V, M3),
            "tool_change": F("T n M6: runs the M6Start/M6End macros, or does nothing if changes are set to be ignored in Config>Logic", V, M3),
            "length_offset": F("G43 H n", V, M3),
            "cycles": F("G81, G83 with R Q, G98; G83 re-enters 'backed off a bit' (amount not given)", V, M3),
            "arc_format": F("G2/G3 X Y I J; IJ mode is a setup option, so G91.1 (incremental) is written", V, M3),
            "full_circle": F("the end point may equal the current point", V, M3),
            "helix": F("Z word on G2/G3", V, M3),
            "arc_tol": F("error when |r_end - r_start| > 0.002 mm (0.0002 in)", V, M3),
            "numbers": F("decimal point optional; 4 decimals (own choice)", V, M3),
            "line": F("256 characters", V, M3),
            "comment": F("( ), not nested; // to the end of the line", V, M3),
            "line_numbers": F("N 0 to 99999, optional (off)", V, M3),
            "work_offset": F("G54 to G59, G59 P n", V, M3),
            "retract": F("G53 G0 Z0, needs G0 or G1 active", V, M3),
            "coolant": F("M8 flood, M7 mist, M9 off", U, M3, "the manual contradicts itself: its M-code table says M7 mist / M8 flood, section 10.8.4 says the opposite"),
            "dwell": F("G4 P in seconds", U, M3, "depends on the option 'G04 Dwell param in Milliseconds' in Config>Logic: check it"),
            "path_mode": F("G64 constant velocity, no tolerance word", V, M3),
            "feed": F(_NO_UNIT, V, M3)}},
    "mach4": {
        "name": "Mach4 Mill", "family": "rs274",
        "cfg": _iso(arc_limit=None, surface="g64_plain", retract="G53 G0 Z0.0", peck_clear=0.25, point=True, one_m=True, dwell="G4 P{:.1f}", g_ok=_G_RS | {9, 15, 16, 52, 65, 68, 69},
                    m_ok=_M_STD | {48, 49, 98, 99}),
        "facts": {
            "program_frame": F("no frame needed; M30 must be followed by a line end, % after it is ignored (written)", V, M4),
            "tool_change": F("T n M6", V, M4),
            "length_offset": F("G43 H n with the Z move", V, M4),
            "cycles": F("G81, G83 X Y Z R Q F, G98; G83 clearance is parameter 5115, default 0.25 mm", V, M4),
            "arc_format": F("G2/G3 X Y I J; centre mode is a setting, so G91.1 (incremental) is written", V, M4),
            "full_circle": F("end point = start point with I J", U, M4, "not stated in the guide"),
            "helix": F("adding the third axis gives a helix", V, M4),
            "arc_tol": F("no limit given; " + _BUD, U, M4),
            "numbers": F("decimal point highly recommended (X1. = X1), always written", V, M4),
            "line": F("no limit given; 256 kept as in Mach3", U, M4),
            "comment": F("( )", U, M4, "only shown in a macro alarm example"),
            "line_numbers": F("optional (off)", V, M4),
            "work_offset": F("G54 and up", V, M4),
            "retract": F("G53 G0 Z0", V, M4),
            "coolant": F("M7 mist, M8 flood, M9 off", V, M4),
            "dwell": F("G4 P: milliseconds without a decimal point, seconds with one: always written with one", V, M4),
            "path_mode": F("G64 constant velocity, no tolerance word", V, M4),
            "feed": F(_NO_UNIT + "; one M code per block", V, M4)}},
    "fanuc": {
        "name": "FANUC 30i/31i/32i-B style", "family": "fanuc",
        "cfg": _iso(dec=3, point=True, two_digit=True, upper=True, percent=True, o_digits=4, ij_code=None, arc_limit=None, retract="G28", n_max=99999,
                    lower_ok=False, line_max=80, dwell="G04 X{:.1f}", surface="aicc",
                    g_ok=(_G_RS - {90.1, 91.1, 92.1}) | {5.1, 9, 15, 16, 52, 65, 68, 69, 74, 76, 84, 87, 88}, m_ok=_M_STD | {19, 29, 98, 99}),
        "facts": {
            "program_frame": F("% / O nnnn / ... / M30 / %", U, FA_O, "O number and M02/M30 read there; the % tape marks are convention, not in the preview"),
            "tool_change": F("T nn M06", U, FA_O, "M codes belong to the machine builder"),
            "length_offset": F("G43 H nn", U, FA_O, "G43/G49 read in the G code list; the H format page is outside the preview"),
            "cycles": F("G81, G83 with R Q, G98", U, FA_O, "G81/G83/G98 are in the G code list; word format and re-entry clearance are outside the preview"),
            "arc_format": F("G02/G03 X Y I J, always incremental from the start", V, FA_O),
            "full_circle": F("X Y omitted or equal to the start point with I J is 360 degrees", V, FA_O),
            "helix": F("third axis on G02/G03. F is the speed along the arc only when parameter 1403#5 (HTG) = 0", V, FA_O),
            "arc_tol": F("alarm PS0020 above parameter 3410, a machine setting; " + _BUD, U, FA_O, "the parameter's default could not be read"),
            "numbers": F("IS-B: 0.001 mm, so 3 decimals. A number without a point counts least input increments (X10 = 0.010 mm) unless 3401#0 DPI = 1: a point is "
                         "always written", V, FA_P, "increment table in " + FA_O),
            "line": F("80 characters kept (own choice)", U, FA_O, "no limit in the pages that could be read"),
            "comment": F("( ) in capitals", U, FA_O, "comment rules are outside the preview"),
            "line_numbers": F("N up to 5 digits, optional (off)", V, FA_O),
            "work_offset": F("G54 to G59", V, FA_O),
            "retract": F("G91 G28 Z0. then G90", U, FA_O, "G28 and G91 are in the G code list; the format page is outside the preview"),
            "coolant": F("M08 on, M09 off", U, FA_O, "M codes belong to the machine builder"),
            "dwell": F("G04 X in seconds with a decimal point", U, FA_O, "G04 is in the G code list; the unit page is outside the preview"),
            "path_mode": F("nothing written by default; aicc=True writes G05.1 Q1 / Q0", U, FA_O, "G05.1 = AI contour control is listed; the Q1 format is outside the preview"),
            "feed": F(_NO_UNIT + ", with a decimal point", V, FA_O)}},
    "haas": {
        "name": "Haas mill (NGC)", "family": "fanuc",
        "cfg": _iso(dec=3, point=True, two_digit=True, upper=True, percent=True, o_digits=5, ij_code=None, arc_limit=None, retract="G53 G00 Z0.", n_max=99999,
                    lower_ok=False, line_max=80, one_m=True, dwell="G04 P{:.1f}", surface="g187",
                    g_ok=(_G_RS - {90.1, 91.1, 92.1}) | {9, 12, 13, 52, 65, 68, 69, 74, 76, 77, 84, 103, 154, 187},
                    m_ok=_M_STD | {19, 31, 33, 88, 89, 97, 98, 99}),
        "facts": {
            "program_frame": F("% / O nnnnn (five digits) / ... / M30 / %", V, HA_D),
            "tool_change": F("T n M06", V, HA_D),
            "length_offset": F("G43 H nn, H must equal T (alarm 332 with Setting 15 on)", V, HA_D),
            "cycles": F("G81, G83 with R Q (Q not together with I J K), G98; re-entry clearance is a setting", V, HA_D),
            "arc_format": F("G02/G03 X Y I J from the start point; the I J method is the preferred one", V, HA_D),
            "full_circle": F("I J without an end point", V, HA_D),
            "helix": F("Z on G02/G03", V, HA_D),
            "arc_tol": F("no limit found; " + _BUD, U, HA_D, "haascnc.com refuses automated reading (403)"),
            "numbers": F("3 metric decimals, a decimal point on every value", U, HA_D, "examples always carry a point; the rule page could not be opened"),
            "line": F("80 characters kept (own choice)", U, HA_D),
            "comment": F("( )", V, HA_D),
            "line_numbers": F("N optional (off)", V, HA_D),
            "work_offset": F("G54 to G59", V, HA_D),
            "retract": F("G53 G00 Z0.: machine zero, ignores the tool length offset", V, HA_D),
            "coolant": F("M08 on, M09 off; one M code per block", V, HA_D),
            "dwell": F("G04 P in seconds with a decimal point", U, HA_D, "only the cycle dwell P1.5 = 1.5 seconds is stated"),
            "path_mode": F("G187 P n E n: P1 rough, P2 medium, P3 finish, E max corner rounding", U, HA_W, "seen as a search excerpt of this page; the page itself returned 403"),
            "feed": F(_NO_UNIT + ", with a decimal point", V, HA_D)}},
    "siemens": {
        "name": "SINUMERIK 840D sl / 828D", "family": "siemens",
        "cfg": {"dec": 4, "line_max": 512, "comment": ";", "arc_limit": None, "upper": False, "lower_ok": True, "surface": "cycle832", "peck_clear": 0.2,
                "cycles": True, "m6": True, "g43": False, "n_max": None, "ext": ".MPF",
                "g_ok": {0, 1, 2, 3, 4, 9, 17, 18, 19, 40, 41, 42, 53, 54, 55, 56, 57, 60, 64, 70, 71, 75, 90, 91, 94, 95, 153, 500, 601, 641, 642, 645, 700, 710}
                | set(range(505, 600)),
                "m_ok": {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 17, 30}},
        "facts": {
            "program_frame": F("file NAME.MPF, no O number; ends M30", V, SI_F),
            "tool_change": F("T n M6", V, SI_F),
            "length_offset": F("D1 activates the tool's edge data (length); there is no G43 H", V, SI_F),
            "cycles": F("MCALL CYCLE81(...) / CYCLE83(...), then one X Y block per hole, MCALL alone to cancel; spindle and feed before the call", V, SI_J,
                        "how CYCLE83 divides the last pecks and its automatic re-entry distance are not stated"),
            "arc_format": F("G2/G3 X Y I J, incremental from the start by default", V, SI_F),
            "full_circle": F("centre without an end point is a full circle", V, SI_F),
            "helix": F("Z on G2/G3, TURN= for extra turns (not used: full turns are written as two halves)", V, SI_F),
            "arc_tol": F("machine data; " + _BUD, U, SI_F, "alarm 14040 and its machine data: the diagnostics manual could not be opened"),
            "numbers": F("decimal point optional; 4 decimals (own choice)", V, SI_F),
            "line": F("512 characters with comment and line end", V, SI_F),
            "comment": F("; to the end of the block", V, SI_F),
            "line_numbers": F("N optional (off)", V, SI_F),
            "work_offset": F("G54 to G57, G505 to G599", V, SI_F),
            "retract": F("G0 G53 Z0 D0 (zero offset and tool length off)", V, SI_F),
            "coolant": F("M8 on, M9 off", V, SI_F, "M8 in the manual's examples; assigned by the machine builder"),
            "dwell": F("G4 F in seconds, in its own block", V, SI_F),
            "path_mode": F("CYCLE832(tolerance, technology, 1): _ROUGH, _SEMIFIN, _FINISH; CYCLE832(0,_OFF,1) to deselect; G64 otherwise", V, SI_M, "values are own choice"),
            "feed": F(_NO_UNIT + "; G710 makes F mm/min", V, SI_F)}},
    "heidenhain": {
        "name": "HEIDENHAIN TNC 640 Klartext", "family": "klartext",
        "cfg": {"dec": 4, "line_max": 250, "comment": ";", "arc_limit": 0.016, "min_r": 0.016, "upper": False, "lower_ok": False, "surface": "cycle32", "peck_clear": 0.2,
                "cycles": True, "m6": True, "g43": False, "n_max": None, "ext": ".H"},
        "facts": {
            "program_frame": F("0 BEGIN PGM name MM ... END PGM name MM, every block numbered; BLK FORM 0.1/0.2 for the blank; M30", V, HE_K),
            "tool_change": F("TOOL CALL n Z S rpm", V, HE_K),
            "length_offset": F("length compensation is active as soon as the tool is called", V, HE_K),
            "cycles": F("CYCL DEF 200 (drilling) and 205 (universal pecking), called with M99 on each hole; re-entry distance is Q258/Q259", V, HE_C),
            "arc_format": F("CC X Y absolute centre, then C X Y DR+/DR-", V, HE_K),
            "full_circle": F("C with the end point equal to the start point", V, HE_K),
            "helix": F("CC, then CP IPA (incremental angle) IZ DR", V, HE_K),
            "arc_tol": F("start and end must lie on the circle; input tolerance at most 0.016 mm (circleDeviation, no. 200901). The writer keeps " + _BUD, V, HE_K,
                         "the setting on a given machine can be lower"),
            "numbers": F("signed values, 4 decimals", V, HE_C, "input ranges are given to 4 decimals"),
            "line": F("250 characters kept (own choice)", U, HE_K, "no NC block limit found; structuring blocks take 252"),
            "comment": F("; text, last character not ~", V, HE_K),
            "line_numbers": F("consecutive from 0", V, HE_K),
            "work_offset": F("the active preset; preset=n writes CYCL DEF 247 Q339", V, HE_C),
            "retract": F("M140 MB MAX in a positioning block: along the tool axis to the travel limit", V, HE_K),
            "coolant": F("M8 on, M9 off, M13 = spindle and coolant", V, HE_K),
            "dwell": F("CYCL DEF 9.0 DWELL TIME / 9.1 DWELL s", V, HE_C),
            "path_mode": F("CYCL DEF 32.0 TOLERANCE / 32.1 T / 32.2 HSC-MODE:0 (finish) or 1 (rough)", V, HE_C, "values are own choice"),
            "feed": F("F in mm/min, one decimal (own choice); FMAX is rapid for that block only", V, HE_K)}},
    "marlin": {
        "name": "Marlin 2.1 (CNC mode)", "family": "marlin",
        "cfg": {"dec": 4, "line_max": 95, "comment": ";", "arc_limit": None, "upper": False, "lower_ok": False, "surface": None, "peck_clear": 0.2, "cycles": False,
                "m6": False, "g43": False, "n_max": None, "ext": ".gcode", "g_ok": {0, 1, 2, 3, 4, 17, 20, 21, 53, 54, 55, 56, 57, 58, 59, 90, 91, 92},
                "m_ok": {0, 1, 3, 4, 5, 7, 8, 9, 117, 400}},
        "facts": {
            "program_frame": F("no frame. M30 is NOT program end: it deletes an SD file, so the file ends with M5", V, MA + "M030.html"),
            "tool_change": F("T selects an extruder, so none is written; " + _SPLIT, V, MA + "M000-M001.html",
                             "T0-T7 is listed as 'Select or Report Tool'; M0 is ignored without an LCD or EMERGENCY_PARSER"),
            "length_offset": F("none. Zero Z for each tool's file", V, MA),
            "cycles": F("no canned cycles: written out as G0/G1", V, MA),
            "arc_format": F("G2/G3 X Y I J incremental (ARC_SUPPORT)", V, MA + "G002-G003.html"),
            "full_circle": F("I J with X Y omitted or equal to the start", V, MA + "G002-G003.html"),
            "helix": F("Z interpolated over the arc", V, MA + "G002-G003.html"),
            "arc_tol": F("the end point is not checked; the arc is cut into 0.1 to 1 mm segments; " + _BUD, V, MA_S),
            "numbers": F("decimal point optional; 4 decimals (own choice)", V, MA),
            "line": F("MAX_CMD_SIZE 96", V, MA_C),
            "comment": F("; only: ( ) needs PAREN_COMMENTS, off by default. Lower case needs GCODE_CASE_INSENSITIVE, off by default", V, MA_C),
            "line_numbers": F("none (N belongs to the serial checksum protocol)", U, MA),
            "work_offset": F("none written: G54 needs CNC_COORDINATE_SYSTEMS, off by default. Zero the axes first", V, MA_C),
            "retract": F("G0 to safe Z; never G28, which homes", V, MA + "G028.html"),
            "coolant": F("M7/M8/M9 need COOLANT_CONTROL, off by default", V, MA_C),
            "dwell": F("G4 S in seconds", V, MA + "G004.html"),
            "path_mode": F("none", V, MA),
            "feed": F("G0 and G1 share one F unless G0_FEEDRATE is set, and motion codes are not modal: G0 carries rapid_feed (own choice), every line its G code", V, MA_C)}},
}


def _variant(base, name, cfg, facts):
    b = CONTROLLERS[base]
    return {"name": name, "family": b["family"], "cfg": {**b["cfg"], **cfg}, "facts": {**b["facts"], **facts}}


CONTROLLERS["grblhal"] = _variant("grbl", "grblHAL", dict(
    line_max=256, cycles=True, g_ok=_G_GRBL | {5, 5.1, 43, 50, 51, 73, 81, 82, 83, 85, 86, 89, 98, 99, 59.1, 59.2, 59.3}, m_ok=_M_STD | {48, 49, 60, 61}), {
    "program_frame": F("no frame written; ends M30", V, HAL_R),
    "tool_change": F("M6 depends on driver and configuration, so it is not used; " + _SPLIT, V, HAL_R),
    "length_offset": F("G43 H is driver dependent, so it is not used. Zero Z for each tool's file", V, HAL_R),
    "cycles": F("G81, G83, G98 supported", V, HAL_R, "word formats as LinuxCNC; re-entry clearance not stated"),
    "arc_format": F("G2/G3 with I J incremental (G91.1)", V, HAL_R), "full_circle": F("end point = start point with I J", V, HAL_C), "helix": F("fully supported", V, HAL_R),
    "arc_tol": F("same test as Grbl: 0.5 mm, or 0.005 mm and 0.1 % of r", V, HAL_C),
    "line": F("256 characters", V, HAL_C), "numbers": F("decimal point optional; 4 decimals (own choice)", V, HAL_C),
    "comment": F("( ) and ;", V, "grblHAL core protocol.c, https://github.com/grblHAL/core/blob/master/protocol.c"),
    "line_numbers": F("N up to 10,000,000, optional (off)", V, HAL_C), "work_offset": F("G54 to G59.3", V, HAL_R),
    "coolant": F("M7, M8, M9", V, HAL_R), "dwell": F("G4 P in seconds", U, HAL_R, "G4 is listed; the unit is taken from Grbl"),
    "path_mode": F("G61 only; no G64", V, HAL_R), "feed": F(_NO_UNIT, V, HAL_R)})
CONTROLLERS["fluidnc"] = _variant("grbl", "FluidNC", dict(line_max=255, g_ok=_G_GRBL | {38.6, 38.7, 38.8, 38.9, 59.1, 59.2, 59.3}, m_ok=_M_STD | {61}), {
    "program_frame": F("no frame written; ends M30 (not required)", V, FLU_W),
    "tool_change": F("M6 T n exists, but on a standard build it selects a spindle; a tool changer needs custom firmware. " + _SPLIT, V, FLU_W),
    "length_offset": F("G43 H is not supported, only G43.1 Z. Zero Z for each tool's file", V, FLU_W),
    "cycles": F("none listed: written out as G0/G1", V, FLU_W),
    "arc_format": F("G2/G3 with I J offsets", V, FLU_W), "full_circle": F("end point = start point with I J", V, FLU_C), "helix": F("a Z value gives a helix", V, FLU_W),
    "arc_tol": F("error 33; same test as Grbl: 0.5 mm, or 0.005 mm and 0.1 % of r", V, FLU_C),
    "line": F("255 characters (LINE_BUFFER_SIZE 256)", V, FLU_C), "comment": F("( ) and ;", V, FLU_W),
    "numbers": F("decimal point optional; 4 decimals (own choice)", V, FLU_W),
    "line_numbers": F("N optional (off)", V, FLU_W), "work_offset": F("G54 to G59.3", V, FLU_W),
    "retract": F("G0 to safe Z in the work system (own choice); retract='machine' writes G53 G0 Z-1 as in the wiki, after homing", V, FLU_W),
    "coolant": F("M7 mist, M8 flood, M9 off", V, FLU_W), "dwell": F("G4 P in seconds", V, FLU_W),
    "path_mode": F("no G64; junction_deviation_mm in the config", V, FLU_W), "feed": F(_NO_UNIT, V, FLU_W)})

FIELDS = list(CONTROLLERS["grbl"]["facts"])
ALIASES = {"tormach": "pathpilot", "haas_ngc": "haas", "sinumerik": "siemens", "840d": "siemens", "828d": "siemens", "klartext": "heidenhain", "tnc640": "heidenhain"}


def resolve(controller):
    c = str(controller).lower()
    c = ALIASES.get(c, c)
    if c not in CONTROLLERS:
        raise KeyError(f"unknown controller {controller!r}; known: {', '.join(CONTROLLERS)}")
    return c


def unverified(cid):
    return [k for k, f in CONTROLLERS[cid]["facts"].items() if not f.verified]


def facts_markdown():
    """the per-controller tables of docs/benchmarks/cam_posts.md"""
    out = []
    for cid, c in CONTROLLERS.items():
        out += [f"### {c['name']} (`{cid}`)", "", "| Field | Rule used | Status | Source |", "|---|---|---|---|"]
        for k, f in c["facts"].items():
            src = f.source + (f". {f.note}" if f.note else "")
            out.append(f"| {k} | {f.rule} | {'verified' if f.verified else '**unverified**'} | {src} |".replace("|r_end - r_start|", "abs(r_end - r_start)"))
        out.append("")
    return "\n".join(out)
