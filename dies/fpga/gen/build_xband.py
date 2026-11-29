"""Generate dut_band v2/v3 (crossbar lanes, v3: plus switched-site lanes, F16) and sign it off with the foundry KLayout decks.

    python3 dies/fpga/gen/build_xband.py                              # full band -> build/fpga/xband/
    python3 dies/fpga/gen/build_xband.py --rows 4 --lanes 2 --cols 6  # quick check
Writes dut_band.gds/.lef/.v/.spice, manifest.csv and signoff.json (run in the eda container).
Exit 0 only if DRC is clean and LVS matches.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))

from xband import XBand                   # noqa: E402
from xlanes import build, NA, NB, NCA, NCB, SITE_LANES   # noqa: E402
from slane import SITE_ROWS, SiteLane       # noqa: E402
from charzlib.geom import new_layout      # noqa: E402
from charzlib.verify import drc, lvs      # noqa: E402


def vint(tok):
    """A Verilog integer literal: 34, 16'h0840, 'b101, 12'd7."""
    import re
    m = re.fullmatch(r"\d*'([bBdDhHoO])([0-9a-fA-F_]+)", tok)
    if m:
        base = {"b": 2, "d": 10, "h": 16, "o": 8}[m.group(1).lower()]
        return int(m.group(2).replace("_", ""), base)
    return int(tok.replace("_", ""))


def rtl_defines():
    """Integer `define values of the v2/v3 band in rtl/fpga_defines.vh (sized literals too:
    a plain \\d+ would read 16'h0840 as 16)."""
    import re
    path = os.path.join(HERE, "..", "rtl", "fpga_defines.vh")
    return {m.group(1): vint(m.group(2)) for m in
            re.finditer(r"^`define\s+(XB_\w+)\s+(\d*'[bBdDhHoO][0-9a-fA-F_]+|\d[\d_]*)\b",
                        open(path).read(), re.M)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=None)
    ap.add_argument("--lanes", type=int, default=None)
    ap.add_argument("--cols", type=int, default=None)
    ap.add_argument("--no-drc", action="store_true")
    ap.add_argument("--no-lvs", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    lanes = build(a.rows, a.lanes, a.cols)
    full = a.rows is None and a.lanes is None and a.cols is None
    out = a.out or os.path.join("build", "fpga", "xband" if full else
                                f"xband_r{a.rows}_l{len(lanes)}_c{a.cols}")
    os.makedirs(out, exist_ok=True)
    band = XBand(lanes)
    ly = new_layout()
    t0 = time.time()
    band.draw(ly)
    # rtl/fpga_defines.vh must match the predecode sizes (XB_*), and XB_EMPTY_ROW0: no lane
    # draws a row >= it, so software uses the last addressable row as the column-background
    # address. Keep the generator honest about both.
    d = rtl_defines()
    for k, v in (("XB_NA", NA), ("XB_NB", NB), ("XB_NCA", NCA), ("XB_NCB", NCB)):
        assert d[k] == v, f"fpga_defines.vh {k} = {d[k]}, gen/xlanes.py has {v}"
    if full:
        # which lanes are switched sites, and how many rows they have, is wired into the RTL
        mask = sum(1 << ln.idx for ln in lanes if isinstance(ln, SiteLane))
        assert mask == d["XB_SITE_LANES"] == sum(1 << i for i in SITE_LANES), (
            f"site lanes: band {mask:#x}, fpga_defines.vh XB_SITE_LANES {d['XB_SITE_LANES']:#x}")
        assert d["XB_SITE_ROWS"] == SITE_ROWS and all(
            ln.R == SITE_ROWS for ln in lanes if isinstance(ln, SiteLane)), "XB_SITE_ROWS"
    for ln in lanes:
        assert ln.R <= d["XB_EMPTY_ROW0"], (
            f"{ln.name} draws {ln.R} rows; fpga_defines.vh XB_EMPTY_ROW0 is {d['XB_EMPTY_ROW0']}")
    gds = os.path.join(out, "dut_band.gds")
    ly.write(gds)
    open(os.path.join(out, "dut_band.lef"), "w").write(band.lef())
    open(os.path.join(out, "dut_band.v"), "w").write(band.verilog())
    net = os.path.join(out, "dut_band.spice")
    open(net, "w").write(band.netlist())
    band.manifest(os.path.join(out, "manifest.csv"))
    w, h = band.size
    duts = sum(ln.geo["duts"] for ln in lanes)
    nsite = sum(isinstance(ln, SiteLane) for ln in lanes)
    print(f"dut_band {'v3' if nsite else 'v2'} {len(lanes)} lanes ({nsite} switched-site): {w:.2f} x {h:.2f} um, {duts} DUTs, "
          f"drawn in {time.time() - t0:.0f}s", flush=True)
    for ln in lanes:
        print(f"  {ln.name}: {ln.geo}", flush=True)
    res = {"size_um": [w, h], "lanes": len(lanes), "duts": duts,
           "lane_geo": {ln.name: ln.geo for ln in lanes}}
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
