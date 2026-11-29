// Site select for one crossbar DUT lane (dut_band v2, dies/fpga/PLAN.md F14): registered
// one-hot row / column predecode with break-before-make.
//
// Row r drives its gate line when RA[r / NB] & RB[r % NB]; column c connects to the lane buses
// when CA[c / NCB] & CB[c % NCB] (the AND sits in the band, next to each row / column). NB and
// NCB are powers of two, so the decode is a bit slice of the address.
// Exactly one RA, one RB, one CA and one CB are high when en = 1 and the address is in range;
// a row >= NA * NB or a column >= NCA * NCB selects nothing (all four groups zero). A row or
// column that the band did not draw (below the range but past that lane's array) has no
// driver: the lines go high and nothing connects. dut_band's manifest lists what exists.
//
// Any change of the wanted site first drives all four groups to zero; the new site is applied
// only after they have all been zero for >= BBM full clk cycles (also after reset and after
// a disable/enable). Every output is a flop with no logic after it.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_lane_xsel #(
    parameter NA  = 15,
    parameter NB  = 16,          // power of 2
    parameter NCA = 6,
    parameter NCB = 8,           // power of 2
    parameter BBM = 2            // 1..3
) (
    input  wire            clk,
    input  wire            rst_n,
    input  wire            en,
    input  wire [7:0]      row,
    input  wire [5:0]      col,
    output logic [NA-1:0]  ra_oh,
    output logic [NB-1:0]  rb_oh,
    output logic [NCA-1:0] ca_oh,
    output logic [NCB-1:0] cb_oh,
    output wire            settled   // outputs equal the wanted site (or all-zero if none)
);
    localparam [1:0] NEED = BBM - 1;
    localparam BB = $clog2(NB);
    localparam CB = $clog2(NCB);

    wire [7:0] ra_i = row >> BB;
    wire [7:0] rb_i = row & (NB - 1);
    wire [5:0] ca_i = col >> CB;
    wire [5:0] cb_i = col & (NCB - 1);

    logic [NA-1:0]  ra_w;
    logic [NB-1:0]  rb_w;
    logic [NCA-1:0] ca_w;
    logic [NCB-1:0] cb_w;
    genvar i;
    generate
        for (i = 0; i < NA; i = i + 1) begin : g_ra
            assign ra_w[i] = (ra_i == i);
        end
        for (i = 0; i < NB; i = i + 1) begin : g_rb
            assign rb_w[i] = (rb_i == i);
        end
        for (i = 0; i < NCA; i = i + 1) begin : g_ca
            assign ca_w[i] = (ca_i == i);
        end
        for (i = 0; i < NCB; i = i + 1) begin : g_cb
            assign cb_w[i] = (cb_i == i);
        end
    endgenerate

    // in range: row < NA*NB and col < NCA*NCB, else no site at all
    wire valid = en & (|ra_w) & (|ca_w);
    wire [NA-1:0]  ra_e = valid ? ra_w : '0;
    wire [NB-1:0]  rb_e = valid ? rb_w : '0;
    wire [NCA-1:0] ca_e = valid ? ca_w : '0;
    wire [NCB-1:0] cb_e = valid ? cb_w : '0;

    wire match = (ra_oh == ra_e) && (rb_oh == rb_e) && (ca_oh == ca_e) && (cb_oh == cb_e);
    wire off   = ~|ra_oh && ~|rb_oh && ~|ca_oh && ~|cb_oh;
    assign settled = match;

    logic [1:0] gap;       // full cycles all groups have been zero (saturating)

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ra_oh <= '0;
            rb_oh <= '0;
            ca_oh <= '0;
            cb_oh <= '0;
            gap   <= 2'd0;
        end else begin
            gap <= off ? ((gap == 2'd3) ? 2'd3 : gap + 2'd1) : 2'd0;
            if (!match) begin
                if (!off) begin
                    ra_oh <= '0;
                    rb_oh <= '0;
                    ca_oh <= '0;
                    cb_oh <= '0;
                end else if (gap >= NEED) begin
                    ra_oh <= ra_e;
                    rb_oh <= rb_e;
                    ca_oh <= ca_e;
                    cb_oh <= cb_e;
                end
            end
        end
    end
endmodule

`default_nettype wire
