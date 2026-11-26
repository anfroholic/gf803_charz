// Two-flop synchronizer, W bits, async reset to RST.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_sync2 #(
    parameter W = 1,
    parameter [W-1:0] RST = {W{1'b0}}
) (
    input  wire         clk,
    input  wire         rst_n,
    input  wire [W-1:0] d,
    output wire [W-1:0] q
);
    logic [W-1:0] s1, s2;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            s1 <= RST;
            s2 <= RST;
        end else begin
            s1 <= d;
            s2 <= s1;
        end
    end
    assign q = s2;
endmodule

`default_nettype wire
