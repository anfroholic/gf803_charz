// One lane pin: source select + /2^p ripple prescaler.
//   src 0: constant 0
//   src 1: DUT lane (SINGLE: the trip pulse, undivided and combinational from the trip
//          flop; otherwise the AUTO toggle through the prescaler). 0 on pins >= N.
//   src 2: the pin's RO bank (after its first /2 stage) through the prescaler
//   src 3: clk/2 (a toggle flop) through the prescaler
// Every path to the pad is a flop output or the trip flop, through static muxes. clk itself
// never reaches the pad: a combinational clk -> pad path makes STA treat the pad wire as
// clock network, which the resizer will not repair (first chip run, 3 mm wires to the north
// pads at 14-17 ns slew).
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_lane_pin (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [1:0] src,
    input  wire [3:0] psc,
    input  wire       dut_sig,
    input  wire       dut_single,
    input  wire       ro_div1,
    output wire       out
);
    logic clk_half;
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) clk_half <= 1'b0;
        else        clk_half <= ~clk_half;
    end

    wire ck_in = (src == 2'd1) ? dut_sig :
                 (src == 2'd2) ? ro_div1 :
                 (src == 2'd3) ? clk_half : 1'b0;
    wire div;

    fc_ripple #(.STAGES(15), .SELW(4)) u_psc (
        .ck(ck_in), .rst_n(rst_n), .sel(psc), .out(div));

    assign out = (src == 2'd0)               ? 1'b0    :
                 (src == 2'd1 && dut_single) ? dut_sig : div;
endmodule

`default_nettype wire
