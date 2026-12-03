"""phlasma elec verbs: build (netlist + wiring list + power budget + every check), check (checks only), schema."""
import csv, io, json, os

from phlasma.core.jobs import BadJob
from .design import Design, DesignError, LIB
from . import checks as C, netlist as N


def _bom_text(job):
    if job.get("bom_text"):
        return job["bom_text"]
    p = job.get("bom_csv")
    if p:
        p = p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p)
        return open(p, newline="").read()
    return ""


def _klipper(job):
    p = job.get("klipper_cfg")
    if not p:
        return ""
    p = p if os.path.isabs(p) else os.path.join(job.get("_dir", "."), p)
    return open(p).read()


def _design(job):
    try:
        return Design(job)
    except (DesignError, KeyError) as e:
        raise BadJob(str(e))


def check(job, out, log, **opts):
    d = _design(job)
    res, ctx = C.run_all(d, _bom_text(job), log, _klipper(job))
    return {"outputs": {}, "checks": res, "metrics": {"parts": len(d.parts), "nets": len(d.nets), "failed": [k for k, v in res.items() if not v["pass"]]}}


def build(job, out, log, **opts):
    d = _design(job)
    res, ctx = C.run_all(d, _bom_text(job), log, _klipper(job))
    outs = {"netlist": N.kicad_net(d, os.path.join(out, f"{d.name}.net")),
            "report": N.report_md(d, res, ctx, os.path.join(out, "electronics.md")),
            "html": N.report_html(d, res, ctx, os.path.join(out, "electronics.html"), job.get("before"))}
    rows = N.wiring_csv(d, ctx, os.path.join(out, "wiring.csv"))
    outs["wiring"] = os.path.join(out, "wiring.csv")
    json.dump({"budget": ctx["budget"], "lengths": {k: v[0] for k, v in ctx["lengths"].items()}}, open(os.path.join(out, "power.json"), "w"), indent=1)
    outs["power"] = os.path.join(out, "power.json")
    return {"outputs": outs, "checks": res, "metrics": {"parts": len(d.parts), "nets": len(d.nets), "cables": len(rows), "failed": [k for k, v in res.items() if not v["pass"]]}}


def schema(job, out, log, **opts):
    return {"outputs": {}, "checks": {}, "metrics": {"part_types": sorted(LIB["parts"]), "motors": sorted(LIB["motors"]), "connectors": sorted(LIB["connector"]),
                                                    "job": "name, settings{i2c_hz,spi_hz}, parts[{ref,type,model?}], nets{name:[REF.PIN]}, drivers[{motor,board,socket,type,run_current_a,cooled?}], cables[{id,nets,awg?,type,chain?,route[]}], placements{ref:[x,y,z]}, bom_csv"}}


VERBS = {"build": build, "check": check, "schema": schema}
