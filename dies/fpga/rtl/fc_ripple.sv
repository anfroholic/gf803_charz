// Ripple divider: STAGES toggle flops, each clocked by the previous stage.
// out = ck / 2^sel (sel = 0 passes ck through). Every tap is a flop output (or ck itself),
// selected by a static mux, so the output is glitch-free while sel is held.
// The chain runs in the clock domain of ck (RO, DUT toggle or clk); it has no timing
// relation to clk except through the static select.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_ripple #(
    parameter STAGES = 15,
    parameter SELW   = 4
) (
    input  wire            ck,
    input  wire            rst_n,
    input  wire [SELW-1:0] sel,
    output wire            out
);
    wire [STAGES:0] t;
    assign t[0] = ck;

    genvar i;
    generate
        for (i = 0; i < STAGES; i = i + 1) begin : g_st
            logic q;
            always_ff @(posedge t[i] or negedge rst_n) begin
                if (!rst_n) q <= 1'b0;
                else        q <= ~q;
            end
            assign t[i+1] = q;
        end
    endgenerate

    generate
        if ((1 << SELW) > STAGES + 1) begin : g_clamp
            localparam [SELW-1:0] SMAX = STAGES;
            assign out = (sel > SMAX) ? t[STAGES] : t[sel];
        end else begin : g_direct
            assign out = t[sel];
        end
    endgenerate
endmodule

`default_nettype wire
