"""Signoff regression for charzlib.cells.mosfet: foundry DRC + LVS over a W x L sweep.

Run inside the eda container:
    python3 -m charzlib.tests.fet_signoff            # corners: Wmin/0.5/10 x Lmin/1/10 per flavor
    python3 -m charzlib.tests.fet_signoff --full     # the matrix die's whole W x L grid
    python3 -m charzlib.tests.fet_signoff --only nfet_03v3

Pass = DRC 0 violations in every device cell AND LVS "Netlists match" for every device,
W/L included. Writes build/charzlib/fet_signoff/summary.json.
"""
import argparse
import collections
import concurrent.futures as cf
import json
import os
import sys

from charzlib.cells.mosfet import FLAVORS, Mosfet
from charzlib.geom import new_layout
from charzlib.tech import LMIN, LV, MV
from charzlib.verify import drc, lvs

OUT = os.path.join("build", "charzlib", "fet_signoff")


def sweep(full: bool, only):
    for fl in FLAVORS:
        if only and fl not in only:
            continue
        wmin = (MV if fl.endswith("06v0") else LV).chan_w
        lmin = LMIN[fl]
        if full:
            ws = [wmin, 0.3, 0.5, 1, 2, 5, 10, 30]
            ls = [lmin, 0.35, 0.5, 1, 2, 5, 10, 20]
        else:
            ws, ls = [wmin, 0.5, 10], [lmin, 1, 10]
        for w in sorted(set(x for x in ws if x >= wmin)):
            for l in sorted(set(x for x in ls if x >= lmin)):
                yield Mosfet(fl, w, l)
    # multi-finger (strapped): the region A switch sizes of the matrix die (D8) + coverage
    multi = [("nfet_06v0", 1, 0.7, 2), ("pfet_06v0", 2, 0.55, 2),       # 2/4 gate/sense
             ("nfet_06v0", 5, 0.7, 5), ("pfet_06v0", 5, 0.55, 10),      # 25/50 site force
             ("nfet_06v0", 10, 0.7, 5), ("pfet_06v0", 10, 0.55, 10),    # 50/100 column force
             ("nfet_03v3", 2, 0.28, 3), ("pfet_03v3", 2, 0.28, 4),
             ("nfet_03v3", 0.5, 10, 2), ("pfet_06v0", 0.36, 1, 3)]
    for fl, w, l, nf in multi:
        if not only or fl in only:
            yield Mosfet(fl, w, l, nf=nf)


def drc_by_cell(lyrdb):
    import klayout.rdb as rdb
    db = rdb.ReportDatabase("drc")
    db.load(lyrdb)
    by = collections.defaultdict(collections.Counter)
    for it in db.each_item():
        by[db.cell_by_id(it.cell_id()).name()][db.category_by_id(it.category_id()).name()] += 1
    return by


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)

    ly = new_layout()
    top = ly.create_cell("fet_signoff")
    devs, x, y, row_h = [], 0.0, 0.0, 0.0
    import klayout.db as kdb
    for m in sweep(a.full, a.only):
        c = m.draw(ly)
        bb = c.bbox()
        if x > 200:
            x, y, row_h = 0.0, y + row_h + 10, 0.0
        top.insert(kdb.DCellInstArray(c.cell.cell_index(),
                                      kdb.DTrans(kdb.DVector(x - bb.left, y - bb.bottom))))
        x += bb.width() + 10
        row_h = max(row_h, bb.height())
        devs.append(m)
    gds = os.path.join(OUT, "fet_signoff.gds")
    ly.write(gds)
    print(f"{len(devs)} devices -> {gds}", flush=True)

    d = drc.run(gds, "fet_signoff", OUT)
    print(f"DRC {d['status']} total={d.get('total')} in {d['seconds']}s", flush=True)
    per_cell = drc_by_cell(d["report"]) if d["status"] != "crashed" else {}

    def one(m):
        net = os.path.join(OUT, m.name + ".spice")
        with open(net, "w") as fh:
            fh.write(f".subckt {m.name} D G S B\n{m.spice()}\n.ends\n")
        return m, lvs.run(gds, m.name, net, os.path.join(OUT, "lvs"))

    results = {}
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        for m, r in ex.map(one, devs):
            drc_rules = dict(per_cell.get(m.name, {}))
            ok = (d["status"] != "crashed" and not drc_rules and r["status"] == "match")
            results[m.name] = {"ok": ok, "drc": drc_rules, "lvs": r["status"], "meta": m.meta}
            print(f"  {'PASS' if ok else 'FAIL'} {m.name:34s} lvs={r['status']:8s} "
                  f"drc={drc_rules or 0}", flush=True)
    # violations in cells that are not devices (e.g. the top) also fail the run
    stray = {k: dict(v) for k, v in per_cell.items() if k not in results}
    summary = {"drc": {k: d[k] for k in ("status", "total", "rc") if k in d}, "stray": stray,
               "devices": results}
    with open(os.path.join(OUT, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    n_ok = sum(r["ok"] for r in results.values())
    print(f"{n_ok}/{len(results)} devices pass; stray violations: {stray or 'none'}")
    sys.exit(0 if n_ok == len(results) and not stray and d["status"] != "crashed" else 1)


if __name__ == "__main__":
    main()
