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

// dut_band version -- the ONE place the band is chosen (PLAN.md F14):
//   default          v3, crossbar lanes + switched-site lanes `XB_SITE_LANES (F16;
//                    dies/fpga/gen/build_xband.py -> build/fpga/xband); v2 = -DXB_SITE_LANES=0
//   -DDUT_BAND_V1    v1, switched sites  (dies/fpga/gen/build_band.py  -> build/fpga/band)
// The generated band views (dut_band.lef/.gds) must be the same version.
`ifndef DUT_BAND_V1
`define DUT_BAND_XBAR
`endif

`ifdef DUT_BAND_XBAR
// v2 predecode per lane (gen/xlanes.py NA NB NCA NCB): row r = RA[r >> 4] & RB[r & 15],
// column c = CA[c >> 3] & CB[c & 7]. A lane's select bus is {CB, CA, RB, RA} (RA at bit 0).
// (gen/build_xband.py reads XB_NA..XB_NCB and XB_EMPTY_ROW0 from here and checks the band.)
`define XB_NA  15             // 13 until F15 grew the array by 20 rows
`define XB_NB  16
`define XB_NCA 6
`define XB_NCB 8
`ifndef ROWS_PER_LANE
`define ROWS_PER_LANE 240     // XB_NA * XB_NB: addressable rows (each lane draws ~206..224)
`endif
`define COLS_PER_LANE 48      // XB_NCA * XB_NCB: addressable columns (each lane draws 16..40)
`define LANE_SEL_W    45      // XB_NA + XB_NB + XB_NCA + XB_NCB
`define XB_EMPTY_ROW0 237     // no lane draws a row >= this: row 239 = column background
`define XB_EMPTY_ROW  239     // XB_NA * XB_NB - 1
// v3 (PLAN.md F16): bit l set = lane l is a v1-style switched-site lane (gen/slane.py) behind
// the same pins: its select bus carries one-hot ROW[XB_SITE_ROWS] in bits 0.., then COL[2]
// (fc_lane_site). 0 = every lane a crossbar (v2). Must match gen/xlanes.py SITE_LANES.
`ifndef XB_SITE_LANES
`define XB_SITE_LANES 32'h0000_0840  // lanes 6 (n) and 11 (p)
`endif
`define XB_SITE_ROWS  34        // rows per site column, row 0 = the empty reference site
`else
// v1: rows (sites) per column per DUT lane; row 0 of each column is the empty reference
// site. 2..32 supported (the register field is always 5 bits). Select bus {COL[2], ROW[R]}.
`ifndef ROWS_PER_LANE
`define ROWS_PER_LANE 32
`endif
`define COLS_PER_LANE 2
`define LANE_SEL_W    (`ROWS_PER_LANE + 2)
`endif

// Ring oscillators per RO bank (one bank per lane pin, 32 banks). Power of 2, 2..16.
`ifndef RO_PER_BANK
`define RO_PER_BANK 16
`endif

// RTL version, readable in the PARAMS register, and the constant ID register:
// "6F" (gf) "803" (run) "F" (fpga die) "01" (v1 band) / "02" (v2 crossbar band) /
// "03" (v3: crossbar band with switched-site lanes, read which from LANE_TYPE).
`ifdef DUT_BAND_XBAR
`define FPGA_RTL_VERSION 8'h03
`define FPGA_CHIP_ID 32'h6F80_3F03
`else
`define FPGA_RTL_VERSION 8'h01
`define FPGA_CHIP_ID 32'h6F80_3F01
`endif

// Std-cell power pins for explicit cell instances (connected only in powered netlists).
`ifdef USE_POWER_PINS
`define FC_PG , .VDD(VDD), .VSS(VSS), .VNW(VDD), .VPW(VSS)
`else
`define FC_PG
`endif

`endif
