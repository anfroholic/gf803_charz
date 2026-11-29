#!/usr/bin/env bash
# One-sided pad-ring study: take a variant (python3 dies/fpga/asic/padstudy/variants.py) through
# LibreLane's Chip flow up to the PDN with the stub core, then render the floorplan DEF.
#   bash dies/fpga/asic/padstudy/run.sh south|west [--to <Step>]
# Runs land in build/fpga/padstudy/<variant>/runs/; the render in docs/img/padstudy/.
set -euo pipefail
V="${1:?variant: south or west}"; shift
REPO="$(cd "$(dirname "$0")/../../../.." && pwd)"
cd "$REPO"
TEMPLATE="${TEMPLATE:-$REPO/../gf180mcu-project-template}"
PDK_ROOT_HOST="$(grep -E '^PDK_ROOT=' .env | head -n1 | cut -d= -f2-)"
TO="${TO:-OpenROAD.GeneratePDN}"
export MSYS_NO_PATHCONV=1
win() { (cd "$1" && pwd -W 2>/dev/null || pwd); }
D=/work/build/fpga/padstudy/$V
docker run --rm \
    -v "$(win "$REPO"):/work" -v "$(win "$TEMPLATE"):/tmpl:ro" -v "$PDK_ROOT_HOST:/pdk" \
    -w "$D" -e PDK_ROOT=/pdk -e PDK=gf180mcuD \
    charz-eda bash -lc "librelane config.yaml --pdk gf180mcuD --pdk-root /pdk --manual-pdk \
        --scl gf180mcu_fd_sc_mcu7t5v0 --pad gf180mcu_fd_io --to $TO $* \
     && run=\$(ls -td runs/RUN_* | head -1) \
     && def=\$(ls \$run/*-openroad-generatepdn/chip_top.def 2>/dev/null || ls \$run/*/chip_top.def | tail -1) \
     && mkdir -p /work/docs/img/padstudy \
     && python3 \$(python3 -c 'import librelane,os;print(os.path.dirname(librelane.__file__))')/scripts/klayout/render.py \
          \$def --output /work/docs/img/padstudy/${V}_floorplan.png \
          --lyp /tmpl/librelane/gf180mcu_render.lyp --lyt /pdk/gf180mcuD/libs.tech/klayout/tech/gf180mcu.lyt \
          --lym /pdk/gf180mcuD/libs.tech/klayout/tech/gf180mcu.map --background-color '#0c1311' \
          --resolution 1400 --oversampling 2 \
          -l /pdk/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/techlef/gf180mcu_fd_sc_mcu7t5v0__nom.tlef \
          -l /pdk/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/lef/gf180mcu_fd_sc_mcu7t5v0.lef \
          -l /work/build/fpga/band/dut_band.lef \
          \$(for f in /tmpl/ip/*/lef/*.lef /pdk/gf180mcuD/libs.ref/gf180mcu_fd_io/lef/gf180mcu_fd_io__*.lef; do echo -l \$f; done) \
     && echo rendered \$def"
