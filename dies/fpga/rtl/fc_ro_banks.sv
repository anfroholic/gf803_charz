// The 32 RO banks (bank k feeds lane pin k) and the RO debug path to bidir[24].
//
// Bank table. Stage counts target ~80 MHz at tt/25C/3.3V from the mcu7t5v0 NLDM liberty
// (4 fF wire per stage assumed, see REGMAP.md for the estimate at ss/ff). NSTG includes
// the nand2_1 enable stage.
//
//  bank cell        NSTG FO  est. f (MHz) tt / ss125C3V0 / ffn40C3V6
//   0-3 inv_1        33   0    77.8 / 40.8 / 129.9   (4 identical banks: 64 rings)
//   4   inv_2        41   0    79.7 / 41.7 / 132.5
//   5   inv_4        45   0    80.9 / 42.2 / 133.8
//   6   inv_8        45   0    79.2 / 41.1 / 131.6
//   7   clkinv_1     29   0    78.6 / 40.9 / 132.1
//   8   clkinv_4     43   0    79.5 / 41.5 / 132.7
//   9   nand2_1      25   0    78.7 / 40.3 / 133.5
//  10   nand2_2      29   0    81.7 / 41.6 / 139.0
//  11   nand2_4      31   0    79.0 / 39.9 / 135.1
//  12   nor2_1       19   0    83.1 / 41.5 / 145.6
//  13   nor2_2       25   0    79.4 / 40.0 / 138.6
//  14   nor2_4       25   0    80.7 / 40.3 / 141.6
//  15   nand3_1      19   0    80.8 / 40.4 / 139.7
//  16   nor3_1       15   0    78.3 / 38.6 / 139.6
//  17   nand4_1      17   0    75.3 / 37.3 / 131.5
//  18   nor4_1       13   0    73.9 / 36.2 / 133.5
//  19   aoi21_1      17   0    84.4 / 41.8 / 148.8
//  20   oai21_1      17   0    80.9 / 39.9 / 143.1
//  21   aoi22_1      21   0    78.0 / 38.9 / 136.2
//  22   oai22_1      15   0    84.2 / 42.1 / 146.8
//  23   xor2_1 (buf) 15   0    78.3 / 39.0 / 137.6
//  24   xnor2_1      13   0    84.0 / 41.5 / 148.6
//  25   buf_1        18   0    77.9 / 39.7 / 133.2
//  26   buf_4        25   0    79.6 / 41.4 / 132.9
//  27   clkbuf_1     18   0    81.1 / 41.8 / 137.4
//  28   mux2_1       11   0    80.8 / 39.7 / 143.2
//  29   dlyb_1        5   0    82.4 / 39.8 / 149.5
//  30   inv_1 FO=4   13   3    78.8 / 41.6 / 130.4   (each stage drives 1 + 3 inv_1)
//  31   inv_1 long   97   0    26.6 / 14.0 /  44.4   (3x stages: separates per-stage delay
//                                                     from fixed mux/divider overhead)
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_ro_banks #(
    parameter M  = 16,
    parameter SW = (M > 1) ? $clog2(M) : 1
) (
`ifdef USE_POWER_PINS
    inout  wire            VDD,
    inout  wire            VSS,
`endif
    input  wire            rst_n,
    input  wire [31:0]     en,          // per bank
    input  wire [32*SW-1:0] sel,        // per bank
    output wire [31:0]     div1,        // per bank, to the lane pins
    // debug pin
    input  wire            dbg_en,
    input  wire [4:0]      dbg_bank,
    input  wire [2:0]      dbg_tap,     // 0 raw, 1..7 raw / 2^tap
    output wire            dbg_out
);
    localparam [32*8-1:0] BANK_TYPE = {
        8'd0, 8'd0, 8'd26, 8'd25, 8'd24, 8'd23, 8'd22, 8'd21,
        8'd20, 8'd19, 8'd18, 8'd17, 8'd16, 8'd15, 8'd14, 8'd13,
        8'd12, 8'd11, 8'd10, 8'd9, 8'd8, 8'd7, 8'd6, 8'd5,
        8'd4, 8'd3, 8'd2, 8'd1, 8'd0, 8'd0, 8'd0, 8'd0};  // bank 31 ... bank 0
    localparam [32*8-1:0] BANK_NSTG = {
        8'd97, 8'd13, 8'd5, 8'd11, 8'd18, 8'd25, 8'd18, 8'd13,
        8'd15, 8'd15, 8'd21, 8'd17, 8'd17, 8'd13, 8'd17, 8'd15,
        8'd19, 8'd25, 8'd25, 8'd19, 8'd31, 8'd29, 8'd25, 8'd43,
        8'd29, 8'd45, 8'd45, 8'd41, 8'd33, 8'd33, 8'd33, 8'd33};  // bank 31 ... bank 0
    localparam [32*8-1:0] BANK_FO = {
        8'd0, 8'd3, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0,
        8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0,
        8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0,
        8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0, 8'd0};  // bank 31 ... bank 0
    // SIM only: behavioural half period of ring 0 of each bank (from the tt estimate).
    localparam [32*16-1:0] BANK_HALF_PS = {
        16'd18797, 16'd6345, 16'd6068, 16'd6188, 16'd6165, 16'd6281, 16'd6418, 16'd5952,
        16'd6386, 16'd5938, 16'd6410, 16'd6180, 16'd5924, 16'd6766, 16'd6640, 16'd6386,
        16'd6188, 16'd6196, 16'd6297, 16'd6017, 16'd6329, 16'd6120, 16'd6353, 16'd6289,
        16'd6361, 16'd6313, 16'd6180, 16'd6274, 16'd6427, 16'd6427, 16'd6427, 16'd6427};

    wire [31:0] raw;

    genvar b;
    generate
        for (b = 0; b < 32; b = b + 1) begin : g_bank
            fc_ro_bank #(
                .M(M), .SW(SW),
                .TYPE(BANK_TYPE[b*8 +: 8]),
                .NSTG(BANK_NSTG[b*8 +: 8]),
                .FO(BANK_FO[b*8 +: 8]),
                // SIM: +8 ps per bank so that the testbench can tell banks apart
                .HALF_PS(BANK_HALF_PS[b*16 +: 16] + 8 * b)
            ) u_bank (
`ifdef USE_POWER_PINS
                .VDD(VDD), .VSS(VSS),
`endif
                .rst_n(rst_n), .en(en[b]), .sel(sel[b*SW +: SW]),
                .raw(raw[b]), .div1(div1[b]));
        end
    endgenerate

    // Debug: selected bank's raw ring output, optionally divided by a 7-stage ripple.
    wire dbg_raw = dbg_en & raw[dbg_bank];
    wire dbg_div;
    fc_ripple #(.STAGES(7), .SELW(3)) u_dbg_div (
        .ck(dbg_raw), .rst_n(rst_n), .sel(dbg_tap), .out(dbg_div));
    assign dbg_out = dbg_en & dbg_div;
endmodule

`default_nettype wire
