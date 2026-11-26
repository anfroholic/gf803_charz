// Reset synchronizer: asynchronous assert, synchronous (2-flop) release.
// Every flop in chip_core takes the output as an asynchronous active-low reset, so all
// DUT-band controls go off the moment rst_n falls, even without a clock.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_rst_sync (
    input  wire clk,
    input  wire rst_n_in,
    output wire rst_n_out
);
    logic [1:0] r;
    always_ff @(posedge clk or negedge rst_n_in) begin
        if (!rst_n_in) r <= 2'b00;
        else           r <= {r[0], 1'b1};
    end
    assign rst_n_out = r[1];
endmodule

`default_nettype wire
