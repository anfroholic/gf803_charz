#!/usr/bin/env bash
# Harden the FPGA die: LibreLane Chip flow on chip_top in the charz-eda image.
#   bash dies/fpga/asic/harden.sh                       # whole flow, real RTL (dies/fpga/rtl)
#   STUB=1 bash dies/fpga/asic/harden.sh --to OpenROAD.GeneratePDN   # pipeline check
#   bash dies/fpga/asic/harden.sh --last-run --from <Step>            # resume
# Needs the band views in build/fpga/band (python3 dies/fpga/gen/build_band.py) and the
# wafer.space template checkout (TEMPLATE, default ../gf180mcu-project-template), mounted
# read-only at /tmpl for the shuttle marker IP. Runs land in dies/fpga/asic/runs/ (gitignored).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$REPO"
TEMPLATE="${TEMPLATE:-$REPO/../gf180mcu-project-template}"
[ -f "$TEMPLATE/ip/gf180mcu_ws_ip__marker/gds/gf180mcu_ws_ip__marker.gds" ] || {
    echo "no wafer.space template at $TEMPLATE (set TEMPLATE=...)"; exit 1; }
PDK_ROOT_HOST="$(grep -E '^PDK_ROOT=' .env | head -n1 | cut -d= -f2-)"
BAND="${BAND:-build/fpga/band}"
[ -f "$BAND/dut_band.lef" ] || { echo "no band views in $BAND"; exit 1; }
export MSYS_NO_PATHCONV=1
win() { (cd "$1" && pwd -W 2>/dev/null || pwd); }
case " $* " in *" --last-run "*) REGEN=0 ;; *) REGEN=1 ;; esac
if [ "$REGEN" = 1 ]; then
    docker run --rm -v "$(win "$REPO"):/work" -w /work charz-eda \
        python3 dies/fpga/asic/emit.py --band "$BAND" ${STUB:+--stub}
fi
docker run --rm \
    -v "$(win "$REPO"):/work" \
    -v "$(win "$TEMPLATE"):/tmpl:ro" \
    -v "$PDK_ROOT_HOST:/pdk" \
    -w /work/dies/fpga/asic \
    -e PDK_ROOT=/pdk -e PDK=gf180mcuD \
    charz-eda bash -lc "librelane config.gen.yaml \
        --pdk gf180mcuD --pdk-root /pdk --manual-pdk \
        --scl gf180mcu_fd_sc_mcu7t5v0 --pad gf180mcu_fd_io \
        --save-views-to /work/build/fpga/asic/final $*"
