// One ring oscillator built from explicit gf180mcu_fd_sc_mcu7t5v0 cells.
//
// Stage 0 is a nand2_1 (A1 = feedback, A2 = en): en = 0 stops the ring with its output
// high. Stages 1..NSTG-1 are TYPE cells; multi-input cells take their side inputs from
// en / enb so that, when enabled, each acts as an inverter (or buffer) on its A1/I/I0
// input, and when disabled each is forced to a constant. FO > 0 hangs FO extra inv_1
// inputs on every stage output (fanout-loaded ring).
// Inverting types need NSTG odd; non-inverting types (xor2, buf, clkbuf, mux2, dlyb)
// oscillate for any NSTG (the NAND is the only inversion).
//
// Every cell instance and the ring nets carry "ro_stg" in their names: the LibreLane
// resizer is configured not to touch .*ro_stg.* . All cells are (* keep *).
//
// Under `SIM the ring is replaced by a behavioural oscillator with half period HALF_PS,
// so event simulators do not spin on a zero-delay loop.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none
`include "fpga_defines.vh"

/* verilator lint_off UNUSEDPARAM */   // TYPE/NSTG/FO are unused in the SIM model
module fc_ro_ring #(
    parameter TYPE    = 0,
    parameter NSTG    = 33,
    parameter FO      = 0,
    parameter HALF_PS = 6000
) (
`ifdef USE_POWER_PINS
    inout  wire VDD,
    inout  wire VSS,
`endif
    input  wire en,
    input  wire enb,
    output wire out
);
/* verilator lint_on UNUSEDPARAM */
`ifdef SIM
    // ------------------------------------------------------------ behavioural model
    reg osc;
    initial osc = 1'b0;
    always begin
        if (en === 1'b1) begin
            #(HALF_PS / 1000.0) osc = ~osc;
        end else begin
            osc = 1'b0;
            @(en);
        end
    end
    assign out = osc;
    wire unused_sim = enb;
`else
    // ------------------------------------------------------------ standard cells
    // TYPE codes (see fc_ro_banks.sv for the bank table):
    //  0 inv_1     1 inv_2     2 inv_4     3 inv_8     4 clkinv_1  5 clkinv_4
    //  6 nand2_1   7 nand2_2   8 nand2_4   9 nor2_1   10 nor2_2   11 nor2_4
    // 12 nand3_1  13 nor3_1   14 nand4_1  15 nor4_1   16 aoi21_1  17 oai21_1
    // 18 aoi22_1  19 oai22_1  20 xor2_1   21 xnor2_1  22 buf_1    23 buf_4
    // 24 clkbuf_1 25 mux2_1   26 dlyb_1
    (* keep *) wire [NSTG-1:0] ro_stg_n;
    // en / enb fan out to every stage. The stages are dont_touch, so the resizer cannot
    // buffer that fanout itself (RSZ-3006 in the first chip run): each ring drives its side
    // inputs from its own kept buf_8s, and the outer ro_en net sees one load.
    (* keep *) wire ro_stg_e, ro_stg_eb;
    (* keep *) gf180mcu_fd_sc_mcu7t5v0__buf_8 ro_stg_ebuf  (.I(en),  .Z(ro_stg_e)  `FC_PG);
    (* keep *) gf180mcu_fd_sc_mcu7t5v0__buf_8 ro_stg_ebbuf (.I(enb), .Z(ro_stg_eb) `FC_PG);
    wire unused_eb = ro_stg_eb;   // inverter/buffer rings use only en

    (* keep *) gf180mcu_fd_sc_mcu7t5v0__nand2_1 ro_stg_en (
        .A1(ro_stg_n[NSTG-1]), .A2(ro_stg_e), .ZN(ro_stg_n[0]) `FC_PG);

    genvar i, j;
    generate
        for (i = 1; i < NSTG; i = i + 1) begin : g_s
            if (TYPE == 0) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__inv_1 ro_stg (.I(ro_stg_n[i-1]), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 1) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__inv_2 ro_stg (.I(ro_stg_n[i-1]), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 2) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__inv_4 ro_stg (.I(ro_stg_n[i-1]), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 3) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__inv_8 ro_stg (.I(ro_stg_n[i-1]), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 4) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__clkinv_1 ro_stg (.I(ro_stg_n[i-1]), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 5) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__clkinv_4 ro_stg (.I(ro_stg_n[i-1]), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 6) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nand2_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_e), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 7) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nand2_2 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_e), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 8) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nand2_4 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_e), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 9) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nor2_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 10) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nor2_2 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 11) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nor2_4 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 12) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nand3_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_e), .A3(ro_stg_e), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 13) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nor3_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .A3(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 14) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nand4_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_e), .A3(ro_stg_e), .A4(ro_stg_e), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 15) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__nor4_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .A3(ro_stg_eb), .A4(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 16) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__aoi21_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_e), .B(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 17) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__oai21_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .B(ro_stg_e), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 18) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__aoi22_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_e), .B1(ro_stg_eb), .B2(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 19) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__oai22_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .B1(ro_stg_e), .B2(ro_stg_e), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 20) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__xor2_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .Z(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 21) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__xnor2_1 ro_stg (.A1(ro_stg_n[i-1]), .A2(ro_stg_eb), .ZN(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 22) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__buf_1 ro_stg (.I(ro_stg_n[i-1]), .Z(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 23) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__buf_4 ro_stg (.I(ro_stg_n[i-1]), .Z(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 24) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__clkbuf_1 ro_stg (.I(ro_stg_n[i-1]), .Z(ro_stg_n[i]) `FC_PG);
            end else if (TYPE == 25) begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__mux2_1 ro_stg (.I0(ro_stg_n[i-1]), .I1(ro_stg_eb), .S(ro_stg_eb), .Z(ro_stg_n[i]) `FC_PG);
            end else begin : t
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__dlyb_1 ro_stg (.I(ro_stg_n[i-1]), .Z(ro_stg_n[i]) `FC_PG);
            end
            for (j = 0; j < FO; j = j + 1) begin : g_ld
                // ZN goes to a kept net with no load: an empty .ZN() fails LibreLane's
                // disconnected-pin check (576 critical pins in the first routed run).
                (* keep *) wire ro_stg_ldo;
                (* keep *) gf180mcu_fd_sc_mcu7t5v0__inv_1 ro_stg_ld (.I(ro_stg_n[i]), .ZN(ro_stg_ldo) `FC_PG);
                wire unused_ldo = ro_stg_ldo;
            end
        end
    endgenerate

    assign out = ro_stg_n[NSTG-1];
`endif
endmodule

`default_nettype wire
