"""Generate dut_band and sign it off with the foundry KLayout decks (eda container).

    python3 dies/fpga/gen/build_band.py                     # full band -> build/fpga/band/
    python3 dies/fpga/gen/build_band.py --rows 4 --lanes 2  # quick check -> build/fpga/band_r4_l2/
Writes <name>.gds (top cell dut_band), .lef, .v (blackbox), .spice (reference), manifest.csv,
then runs DRC (deep, all decks but density) and LVS. Exit 0 only if DRC is clean and LVS matches.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))

from band import Band                     # noqa: E402
from lanes import build                   # noqa: E402
from charzlib.geom import new_layout      # noqa: E402
from charzlib.verify import drc, lvs      # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=32)
    ap.add_argument("--lanes", type=int, default=None)
    ap.add_argument("--no-drc", action="store_true")
    ap.add_argument("--no-lvs", action="store_true")
    a = ap.parse_args()
    lanes = build(a.rows, a.lanes)
    full = a.rows == 32 and a.lanes is None
    out = os.path.join("build", "fpga", "band" if full else f"band_r{a.rows}_l{len(lanes)}")
    os.makedirs(out, exist_ok=True)
    band = Band(lanes)
    ly = new_layout()
    t0 = time.time()
    band.draw(ly)
    gds = os.path.join(out, "dut_band.gds")
    ly.write(gds)
    open(os.path.join(out, "dut_band.lef"), "w").write(band.lef())
    open(os.path.join(out, "dut_band.v"), "w").write(band.verilog())
    net = os.path.join(out, "dut_band.spice")
    open(net, "w").write(band.netlist())
    band.manifest(os.path.join(out, "manifest.csv"))
    w, h = band.size
    print(f"dut_band {len(lanes)} lanes x 2 x {a.rows}: {w:.2f} x {h:.2f} um "
          f"({w * h / 1e6:.2f} mm2), {len(ly.top_cells()[0].name)} drawn in {time.time() - t0:.0f}s",
          flush=True)
    res = {"size_um": [w, h], "lanes": len(lanes), "rows": a.rows}
    ok = True
    if not a.no_drc:
        d = drc.run(gds, "dut_band", os.path.join(out, "drc"))
        print(f"DRC {d['status']} total={d.get('total')} in {d['seconds']}s {d.get('rules', '')}",
              flush=True)
        res["drc"] = {k: d.get(k) for k in ("status", "total", "rules", "seconds")}
        ok &= d["status"] == "clean"
    if not a.no_lvs:
        r = lvs.run(gds, "dut_band", net, os.path.join(out, "lvs"))
        print(f"LVS {r['status']} in {r['seconds']}s", flush=True)
        res["lvs"] = {k: r.get(k) for k in ("status", "seconds")}
        ok &= r["status"] == "match"
    json.dump(res, open(os.path.join(out, "signoff.json"), "w"), indent=1)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
