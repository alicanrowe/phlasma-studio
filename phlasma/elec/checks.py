"""Automatic electrical checks. Each one exists because a real design failed that way (or nearly did); `lesson` says which.
check(d, ctx) -> {"pass": bool, "findings": [{"level": fail|warn|info, "where": ..., "msg": ...}], "lesson": ...}
ctx = {"lengths": {cable_id: (m, source, missing)}, "currents": net_currents, "bom_text": str}"""
import math, re

from .design import LIB
from . import power as P
from .harness import cable_length_m


def _r(lesson):
    return {"findings": [], "lesson": lesson}


def _f(r, level, where, msg, **x):
    r["findings"].append({"level": level, "where": where, "msg": msg, **x})


def _done(r):
    r["pass"] = not any(f["level"] == "fail" for f in r["findings"])
    return r


def cable_of(d, net):
    return next((c for c in d.cables if net in c.get("nets", [])), None)


# ------------------------------------------------------------------ wiring sanity
def pins(d, ctx):
    r = _r("every net pin exists, no pin on two nets, every power input is wired (Stinger pin map had never met a board)")
    for m in d.problems:
        _f(r, "fail", "netlist", m)
    for p in d.parts.values():
        for pin in p.pins:
            if p.info.get(pin, {}).get("role") == "pwr_in" and not d.net_of(p.ref, pin):
                _f(r, "fail", f"{p.ref}.{pin}", "power input not connected")
    mcu = {}
    for (ref, pin), net in d.pin_net.items():
        if d.pin_info(ref, pin).get("note"):
            _f(r, "info", f"{ref}.{pin}", d.pin_info(ref, pin)["note"])
        m = d.pin_info(ref, pin).get("mcu")
        if m and d.parts[ref].kind == "board":
            mcu.setdefault((ref, m), []).append((pin, net))
    for (ref, m), v in mcu.items():
        if len({n for _, n in v}) > 1:
            _f(r, "fail", f"{ref}.{m}", "one MCU pin wired to two different nets: " + ", ".join(f"{p}->{n}" for p, n in v))
    return _done(r)


# ------------------------------------------------------------------ inductive loads
def flyback(d, ctx):
    r = _r("inductive load on a switched output needs a clamp: on-board diode, or one fitted across the load (pump-on-heater-output suspicion, 3 Dec)")
    for p in d.parts.values():
        if not (p.get("inductive") and p.kind == "load"):
            continue
        low, high = d.net_of(p.ref, "-"), d.net_of(p.ref, "+")
        sw = [(ref, pin) for ref, pin in d.nets.get(low, []) if d.pin_info(ref, pin).get("role") == "out_sw"]
        if not sw:
            continue
        ref, pin = sw[0]
        info = d.pin_info(ref, pin)
        diode = [q for q in d.of_kind("diode") if d.net_of(q.ref, "A") == low and d.net_of(q.ref, "K") == high]
        if diode:
            _f(r, "info", p.ref, f"clamped by {diode[0].ref} across the load")
        elif info.get("flyback") and d.net_of(ref, info["flyback_to"]) == high:
            _f(r, "info", p.ref, f"{ref}.{pin} has an on-board flyback diode to {info['flyback_to']} ({info.get('ref', 'schematic')}); no external diode needed")
        elif info.get("flyback"):
            _f(r, "fail", p.ref, f"{ref}.{pin} clamps to {info['flyback_to']}, but the pump + is not on that net, so the on-board diode does not see the load")
        else:
            _f(r, "fail", p.ref, f"switched by {ref}.{pin} with no flyback diode (none on the board, none in the netlist): the turn-off spike can kill the FET")
    return _done(r)


# ------------------------------------------------------------------ drivers
def _fan_cools(d, ctx, dr):
    fan = d.parts.get(dr["cooled_by"])
    if not fan:
        return False
    sw = [(a, b) for a, b in d.nets.get(d.net_of(fan.ref, "-"), []) if d.pin_info(a, b).get("role") == "out_sw"]
    if not sw:
        return False
    mcu = d.pin_info(*sw[0]).get("mcu")
    cfg = _cfg(ctx.get("klipper_text", ""))
    for sec in {s for s, k, v in cfg if s.startswith("controller_fan")}:
        kv = {k: v for s, k, v in cfg if s == sec}
        if kv.get("pin", "").lstrip("!") == mcu and dr.get("klipper") in [x.strip() for x in kv.get("stepper", "").split(",")]:
            return True
    return False


def drivers(d, ctx):
    r = _r("driver current over its rating, or over the motor's; output FET over its rating; coils on the wrong socket")
    for dr in d.job.get("drivers", []):
        lib = LIB["parts"][dr["type"]]
        m, board = d.parts[dr["motor"]], d.parts[dr["board"]]
        I, w = dr["run_current_a"], dr["motor"]
        if not (isinstance(I, (int, float)) and 0 < I < float("inf")):
            _f(r, "fail", w, f"run current {I} A must be above zero")
            continue
        if I > lib["rms_max_a"]:
            _f(r, "fail", w, f"run current {I} A is over the {dr['type']} limit of {lib['rms_max_a']} A RMS")
        if I > m.lib["motor"]["rated_a"]:
            _f(r, "fail", w, f"run current {I} A is over the motor rating of {m.lib['motor']['rated_a']} A")
        cooled = dr.get("cooled")
        if dr.get("cooled_by"):
            cooled = _fan_cools(d, ctx, dr)
            _f(r, "info" if cooled else "warn", w, f"driver cooling by {dr['cooled_by']}: " + ("fan wired to a switched output and listed in the config's controller_fan" if cooled else "fan not wired to a switched output, or not run by printer.cfg"))
        if I > lib["derate_no_cooling"] * lib["rms_max_a"] and not cooled:
            _f(r, "warn", w, f"{I} A is above {lib['derate_no_cooling']:.0%} of the driver limit ({lib['derate_no_cooling'] * lib['rms_max_a']:.2f} A); needs a heatsink and airflow, or set cooled:true once fitted")
        for c in ("A1", "A2", "B1", "B2"):
            a, b = d.net_of(m.ref, c), d.net_of(board.ref, f"{dr['socket']}_{c}")
            if not a or a != b:
                _f(r, "fail", w, f"coil pin {c} is not wired to {board.ref} {dr['socket']}_{c}")
    for p in d.of_kind("board"):
        for pin, info in p.info.items():
            if info.get("role") == "out_sw":
                n = d.net_of(p.ref, pin)
                if not n:
                    continue
                pk = sum(q.params.get("peak_a", 0.7) for ref, pn in d.nets[n] for q in [d.parts[ref]] if q.get("inductive") and pn == "-")
                if pk > info["max_a"]:
                    _f(r, "fail", f"{p.ref}.{pin}", f"{pk:.2f} A peak over the {info['max_a']} A output rating")
                elif pk > 0.8 * info["max_a"]:
                    _f(r, "warn", f"{p.ref}.{pin}", f"{pk:.2f} A is over 80% of the {info['max_a']} A output rating")
    return _done(r)


# ------------------------------------------------------------------ buses
I2C_TR_NS = {100000: 1000, 400000: 300, 1000000: 120}


def _len(d, ctx, net):
    c = cable_of(d, net)
    if not c:
        return (None, None, None), None
    return ctx["lengths"][c["id"]], c


def buses(d, ctx):
    r = _r("I2C over a cable chain (AS5600 on the Pi) was unproven; clocked sensor lines need a length limit")
    hz = d.settings.get("i2c_hz", 100000)
    cap = {"twisted": 60, "shielded": 110, "ribbon": 50, "power": 80}
    by = {}
    for (ref, pin), net in d.pin_net.items():
        b = d.pin_info(ref, pin).get("bus")
        if b:
            by.setdefault(net, []).append((ref, pin, b, d.pin_info(ref, pin)))
    for net, members in by.items():
        kind = members[0][2]
        (L, src, miss), c = _len(d, ctx, net)
        if c is None:
            if len({m[0] for m in members}) > 1:
                _f(r, "warn", net, "bus has no cable defined, so its length is unchecked")
            continue
        if miss or L == 0:
            _f(r, "fail", net, f"cable {c['id']} has no CAD positions for {miss or 'its route'}; length unknown")
            continue
        shielded = c.get("type") == "shielded" or c.get("shielded")
        if kind.startswith("i2c"):
            C = L * cap[c.get("type", "twisted")] + sum(m[3].get("cap_pf", 10) for m in members)
            rs = [m[3]["pullup_ohm"] for m in members if m[3].get("pullup_ohm")]
            R = 1 / sum(1 / x for x in rs) if rs else None
            tr = 0.8473 * R * C * 1e-3 if R else None
            lim = I2C_TR_NS.get(hz, 1000)
            msg = f"{L:.2f} m ({src}), {C:.0f} pF, pull-up {R:.0f} ohm, rise {tr:.0f} ns at {hz // 1000} kHz (limit {lim} ns, 400 pF)" if R else f"{L:.2f} m, no pull-up on the net"
            if not R:
                _f(r, "fail", net, msg)
            elif C > 400 or tr > lim:
                _f(r, "fail", net, msg)
            elif tr > 0.7 * lim:
                _f(r, "warn", net, msg + "; under 30% margin")
            else:
                _f(r, "info", net, msg)
            if any(m[3].get("pullup_assumed") for m in members):
                _f(r, "warn", net, "a pull-up value is assumed (breakout board); measure it with the board on the bench")
            if c.get("chain") and not shielded:
                _f(r, "warn", net, f"{c['id']} runs in a cable chain unshielded; stepper wires beside it couple noise into SDA/SCL. Use shielded twisted pair, shield to ground at one end")
        elif kind.startswith("hx711"):
            lim = 2.0 if shielded else 0.5
            _f(r, "fail" if L > 2.0 else "warn" if L > lim else "info", net, f"HX711 line {L:.2f} m ({src}); limit {lim} m {'shielded' if shielded else 'unshielded (2 m with shielded twisted pair)'}")
        elif kind.startswith("spi"):
            f = d.settings.get("spi_hz", 1_000_000)
            lim = (0.5 if f <= 1e6 else 0.3 if f <= 4e6 else 0.15 if f <= 1e7 else 0.1) * (2 if shielded else 1)
            _f(r, "fail" if L > lim else "info", net, f"SPI {L:.2f} m at {f / 1e6:g} MHz, limit {lim} m")
    return _done(r)


# ------------------------------------------------------------------ e-stop
def estop(d, ctx):
    r = _r("e-stop must cut every actuator supply by hardware, not by firmware (Klipper M112 needs a live MCU)")
    psu, root = P.psu_root(d)
    if psu is None:
        _f(r, "fail", "estop", "no power supply in the design, so there is nothing for the e-stop to cut")
        return _done(r)
    cons = d.of_kind("contactor")
    if not cons:
        _f(r, "fail", "estop", "no contactor in the design: stopping depends on firmware alone")
        return _done(r)
    adj = {}
    for a, b, part in d.edges():
        adj.setdefault(a, []).append((b, part))
        adj.setdefault(b, []).append((a, part))
    seen = {root: []}
    q = [root]
    while q:                                    # live side: everything reachable without crossing a contactor
        n = q.pop(0)
        for m, part in adj.get(n, []):
            if part.kind != "contactor" and m not in seen:
                seen[m] = seen[n] + [part]
                q.append(m)
    for k in cons:
        a1 = d.net_of(k.ref, "A1")
        if a1 not in seen or not any(x.kind == "estop" for x in seen[a1]):
            _f(r, "fail", k.ref, "coil is not fed through an e-stop contact")
        elif any(x.kind == "estop" and x.params.get("contact", x.lib["contact"]) != "NC" for x in seen[a1]):
            _f(r, "fail", k.ref, "e-stop contact is not normally-closed (a broken wire would not stop the machine)")
        else:
            _f(r, "info", k.ref, "coil fed through a normally-closed e-stop contact")
        if d.net_of(k.ref, "A2") != d.net_of(psu.ref, "V-"):
            _f(r, "fail", k.ref, "coil return is not on the PSU 0 V")
    for p in d.parts.values():
        live = p.kind == "board" or (p.kind == "load" and p.get("inductive"))
        for pin in p.pins:
            if live and p.info.get(pin, {}).get("role") == "pwr_in" and d.net_of(p.ref, pin) in seen:
                _f(r, "fail", f"{p.ref}.{pin}", "powered from the live 24 V, not through the contactor: the e-stop would not cut it")
    cur = ctx["currents"]
    for k in cons:
        n = d.net_of(k.ref, "T1")
        if n in cur and cur[n][1] > k.lib["contact_a"]:
            _f(r, "fail", k.ref, f"{cur[n][1]:.1f} A peak through a {k.lib['contact_a']} A contact")
    return _done(r)


# ------------------------------------------------------------------ connectors
def pin_current(d, ref, pin, cur):
    p, info = d.parts[ref], d.pin_info(ref, pin)
    n = d.net_of(ref, pin)
    for dr in d.job.get("drivers", []):
        if dr["board"] == ref and pin.startswith(dr["socket"] + "_"):
            return dr["run_current_a"], dr["run_current_a"] * 1.41
    if info.get("role") == "out_sw" and n:
        pk = sum(d.parts[a].params.get("peak_a", 0.7) for a, b in d.nets[n] if d.parts[a].get("inductive") and b == "-")
        return pk * 0.7, pk
    if pin in ("MOTOR_PWR+", "LOGIC_PWR+", "HE+") and n in cur:
        return cur[n]
    return 0.0, 0.0


def connectors(d, ctx):
    r = _r("connector pin carrying more than its contact is rated for")
    for p in d.of_kind("board"):
        for pin, info in p.info.items():
            sk = info.get("socket")
            if not sk:
                continue
            I, pk = pin_current(d, p.ref, pin, ctx["currents"])
            conn = p.lib["sockets"].get(sk) or p.lib["sockets"].get(sk.rstrip("0123456789_"))
            if not I and not pk:
                continue
            rate = LIB["connector"][conn["conn"]]["pin_a"]
            where = f"{p.ref}.{pin}"
            msg = f"{I:.2f} A steady, {pk:.2f} A peak on a {conn['conn']} contact rated {rate} A"
            _f(r, "fail" if I > rate else "warn" if pk > rate else "info", where, msg)
    for dr in d.job.get("drivers", []):
        board = d.parts[dr["board"]]
        rate = LIB["connector"][board.lib["sockets"]["MOTOR"]["conn"]]["pin_a"]
        I = dr["run_current_a"]
        _f(r, "fail" if I > rate else "warn" if I * 1.41 > rate else "info", f"{dr['motor']} on {dr['socket']}", f"{I} A RMS ({I * 1.41:.2f} A peak) on a {board.lib['sockets']['MOTOR']['conn']} contact rated {rate} A")
    return _done(r)


# ------------------------------------------------------------------ power, fuses, wires
def power(d, ctx):
    r = _r("supply sized for typical load with margin; regulators and the board's 5 V rail within their ratings")
    b = ctx["budget"]
    if "psu" not in b:
        _f(r, "fail", "supply", "no power supply feeds the design (no psu part with V+ on a net)")
    parent = P.tree(d)[0]
    off = sorted({(x["load"], x["net"]) for x in b["loads"] if x["net"] not in parent and (x["typ_a"] or x["peak_a"])})
    for x, net in off:
        # a small rail out of a part that is itself powered (a Pi's 3.3 V pin) has a source, but the budget does not know its share
        fed = any(d.pin_info(ref, pin).get("role") == "pwr_out" and any(d.parts[ref].info.get(q, {}).get("role") == "pwr_in" and d.net_of(ref, q) for q in d.parts[ref].pins) for ref, pin in d.nets.get(net, []))
        _f(r, "warn" if fed else "fail", x, "is fed from another part's output whose input share is not modelled: its current is missing from the budget" if fed else
           "has no path back to the supply: it is unpowered, and its current is missing from the budget")
    if "psu" in b:
        s = b["psu"]
        m = s["margin_rule"]
        # brown-out: the axes that start together (all of them, unless the design's settings.axes_moving_together says fewer) draw their peaks while everything else draws its typical current
        rise = sorted((P.stepper_draw(d.parts[q["motor"]], q) for q in d.job.get("drivers", []) if q["run_current_a"] > 0), key=lambda x: x[0] - x[1])
        together = d.settings.get("axes_moving_together", len(rise))
        start = s["typ_a"] + sum(pk - ty for ty, pk in rise[:max(int(together), 1)])
        if start > s["max_a"]:
            _f(r, "fail", s["ref"], f"{min(int(together), len(rise))} axes starting together draw {start:.2f} A from a {s['max_a']} A supply: the rail sags and the board resets (set settings.axes_moving_together if fewer ever move at once)")
        lvl = "fail" if s["typ_a"] > m * s["max_a"] else "warn" if s["peak_sum_a"] > 0.9 * s["max_a"] else "info"
        _f(r, lvl, s["ref"], f"typical {s['typ_a']} A ({s['typ_pct']}%), sum of peaks {s['peak_sum_a']} A ({s['peak_pct']}%) of {s['max_a']} A; rule: typical at most {m:.0%}. {s['watts_typ']} W, {s['ac_a_115']} A from 115 VAC")
    for p in d.of_kind("dcdc"):
        n = d.net_of(p.ref, "VOUT+")
        load = sum(e["peak"] * (e["v"] / 5.1) for q in d.parts.values() for e in (q.get("draw", []) or []) if d.net_of(q.ref, e["pin"]) == n)
        _f(r, "fail" if load > p.lib["max_a"] else "warn" if load > 0.8 * p.lib["max_a"] else "info", p.ref, f"{load:.2f} A peak of {p.lib['max_a']} A at {p.lib['v_out']} V")
    for k, v in P.rail_loads_5v(d).items():
        _f(r, "fail" if v["peak_a"] > v["usable_a"] else "info", k, f"{v['peak_a']} A peak of {v['usable_a']:.1f} A usable")
    return _done(r)


STD_FUSES = [0.5, 1, 1.6, 2, 2.5, 3.15, 4, 5, 6.3, 8, 10, 12, 15, 16, 20]


def fuses(d, ctx):
    r = _r("fuse above the wire's ampacity protects nothing; below the load's peak it blows in normal use")
    cur, parent = ctx["currents"], ctx["parent"]
    for p in d.parts.values():
        if p.kind == "inlet" or p.kind == "psu":
            continue
        if p.kind == "fuse":
            rate = p.params.get("rating_a")
            n = d.net_of(p.ref, "2")
            pk = cur.get(n, (0, 0))[1]
            if rate is None:
                _f(r, "warn", p.ref, "rating not set")
                continue
            if pk and rate < 1.25 * pk:
                _f(r, "fail", p.ref, f"{rate} A fuse under 1.25 x the {pk:.2f} A peak it carries: nuisance blows")
            wires = [ctx["amp"][c["id"]] for c in d.cables for x in c.get("nets", []) if x in (d.net_of(p.ref, "1"), n) and c["id"] in ctx["amp"]]
            if wires and rate > min(wires):
                _f(r, "fail", p.ref, f"{rate} A fuse over the {min(wires):.1f} A ampacity of its wire")
            else:
                _f(r, "info", p.ref, f"{rate} A for {pk:.2f} A peak")
    inlet = d.of_kind("inlet")
    psu = d.of_kind("psu")
    if inlet and psu and "psu" in ctx["budget"]:
        fu = [p for p in inlet if p.params.get("fuse_a")]
        if not fu:
            _f(r, "fail", inlet[0].ref, "no mains fuse rating set on the inlet")
        else:
            f = fu[0]
            ac = ctx["budget"]["psu"]["ac_a_115"]
            ok = f.params["fuse_a"] >= 1.25 * ctx["budget"]["psu"]["max_a"] * psu[0].lib["v"] / psu[0].lib["eff"] / 115 * 0.5
            _f(r, "fail" if f.params["fuse_a"] > 6.3 or not ok else "info", f.ref, f"mains fuse {f.params['fuse_a']} A{' slow-blow' if f.params.get('slow_blow') else ''} for {ac} A typical at 115 VAC (PSU full load {psu[0].lib['ac_a_115']} A)")
            if psu[0].lib.get("slow_blow_ac_fuse") and not f.params.get("slow_blow"):
                _f(r, "fail", f.ref, "PSU has a cold-start inrush of 60 A at 230 VAC: the mains fuse must be slow-blow")
    for p in d.of_kind("board"):
        for name, fz in p.lib.get("fuses", {}).items():
            if p.params.get("fuses", {}).get(name) is None and fz["rating_a"] is None:
                _f(r, "warn", f"{p.ref} {name}", "installed fuse rating unknown: " + fz["note"])
    return _done(r)


def wires(d, ctx):
    r = _r("wire gauge against current (ampacity) and voltage drop over the real harness length")
    cur = ctx["currents"]
    for c in d.cables:
        L, src, miss = ctx["lengths"][c["id"]]
        awg = str(c["awg"]) if c.get("awg") else None
        amp = [cur[n] for n in c.get("nets", []) if n in cur]
        I = max((a[1] for a in amp), default=0.0)
        if I == 0:
            continue
        if miss:
            _f(r, "fail", c["id"], f"no CAD positions for {miss}; length unknown")
            continue
        v = 24.0 if any(n.startswith(("V24", "24")) for n in c["nets"]) else c.get("volts", 24.0)
        derate = 0.8 if c.get("chain") else 1.0
        def ok(g):
            return LIB["wire"]["ampacity_a"][g] * derate >= I and 2 * I * LIB["wire"]["ohm_per_m"][g] * L <= 0.03 * v
        rec = next((g for g in sorted(LIB["wire"]["ampacity_a"], key=lambda x: -int(x)) if ok(g)), "12")
        if awg is None:
            _f(r, "info", c["id"], f"{I:.2f} A peak over {L:.2f} m: use {rec} AWG or thicker")
            continue
        a, drop = LIB["wire"]["ampacity_a"][awg] * derate, 2 * I * LIB["wire"]["ohm_per_m"][awg] * L
        msg = f"{awg} AWG {L:.2f} m ({src}), {I:.2f} A peak, ampacity {a:.1f} A, drop {drop:.2f} V ({100 * drop / v:.1f}%)"
        _f(r, "fail" if I > a or drop > 0.03 * v else "info", c["id"], msg if ok(awg) else msg + f"; use {rec} AWG or thicker")
        ctx["amp"][c["id"]] = a
    return _done(r)


# ------------------------------------------------------------------ Klipper config against the board
def _cfg(txt):
    sec, out = None, []
    for ln in txt.splitlines():
        ln = ln.split("#")[0].strip()
        m = re.match(r"\[(.+)\]$", ln)
        if m:
            sec = m.group(1)
        elif sec and ":" in ln:
            k, v = [x.strip() for x in ln.split(":", 1)]
            out.append((sec, k, v))
    return out


def klipper(d, ctx):
    r = _r("a config pin the board cannot reach, a wire the config never uses, or step/dir/enable/uart on the wrong driver socket")
    txt = ctx.get("klipper_text", "")
    if not txt:
        _f(r, "info", "klipper", "no printer.cfg given, skipped")
        return _done(r)
    cfg = _cfg(txt)
    board = next(iter(d.of_kind("board")), None)
    mp = board.lib["motor_pins"]
    used_motor = set()
    for dr in d.job.get("drivers", []):
        want = mp[dr["socket"]]
        sec = dr.get("klipper")
        got = {k.replace("_pin", ""): v.lstrip("!^~") for s, k, v in cfg if s == sec and k in ("step_pin", "dir_pin", "enable_pin")}
        lib = LIB["parts"][dr["type"]]
        drv = f"{lib.get('klipper', 'tmc2209')} {sec}"                    # the section has to be for the driver that is plugged in
        bus = {k: v for s, k, v in cfg if s == drv}
        spi = lib.get("bus") == "spi"
        got["uart"] = bus.get("cs_pin" if spi else "uart_pin")           # on a driver socket the chip select and the uart share one pin
        for other in sorted({s for s, k, v in cfg if s.startswith("tmc") and s.split(" ", 1)[-1] == sec and s != drv}):
            _f(r, "fail", sec, f"config has [{other}], but {dr['socket']} holds a {dr['type']}, which needs [{drv}]")
        if spi:
            if bus.get("spi_bus") != board.lib.get("spi_bus"):
                _f(r, "fail", sec, f"config spi_bus is {bus.get('spi_bus')}, but the driver sockets are on {board.lib.get('spi_bus')}")
            if float(bus.get("sense_resistor", "nan")) != lib["sense_resistor"]:
                _f(r, "fail", sec, f"config sense_resistor is {bus.get('sense_resistor')}, the {dr['type']} has {lib['sense_resistor']} ohm: every current would be wrong by that ratio")
        used_motor |= set(want.values())
        for k, v in want.items():
            if got.get(k) != v:
                _f(r, "fail", f"{sec}.{k}", f"config has {got.get(k)}, but {dr['socket']} {k} is {v} on the board")
        run = next((float(v.split()[0]) for s, k, v in cfg if s == drv and k == "run_current"), None)
        boot = dr.get("config_current_a", dr["run_current_a"])           # a drive may start low and be raised by the program; run_current_a stays the highest, for wires and heat
        if boot > dr["run_current_a"]:
            _f(r, "fail", sec, f"design's config_current_a {boot} A is over its run_current_a {dr['run_current_a']} A, which wires, supply and heat are checked at")
        if run is not None and abs(run - boot) > 1e-6:
            _f(r, "fail", sec, f"config run_current {run} A, design says {boot} A")
    homed = sorted({s for s, k, v in cfg if re.fullmatch(r"stepper_\w+", s)})
    if homed and not any(s == "force_move" and k == "enable_force_move" and v.split("#")[0].strip().lower() in ("true", "1", "yes", "on") for s, k, v in cfg):
        _f(r, "warn", "force_move", f"{', '.join(homed)} can't be jogged before homing (Klipper refuses, and [force_move] enable_force_move: True is missing), so the first motion would be "
           "a G28 with unproven directions: a reversed axis then runs away from its end stop")
    cfg_pins = {v.lstrip("^!~") for s, k, v in cfg if k.endswith("pin") and re.fullmatch(r"[\^!~]*P[A-K]\d+", v)}
    wired = {d.pin_info(a, b)["mcu"] for (a, b) in d.pin_net if d.pin_info(a, b).get("mcu") and d.parts[a].kind == "board"}
    for pn in sorted(cfg_pins - used_motor - wired):
        _f(r, "fail", pn, "used in printer.cfg but nothing is wired to it in the design")
    for pn in sorted(wired - cfg_pins):
        _f(r, "warn", pn, "wired in the design but never used in printer.cfg")
    if not r["findings"]:
        _f(r, "info", "klipper", "every config pin matches a socket and a wire")
    return _done(r)


# ------------------------------------------------------------------ levels
def levels(d, ctx):
    r = _r("a 5 V output into a 3.3 V-only input, or a high level too low to be read")
    for net, members in d.nets.items():
        drv = [(a, b, d.pin_info(a, b)) for a, b in members if d.pin_info(a, b).get("level_v") and d.pin_info(a, b).get("role") in ("out", "io")]
        rcv = [(a, b, d.pin_info(a, b)) for a, b in members if d.pin_info(a, b).get("max_in_v")]
        for a, b, i in drv:
            for a2, b2, j in rcv:
                if (a, b) == (a2, b2):
                    continue
                if i["level_v"] > j["max_in_v"] + 0.3:
                    _f(r, "fail", net, f"{a}.{b} drives {i['level_v']} V into {a2}.{b2} which tolerates {j['max_in_v']} V")
                elif j.get("min_high_v") and i["level_v"] < j["min_high_v"]:
                    _f(r, "fail", net, f"{a}.{b} high level {i['level_v']} V is under the {j['min_high_v']} V {a2}.{b2} needs")
    return _done(r)


def bom(d, ctx):
    r = _r("the wiring map named a 23HS30 motor while the BOM bought a 23HS22 (a pin map and a BOM drifted apart)")
    txt = ctx.get("bom_text", "")
    if not txt:
        _f(r, "info", "bom", "no BOM given, cross-check skipped")
        return _done(r)
    for p in d.parts.values():
        for key in ([p.params["model"]] if p.params.get("model") else []) + ([p.params["bom_expect"]] if p.params.get("bom_expect") else []):
            core = re.sub(r"-.*$", "", key)
            if core.lower() not in txt.lower():
                alt = sorted(set(re.findall(r"\b\d{2}HS\d{2}-\d{4}\w*", txt)))
                _f(r, "fail", p.ref, f"design says {key}, the BOM does not list it" + (f" (BOM motors: {', '.join(alt)})" if alt else ""))
    return _done(r)


def run_all(d, bom_text="", log=lambda *a, **k: None, klipper_text=""):
    lengths = {c["id"]: cable_length_m(c, d.placements) for c in d.cables}
    ctx = {"lengths": lengths, "currents": P.net_currents(d), "budget": P.budget(d), "bom_text": bom_text, "klipper_text": klipper_text, "amp": {}}
    ctx["parent"] = P.tree(d)[0]
    out = {}
    for fn in [pins, klipper, flyback, drivers, buses, estop, connectors, power, wires, fuses, levels, bom]:   # wires before fuses: it fills ctx["amp"]
        out[fn.__name__] = fn(d, ctx)
        log("check", "info" if out[fn.__name__]["pass"] else "warn", name=fn.__name__, ok=out[fn.__name__]["pass"])
    return out, ctx
