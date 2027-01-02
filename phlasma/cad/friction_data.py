"""Published friction ranges that replace the assumed values in the drive checks. Read 12 Dec 2026; the source is named on every entry.

SCREW_NUT_MU: coefficient of friction of the thread, f, for a screw and nut pair, as tabulated in Budynas and Nisbett, Shigley's Mechanical Engineering Design 8th ed., and
Rothbart, Mechanical Design and Systems Handbook 2nd ed., as reproduced at https://amesweb.info/Screws/screw-nut-collar-friction-table.aspx (the page cites both books; the Shigley
book itself was not opened here). Steel screw: dry on steel 0.15 to 0.25, bronze 0.15 to 0.23, brass 0.15 to 0.19; with machine oil on steel 0.11 to 0.17, bronze 0.10 to 0.16, brass 0.10 to 0.15.
Acetal with PTFE nut on stainless screw: 0.08 to 0.14 (Thomson/Danaher lead screw catalogue, as quoted by a search result; the catalogue page was not opened here).
ROLLING_MU: HIWIN linear guideways catalogue GW-12-0-EN-2409-K, section 2.6.1: "In general, the friction coefficient is about 0.004, depending on the series", F = mu W + S with S the
wiper and grease drag, which is NOT included here (a stated gap). Thrust-collar friction is not used by these checks."""

SCREW_NUT_MU = {
    ("steel", "bronze", "dry"): (0.15, 0.23), ("steel", "bronze", "oiled"): (0.10, 0.16),
    ("steel", "brass", "dry"): (0.15, 0.19), ("steel", "brass", "oiled"): (0.10, 0.15),
    ("steel", "steel", "dry"): (0.15, 0.25), ("steel", "steel", "oiled"): (0.11, 0.17),
    ("stainless", "acetal_ptfe", "as_supplied"): (0.08, 0.14),
}
ROLLING_MU = 0.004


def mu_range(screw="steel", nut="bronze", state="oiled"):
    """(low, high) published coefficient for the pair; the drive checks run both ends"""
    if (screw, nut, state) not in SCREW_NUT_MU:
        from ..core.jobs import BadJob
        raise BadJob(f"no friction value for a {screw!r} screw on a {nut!r} nut, {state!r}; known (screw, nut, lubrication): {sorted(SCREW_NUT_MU)}")
    return SCREW_NUT_MU[(screw, nut, state)]


# Synchronous (toothed) belt drive efficiency "96 to 98 % when properly designed and applied": Autodesk Inventor help, Synchronous Belt Calculation Basics
# (help.autodesk.com GUID-1D74259A-BCF9-4650-95D3-D8049075390C). A general figure, not GT2-specific. The stroke force of a honing move is NOT here:
# no published coefficient for a steel chisel on a waterstone was found (searched 12 Dec 2026), so that stays an assumed 0.2 to 0.5 until it is measured with the load cell.
BELT_EFFICIENCY = (0.96, 0.98)
# HIWIN linear guideway catalogue: friction coefficient "about 0.004 depending on the series"; at 10 % or less of the dynamic rating wipers and grease dominate. Not confirmed for MGN12 itself.
