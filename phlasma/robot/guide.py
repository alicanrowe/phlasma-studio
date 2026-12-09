"""Plain-language assembly guide written from the design: which part goes where, which bolt, how tight, what to measure before moving on,
and a first-power checklist. Every number is read off the design; nothing is generic text with blanks. Output: one HTML page (black
background, text in HTML) and the same steps as Markdown. Times are ranges for a first build by one person with hand tools."""
import html
import os

TORQUE = {"M5": "5 to 6 N m (finger-tight plus a quarter turn on nylon-lock nuts)", "M4": "2.5 to 3 N m", "M3": "1 to 1.2 N m", "M8": "20 to 25 N m"}


def steps(design, spec, info, bom, cfg, sim):
    d, pk, st, dr = design["derived"], design["pick"], design["structure"], design["drives"]
    g = info["geometry"]
    L = info["lengths_mm"]
    mx = pk["motors"]
    gauge = d["gauge_m"] * 1000
    S = []

    def add(title, hours, what, check, parts=(), warn=None):
        S.append({"title": title, "hours": hours, "do": what, "check": check, "parts": list(parts), "warn": warn})
    cust = info["custom"]
    add("Get the parts", (1, 3) if not info["printed"] else (2, 5),
        [f"Order everything in bom.csv. {len(bom['bought'])} bought lines; prices there are estimates, so check each part at its vendor before paying.",
         f"Send the DXF files in cad/dxf/nested to a cutting service (waterjet or laser) in 3/16 in (4.76 mm) 6061 aluminium: {len(cust) - len(info['printed'])} plates.",
         *( [f"Print {', '.join(info['printed'])} from cad/stl in PETG or ASA, 0.2 mm layers, 4 walls, 40 % infill, flat on the largest face."] if info["printed"] else ["You have no printer, so the tool is held by a clamp plate cut from sheet instead of a printed holder."]),
         f"Cut the tubes to length: rails 2 x {L['rail']:.0f} mm, beam {L['beam']:.0f} mm, legs 2 x {L['leg']:.0f} mm, tool column {L['z_column']:.0f} mm, leadscrew {L['leadscrew']:.0f} mm. Deburr every cut."],
        "Measure every cut length against this list; a part more than 1 mm off is re-cut now, not later.", ["bom.csv", "cad/dxf/*.dxf"])
    add("Lay the rails on the bed", (0.5, 1.5),
        [f"Put the two rails on the bed side walls, {gauge:.0f} mm apart centre to centre, parallel, top faces level, fixed every 600 mm.",
         f"Fix the belts later; leave the rail ends free for the end stops."],
        f"Measure the gap at both ends and in the middle: all within 1.5 mm of {gauge:.0f}. Measure both diagonals: within 2 mm of each other.", [pk["rail"]["id"]])
    add("Build the two end carriages", (1, 2),
        [f"Bolt the {pk['wheel']['id']} wheels to each end plate (end_plate_L, end_plate_R) with M5 bolts: 2 wheels, {st['wheelbase_m'] * 1000:.0f} mm apart, flange on the inboard side.",
         f"Bolt the X motor ({mx['X']['id']}) to the outside of each end plate: 4 x M4, shaft through the plate, then fit the {dr['X']['teeth']}-tooth pulley on the shaft with its grub screw on the flat."],
        "The wheel must spin freely with no side play. The pulley must sit level with the belt path.", ["end_plate_L", "end_plate_R", pk["wheel"]["id"]])
    add("Stand the legs and hang the beam", (1, 2),
        [f"Bolt a leg to each end plate on its inside face (4 x M5). The legs stand {L['leg']:.0f} mm tall.",
         f"Slide the beam between the legs at {g['z_bb']:.0f} mm above the rails' ground level and clamp it with the two beam brackets (beam_bracket_L, beam_bracket_R): M5 through-bolts with crush sleeves so the tube is not squashed.",
         "Fit the Y motor plate and idler plate on the back face of the beam."],
        f"Put the gantry on the rails. Push it by hand along the whole length: it must roll without binding and stay square. Measure the beam to rail distance at both ends: within 1 mm. {TORQUE['M5']}.", ["leg", "beam", "beam_bracket_L", "beam_bracket_R", "y_motor_plate", "y_idler_plate"])
    add("Carriage and tool column", (1, 2),
        [f"Bolt the 4 carriage wheels to carriage_plate (2 above the beam, 2 below) and slide it on the beam. Snug the wheels so there is no play but it still rolls with one finger.",
         f"Bolt the tool column ({L['z_column']:.0f} mm) to the carriage plate (4 x M5 with crush sleeves). Put z_top_plate on top, then the Z motor ({mx['Z']['id']}) on it with 4 x M4; join motor shaft and leadscrew with the flexible coupler.",
         f"Fit the nut bracket on the tool plate and thread the leadscrew nut through it. Slide the tool plate on the column wheels, then fit the {'printed tool holder' if info['printed'] else 'clamp plate'} and the {'nozzle' if 'water' in spec['task'] else 'tool'}."],
        "Run the tool plate up and down by hand through the whole travel: no tight spots, nut never touches the motor or the column ends.", ["carriage_plate", "z_top_plate", "tool_plate", "nut_bracket", pk["screw"]["id"]])
    add("Belts", (0.5, 1.5),
        [f"X: run one {pk['belt_x']['id']} belt along each rail, fixed at both ends with a clamp, passing round the motor pulley. Same tension both sides.",
         f"Y: run {pk['belt_y']['id']} along the beam from the motor pulley round the idler, and clamp it to the carriage plate."],
        "Pluck the belt: it should be firm, about like a guitar string tuned low, not tight. Both X belts must feel the same.", [pk["belt_x"]["id"], pk["belt_y"]["id"]])
    add("Wiring and electronics", (2, 4),
        [f"Mount the controller board ({design['electronics']['board']['id']}) and supply ({design['electronics']['psu']['id']}) in the enclosure, away from water. Cable glands down.",
         f"Connect X1 and X2 (two motors, same direction) to separate driver outputs, Y, Z to theirs. Set driver current to {cfg['driver_current_a']['X']} A (X), {cfg['driver_current_a']['Y']} A (Y), {cfg['driver_current_a']['Z']} A (Z) before power-up.",
         "Wire the three home switches (X, Y, Z minimum) and the moisture probes.", *( ["Fit the solar panel, charge controller and battery as the diagram in bom.csv notes; fuse the battery lead."] if design["energy"]["source"] == "solar" else [] ),
         *( [f"Connect the {design['water']['part']['id']} to the coolant relay output (M8) so the controller can switch the water."] if design.get("water") else [])],
        "Before power: meter each motor coil (low ohms), check no motor wire touches the frame, and that the supply voltage matches the board range.", ["controller.py", "config.json"],
        "Mains and battery wiring can hurt you or start a fire. If you are not sure, have an electrician check the supply side before you power up.")
    add("Load the control software", (0.5, 1.5),
        ["Flash GRBL-compatible firmware to the board and load config.json values (steps per mm per axis, max feed, accel).", "Run: python3 control/controller.py --dry-run. It should list 0 errors, a pass time of about " + f"{sim['duration_s'] / 60:.1f} minutes and about {sim['water_delivered_l']:.1f} litres."],
        "The dry-run numbers match this guide within about 2 %. If not, a steps-per-mm value is wrong.", ["control/config.json", "control/coverage.gcode"])
    add("First power-up", (1, 2),
        ["With the water off and the tool lifted, jog each axis 20 mm at low speed. Directions must match the axes: X along the bed, Y across, Z up.", "Home all axes ($H). Then jog to the far ends: nothing may hit a stop before the soft limit.",
         "Run one pass dry (water off). Watch for belt slip, wheel climbing, a motor missing steps (a click or a jump).", "Open the water and run a real pass. Collect the water in a measuring jug on a row: it should match about " + f"{spec['water']['l_per_m2_day']:g} L per m2."],
        "Any axis that stalls or buzzes: lower its speed 20 % in config.json and re-run before anything else.", [])
    add("Keep it working", (0, 0), ["Monthly: wipe the rails, check belt tension, check bolts (thread-locked ones should not turn).", "Before frost: drain pump or valve and hoses.", "Every season: look at the wheels for flat spots and the leadscrew nut for wear."], "Keep a log of pass time; a rising time means something is dragging.", [])
    return S


def to_markdown(name, S, spec, stats):
    lo = sum(s["hours"][0] for s in S)
    hi = sum(s["hours"][1] for s in S)
    out = [f"# Build guide: {name}", "", f"First build by one person with hand tools: about {lo:.0f} to {hi:.0f} hours, plus waiting for parts.", ""]
    out += [f"Stats: {stats}", ""]
    for i, s in enumerate(S, 1):
        out += [f"## {i}. {s['title']}  ({s['hours'][0]} to {s['hours'][1]} h)", ""] + [f"- {x}" for x in s["do"]] + ["", f"**Check before moving on:** {s['check']}"]
        if s["warn"]:
            out += ["", f"**Careful:** {s['warn']}"]
        out += [""]
    return "\n".join(out)


CSS = """:root{--bg:#000;--fg:#e8e8e8;--dim:#9a9a9a;--acc:#1D847E;--card:#0c0c0c;--line:#222}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.55 system-ui,sans-serif}
main{max-width:860px;margin:0 auto;padding:32px 20px 80px}h1{font-size:30px;margin:0 0 6px}h2{font-size:21px;margin:0}.sub{color:var(--dim)}
.step{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin:18px 0}.hd{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
.t{color:var(--dim);font-size:14px;white-space:nowrap}li{margin:6px 0}.chk{border-left:3px solid var(--acc);padding:6px 12px;margin-top:12px;color:#cfe}.warn{border-left:3px solid #c88;padding:6px 12px;margin-top:10px;color:#fdd}
img{width:100%;border-radius:8px;margin:14px 0;background:#000}code{color:#9fd}.n{color:var(--acc);font-weight:600;margin-right:8px}"""


def to_html(name, S, spec, stats, images=()):
    lo = sum(s["hours"][0] for s in S)
    hi = sum(s["hours"][1] for s in S)
    h = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Build guide: {html.escape(name)}</title><style>{CSS}</style><main>",
         f"<h1>Build guide: {html.escape(name)}</h1><p class=sub>First build by one person with hand tools: about {lo:.0f} to {hi:.0f} hours, plus waiting for parts. Nothing here has been built or bench tested; the numbers come from the simulation and the parts data, and the evidence record says how far each one is trusted.</p>",
         f"<p class=sub>{html.escape(stats)}</p>"]
    for im in images:
        h.append(f"<img src='{html.escape(im)}' alt='3D views of the robot'>")
    for i, s in enumerate(S, 1):
        h.append(f"<section class=step><div class=hd><h2><span class=n>{i}</span>{html.escape(s['title'])}</h2><span class=t>{s['hours'][0]} to {s['hours'][1]} h</span></div><ul>")
        h += [f"<li>{html.escape(x)}</li>" for x in s["do"]]
        h.append(f"</ul><div class=chk><b>Check before moving on:</b> {html.escape(s['check'])}</div>")
        if s["warn"]:
            h.append(f"<div class=warn><b>Careful:</b> {html.escape(s['warn'])}</div>")
        h.append("</section>")
    h.append("</main>")
    return "\n".join(h)


def write_with(S, name, spec, stats, folder, images=()):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "assembly_guide.md"), "w") as f:
        f.write(to_markdown(name, S, spec, stats))
    with open(os.path.join(folder, "assembly_guide.html"), "w") as f:
        f.write(to_html(name, S, spec, stats, images))
    return S


def write(design, spec, info, bom, cfg, sim, folder, images=()):
    os.makedirs(folder, exist_ok=True)
    S = steps(design, spec, info, bom, cfg, sim)
    stats = f"Bed {design['derived']['Lx']:.2f} x {design['derived']['Ly']:.2f} m, task: {spec['task']}, one full pass in {sim['duration_s'] / 60:.1f} min, estimated parts cost ${bom['total_usd_range'][0]} to ${bom['total_usd_range'][1]}."
    name = f"{spec['task']} gantry for a {design['derived']['Lx']:.1f} x {design['derived']['Ly']:.1f} m bed"
    with open(os.path.join(folder, "assembly_guide.md"), "w") as f:
        f.write(to_markdown(name, S, spec, stats))
    with open(os.path.join(folder, "assembly_guide.html"), "w") as f:
        f.write(to_html(name, S, spec, stats, images))
    return S
