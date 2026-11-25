"""Foundry KLayout DRC on a GDS. Runs INSIDE the eda container (klayout on PATH, PDK at $PDK_ROOT).

Invocation matches the bldc_driver tree's signed-off flow: variant D, run_mode=deep.
`deep` is required: `flat` crashes on DNWELL cells and still leaves an empty report that reads
as 0 violations. A run only counts when klayout exits 0 AND the report exists; anything else is
`crashed`, never `clean`.
"""
import collections
import os
import subprocess
import time

from ..pdk import klayout_tech


def count(lyrdb: str) -> dict:
    import klayout.rdb as rdb
    db = rdb.ReportDatabase("drc")
    db.load(lyrdb)
    by = collections.Counter()
    for it in db.each_item():
        by[db.category_by_id(it.category_id()).name()] += 1
    return dict(by)


def run(gds: str, topcell: str, outdir: str, decks: str = "all,-density", timeout: int = 7200) -> dict:
    os.makedirs(outdir, exist_ok=True)
    rep = os.path.join(outdir, f"{topcell}.lyrdb")
    log = os.path.join(outdir, f"{topcell}.drc.log")
    if os.path.exists(rep):
        os.remove(rep)
    cmd = ["klayout", "-b", "-r", os.path.join(klayout_tech(), "drc", "gf180mcu.drc"),
           "-rd", f"input={os.path.abspath(gds)}", "-rd", f"topcell={topcell}",
           "-rd", "variant=D", "-rd", f"decks={decks}", "-rd", "run_mode=deep",
           "-rd", f"report={os.path.abspath(rep)}"]
    t0 = time.time()
    with open(log, "w", encoding="utf-8") as fh:
        try:
            rc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    res = {"cell": topcell, "gds": gds, "seconds": round(time.time() - t0, 1), "rc": rc,
           "report": rep, "log": log}
    if rc == 0 and os.path.exists(rep):
        res["rules"] = count(rep)
        res["total"] = sum(res["rules"].values())
        res["status"] = "clean" if res["total"] == 0 else "violations"
    else:
        res["status"] = "crashed"
    return res
