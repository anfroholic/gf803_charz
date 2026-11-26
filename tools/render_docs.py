"""Render layout PNGs for docs/status.html (KLayout, standalone; eda container).

    docker run --rm -v <repo>:/work -v <template>:/tmpl:ro -v <pdk>:/pdk:ro -w /work charz-eda \
        python3 tools/render_docs.py --run dies/fpga/asic/runs/RUN_<stamp>

Chip-level images use the wafer.space template's render layer set (metals); cell-level images
use the PDK's full layer set (diffusion, poly, implants). Output: docs/img/status/.
"""
import argparse
import os

import klayout.db as db
import klayout.lay as lay

TEMPLATE_LYP = "/tmpl/librelane/gf180mcu_render.lyp"
PDK_LYP = "/pdk/gf180mcuD/libs.tech/klayout/tech/gf180mcu.lyp"
BG = "#0c1311"          # docs page inset colour
OUT = "docs/img/status"


def jobs(run):
    chip = f"{run}/64-klayout-sealring/chip_top.gds"
    sites = "build/matrix/site_signoff/site_signoff.gds"
    sw = "build/charzlib/switch_signoff/switch_signoff.gds"
    return [
        dict(gds=chip, top="chip_top", out="chip_full.png", w=1400, lyp=TEMPLATE_LYP),
        dict(gds=chip, top="chip_top", out="chip_seam_zoom.png", w=1400, lyp=TEMPLATE_LYP,
             crop=(400, 1500, 1000, 1920)),
        dict(gds=chip, top="chip_top", out="chip_core_zoom.png", w=1400, lyp=TEMPLATE_LYP,
             crop=(1700, 700, 2100, 980)),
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
    box = db.DBox(*j["crop"]) if j.get("crop") else cv.cell.dbbox()
    w = j["w"]
    h = int(round(w * box.height() / box.width()))
    out = os.path.join(OUT, j["out"])
    v.save_image_with_options(out, w, h, 0, 0, 0, box, False)
    print("wrote", out, f"{w}x{h}", cv.cell.name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="LibreLane run dir with 64-klayout-sealring")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    for j in jobs(a.run.rstrip("/")):
        render(j)
