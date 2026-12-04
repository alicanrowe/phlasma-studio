"""A design = parts (from library.json) + nets (lists of "REF.PIN") + cables + CAD placements. Pure data in, no UI."""
import json, os

LIB = json.load(open(os.path.join(os.path.dirname(__file__), "library.json")))


class DesignError(Exception):
    pass


class Part:
    def __init__(self, d):
        self.ref, self.type = d["ref"], d["type"]
        self.params = d
        if self.type == "stepper":
            lib = {"kind": "motor_stepper", "pins": ["A1", "A2", "B1", "B2"], "pin_info": {p: {"role": "io"} for p in ("A1", "A2", "B1", "B2")}}
            m = LIB["motors"].get(d.get("model", ""), LIB["motors"]["nema17_generic"])
            lib.update(motor=m)
        elif self.type in LIB["parts"]:
            lib = dict(LIB["parts"][self.type])
        else:
            raise DesignError(f"{self.ref}: unknown part type {self.type!r} (not in phlasma/elec/library.json)")
        self.lib = lib
        self.kind = lib["kind"]
        self.pins = lib.get("pins", [])
        self.info = lib.get("pin_info", {})
        self.through = [tuple(x) for x in lib.get("through", [])]

    def get(self, k, default=None):
        return self.params.get(k, self.lib.get(k, default))


class Design:
    def __init__(self, job):
        self.job = job
        self.name = job.get("name", "design")
        self.settings = job.get("settings", {})
        self.parts = {}
        for d in job["parts"]:
            if d["ref"] in self.parts:
                raise DesignError(f"duplicate ref {d['ref']}")
            self.parts[d["ref"]] = Part(d)
        self.nets, self.pin_net, self.problems = {}, {}, []
        for net, pins in job["nets"].items():
            for ps in pins:
                ref, _, pin = ps.partition(".")
                p = self.parts.get(ref)
                if p is None or pin not in p.pins:
                    self.problems.append(f"net {net}: {ps} is not a pin of any part")
                    continue
                if (ref, pin) in self.pin_net and self.pin_net[(ref, pin)] != net:
                    self.problems.append(f"{ps} is on two nets: {self.pin_net[(ref, pin)]} and {net}")
                    continue
                self.pin_net[(ref, pin)] = net
                self.nets.setdefault(net, []).append((ref, pin))
        self.cables = job.get("cables", [])
        self.placements = job.get("placements", {})

    def of_kind(self, *kinds):
        return [p for p in self.parts.values() if p.kind in kinds]

    def net_of(self, ref, pin):
        return self.pin_net.get((ref, pin))

    def pin_info(self, ref, pin):
        return self.parts[ref].info.get(pin, {})

    def edges(self):
        """net-to-net links through closed switches/fuses/contacts: [(netA, netB, part)]"""
        out = []
        for p in self.parts.values():
            for a, b in p.through:
                na, nb = self.net_of(p.ref, a), self.net_of(p.ref, b)
                if na and nb and na != nb:
                    out.append((na, nb, p))
        return out

    def net_of_pin_role(self, role):
        return [(r, p) for (r, p) in self.pin_net if self.pin_info(r, p).get("role") == role]
