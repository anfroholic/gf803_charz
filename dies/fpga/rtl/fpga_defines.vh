// gf803 FPGA-native charz die -- shared RTL defines.
// Every block (chip_core, the dut_band black box, the testbenches) follows these.
// Each one can be overridden from the command line (-D) for parameter sweeps in simulation;
// the dut_band hard macro must be generated with the same N_DUT_LANES / ROWS_PER_LANE.
`ifndef FPGA_DEFINES_VH
`define FPGA_DEFINES_VH

// DUT lanes in the dut_band macro (lane pins 0..N-1 carry them). 12..16 supported.
// Must equal the lane count dies/fpga/gen/band.py drew (the generated dut_band.v).
`ifndef N_DUT_LANES
`define N_DUT_LANES 12    // dut_band v1: 12 lanes (PLAN.md F8)
`endif

// Rows (sites) per column per DUT lane; row 0 of each column is the empty reference
// site. 2..32 supported (the register field is always 5 bits).
`ifndef ROWS_PER_LANE
`define ROWS_PER_LANE 32
`endif

// Ring oscillators per RO bank (one bank per lane pin, 32 banks). Power of 2, 2..16.
`ifndef RO_PER_BANK
`define RO_PER_BANK 16
`endif

// RTL version, readable in the PARAMS register.
`define FPGA_RTL_VERSION 8'h01

// Constant ID register value: "6F" (gf) "803" (run) "F" (fpga die) "01" (v1).
`define FPGA_CHIP_ID 32'h6F80_3F01

// Std-cell power pins for explicit cell instances (connected only in powered netlists).
`ifdef USE_POWER_PINS
`define FC_PG , .VDD(VDD), .VSS(VSS), .VNW(VDD), .VPW(VSS)
`else
`define FC_PG
`endif

`endif
