"""Fill config.yaml's @...@ fields and write config.gen.yaml (what LibreLane reads).

Placement of dut_band and the core PDN phase are computed here, from the band's LEF, so the
band's per-lane VDD/VSS stripes sit exactly on the core grid's M4 straps (PLAN.md §11).
    python3 dies/fpga/asic/emit.py [--stub] [--band build/fpga/xband | build/fpga/band]
The band version (v2 crossbar or v1 sites) is read from its LEF; a v1 band adds
VERILOG_DEFINES DUT_BAND_V1 so the RTL matches it (PLAN.md F14, F15).
"""
import argparse
import glob
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
CORE = (442.0, 442.0, 3490.0, 4680.0)
TOP_MARGIN = 40.0          # band top below the core top: room for core M4 straps above the band ring
CORE_X0_SNAPPED = 442.4    # IFP-0028: core lower-left snapped to (442.40, 442.96)
STRIPE_VDD_X = 1.0         # band.py STRIPE["VDD"][0]: left edge of a lane's VDD stripe
LANE_PITCH = 243.0         # band.py LANE_PITCH


def lef_size(path):
    m = re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", open(path).read())
    return float(m.group(1)), float(m.group(2))


def band_version(lef):
    """'v2' or 'v1' from the band's LEF pins; for v2, check the predecode pin counts against
    rtl/fpga_defines.vh, which picks the RTL side (v2 unless DUT_BAND_V1 is defined)."""
    t = open(lef).read()
    lanes = len(re.findall(r"PIN CMP\[\d+\]", t))
    if "PIN RA[" not in t:
        return "v1"
    d = {m.group(1): int(m.group(2)) for m in re.finditer(
        r"^`define\s+(XB_N\w+)\s+(\d+)\b",
        open(os.path.join(REPO, "dies", "fpga", "rtl", "fpga_defines.vh")).read(), re.M)}
    for grp, key in (("RA", "XB_NA"), ("RB", "XB_NB"), ("CA", "XB_NCA"), ("CB", "XB_NCB")):
        n = len(re.findall(rf"PIN {grp}\[\d+\]", t))
        assert n == lanes * d[key], (
            f"band LEF has {n} {grp} pins for {lanes} lanes; fpga_defines.vh {key} = {d[key]}")
    return "v2"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stub", action="store_true", help="use src/chip_core_stub.sv")
    ap.add_argument("--band", default="build/fpga/xband")
    a = ap.parse_args()
    band_dir = os.path.join(REPO, a.band)
    ver = band_version(os.path.join(band_dir, "dut_band.lef"))
    w, h = lef_size(os.path.join(band_dir, "dut_band.lef"))
    x = round((CORE[0] + (CORE[2] - CORE[0] - w) / 2) / 0.56) * 0.56     # on the M4 track grid
    y = round((CORE[3] - TOP_MARGIN - h) / 0.005) * 0.005
    # core-grid PDN_VOFFSET is measured from the core origin as OpenROAD snaps it (442.4) to
    # the strap CENTRE line (run 2026-11-25: offset 66.92 put the centre at 509.32)
    voff = (x + STRIPE_VDD_X + 1.5 - CORE_X0_SNAPPED) % LANE_PITCH
    if a.stub:
        files = ["dir::src/chip_top.sv", "dir::src/chip_core_stub.sv"]
    else:
        rtl = sorted(glob.glob(os.path.join(REPO, "dies", "fpga", "rtl", "*.sv"))
                     + glob.glob(os.path.join(REPO, "dies", "fpga", "rtl", "*.v")))
        rtl = [f for f in rtl if not os.path.basename(f).startswith("dut_band")]
        files = ["dir::src/chip_top.sv"] + ["dir::" + os.path.relpath(f, HERE).replace(os.sep, "/")
                                             for f in rtl]
    # the container sees the repo at /work
    band_c = "/work/" + os.path.relpath(band_dir, REPO).replace(os.sep, "/")
    s = open(os.path.join(HERE, "config.yaml")).read()
    s = s.replace("'@VERILOG_FILES@'", json.dumps(files))
    s = s.replace("'@PDN_VOFFSET@'", f"{voff:.3f}")
    s = s.replace("'@BAND_DIR@", "'" + band_c)
    s = s.replace("'@BAND_LOCATION@'", f"[{x:.3f}, {y:.3f}]")
    assert "'@" not in s, "unfilled @...@ field in config.yaml"
    if ver == "v1":     # the RTL defaults to v2 (fpga_defines.vh); a v1 band needs the switch
        assert "VERILOG_DEFINES" not in s, "config.yaml already sets VERILOG_DEFINES"
        s += "\n# emit.py: the band is v1, so the RTL is built for it\nVERILOG_DEFINES: [DUT_BAND_V1]\n"
    open(os.path.join(HERE, "config.gen.yaml"), "w").write(s)
    info = {"band_version": ver, "band_size": [w, h], "band_location": [x, y], "pdn_voffset": voff,
            "band_top": y + h, "digital_area_um": [CORE[2] - CORE[0], y - CORE[1]],
            "verilog_files": files}
    json.dump(info, open(os.path.join(HERE, "config.gen.json"), "w"), indent=1)
    print(json.dumps(info, indent=1))


if __name__ == "__main__":
    main()
