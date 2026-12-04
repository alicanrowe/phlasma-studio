"""Power budget: every load's draw is pushed back through regulators to the supply, then summed down a tree of nets
rooted at the PSU, so each wire and fuse sees the current that really flows in it. Amps, volts, ohms; all numbers typed or from library.json."""
from .design import LIB


def stepper_draw(p, drv):
    """supply current of one stepper at its driver current: copper loss 2 I^2 R over the bus voltage (typ), x2.5 on accel (peak)."""
    m = p.lib["motor"]
    I = drv["run_current_a"]
    v = drv.get("v", 24.0)
    typ = 2 * I * I * m.get("r_ohm", 2.0) / v
    return typ, 2.5 * typ


def raw_draws(d):
    """[(net, typ_a, peak_a, volts, label)] for every consuming pin, before forwarding through regulators"""
    out = []
    for p in d.parts.values():
        for e in p.get("draw", []) or []:
            n = d.net_of(p.ref, e["pin"])
            if n:
                out.append((n, e["typ"], e["peak"], e["v"], f"{p.ref}.{e['pin']}"))
        if p.kind == "board" and p.lib.get("base_draw_a"):
            n = d.net_of(p.ref, "LOGIC_PWR+")
            if n:
                out.append((n, p.lib["base_draw_a"], p.lib["base_draw_a"], 24.0, f"{p.ref} board"))
        if p.kind == "load" and p.get("inductive"):
            n = d.net_of(p.ref, "+")
            if n:
                out.append((n, p.params.get("typ_a", 0.5), p.params.get("peak_a", 0.7), 24.0, f"{p.ref} pump"))
    for dr in d.job.get("drivers", []):
        m = d.parts[dr["motor"]]
        board = d.parts[dr["board"]]
        n = d.net_of(board.ref, "MOTOR_PWR+")
        if n:
            typ, peak = stepper_draw(m, dr)
            out.append((n, typ, peak, 24.0, f"{dr['motor']} on {dr['board']}.{dr['socket']}"))
    return out


def _source_of(d, net):
    """if `net` is powered by a regulator output, return (net_of_its_input, eff, v_in) else None"""
    for ref, pin in d.nets.get(net, []):
        p = d.parts[ref]
        info = p.info.get(pin, {})
        if info.get("role") != "pwr_out":
            continue
        if p.kind == "dcdc" and pin == "VOUT+":
            return d.net_of(ref, "VIN+"), p.lib["eff"], 24.0
        sp = info.get("source_pin")
        if sp:
            return d.net_of(ref, sp), info.get("eff", 0.9), (5.0 if sp == "5V" else 24.0)
        if info.get("v") == "LOGIC_PWR+":       # HE+ is the logic input after its fuse
            return d.net_of(ref, "LOGIC_PWR+"), 1.0, None
    return None


def draws(d):
    """draws after forwarding to the PSU side: [(net, typ_a, peak_a, label)] with currents in the net's own volts"""
    out = []
    for net, typ, peak, v, label in raw_draws(d):
        seen = 0
        while True:
            src = _source_of(d, net)
            if not src or not src[0] or seen > 4:
                break
            nin, eff, vin = src
            if vin:
                f = v / vin / eff
                typ, peak, v = typ * f, peak * f, vin
            net, seen = nin, seen + 1
        out.append((net, typ, peak, label))
    return out


def psu_root(d):
    for p in d.of_kind("psu"):
        n = d.net_of(p.ref, "V+")
        if n:
            return p, n
    return None, None


def tree(d):
    """BFS from the PSU V+ net across closed contacts. -> (parent {net: (parent_net, part)}, order)"""
    _, root = psu_root(d)
    if not root:
        return {}, []
    adj = {}
    for a, b, part in d.edges():
        adj.setdefault(a, []).append((b, part))
        adj.setdefault(b, []).append((a, part))
    parent, order, q = {root: None}, [root], [root]
    while q:
        n = q.pop(0)
        for m, part in adj.get(n, []):
            if m not in parent:
                parent[m] = (n, part)
                order.append(m)
                q.append(m)
    return parent, order


def net_currents(d):
    """{net: (typ_a, peak_a)} current flowing into the net's subtree (what its wire and fuse carry)"""
    parent, order = tree(d)
    own = {n: [0.0, 0.0] for n in order}
    for net, typ, peak, _ in draws(d):
        if net in own:
            own[net][0] += typ
            own[net][1] += peak
    tot = {n: list(v) for n, v in own.items()}
    for n in reversed(order):
        if parent[n]:
            for i in (0, 1):
                tot[parent[n][0]][i] += tot[n][i]
    return {n: tuple(v) for n, v in tot.items()}


def budget(d):
    psu, root = psu_root(d)
    cur = net_currents(d)
    rows = []
    for net, typ, peak, label in draws(d):
        rows.append({"net": net, "load": label, "typ_a": round(typ, 3), "peak_a": round(peak, 3)})
    out = {"loads": rows, "nets": {n: {"typ_a": round(v[0], 3), "peak_a": round(v[1], 3)} for n, v in cur.items()}}
    if psu:
        t, pk = cur.get(root, (0, 0))
        cap = psu.lib["max_a"]
        out["psu"] = {"ref": psu.ref, "max_a": cap, "typ_a": round(t, 2), "peak_sum_a": round(pk, 2),
                      "typ_pct": round(100 * t / cap), "peak_pct": round(100 * pk / cap), "margin_rule": psu.lib["margin"],
                      "watts_typ": round(t * psu.lib["v"], 1), "ac_a_115": round(t * psu.lib["v"] / psu.lib["eff"] / 115, 2)}
    return out


def rail_loads_5v(d):
    """per-board-rail totals (5 V and 3.3 V users) against the board's usable rating"""
    res = {}
    for p in d.of_kind("board"):
        for pin, info in p.info.items():
            if info.get("role") == "pwr_out" and info.get("rail") in ("5V", "3V3"):
                n = d.net_of(p.ref, pin)
                if not n:
                    continue
                typ = sum(e["typ"] for q in d.parts.values() for e in (q.get("draw", []) or []) if d.net_of(q.ref, e["pin"]) == n)
                peak = sum(e["peak"] for q in d.parts.values() for e in (q.get("draw", []) or []) if d.net_of(q.ref, e["pin"]) == n)
                res[f"{p.ref}.{pin}"] = {"typ_a": round(typ, 3), "peak_a": round(peak, 3), "usable_a": info["max_a"] * info["usable_frac"]}
    return res
