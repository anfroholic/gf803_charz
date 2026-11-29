// SPDX-License-Identifier: Apache-2.0
// gf803 FPGA-native charz die, v1 digital core (dies/fpga/PLAN.md section 11).
//
// Ports are exactly the wafer.space gf180mcu-project-template chip_core. Here:
// NUM_INPUT_PADS = 8, NUM_BIDIR_PADS = 40, NUM_ANALOG_PADS = 6.
//
// Pins (see REGMAP.md for the full map)
//   input_in[0] SCK  [1] MOSI  [2] CS_N  [3] SYNC  [4..7] spare (readable in ST_IN)
//   bidir[0] MISO  [1] ALERT
//   bidir[2..13]  lane pins L0..L11
//   bidir[14]->[15] soft loopback A      bidir[16..23] lane pins L12..L19
//   bidir[24] RO debug  [25] CMP debug   bidir[26]->[27] soft loopback B
//   bidir[39..28] lane pins L20..L31 (L20 on bidir[39])
//   analog[0] FORCE [1] SENSE [2] AVDD [3] VG [4] VD [5] VS -> dut_band, wires only
//
// One clock domain (clk). Asynchronous paths: CMP from dut_band into the lane trip flops
// and the debug pin, the ring oscillators and their dividers, the lane-pin prescalers.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none
`include "fpga_defines.vh"

module chip_core #(
    parameter NUM_INPUT_PADS  = 8,
    parameter NUM_BIDIR_PADS  = 40,
    parameter NUM_ANALOG_PADS = 6
    )(
    `ifdef USE_POWER_PINS
    inout  wire VDD,
    inout  wire VSS,
    `endif

    input  wire clk,       // clock
    input  wire rst_n,     // reset (active low)

    input  wire [NUM_INPUT_PADS-1:0] input_in,   // Input value
    output wire [NUM_INPUT_PADS-1:0] input_pu,   // Pull-up
    output wire [NUM_INPUT_PADS-1:0] input_pd,   // Pull-down

    input  wire [NUM_BIDIR_PADS-1:0] bidir_in,   // Input value
    output wire [NUM_BIDIR_PADS-1:0] bidir_out,  // Output value
    output wire [NUM_BIDIR_PADS-1:0] bidir_oe,   // Output enable
    output wire [NUM_BIDIR_PADS-1:0] bidir_cs,   // Input type (0=CMOS Buffer, 1=Schmitt Trigger)
    output wire [NUM_BIDIR_PADS-1:0] bidir_sl,   // Slew rate (0=fast, 1=slow)
    output wire [NUM_BIDIR_PADS-1:0] bidir_ie,   // Input enable
    output wire [NUM_BIDIR_PADS-1:0] bidir_pu,   // Pull-up
    output wire [NUM_BIDIR_PADS-1:0] bidir_pd,   // Pull-down

    inout  wire [NUM_ANALOG_PADS-1:0] analog  // Analog
);
    localparam N   = `N_DUT_LANES;
    localparam R   = `ROWS_PER_LANE;
    localparam M   = `RO_PER_BANK;
    localparam SW  = (M > 1) ? $clog2(M) : 1;
    localparam BBM = 2;

    // ---------------------------------------------------------------- elaboration checks
    generate
        if (NUM_INPUT_PADS != 8 || NUM_BIDIR_PADS != 40 || NUM_ANALOG_PADS != 6) begin : g_bad_pads
            fc_param_error_pad_counts_must_be_8_40_6 u_err ();
        end
        if (N < 1 || N > 16) begin : g_bad_n
            fc_param_error_n_dut_lanes_must_be_1_to_16 u_err ();
        end
`ifndef DUT_BAND_XBAR
        if (R < 2 || R > 32) begin : g_bad_r
            fc_param_error_rows_per_lane_must_be_2_to_32 u_err ();
        end
`endif
    endgenerate

    // ---------------------------------------------------------------- reset, inputs
    wire rst_sn;
    fc_rst_sync u_rst (.clk(clk), .rst_n_in(rst_n), .rst_n_out(rst_sn));

    // CS_N resets high, everything else low.
    wire [7:0] in_s;
    fc_sync2 #(.W(8), .RST(8'b0000_0100)) u_in_sync (
        .clk(clk), .rst_n(rst_sn), .d(input_in), .q(in_s));

    wire [39:0] bidir_s;
    fc_sync2 #(.W(40)) u_bidir_sync (
        .clk(clk), .rst_n(rst_sn), .d(bidir_in), .q(bidir_s));

    wire sck_s  = in_s[0];
    wire mosi_s = in_s[1];
    wire csn_s  = in_s[2];
    wire sync_s = in_s[3];

    assign input_pu = '0;
    assign input_pd = '0;

    // ---------------------------------------------------------------- registers
    wire [N-1:0]     lane_done, lane_armed, lane_busy, cmp_s;
    wire [N*32-1:0]  lane_cfg;
    wire [N-1:0]     lane_restart;
    wire [32*32-1:0] pin_cfg;
    wire [40*3-1:0]  pad_mode;
    wire [31:0]      ctrl;
    wire             cmd_sync, cmd_clr_done;
    wire             miso;
    logic [15:0]     sync_cnt;

    fc_spi_regs #(.N(N), .R(R), .M(M)) u_regs (
        .clk(clk), .rst_n(rst_sn),
        .sck_s(sck_s), .mosi_s(mosi_s), .csn_s(csn_s), .miso(miso),
        .st_done(lane_done), .st_armed(lane_armed), .st_busy(lane_busy), .st_cmp(cmp_s),
        .st_input(in_s), .st_bidir(bidir_s), .st_sync_cnt(sync_cnt),
        .lane_cfg(lane_cfg), .lane_restart(lane_restart), .pin_cfg(pin_cfg),
        .pad_mode(pad_mode), .ctrl(ctrl), .cmd_sync(cmd_sync), .cmd_clr_done(cmd_clr_done));

    wire       c_slew       = ctrl[0];
    wire       c_lb_a       = ctrl[1];
    wire       c_lb_b       = ctrl[2];
    wire       c_miso_drive = ctrl[3];
    wire [1:0] c_alert_sel  = ctrl[5:4];
    wire [3:0] c_dbg_lane   = ctrl[11:8];
    wire [4:0] c_dbg_bank   = ctrl[20:16];
    wire [2:0] c_dbg_tap    = ctrl[23:21];
    wire       c_dbg_ro_en  = ctrl[24];
    wire       unused_ctrl  = ^{ctrl[31:25], ctrl[15:12], ctrl[7:6]};   // reserved bits

    // ---------------------------------------------------------------- SYNC
    // Rising edge of the synchronized SYNC pad, or CMD.SYNC: one clk pulse. Every armed
    // SINGLE lane releases on the clk edge that ends this pulse.
    logic sync_d;
    wire  sync_pulse = (sync_s & ~sync_d) | cmd_sync;
    always_ff @(posedge clk or negedge rst_sn) begin
        if (!rst_sn) begin
            sync_d   <= 1'b0;
            sync_cnt <= 16'd0;
        end else begin
            sync_d <= sync_s;
            if (sync_pulse) sync_cnt <= sync_cnt + 16'd1;
        end
    end

    // ---------------------------------------------------------------- DUT lanes
    // per-lane dut_band select bus (fpga_defines.vh): v2 {CB, CA, RB, RA}, v1 {COL, ROW}
    localparam LSW = `LANE_SEL_W;
    wire [N*LSW-1:0] b_sel;
    wire [N-1:0]   b_fsel, b_fselb, b_ssel, b_sselb, b_pre, b_preb, b_cen, b_cmp;
    wire [N-1:0]   lane_sig, lane_single;

    genvar l;
    generate
        for (l = 0; l < N; l = l + 1) begin : g_dut
            wire [31:0] c = lane_cfg[l*32 +: 32];
`ifdef DUT_BAND_XBAR
            // v2/v3: column c[5:0], row c[31:24] (REGMAP.md LANE), for both lane types
            wire [7:0] s_row = c[31:24];
            wire [5:0] s_col = c[5:0];
            wire unused_c = ^{c[15:13]};             // reserved bits
`else
            // v1: row c[4:0], column c[5]
            wire [7:0] s_row = {3'b000, c[4:0]};
            wire [5:0] s_col = {5'b00000, c[5]};
            wire unused_c = ^{c[31:24], c[15:13]};   // reserved bits
`endif
`ifdef DUT_BAND_XBAR
            localparam SITE = (`XB_SITE_LANES >> l) & 1;   // switched-site lane (F16)
`else
            localparam SITE = 0;
`endif
            fc_lane_engine #(.R(R), .BBM(BBM), .SW(LSW), .SITE(SITE)) u_eng (
                .clk(clk), .rst_n(rst_sn),
                .cfg_row(s_row), .cfg_col(s_col), .cfg_sel(c[6]), .cfg_pol(c[7]),
                .cfg_mode(c[9:8]), .cfg_fsel(c[10]), .cfg_ssel(c[11]), .cfg_cen(c[12]),
                .cfg_tpre(c[23:16]),
                .restart(lane_restart[l]), .sync_pulse(sync_pulse), .clr_done(cmd_clr_done),
                .cmp(b_cmp[l]),
                .sel_oh(b_sel[l*LSW +: LSW]),
                .fsel(b_fsel[l]), .fselb(b_fselb[l]), .ssel(b_ssel[l]), .sselb(b_sselb[l]),
                .pre(b_pre[l]), .preb(b_preb[l]), .cen(b_cen[l]),
                .sig(lane_sig[l]), .single(lane_single[l]),
                .armed(lane_armed[l]), .busy(lane_busy[l]), .done(lane_done[l]));
        end
    endgenerate

    fc_sync2 #(.W(N)) u_cmp_sync (.clk(clk), .rst_n(rst_sn), .d(b_cmp), .q(cmp_s));

    // split the per-lane select buses into the dut_band port buses
`ifdef DUT_BAND_XBAR
    localparam NA = `XB_NA, NB = `XB_NB, NCA = `XB_NCA, NCB = `XB_NCB;
    wire [N*NA-1:0]  b_ra;
    wire [N*NB-1:0]  b_rb;
    wire [N*NCA-1:0] b_ca;
    wire [N*NCB-1:0] b_cb;
    generate
        for (l = 0; l < N; l = l + 1) begin : g_sel
            assign b_ra[l*NA +: NA]   = b_sel[l*LSW +: NA];
            assign b_rb[l*NB +: NB]   = b_sel[l*LSW + NA +: NB];
            assign b_ca[l*NCA +: NCA] = b_sel[l*LSW + NA + NB +: NCA];
            assign b_cb[l*NCB +: NCB] = b_sel[l*LSW + NA + NB + NCA +: NCB];
        end
    endgenerate
`else
    wire [N*R-1:0] b_row;
    wire [N*2-1:0] b_col;
    generate
        for (l = 0; l < N; l = l + 1) begin : g_sel
            assign b_row[l*R +: R] = b_sel[l*LSW +: R];
            assign b_col[l*2 +: 2] = b_sel[l*LSW + R +: 2];
        end
    endgenerate
`endif

    // The analog macro. analog[] pass straight through: no logic on these nets.
    dut_band u_band (
`ifdef USE_POWER_PINS
        .VDD(VDD), .VSS(VSS),
`endif
        .FORCE(analog[0]), .SENSE(analog[1]), .AVDD(analog[2]),
        .VG(analog[3]), .VD(analog[4]), .VS(analog[5]),
`ifdef DUT_BAND_XBAR
        .RA(b_ra), .RB(b_rb), .CA(b_ca), .CB(b_cb),
`else
        .ROW(b_row), .COL(b_col),
`endif
        .FSEL(b_fsel), .FSELB(b_fselb), .SSEL(b_ssel), .SSELB(b_sselb),
        .PRE(b_pre), .PREB(b_preb), .CEN(b_cen), .CMP(b_cmp));

    // ---------------------------------------------------------------- RO banks
    wire [31:0]    ro_en;
    wire [32*SW-1:0] ro_sel;
    wire [31:0]    ro_div1;
    wire           dbg_ro;

    genvar k;
    generate
        for (k = 0; k < 32; k = k + 1) begin : g_rocfg
            assign ro_en[k]            = pin_cfg[k*32 + 12];
            assign ro_sel[k*SW +: SW]  = pin_cfg[k*32 + 8 +: SW];
            // reserved bits (and RO_SEL bits above log2(M))
            wire unused_pin = ^{pin_cfg[k*32 + 13 +: 19], pin_cfg[k*32 + 2 +: 2],
                                pin_cfg[k*32 + 8 + SW +: (5 - SW)]};
        end
    endgenerate

    fc_ro_banks #(.M(M), .SW(SW)) u_ro (
`ifdef USE_POWER_PINS
        .VDD(VDD), .VSS(VSS),
`endif
        .rst_n(rst_sn), .en(ro_en), .sel(ro_sel), .div1(ro_div1),
        .dbg_en(c_dbg_ro_en), .dbg_bank(c_dbg_bank), .dbg_tap(c_dbg_tap), .dbg_out(dbg_ro));

    // ---------------------------------------------------------------- lane pins
    wire [31:0] lane_out;
    generate
        for (k = 0; k < 32; k = k + 1) begin : g_pin
            wire pin_dut_sig, pin_dut_single;
            if (k < N) begin : g_d
                assign pin_dut_sig    = lane_sig[k];
                assign pin_dut_single = lane_single[k];
            end else begin : g_nd
                assign pin_dut_sig    = 1'b0;
                assign pin_dut_single = 1'b0;
            end
            fc_lane_pin u_pin (
                .clk(clk), .rst_n(rst_sn),
                .src(pin_cfg[k*32 +: 2]), .psc(pin_cfg[k*32 + 4 +: 4]),
                .dut_sig(pin_dut_sig), .dut_single(pin_dut_single),
                .ro_div1(ro_div1[k]), .out(lane_out[k]));
        end
    endgenerate

    // ---------------------------------------------------------------- ALERT
    //  0 ALL_DONE : no lane busy and at least one lane done (rises when the last lane
    //               released by SYNC trips; falls at the next release)
    //  1 ANY_DONE : at least one lane done
    //  2 ALL_ARMED: at least one SINGLE lane, and every SINGLE lane armed (ready for SYNC)
    //  3 SYNC     : synchronized SYNC pad level (latency check)
    logic alert_q;
    wire  any_single = |lane_single;
    wire  all_armed  = any_single & (&(lane_armed | ~lane_single));
    always_ff @(posedge clk or negedge rst_sn) begin
        if (!rst_sn) alert_q <= 1'b0;
        else case (c_alert_sel)
            2'd0:    alert_q <= ~|lane_busy & |lane_done;
            2'd1:    alert_q <= |lane_done;
            2'd2:    alert_q <= all_armed;
            default: alert_q <= sync_s;
        endcase
    end

    // ---------------------------------------------------------------- CMP debug
    // Raw (unsynchronized) comparator of the selected lane, straight to bidir[25].
    wire dbg_cmp;
    generate
        if (N < 16) begin : g_dbgc
            assign dbg_cmp = (c_dbg_lane < N) ? b_cmp[c_dbg_lane] : 1'b0;
        end else begin : g_dbgc_full
            assign dbg_cmp = b_cmp[c_dbg_lane];
        end
    endgenerate

    // ---------------------------------------------------------------- pad functions
    // Normal function of every bidir pad: out / oe / ie.
    logic [39:0] f_out, f_oe, f_ie;
    integer p;
    always @* begin
        f_out = '0;
        f_oe  = '1;
        f_ie  = '0;
        // MISO: Hi-Z while CS_N is high unless CTRL.MISO_DRIVE
        f_out[0] = miso;
        f_oe[0]  = ~csn_s | c_miso_drive;
        f_ie[0]  = ~f_oe[0];
        f_out[1] = alert_q;
        // lane pins
        for (p = 0; p < 12; p = p + 1) f_out[2 + p]  = lane_out[p];
        for (p = 0; p < 8;  p = p + 1) f_out[16 + p] = lane_out[12 + p];
        for (p = 0; p < 12; p = p + 1) f_out[39 - p] = lane_out[20 + p];
        // soft loopbacks: first pad is always an input; second pad copies it when enabled
        f_oe[14]  = 1'b0;  f_ie[14] = 1'b1;
        f_out[15] = c_lb_a & bidir_in[14];
        f_oe[15]  = c_lb_a; f_ie[15] = ~c_lb_a;
        f_oe[26]  = 1'b0;  f_ie[26] = 1'b1;
        f_out[27] = c_lb_b & bidir_in[26];
        f_oe[27]  = c_lb_b; f_ie[27] = ~c_lb_b;
        // debug outputs
        f_out[24] = dbg_ro;
        f_out[25] = dbg_cmp;
    end

    // Pad test modes (PADMODE registers), per pad:
    //  0 normal function             4 weak pull-up only   (oe=0, ie=1, pu=1)
    //  1 Hi-Z      (oe=0, ie=1)      5 weak pull-down only (oe=0, ie=1, pd=1)
    //  2 drive 0   (oe=1, ie=1)      6 Hi-Z, Schmitt input (oe=0, ie=1, cs=1)
    //  3 drive 1   (oe=1, ie=1)      7 normal function with ie forced to 1
    genvar q;
    generate
        for (q = 0; q < 40; q = q + 1) begin : g_pad
            wire [2:0] m = pad_mode[q*3 +: 3];
            wire normal = (m == 3'd0) | (m == 3'd7);
            assign bidir_out[q] = normal ? f_out[q] : (m == 3'd3);
            assign bidir_oe[q]  = normal ? f_oe[q]  : ((m == 3'd2) | (m == 3'd3));
            assign bidir_ie[q]  = (m == 3'd0) ? f_ie[q] : 1'b1;
            assign bidir_pu[q]  = (m == 3'd4);
            assign bidir_pd[q]  = (m == 3'd5);
            assign bidir_cs[q]  = (m == 3'd6);
            assign bidir_sl[q]  = c_slew;
        end
    endgenerate
endmodule

`default_nettype wire
