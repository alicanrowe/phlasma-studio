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
    return SCREW_NUT_MU[(screw, nut, state)]
