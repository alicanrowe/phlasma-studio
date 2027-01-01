# Post-processors (`cam_posts`)

**Not run on any machine.** Everything below compares text with text: a `cam.Program` is written for a control, read back by a separate reader
and compared move by move. Nobody has loaded these files on a control, in simulation or in metal. Code: `phlasma/cad/cam_posts.py` (interface),
`phlasma/cad/posts/` (facts, writers, readers, checks); tests: `tests/test_cam_posts.py`.

```python
from phlasma.cad import cam_posts as P
text  = P.post(prog, "haas", stock=(-44, -29, -6, 44, 29, 0), coolant="flood")   # text, or PostError
files = P.post_files(prog, "grbl")                                               # {name: text}, one file per tool
P.validate(text, "haas")                                                         # [] or [{"line", "code", "msg"}]
P.read_back(text, "haas")                                                        # moves as cam.parse_gcode gives them
```

## Measured (1 Jan 2027, `python -m pytest tests/test_cam_posts.py -s`)

Largest distance between an end point, start point or arc centre in the Program and the same point read back from the text. Move type, arc direction,
spindle, tool and operation tag match on every move; feeds match to 0.05 mm/min (one decimal is written).

| Controls | Number grid | Bracket (1951 moves, 45 arcs, 4 pecked holes) | 3D raster (over 5000 mostly slanted lines, helices, drilling) | 600 random arcs, R 0.05 to 400: worst start/end radius mismatch |
|---|---|---|---|---|
| grbl, grblhal, fluidnc, linuxcnc, pathpilot, mach3, mach4, siemens, marlin | 0.0001 mm | 0.00007 mm | 0.00005 mm | 0.00018 mm |
| heidenhain | 0.0001 mm | 0.00007 mm | 0.00005 mm | 0.00017 mm |
| fanuc, haas | 0.001 mm | 0.00069 mm | 0.00050 mm | 0.00100 mm |

Gate: 0.001 mm on positions; arc mismatch at most the smaller of the control's documented limit and 0.002 mm (Mach3's limit, the tightest found).
The writer picks the arc centre from the grid points next to the true centre so the two radii agree; an arc that is wrong in the Program is refused.

What the round trip cannot show: that a rule in the tables is right for a given machine, or an error shared by writer and reader because both follow
the same table. For Grbl, LinuxCNC and Mach3, `cam.parse_gcode` (written earlier, without these tables) is a second reader and finds the same cutting length.

## Traps found in the manuals

- **Grbl, jogging:** a jog is accepted only in Idle or Jog state, so Z cannot be zeroed again during an M0 stop. Several tools therefore become one file per
  tool; `tool_change="pause"` exists for tools with equal preset length. grblHAL and FluidNC are split too, because M6 there depends on the build.
- **Marlin:** M30 deletes an SD file, so it is never written. `S` is PWM 0 to 255 unless `CUTTER_POWER_UNIT` is set to RPM. G0 and G1 share one feed.
- **PathPilot:** G64's tolerance must be given in inches, so it is written between G20 and G21. `%` should not be used.
- **Mach3:** its manual contradicts itself on coolant (M7 mist / M8 flood in the table, the opposite in 10.8.4), and G4's unit is a setting. Arc limit 0.002 mm.
- **Mach4:** G4 P is milliseconds without a decimal point and seconds with one.
- **FANUC:** a number without a decimal point counts 0.001 mm steps (unless the calculator-type parameter is set). G91.1 is not the arc-centre mode there.
  With parameter 1403#5 = 0 the feed on a helix is along the arc only, so the tool moves faster than F.
- **LinuxCNC:** M6 does not change the length offset and does not stop coolant.

## Choices that are mine, not a maker's

Spindle dwell 2 s; smoothing tolerance 0.05 mm rough and 0.01 mm finish; retract with G0 to safe Z on Grbl types (many are not homed), to machine zero
elsewhere; Marlin rapid feed 3000 mm/min; 4 decimals where no limit is given; peck re-entry 0.2 mm where the manual gives none.

## Missing

Sources not opened: FANUC's operator and parameter manuals beyond the public preview pages, Haas Automation's own pages (refuse automated reading; a Haas
distributor's 2026 manual was used), the SINUMERIK diagnostics manual (arc tolerance machine data), Tormach's arc tolerance. Those fields are marked below and
printed in every file header. Not supported: 4th and 5th axis, cutter compensation, tapping, G18/G19 arcs, sub-programs, inch output, probing.

## Rules per control

"verified" = read in the cited text on 1 Jan 2027. It does not mean tested on the control.

### Grbl 1.1 (`grbl`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | no % and no O number (both unsupported); ends M30 | verified | Grbl v1.1 source, protocol.h / protocol.c, https://github.com/gnea/grbl/blob/master/grbl/protocol.h. '%' feature is a TODO in protocol.c; M2/M30 in commands.md |
| tool_change | M6 is not in the supported list; no tool changer code is emitted: post_files() writes one file per tool (default). tool_change='pause' writes one file with M0 stops, usable only with tools of equal preset length | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md. a jog is only accepted in Idle or Jog state (jogging.md), so Z cannot be re-zeroed during an M0 stop |
| length_offset | no G43 H; only G43.1/G49 exist. Zero Z for each tool's file | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md |
| cycles | no canned cycles: G81/G83 written out as G0/G1 | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md. motion modes are G0 G1 G2 G3 G38.x G80 only |
| arc_format | G2/G3 with I J incremental from the start (G91.1 is the only mode) | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md |
| full_circle | end point = start point with I J is a full circle | verified | Grbl v1.1 source, motion_control.c (mc_arc), https://github.com/gnea/grbl/blob/master/grbl/motion_control.c |
| helix | Z word on G2/G3 | verified | Grbl v1.1 source, gcode.c (gnea/grbl master), https://github.com/gnea/grbl/blob/master/grbl/gcode.c |
| arc_tol | error 33 when abs(r_end - r_start) > 0.5 mm, or > 0.005 mm and > 0.1 % of r | verified | Grbl v1.1 source, gcode.c (gnea/grbl master), https://github.com/gnea/grbl/blob/master/grbl/gcode.c |
| numbers | decimal point optional; 4 decimals (own choice) | verified | Grbl v1.1 source, gcode.c (gnea/grbl master), https://github.com/gnea/grbl/blob/master/grbl/gcode.c |
| line | 79 characters after spaces and comments are removed (LINE_BUFFER_SIZE 80 with terminator) | verified | Grbl v1.1 source, protocol.h / protocol.c, https://github.com/gnea/grbl/blob/master/grbl/protocol.h |
| comment | ( ) and ; are stripped before parsing; lower case is raised to upper | verified | Grbl v1.1 source, protocol.h / protocol.c, https://github.com/gnea/grbl/blob/master/grbl/protocol.h |
| line_numbers | N up to 10,000,000, optional (off) | verified | Grbl v1.1 source, gcode.c (gnea/grbl master), https://github.com/gnea/grbl/blob/master/grbl/gcode.c |
| work_offset | G54 to G59 | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md |
| retract | G0 to safe Z in the work system; no G53/G28 because many Grbl machines are not homed | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md. own choice; retract='machine' writes G53 G0 Z-1 |
| coolant | M8 flood, M9 off; M7 mist only when compiled in (ENABLE_M7) | verified | Grbl v1.1 source, gcode.c (gnea/grbl master), https://github.com/gnea/grbl/blob/master/grbl/gcode.c |
| dwell | G4 P in seconds | verified | Grbl v1.1 Interface, https://github.com/gnea/grbl/blob/master/doc/markdown/interface.md |
| path_mode | no G64; cornering is the junction deviation setting $11 | verified | Grbl v1.1 Settings, https://github.com/gnea/grbl/blob/master/doc/markdown/settings.md |
| feed | feed in mm/min, one decimal (own choice); modal | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md |

### LinuxCNC (`linuxcnc`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | M2/M30 ends the file, % lines optional (not written) | verified | LinuxCNC G-Code Overview (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/overview.html |
| tool_change | T n M6; the spindle is stopped after M6, coolant is not, so M9 is written first | verified | LinuxCNC M-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/m-code.html |
| length_offset | M6 does not change the length offset: G43 H n after it | verified | LinuxCNC M-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/m-code.html |
| cycles | G81, G83 with R Q, G98; G83 re-enters to 0.254 mm above the last depth | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| arc_format | G2/G3 X Y I J, incremental centre (G91.1 written) | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| full_circle | end point = start point with I J | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| helix | Z word on G2/G3 | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| arc_tol | error when abs(r_end - r_start) > 0.5 mm, or > 0.005 mm and > 0.1 % of r | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| numbers | decimal point optional; 4 decimals (own choice) | verified | LinuxCNC G-Code Overview (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/overview.html |
| line | 256 characters | verified | LinuxCNC G-Code Overview (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/overview.html |
| comment | ( ) or ; to the end of the line | verified | LinuxCNC G-Code Overview (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/overview.html |
| line_numbers | optional; the manual advises against them (off) | verified | LinuxCNC G-Code Overview (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/overview.html |
| work_offset | G54 to G59.3 | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| retract | G53 G0 Z0: machine zero, so the machine must be homed with Z0 at the top | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| coolant | M7 mist, M8 flood, M9 off | verified | LinuxCNC M-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/m-code.html |
| dwell | G4 P in seconds | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |
| path_mode | G64 P- Q-: P max deviation, Q collinear merge, in program units | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html. values are own choice |
| feed | feed in mm/min, one decimal (own choice); modal | verified | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html |

### Tormach PathPilot (mill) (`pathpilot`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | no $ or % at the beginning or end; ends M30 | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| tool_change | T n M06 on one line | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines. the page recommends a G30 before the change; not written because G30 moves all axes: G53 G0 Z0 instead |
| length_offset | G43 H n | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| cycles | G81, G83 (retract to R), G98; G80 also cancels the motion mode, so G0/G1 is written again | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| arc_format | G2/G3 X Y I J, G91.1 written | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| full_circle | end point = start point with I J | **unverified** | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html. LinuxCNC rule; Tormach says it shares LinuxCNC code but the G02 page does not say it |
| helix | Z word on G2/G3 ('circular or helical arc') | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| arc_tol | LinuxCNC limit assumed: 0.5 mm, or 0.005 mm and 0.1 % of r | **unverified** | LinuxCNC G-Codes (stable docs, updated 2026-12-30), https://linuxcnc.org/docs/stable/html/gcode/g-code.html. no tolerance on Tormach's own G02/G03 page |
| numbers | decimal point optional; 4 decimals (own choice) | verified | Tormach G-Code Formatting Reference, https://tormach.com/g-code-formatting-reference |
| line | 256 characters, program up to 999,999 lines | verified | Tormach G-Code Formatting Reference, https://tormach.com/g-code-formatting-reference |
| comment | ( ); the end-of-block character ; should not be used | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| line_numbers | N 0 to 99,999,999, optional (off) | verified | Tormach G-Code Formatting Reference, https://tormach.com/g-code-formatting-reference |
| work_offset | G54 to G59.3, G54.1 P1 to P500 | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| retract | G53 G0 Z0 | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| coolant | M7 mist, M8 flood, M9 off | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| dwell | G4 P in seconds | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |
| path_mode | G64 P Q, which must be specified in inch units: written between G20 and G21 at the start | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines. values are own choice |
| feed | feed in mm/min, one decimal (own choice); modal | verified | Tormach PathPilot Post Processor Guidelines, https://knowledgebase.tormach.com/8l/pathpilot-post-processor-guidelines |

### Mach3 Mill (`mach3`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | no frame needed (% starts a comment line); ends M30 | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| tool_change | T n M6: runs the M6Start/M6End macros, or does nothing if changes are set to be ignored in Config>Logic | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| length_offset | G43 H n | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| cycles | G81, G83 with R Q, G98; G83 re-enters 'backed off a bit' (amount not given) | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| arc_format | G2/G3 X Y I J; IJ mode is a setup option, so G91.1 (incremental) is written | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| full_circle | the end point may equal the current point | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| helix | Z word on G2/G3 | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| arc_tol | error when abs(r_end - r_start) > 0.002 mm (0.0002 in) | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| numbers | decimal point optional; 4 decimals (own choice) | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| line | 256 characters | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| comment | ( ), not nested; // to the end of the line | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| line_numbers | N 0 to 99999, optional (off) | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| work_offset | G54 to G59, G59 P n | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| retract | G53 G0 Z0, needs G0 or G1 active | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| coolant | M8 flood, M7 mist, M9 off | **unverified** | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf. the manual contradicts itself: its M-code table says M7 mist / M8 flood, section 10.8.4 says the opposite |
| dwell | G4 P in seconds | **unverified** | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf. depends on the option 'G04 Dwell param in Milliseconds' in Config>Logic: check it |
| path_mode | G64 constant velocity, no tolerance word | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |
| feed | feed in mm/min, one decimal (own choice); modal | verified | Using Mach3Mill, Rev 1.84-A2, https://www.machsupport.com/wp-content/uploads/2013/02/Mach3Mill_1.84.pdf |

### Mach4 Mill (`mach4`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | no frame needed; M30 must be followed by a line end, % after it is ignored (written) | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| tool_change | T n M6 | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| length_offset | G43 H n with the Z move | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| cycles | G81, G83 X Y Z R Q F, G98; G83 clearance is parameter 5115, default 0.25 mm | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| arc_format | G2/G3 X Y I J; centre mode is a setting, so G91.1 (incremental) is written | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| full_circle | end point = start point with I J | **unverified** | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf. not stated in the guide |
| helix | adding the third axis gives a helix | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| arc_tol | no limit given; own budget 0.002 mm | **unverified** | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| numbers | decimal point highly recommended (X1. = X1), always written | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| line | no limit given; 256 kept as in Mach3 | **unverified** | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| comment | ( ) | **unverified** | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf. only shown in a macro alarm example |
| line_numbers | optional (off) | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| work_offset | G54 and up | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| retract | G53 G0 Z0 | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| coolant | M7 mist, M8 flood, M9 off | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| dwell | G4 P: milliseconds without a decimal point, seconds with one: always written with one | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| path_mode | G64 constant velocity, no tolerance word | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |
| feed | feed in mm/min, one decimal (own choice); modal; one M code per block | verified | Mach4 Mill Programming Guide, Version 1.1 Build 3775 (2014), https://www.machsupport.com/wp-content/uploads/2014/05/Mill%20GCode%20Programming.pdf |

### FANUC 30i/31i/32i-B style (`fanuc`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | % / O nnnn / ... / M30 / % | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. O number and M02/M30 read there; the % tape marks are convention, not in the preview |
| tool_change | T nn M06 | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. M codes belong to the machine builder |
| length_offset | G43 H nn | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. G43/G49 read in the G code list; the H format page is outside the preview |
| cycles | G81, G83 with R Q, G98 | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. G81/G83/G98 are in the G code list; word format and re-entry clearance are outside the preview |
| arc_format | G02/G03 X Y I J, always incremental from the start | verified | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136 |
| full_circle | X Y omitted or equal to the start point with I J is 360 degrees | verified | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136 |
| helix | third axis on G02/G03. F is the speed along the arc only when parameter 1403#5 (HTG) = 0 | verified | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136 |
| arc_tol | alarm PS0020 above parameter 3410, a machine setting; own budget 0.002 mm | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. the parameter's default could not be read |
| numbers | IS-B: 0.001 mm, so 3 decimals. A number without a point counts least input increments (X10 = 0.010 mm) unless 3401#0 DPI = 1: a point is always written | verified | FANUC Series 30i/31i/32i-B Parameter Manual B-64490EN/03, SlideShare preview (pages 1-88 only), https://www.slideshare.net/slideshow/b-64490-en03/15400188. increment table in FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136 |
| line | 80 characters kept (own choice) | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. no limit in the pages that could be read |
| comment | ( ) in capitals | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. comment rules are outside the preview |
| line_numbers | N up to 5 digits, optional (off) | verified | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136 |
| work_offset | G54 to G59 | verified | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136 |
| retract | G91 G28 Z0. then G90 | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. G28 and G91 are in the G code list; the format page is outside the preview |
| coolant | M08 on, M09 off | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. M codes belong to the machine builder |
| dwell | G04 X in seconds with a decimal point | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. G04 is in the G code list; the unit page is outside the preview |
| path_mode | nothing written by default; aicc=True writes G05.1 Q1 / Q0 | **unverified** | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136. G05.1 = AI contour control is listed; the Q1 format is outside the preview |
| feed | feed in mm/min, one decimal (own choice); modal, with a decimal point | verified | FANUC Series 30i/31i/32i-B Operator's Manual B-64484EN/03, SlideShare preview (pages 1-70 only), https://www.slideshare.net/slideshow/b-64484-en03/15400136 |

### Haas mill (NGC) (`haas`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | % / O nnnnn (five digits) / ... / M30 / % | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| tool_change | T n M06 | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| length_offset | G43 H nn, H must equal T (alarm 332 with Setting 15 on) | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| cycles | G81, G83 with R Q (Q not together with I J K), G98; re-entry clearance is a setting | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| arc_format | G02/G03 X Y I J from the start point; the I J method is the preferred one | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| full_circle | I J without an end point | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| helix | Z on G02/G03 | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| arc_tol | no limit found; own budget 0.002 mm | **unverified** | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf. haascnc.com refuses automated reading (403) |
| numbers | 3 metric decimals, a decimal point on every value | **unverified** | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf. examples always carry a point; the rule page could not be opened |
| line | 80 characters kept (own choice) | **unverified** | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| comment | ( ) | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| line_numbers | N optional (off) | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| work_offset | G54 to G59 | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| retract | G53 G00 Z0.: machine zero, ignores the tool length offset | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| coolant | M08 on, M09 off; one M code per block | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |
| dwell | G04 P in seconds with a decimal point | **unverified** | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf. only the cycle dwell P1.5 = 1.5 seconds is stated |
| path_mode | G187 P n E n: P1 rough, P2 medium, P3 finish, E max corner rounding | **unverified** | Haas Automation G187 page, https://www.haascnc.com/service/codes-settings.type=gcode.machine=mill.value=G187.html. seen as a search excerpt of this page; the page itself returned 403 |
| feed | feed in mm/min, one decimal (own choice); modal, with a decimal point | verified | Haas Mill Programming Manual, Productivity Inc (a Haas Factory Outlet, not Haas Automation itself), revised 06/26, https://productivity.com/wp-content/uploads/2025/10/Mill-Programming-2026.pdf |

### SINUMERIK 840D sl / 828D (`siemens`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | file NAME.MPF, no O number; ends M30 | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| tool_change | T n M6 | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| length_offset | D1 activates the tool's edge data (length); there is no G43 H | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| cycles | MCALL CYCLE81(...) / CYCLE83(...), then one X Y block per hole, MCALL alone to cancel; spindle and feed before the call | verified | SINUMERIK 840D sl/828D Job Planning, Programming Manual 03/2013, 6FC5398-2BP40-3BA1, https://cache.industry.siemens.com/dl/files/038/70265038/att_80019/v1/PGAsl_0313_en_en-US.pdf. how CYCLE83 divides the last pecks and its automatic re-entry distance are not stated |
| arc_format | G2/G3 X Y I J, incremental from the start by default | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| full_circle | centre without an end point is a full circle | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| helix | Z on G2/G3, TURN= for extra turns (not used: full turns are written as two halves) | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| arc_tol | machine data; own budget 0.002 mm | **unverified** | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf. alarm 14040 and its machine data: the diagnostics manual could not be opened |
| numbers | decimal point optional; 4 decimals (own choice) | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| line | 512 characters with comment and line end | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| comment | ; to the end of the block | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| line_numbers | N optional (off) | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| work_offset | G54 to G57, G505 to G599 | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| retract | G0 G53 Z0 D0 (zero offset and tool length off) | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| coolant | M8 on, M9 off | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf. M8 in the manual's examples; assigned by the machine builder |
| dwell | G4 F in seconds, in its own block | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |
| path_mode | CYCLE832(tolerance, technology, 1): _ROUGH, _SEMIFIN, _FINISH; CYCLE832(0,_OFF,1) to deselect; G64 otherwise | verified | SINUMERIK Mold-Making with 3- to 5-Axis Simultaneous Milling, Manual 09/2018, https://cache.industry.siemens.com/dl/files/409/109762409/att_968156/v1/SIN_WF5_0918_en-US.pdf. values are own choice |
| feed | feed in mm/min, one decimal (own choice); modal; G710 makes F mm/min | verified | SINUMERIK 840D sl/828D Fundamentals, Programming Manual 03/2013, 6FC5398-1BP40-3BA1, https://cache.industry.siemens.com/dl/files/554/74475554/att_56792/v1/PGsl_0313_en_en-US.pdf |

### HEIDENHAIN TNC 640 Klartext (`heidenhain`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | 0 BEGIN PGM name MM ... END PGM name MM, every block numbered; BLK FORM 0.1/0.2 for the blank; M30 | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| tool_change | TOOL CALL n Z S rpm | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| length_offset | length compensation is active as soon as the tool is called | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| cycles | CYCL DEF 200 (drilling) and 205 (universal pecking), called with M99 on each hole; re-entry distance is Q258/Q259 | verified | HEIDENHAIN TNC 640 Programming of Machining Cycles 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/zyklen_bearbeitung/1303406-22.pdf |
| arc_format | CC X Y absolute centre, then C X Y DR+/DR- | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| full_circle | C with the end point equal to the start point | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| helix | CC, then CP IPA (incremental angle) IZ DR | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| arc_tol | start and end must lie on the circle; input tolerance at most 0.016 mm (circleDeviation, no. 200901). The writer keeps own budget 0.002 mm | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf. the setting on a given machine can be lower |
| numbers | signed values, 4 decimals | verified | HEIDENHAIN TNC 640 Programming of Machining Cycles 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/zyklen_bearbeitung/1303406-22.pdf. input ranges are given to 4 decimals |
| line | 250 characters kept (own choice) | **unverified** | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf. no NC block limit found; structuring blocks take 252 |
| comment | ; text, last character not ~ | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| line_numbers | consecutive from 0 | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| work_offset | the active preset; preset=n writes CYCL DEF 247 Q339 | verified | HEIDENHAIN TNC 640 Programming of Machining Cycles 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/zyklen_bearbeitung/1303406-22.pdf |
| retract | M140 MB MAX in a positioning block: along the tool axis to the travel limit | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| coolant | M8 on, M9 off, M13 = spindle and coolant | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |
| dwell | CYCL DEF 9.0 DWELL TIME / 9.1 DWELL s | verified | HEIDENHAIN TNC 640 Programming of Machining Cycles 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/zyklen_bearbeitung/1303406-22.pdf |
| path_mode | CYCL DEF 32.0 TOLERANCE / 32.1 T / 32.2 HSC-MODE:0 (finish) or 1 (rough) | verified | HEIDENHAIN TNC 640 Programming of Machining Cycles 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/zyklen_bearbeitung/1303406-22.pdf. values are own choice |
| feed | F in mm/min, one decimal (own choice); FMAX is rapid for that block only | verified | HEIDENHAIN TNC 640 Klartext Programming User's Manual 10/2022 (34059x-17), https://content.heidenhain.de/doku/tnc_guide/pdf_files/TNC640/34059x-17/bhb/892903-2B.pdf |

### Marlin 2.1 (CNC mode) (`marlin`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | no frame. M30 is NOT program end: it deletes an SD file, so the file ends with M5 | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/M030.html |
| tool_change | T selects an extruder, so none is written; no tool changer code is emitted: post_files() writes one file per tool (default). tool_change='pause' writes one file with M0 stops, usable only with tools of equal preset length | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/M000-M001.html. T0-T7 is listed as 'Select or Report Tool'; M0 is ignored without an LCD or EMERGENCY_PARSER |
| length_offset | none. Zero Z for each tool's file | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/ |
| cycles | no canned cycles: written out as G0/G1 | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/ |
| arc_format | G2/G3 X Y I J incremental (ARC_SUPPORT) | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/G002-G003.html |
| full_circle | I J with X Y omitted or equal to the start | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/G002-G003.html |
| helix | Z interpolated over the arc | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/G002-G003.html |
| arc_tol | the end point is not checked; the arc is cut into 0.1 to 1 mm segments; own budget 0.002 mm | verified | Marlin G2_G3.cpp (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/src/gcode/motion/G2_G3.cpp |
| numbers | decimal point optional; 4 decimals (own choice) | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/ |
| line | MAX_CMD_SIZE 96 | verified | Marlin Configuration_adv.h (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/Configuration_adv.h |
| comment | ; only: ( ) needs PAREN_COMMENTS, off by default. Lower case needs GCODE_CASE_INSENSITIVE, off by default | verified | Marlin Configuration_adv.h (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/Configuration_adv.h |
| line_numbers | none (N belongs to the serial checksum protocol) | **unverified** | Marlin G-code docs, https://marlinfw.org/docs/gcode/ |
| work_offset | none written: G54 needs CNC_COORDINATE_SYSTEMS, off by default. Zero the axes first | verified | Marlin Configuration_adv.h (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/Configuration_adv.h |
| retract | G0 to safe Z; never G28, which homes | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/G028.html |
| coolant | M7/M8/M9 need COOLANT_CONTROL, off by default | verified | Marlin Configuration_adv.h (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/Configuration_adv.h |
| dwell | G4 S in seconds | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/G004.html |
| path_mode | none | verified | Marlin G-code docs, https://marlinfw.org/docs/gcode/ |
| feed | G0 and G1 share one F unless G0_FEEDRATE is set, and motion codes are not modal: G0 carries rapid_feed (own choice), every line its G code | verified | Marlin Configuration_adv.h (bugfix-2.1.x), https://github.com/MarlinFirmware/Marlin/blob/bugfix-2.1.x/Marlin/Configuration_adv.h |

### grblHAL (`grblhal`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | no frame written; ends M30 | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| tool_change | M6 depends on driver and configuration, so it is not used; no tool changer code is emitted: post_files() writes one file per tool (default). tool_change='pause' writes one file with M0 stops, usable only with tools of equal preset length | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| length_offset | G43 H is driver dependent, so it is not used. Zero Z for each tool's file | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| cycles | G81, G83, G98 supported | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md. word formats as LinuxCNC; re-entry clearance not stated |
| arc_format | G2/G3 with I J incremental (G91.1) | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| full_circle | end point = start point with I J | verified | grblHAL core gcode.c / protocol.h, https://github.com/grblHAL/core/blob/master/gcode.c |
| helix | fully supported | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| arc_tol | same test as Grbl: 0.5 mm, or 0.005 mm and 0.1 % of r | verified | grblHAL core gcode.c / protocol.h, https://github.com/grblHAL/core/blob/master/gcode.c |
| numbers | decimal point optional; 4 decimals (own choice) | verified | grblHAL core gcode.c / protocol.h, https://github.com/grblHAL/core/blob/master/gcode.c |
| line | 256 characters | verified | grblHAL core gcode.c / protocol.h, https://github.com/grblHAL/core/blob/master/gcode.c |
| comment | ( ) and ; | verified | grblHAL core protocol.c, https://github.com/grblHAL/core/blob/master/protocol.c |
| line_numbers | N up to 10,000,000, optional (off) | verified | grblHAL core gcode.c / protocol.h, https://github.com/grblHAL/core/blob/master/gcode.c |
| work_offset | G54 to G59.3 | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| retract | G0 to safe Z in the work system; no G53/G28 because many Grbl machines are not homed | verified | Grbl v1.1 Commands, https://github.com/gnea/grbl/blob/master/doc/markdown/commands.md. own choice; retract='machine' writes G53 G0 Z-1 |
| coolant | M7, M8, M9 | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| dwell | G4 P in seconds | **unverified** | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md. G4 is listed; the unit is taken from Grbl |
| path_mode | G61 only; no G64 | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |
| feed | feed in mm/min, one decimal (own choice); modal | verified | grblHAL core README (build 20261212), https://github.com/grblHAL/core/blob/master/README.md |

### FluidNC (`fluidnc`)

| Field | Rule used | Status | Source |
|---|---|---|---|
| program_frame | no frame written; ends M30 (not required) | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| tool_change | M6 T n exists, but on a standard build it selects a spindle; a tool changer needs custom firmware. no tool changer code is emitted: post_files() writes one file per tool (default). tool_change='pause' writes one file with M0 stops, usable only with tools of equal preset length | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| length_offset | G43 H is not supported, only G43.1 Z. Zero Z for each tool's file | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| cycles | none listed: written out as G0/G1 | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| arc_format | G2/G3 with I J offsets | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| full_circle | end point = start point with I J | verified | FluidNC source GCode.cpp / Protocol.h, https://github.com/bdring/FluidNC/blob/main/FluidNC/src/GCode.cpp |
| helix | a Z value gives a helix | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| arc_tol | error 33; same test as Grbl: 0.5 mm, or 0.005 mm and 0.1 % of r | verified | FluidNC source GCode.cpp / Protocol.h, https://github.com/bdring/FluidNC/blob/main/FluidNC/src/GCode.cpp |
| numbers | decimal point optional; 4 decimals (own choice) | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| line | 255 characters (LINE_BUFFER_SIZE 256) | verified | FluidNC source GCode.cpp / Protocol.h, https://github.com/bdring/FluidNC/blob/main/FluidNC/src/GCode.cpp |
| comment | ( ) and ; | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| line_numbers | N optional (off) | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| work_offset | G54 to G59.3 | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| retract | G0 to safe Z in the work system (own choice); retract='machine' writes G53 G0 Z-1 as in the wiki, after homing | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| coolant | M7 mist, M8 flood, M9 off | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| dwell | G4 P in seconds | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| path_mode | no G64; junction_deviation_mm in the config | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
| feed | feed in mm/min, one decimal (own choice); modal | verified | FluidNC wiki, Supported Gcodes, http://wiki.fluidnc.com/en/features/supported_gcodes |
