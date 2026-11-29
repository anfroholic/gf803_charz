"""Render layout PNGs for docs/status.html (KLayout, standalone; eda container).

    docker run --rm -v <repo>:/work -v <template>:/tmpl:ro -v <pdk>:/pdk:ro -w /work charz-eda \
        python3 tools/render_docs.py --run dies/fpga/asic/runs/RUN_<stamp> [--tag _v2] [--only chip,xband]

Chip-level images use the wafer.space template's render layer set (metals); cell-level images
use the PDK's full layer set (diffusion, poly, implants). Output: docs/img/status/.
"""
import argparse
import fnmatch
import glob
import os

import klayout.db as db
import klayout.lay as lay

TEMPLATE_LYP = "/tmpl/librelane/gf180mcu_render.lyp"
PDK_LYP = "/pdk/gf180mcuD/libs.tech/klayout/tech/gf180mcu.lyp"
BG = "#0c1311"          # docs page inset colour
OUT = "docs/img/status"


def jobs(run, tag=""):
    # step numbers shift between LibreLane runs (64 in the v1 runs, 63 in the v2 run)
    seal = sorted(glob.glob(f"{run}/*-klayout-sealring/chip_top.gds"))
    chip = seal[-1] if seal else f"{run}/<no sealring step>/chip_top.gds"
    xb = "build/fpga/xband/dut_band.gds"
    sites = "build/matrix/site_signoff/site_signoff.gds"
    sw = "build/charzlib/switch_signoff/switch_signoff.gds"
    return [
        dict(gds=chip, top="chip_top", out=f"chip_full{tag}.png", w=1400, lyp=TEMPLATE_LYP),
        # 600 x 420 um on the band's bottom-left corner, wherever the band sits (v1 / v2)
        dict(gds=chip, top="chip_top", out=f"chip_seam_zoom{tag}.png", w=1400, lyp=TEMPLATE_LYP,
             band_rel=(-100, -210, 500, 210)),
        dict(gds=chip, top="chip_top", out=f"chip_core_zoom{tag}.png", w=1400, lyp=TEMPLATE_LYP,
             crop=(1700, 700, 2100, 980)),
        # 300 x 210 um mid-height on v3's site lane 6 (slane6_n at band x 1459-1700)
        dict(gds=chip, top="chip_top", out=f"chip_site_lane_zoom{tag}.png", w=1400, lyp=TEMPLATE_LYP,
             band_rel=(1430, 1500, 1730, 1710)),
        dict(gds=xb, out="xband_full.png", w=1400, lyp=TEMPLATE_LYP),
        # the v3 band exactly as the v3 chip run (RUN_2026-11-27_16-16-09) used it
        dict(gds="build/fpga/asic/band_snap/20261127_101532/dut_band.gds", out="xband_v3_full.png",
             w=1400, lyp=TEMPLATE_LYP),
        dict(gds=xb, out="xband_lane0_zoom.png", w=1400, lyp=TEMPLATE_LYP, crop=(20, 1520, 200, 1640)),
        dict(gds="build/fpga/band/dut_band.gds", out="band_full.png", w=1400, lyp=TEMPLATE_LYP),
        dict(gds="build/fpga/band_r4_l2/dut_band.gds", out="band_r4_l2.png", w=1400),
        dict(gds=sites, out="sites.png", w=1400),
        dict(gds=sites, top="site_pfet_03v3_w10_l0p28", out="site_pfet.png", w=1100),
        dict(gds="build/matrix/tile_signoff/tile_signoff.gds", out="tile.png", w=900),
        dict(gds=sw, out="switches.png", w=1600),
        dict(gds=sw, top="tsw06_n25_p50_f5", out="tsw_25_50.png", w=1400),
        dict(gds=sw, top="and_select06", out="and_select.png", w=900),
        dict(gds="build/charzlib/fet_signoff/fet_signoff.gds", out="fet_grid.png", w=700),
    ]


def render(j):
    if not os.path.exists(j["gds"]):
        print("skip (missing)", j["gds"])
        return
    v = lay.LayoutView()
    for k, val in (("background-color", BG), ("grid-visible", "false"),
                   ("grid-show-ruler", "false"), ("text-visible", "false"),
                   ("cell-box-visible", "false")):
        v.set_config(k, val)
    idx = v.load_layout(j["gds"], 0)
    cv = v.cellview(idx)
    if j.get("top"):
        cv.cell_name = j["top"]
    v.load_layer_props(j.get("lyp", PDK_LYP))
    v.max_hier()
    if j.get("band_rel"):
        bands = [i for i in cv.cell.each_inst() if i.cell.name == "dut_band"]
        assert bands, "no dut_band instance in " + j["gds"]
        bb = bands[0].dbbox()
        dx0, dy0, dx1, dy1 = j["band_rel"]
        box = db.DBox(bb.left + dx0, bb.bottom + dy0, bb.left + dx1, bb.bottom + dy1)
    elif j.get("crop"):
        box = db.DBox(*j["crop"])
    else:
        box = cv.cell.dbbox()
    w = j["w"]
    h = int(round(w * box.height() / box.width()))
    out = os.path.join(OUT, j["out"])
    v.save_image_with_options(out, w, h, 0, 0, 0, box, False)
    print("wrote", out, f"{w}x{h}", cv.cell.name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="LibreLane run dir with a *-klayout-sealring step")
    ap.add_argument("--tag", default="", help="suffix for the chip images, e.g. _v2")
    ap.add_argument("--only", default="", help="comma list of output-name globs, e.g. chip*,xband*")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    pats = [p.strip() for p in a.only.split(",") if p.strip()]
    for j in jobs(a.run.rstrip("/"), a.tag):
        if not pats or any(fnmatch.fnmatch(j["out"], p) for p in pats):
            render(j)
