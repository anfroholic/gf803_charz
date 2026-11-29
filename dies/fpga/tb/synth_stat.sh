#!/usr/bin/env bash
# Yosys sanity synthesis of chip_core (not the LibreLane flow): checks that the RTL parses
# with yosys' native SystemVerilog front end, that no latches are inferred, and reports
# the std-cell count / area against the tt 3.3 V liberty. Output: build/fpga_rtl/.
set -euo pipefail
cd "$(dirname "$0")/.."
LIB=/pdk/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30.lib
OUT=/work/build/fpga_rtl
mkdir -p "$OUT"
cat > "$OUT/synth.ys" <<YS
read_liberty -lib $LIB
read_verilog -sv -Irtl rtl/fc_sync2.sv rtl/fc_rst_sync.sv rtl/fc_ripple.sv rtl/fc_lane_ilock.sv rtl/fc_lane_site.sv rtl/fc_lane_xsel.sv rtl/fc_lane_engine.sv rtl/fc_lane_pin.sv rtl/fc_ro_ring.sv rtl/fc_ro_bank.sv rtl/fc_ro_banks.sv rtl/fc_spi_regs.sv rtl/chip_core.sv rtl/dut_band_bb.v
hierarchy -check -top chip_core
proc
select -assert-none t:\$dlatch t:\$adlatch t:\$dlatchsr
flatten
synth -top chip_core
select -assert-none t:\$dlatch t:\$_DLATCH_*
dfflibmap -liberty $LIB
abc -liberty $LIB
opt_clean
stat -liberty $LIB
tee -o $OUT/ro_cells.txt select -count c:*ro_stg*
write_verilog -noattr $OUT/chip_core_synth.v
YS
yosys -q -l "$OUT/synth.log" -s "$OUT/synth.ys" > /dev/null
# (the eda image has no sed/awk: plain grep on the last statistics block)
grep -E '^ +[0-9]+ .*(cells|gf180mcu_fd_sc_mcu7t5v0__|dut_band)$|Chip area|sequential' "$OUT/synth.log" | tail -n 60
echo "cells named *ro_stg*: $(cat "$OUT/ro_cells.txt")"
