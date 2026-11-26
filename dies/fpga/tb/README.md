# chip_core testbenches

Plain Verilog/SystemVerilog for iverilog 13 (no cocotb), plus verilator lint. Run everything
in the eda container:

```sh
MSYS_NO_PATHCONV=1 docker compose run --rm eda bash -c "cd /work && bash dies/fpga/tb/run.sh"
MSYS_NO_PATHCONV=1 docker compose run --rm eda bash -c "cd /work && bash dies/fpga/tb/synth_stat.sh"
```

Logs go to `build/fpga_tb/` (and `build/fpga_rtl/` for the yosys run). `run.sh` exits 0 only
if every step passes. Runtime about 5 minutes.

| File | What it checks |
|---|---|
| `tb_chip.sv` + `dut_band_model.sv` | The whole `chip_core` (`-DSIM`) driven like the tester: SPI on the input pads, a pad model on `bidir_*`, a behavioural `dut_band` (DF node precharged by PRE, discharged/charged by the selected site after `t_base + row·10 ns + col·5 ns`, empty site 4–20 µs, optional comparator chatter). A per-cycle monitor checks every lane for: complementary pairs, PRE & FSEL never both on, ROW/COL one-hot-or-zero and driven together, ≥ 2 all-zero cycles before any site connects, ≥ 2 cycles between FSEL off and PRE on and vice versa. Sections: 1 SPI + every register class (ID, PARAMS, SCRATCH, CTRL, LANE, PIN, PADMODE, broadcasts, bursts, read-before-write, 0xA5 header, SCK clk/4 and clk/8), 2 lane decode, 3 interlocks + 150 random SPI writes + asynchronous reset, 4 SINGLE (common release edge, pulse width = trip time ± 10 ps, chatter, p lane, DONE/ARMED/BUSY, ALERT, re-arm, CMD.SYNC, empty site, SYNC during precharge), 5 AUTO (exact period formula, prescaler), 6 RO banks (all 32 bank→pin routes, ring select, prescaler, enable, long ring, debug pin raw and /8), 7 clk source, 8 soft loopbacks, 9 all 7 pad test modes + `ST_BIDIR` readback with tester-driven levels and pulls, 10 spare inputs, ALERT = SYNC. Run for (N, R) = (14, 32), (16, 24), (12, 32). |
| `tb_lane_fuzz.sv` | One `fc_lane_engine` with random config / restart / SYNC / clear every cycle and a randomly toggling (sometimes sub-ns glitching) CMP, 200,000 cycles, asynchronous resets: same interlock invariants, plus "the SINGLE pulse only rises on a clk edge". |
| `tb_ro_cells.sv` | `fc_ro_ring` with the **real PDK cell models** (no `SIM`, `iverilog -gspecify`): every one of the 27 cell types and the fanout ring is static when disabled, oscillates when enabled, stops again. Proves ring parity / side-input polarity and that every cell and pin name exists. Run without and with `USE_POWER_PINS`. |
| `lint/` | `waivers.vlt` (the only waiver: `UNOPTFLAT` on `*ro_stg*` nets, the ring loops) and `gf180_sc_stubs.v` (functional stand-ins of the 27 ring cells so verilator can lint the synthesis view). |
| `synth_stat.sh` | yosys 0.66 native front end: `synth` + `dfflibmap` + `abc` on the tt 3.3 V liberty; asserts no latches; cell count and area. |

Also in `run.sh`: verilator `--lint-only -Wall` of `chip_core` in the synthesis view (stubs),
the `USE_POWER_PINS` view and the `SIM` view; and an iverilog elaboration of the synthesis
view against the PDK's `gf180mcu_fd_sc_mcu7t5v0.v`.

## Status (2026-11-25)

`run.sh`: **ALL PASS** (10/10 steps).

```
PASS  lint chip_core (synthesis view)  -Wall, waiver: UNOPTFLAT on *ro_stg* only
PASS  lint chip_core (USE_POWER_PINS)  -Wall
PASS  lint chip_core (SIM view)  -Wall, no waivers
PASS  elaborate chip_core + PDK cells  iverilog, no SIM
PASS  tb_ro_cells  pass=28 fail=0
PASS  tb_ro_cells -DUSE_POWER_PINS  pass=28 fail=0
PASS  tb_lane_fuzz  pass=1 fail=0     (200,000 cycles, 0 violations; 4,404 releases,
                                       2,696 AUTO toggles, 20,044 site connects,
                                       12,021 PRE-on, 9,919 FSEL-on events)
PASS  tb_chip N=14 R=32  pass=93 fail=0   (monitor: 80,197 cycle samples, 0 violations)
PASS  tb_chip N=16 R=24  pass=93 fail=0
PASS  tb_chip N=12 R=32  pass=93 fail=0
```

`synth_stat.sh` (yosys, tt 3.3 V liberty, `dut_band` black box): no latches;
26,635 cells, 0.609 mm² cell area: 13,984 ring cells (≈ 0.25 mm²), 2,522 flops
(2,460 `dffrnq_1` + 62 `dffsnq_1`, 0.189 mm²), the rest combinational.

Timing (not part of `run.sh`; OpenSTA on the yosys netlist after an un-placed OpenROAD
`repair_design`, ss 125 °C 3.0 V, ideal clock, no wire load): worst clk reg→reg setup slack
+6.7 ns at 40 ns. Still open before placement: the reset net (2,520 sinks; LibreLane's
placement-aware buffering handles it) and static-config→ring→pad paths (see below).

## Notes for the LibreLane integration

- `VERILOG_FILES`: `rtl/fc_*.sv`, `rtl/chip_core.sv`, `rtl/dut_band_bb.v` (black box; the
  macro's own netlist/LEF/GDS replace it). `VERILOG_INCLUDE_DIRS`: `dies/fpga/rtl`
  (`fpga_defines.vh`). Do not define `SIM`.
- `RSZ_DONT_TOUCH_RX: ".*ro_stg.*"` (every ring cell and ring net matches; 13,984 cells).
- SDC: the rings are combinational loops; declare false paths through them and from the
  static configuration into the async clocks/pads, e.g.
  `set_false_path -through [get_pins -hier *ro_stg*/*]`, and treat `bidir_out[24]` (RO
  debug), `bidir_out[25]` (raw CMP) and the lane pins as asynchronous outputs. Paths from
  `CMP` (dut_band output) into the trip flops' RN pins are asynchronous by design.
- Std-cell power pins on the ring cells are connected only under `USE_POWER_PINS`
  (`VDD`/`VSS`/`VNW`=VDD/`VPW`=VSS).
