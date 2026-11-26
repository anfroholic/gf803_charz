#!/usr/bin/env bash
# chip_core regression: lint + simulations. Run inside the eda container:
#   MSYS_NO_PATHCONV=1 docker compose run --rm eda bash -c "cd /work && bash dies/fpga/tb/run.sh"
# Logs and build products go to build/fpga_tb/. Exit status 0 only if every step passes.
set -u
cd "$(dirname "$0")/.."                      # dies/fpga
OUT=../../build/fpga_tb
mkdir -p "$OUT"
PDKV=${PDK_ROOT:-/pdk}/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog
RTL="rtl/fc_sync2.sv rtl/fc_rst_sync.sv rtl/fc_ripple.sv rtl/fc_lane_ilock.sv rtl/fc_lane_site.sv
     rtl/fc_lane_engine.sv rtl/fc_lane_pin.sv rtl/fc_ro_ring.sv rtl/fc_ro_bank.sv rtl/fc_ro_banks.sv
     rtl/fc_spi_regs.sv rtl/chip_core.sv"
IVL="iverilog -g2012 -Irtl"
# iverilog prints a "sorry: constant selects in always_* ..." note for some always @*
# blocks (sensitivity is merely wider than needed); filter that one note only.
quiet() { grep -v "sorry: constant selects in always_\* processes" || true; }

declare -a SUMMARY
FAILED=0
step() {   # step <name> <rc> <detail>
    if [ "$2" -eq 0 ]; then SUMMARY+=("PASS  $1  $3"); else SUMMARY+=("FAIL  $1  $3"); FAILED=1; fi
}
tbsum() {  # tbsum <log>: pass/fail counts from TB_SUMMARY
    local line; line=$(grep -h "TB_SUMMARY" "$1" | tail -1)
    echo "${line#TB_SUMMARY }"
}
tbrc() {   # 0 if the log has a TB_SUMMARY with fail=0
    grep -q "TB_SUMMARY.*fail=0" "$1"
}

echo "== verilator lint (synthesis view: real cells via functional stubs)"
verilator --lint-only -Wall -Irtl --top-module chip_core tb/lint/waivers.vlt $RTL \
    rtl/dut_band_bb.v tb/lint/gf180_sc_stubs.v > "$OUT/lint_synth.log" 2>&1
rc=$?; cat "$OUT/lint_synth.log"; step "lint chip_core (synthesis view)" $rc "-Wall, waiver: UNOPTFLAT on *ro_stg* only"

echo "== verilator lint (USE_POWER_PINS view)"
verilator --lint-only -Wall -DUSE_POWER_PINS -Irtl --top-module chip_core tb/lint/waivers.vlt $RTL \
    rtl/dut_band_bb.v tb/lint/gf180_sc_stubs.v > "$OUT/lint_pwr.log" 2>&1
rc=$?; cat "$OUT/lint_pwr.log"; step "lint chip_core (USE_POWER_PINS)" $rc "-Wall"

echo "== verilator lint (SIM view)"
verilator --lint-only -Wall -DSIM -Irtl --top-module chip_core $RTL rtl/dut_band_bb.v \
    > "$OUT/lint_sim.log" 2>&1
rc=$?; cat "$OUT/lint_sim.log"; step "lint chip_core (SIM view)" $rc "-Wall, no waivers"

echo "== elaborate chip_core (synthesis view) against the PDK cell models"
$IVL -o "$OUT/elab.vvp" -s chip_core $RTL rtl/dut_band_bb.v \
    "$PDKV/primitives.v" "$PDKV/gf180mcu_fd_sc_mcu7t5v0.v" 2>&1 | quiet | tee "$OUT/elab.log"
rc=${PIPESTATUS[0]}; step "elaborate chip_core + PDK cells" $rc "iverilog, no SIM"

echo "== tb_ro_cells: every RO cell type with the PDK models (specify delays)"
for pw in "" "-DUSE_POWER_PINS"; do
    tag=${pw:+_pwr}
    $IVL -gspecify $pw -o "$OUT/tb_ro_cells$tag.vvp" -s tb_ro_cells tb/tb_ro_cells.sv rtl/fc_ro_ring.sv \
        "$PDKV/primitives.v" "$PDKV/gf180mcu_fd_sc_mcu7t5v0.v" > "$OUT/tb_ro_cells$tag.build.log" 2>&1 \
        && vvp -n "$OUT/tb_ro_cells$tag.vvp" > "$OUT/tb_ro_cells$tag.log" 2>&1
    grep -E "PASS|FAIL" "$OUT/tb_ro_cells$tag.log" | tail -3
    tbrc "$OUT/tb_ro_cells$tag.log"; step "tb_ro_cells${pw:+ $pw}" $? "$(tbsum "$OUT/tb_ro_cells$tag.log")"
done

echo "== tb_lane_fuzz: one lane engine, random inputs every cycle"
$IVL -DSIM -o "$OUT/tb_lane_fuzz.vvp" -s tb_lane_fuzz tb/tb_lane_fuzz.sv $RTL 2>&1 | quiet
vvp -n "$OUT/tb_lane_fuzz.vvp" > "$OUT/tb_lane_fuzz.log" 2>&1
grep -E "coverage|PASS|FAIL|VIOLATION" "$OUT/tb_lane_fuzz.log"
tbrc "$OUT/tb_lane_fuzz.log"; step "tb_lane_fuzz" $? "$(tbsum "$OUT/tb_lane_fuzz.log")"

for cfg in "14 32" "16 24" "12 32"; do
    set -- $cfg
    echo "== tb_chip  N_DUT_LANES=$1 ROWS_PER_LANE=$2"
    $IVL -DSIM -DN_DUT_LANES=$1 -DROWS_PER_LANE=$2 -o "$OUT/tb_chip_$1_$2.vvp" -s tb_chip \
        tb/tb_chip.sv tb/dut_band_model.sv $RTL 2>&1 | quiet
    vvp -n "$OUT/tb_chip_$1_$2.vvp" > "$OUT/tb_chip_$1_$2.log" 2>&1
    grep -E "^(FAIL|MONITOR)" "$OUT/tb_chip_$1_$2.log"
    tbrc "$OUT/tb_chip_$1_$2.log"; step "tb_chip N=$1 R=$2" $? "$(tbsum "$OUT/tb_chip_$1_$2.log")"
done

echo
echo "================ summary"
printf '%s\n' "${SUMMARY[@]}"
if [ $FAILED -eq 0 ]; then echo "ALL PASS"; else echo "SOME STEPS FAILED"; fi
exit $FAILED
