// Hard interlock for one DUT lane's precharge TG (PRE) and FORCE T-switch (FSEL).
//
// Guarantees, by construction (no register can override them):
//  * PRE and FSEL are never 1 together (that would short the FORCE pad to VD).
//  * Break-before-make: PRE rises only after FSEL has been 0 for >= BBM full clk cycles,
//    and FSEL rises only after PRE has been 0 for >= BBM full clk cycles.
//  * A FORCE request wins: while fsel_req = 1 the precharge request is ignored.
//  * Reset (asynchronous): PRE = FSEL = 0, PREB = FSELB = 1.
//  * Each complementary pair comes from two flops on the same clock edge, with no logic
//    between the flops and the macro pins.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_lane_ilock #(
    parameter BBM = 2            // 1..3
) (
    input  wire clk,
    input  wire rst_n,
    input  wire pre_req,
    input  wire fsel_req,
    output logic pre,
    output logic preb,
    output logic fsel,
    output logic fselb
);
    localparam [1:0] NEED = BBM - 1;

    logic [1:0] pre_off;   // full cycles PRE has been 0 (saturating)
    logic [1:0] fsel_off;  // full cycles FSEL has been 0 (saturating)

    wire pre_nxt  = pre_req & ~fsel_req & ~fsel & (fsel_off >= NEED);
    wire fsel_nxt = fsel_req & ~pre & (pre_off >= NEED);

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pre      <= 1'b0;
            fsel     <= 1'b0;
            pre_off  <= 2'd0;
            fsel_off <= 2'd0;
        end else begin
            pre      <= pre_nxt;
            fsel     <= fsel_nxt;
            pre_off  <= pre  ? 2'd0 : ((pre_off  == 2'd3) ? 2'd3 : pre_off  + 2'd1);
            fsel_off <= fsel ? 2'd0 : ((fsel_off == 2'd3) ? 2'd3 : fsel_off + 2'd1);
        end
    end

    // Complement flops: async set, same D inverted.
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            preb  <= 1'b1;
            fselb <= 1'b1;
        end else begin
            preb  <= ~pre_nxt;
            fselb <= ~fsel_nxt;
        end
    end
endmodule

`default_nettype wire
