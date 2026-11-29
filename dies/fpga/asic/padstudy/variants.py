"""One-sided pad-ring study (docs/padring_study.html): floorplan variants of the FPGA die.

Writes a self-contained LibreLane config per variant under build/fpga/padstudy/<name>/ from
the real chip config (dies/fpga/asic/config.yaml) with a stub core, a one-sided pad list, a
larger core and the band moved, so `run.sh <name>` can take it through the floorplan, pad
ring and PDN. Nothing under dies/fpga/asic/ is changed.

    python3 dies/fpga/asic/padstudy/variants.py          # eda container (or host python)
    bash dies/fpga/asic/padstudy/run.sh south            # host, Git Bash
"""
import json
import math
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ASIC = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(ASIC, "..", "..", ".."))
OUT = os.path.join(REPO, "build", "fpga", "padstudy")
BAND_LEF = os.path.join(REPO, "build", "fpga", "band", "dut_band.lef")
SITE_W, ROW_H = 0.56, 3.92          # mcu7t5v0 site
LANE_PITCH, STRIPE_VDD_X = 243.0, 1.0
BAND_MARGIN = 40.0                  # band edge to core edge (room for core straps), as emit.py
EDGE = 100.0                        # core edge to die edge on a side with no pads (seal 26 + core ring)
MARKER_Y = 5122 - (245 + 36)        # wafer.space marker (top-right corner) lower edge: 4841
CORE_TOP = 4820.0                   # stays below the marker, so the core can widen to the east


def P(name):
    """LibreLane pad instance regex for chip_top's generate names."""
    m = re.match(r"(\w+)\[(\d+)\]$", name)
    # written into a double-quoted YAML string, so the regex backslash is doubled
    return f"{m.group(1)}\\\\[{m.group(2)}\\\\].pad" if m else name


# signal names -> chip_top instances (the study's pinout; see docs/padring_study.html)
COMMON = {"clk": "clk_pad", "rst_n": "rst_n_pad",
          "SCK": "inputs[0]", "MOSI": "inputs[1]", "CS_N": "inputs[2]", "SYNC": "inputs[3]",
          "MISO": "bidir[0]", "ALERT": "bidir[1]",
          "FORCE": "analog[0]", "SENSE": "analog[1]", "AVDD": "analog[2]", "VG": "analog[3]",
          "VD": "analog[4]", "VS": "analog[5]"}
COMMON.update({f"L{k}": f"bidir[{2 + k}]" for k in range(12)})
WEST_EXTRA = {"LBA_in": "bidir[14]", "LBA_out": "bidir[15]", "RO_DBG": "bidir[20]",
              "CMP_DBG": "bidir[21]"}
WEST_EXTRA.update({f"L{k}": f"bidir[{4 + k}]" for k in range(12, 16)})

L0_11 = [f"L{k}" for k in range(12)]
VARIANTS = {
    # south only: 26 signals + 6 supplies = 32 cells, listed west -> east. Band at the BOTTOM,
    # mirrored (FS) so its analog bus faces the pads; logic above it.
    "south": dict(
        side="SOUTH", counts=dict(DVDD=2, DVSS=2, VDD=1, VSS=1, INPUT=4, BIDIR=14, ANALOG=6),
        order=["dvss_pads[0]", "dvdd_pads[0]", "clk", "rst_n", "SCK", "MOSI", "CS_N", "SYNC",
               "MISO", "ALERT", "vss_pads[0]", "vdd_pads[0]"] + L0_11
              + ["dvdd_pads[1]", "dvss_pads[1]", "FORCE", "SENSE", "AVDD", "VG", "VD", "VS"],
        core=(EDGE, 442.0, 3932 - EDGE, CORE_TOP), band_at="bottom"),
    # west only: 34 signals + 8 supplies = 42 cells, listed south -> north. Band at the top as
    # today; analog pads at the north end of the west edge, next to the band's analog bus.
    "west": dict(
        side="WEST", counts=dict(DVDD=3, DVSS=3, VDD=1, VSS=1, INPUT=4, BIDIR=22, ANALOG=6),
        order=["dvss_pads[0]", "dvdd_pads[0]", "clk", "rst_n", "SCK", "MOSI", "CS_N", "SYNC",
               "MISO", "ALERT", "vss_pads[0]", "vdd_pads[0]"] + L0_11[:6]
              + ["dvss_pads[1]", "dvdd_pads[1]"] + L0_11[6:]
              + ["L12", "L13", "L14", "L15", "RO_DBG", "CMP_DBG", "LBA_in", "LBA_out",
                 "dvdd_pads[2]", "dvss_pads[2]", "VS", "VD", "VG", "AVDD", "SENSE", "FORCE"],
        core=(442.0, EDGE, 3932 - EDGE, CORE_TOP), band_at="top"),
}


def lef_size(path):
    m = re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", open(path).read())
    return float(m.group(1)), float(m.group(2))


def build(name, v):
    d = os.path.join(OUT, name)
    os.makedirs(os.path.join(d, "src"), exist_ok=True)
    c = v["counts"]
    names = dict(COMMON, **(WEST_EXTRA if name == "west" else {}))
    pads = [P(names.get(s, s)) for s in v["order"]]
    n_cells = c["DVDD"] + c["DVSS"] + c["VDD"] + c["VSS"] + 2 + c["INPUT"] + c["BIDIR"] + c["ANALOG"]
    assert len(pads) == len(set(pads)) == n_cells, (name, len(pads), n_cells)

    open(os.path.join(d, "src", "slot_defines.svh"), "w").write(
        f"// padstudy '{name}': one-sided ring, {n_cells} cells on the {v['side'].lower()} edge\n"
        + "".join(f"`define NUM_{k}_PADS {c[k]}\n" for k in
                  ("DVDD", "DVSS", "VDD", "VSS", "INPUT", "BIDIR", "ANALOG")))
    for f in ("chip_top.sv", "generated_defines.svh"):
        open(os.path.join(d, "src", f), "w").write(open(os.path.join(ASIC, "src", f)).read())
    stub = open(os.path.join(ASIC, "src", "chip_core_stub.sv")).read()
    stub = stub.replace("assign bidir_out = {28'd0, cmp ^ row[N*R-1 -: N]};",
                        "assign bidir_out = {{(NUM_BIDIR_PADS-N){1'b0}}, cmp ^ row[N*R-1 -: N]};")
    assert "NUM_BIDIR_PADS-N" in stub
    open(os.path.join(d, "src", "chip_core_stub.sv"), "w").write(stub)

    # core, band placement, PDN phase (same rules as emit.py)
    x0, y0, x1, y1 = v["core"]
    sx0 = math.ceil(x0 / SITE_W) * SITE_W
    bw, bh = lef_size(BAND_LEF)
    bx = round((x0 + (x1 - x0 - bw) / 2) / SITE_W) * SITE_W
    if v["band_at"] == "top":
        by, orient = round((y1 - BAND_MARGIN - bh) / 0.005) * 0.005, "N"
    else:
        by, orient = round((y0 + BAND_MARGIN) / 0.005) * 0.005, "FS"
    voff = (bx + STRIPE_VDD_X + 1.5 - sx0) % LANE_PITCH

    s = open(os.path.join(ASIC, "config.yaml")).read()
    s = s.replace("dir::src", f"dir::src").replace("dir::../rtl", "/work/dies/fpga/rtl")
    for f in ("chip_top.sdc", "pdn/pdn_cfg.tcl"):
        s = s.replace(f"dir::{f}", f"/work/dies/fpga/asic/{f}")
    s = s.replace("'@VERILOG_FILES@'", json.dumps(["dir::src/chip_top.sv", "dir::src/chip_core_stub.sv"]))
    s = s.replace("'@PDN_VOFFSET@'", f"{voff:.3f}")
    s = s.replace("'@BAND_DIR@", "'/work/build/fpga/band")
    s = s.replace("'@BAND_LOCATION@'", f"[{bx:.3f}, {by:.3f}]")
    s = re.sub(r"(i_chip_core\.u_band:\n\s+location: .*\n\s+orientation: )N", rf"\g<1>{orient}", s)
    s = s.replace("CORE_AREA: [442, 442, 3490, 4680]", f"CORE_AREA: [{x0:g}, {y0:g}, {x1:g}, {y1:g}]")
    # pad lists: one side gets everything, the other three are empty
    for side in ("SOUTH", "EAST", "NORTH", "WEST"):
        lst = ", ".join(f'"{p}"' for p in pads) if side == v["side"] else ""
        # the list ends at the ']' that closes a line (pad names contain '\\]' too)
        s, n = re.subn(rf"PAD_{side}: \[.*?\][ \t]*\n", lambda _: f"PAD_{side}: [{lst}]\n", s,
                       flags=re.S)
        assert n == 1, side
    assert "'@" not in s and f"orientation: {orient}" in s
    open(os.path.join(d, "config.yaml"), "w").write(s)
    info = dict(variant=name, side=v["side"], cells=n_cells, counts=c, core=v["core"],
                core_area_mm2=round((x1 - x0) * (y1 - y0) / 1e6, 3), band_location=[bx, by],
                band_orientation=orient, pdn_voffset=round(voff, 3), pads=v["order"])
    json.dump(info, open(os.path.join(d, "variant.json"), "w"), indent=1)
    print(name, n_cells, "cells, core", info["core_area_mm2"], "mm2, band", bx, by, orient)


if __name__ == "__main__":
    for k, v in VARIANTS.items():
        build(k, v)
