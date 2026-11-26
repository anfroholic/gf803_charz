// One RO bank: M identical rings, only the selected one enabled, an M:1 mux and a first
// /2 stage clocked by the mux output.
//   raw  = selected ring output (the bank's undivided signal, for the debug pin)
//   div1 = raw / 2 (goes to the lane pin's prescaler)
// With en = 0 every ring is stopped and raw is constant.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_ro_bank #(
    parameter M       = 16,
    parameter TYPE    = 0,
    parameter NSTG    = 33,
    parameter FO      = 0,
    parameter HALF_PS = 6000,    // SIM only: ring i runs at HALF_PS + 64*i
    parameter SW      = (M > 1) ? $clog2(M) : 1
) (
`ifdef USE_POWER_PINS
    inout  wire          VDD,
    inout  wire          VSS,
`endif
    input  wire          rst_n,
    input  wire          en,
    input  wire [SW-1:0] sel,
    output wire          raw,
    output wire          div1
);
    wire [M-1:0] ro_out;

    genvar i;
    generate
        for (i = 0; i < M; i = i + 1) begin : g_ro
            localparam [SW-1:0] IDX = i;
            wire ro_en  = en & (sel == IDX);
            wire ro_enb = ~ro_en;
            fc_ro_ring #(
                .TYPE(TYPE), .NSTG(NSTG), .FO(FO), .HALF_PS(HALF_PS + 64 * i)
            ) u_ring (
`ifdef USE_POWER_PINS
                .VDD(VDD), .VSS(VSS),
`endif
                .en(ro_en), .enb(ro_enb), .out(ro_out[i]));
        end
    endgenerate

    assign raw = ro_out[sel];

    logic d1;
    always_ff @(posedge raw or negedge rst_n) begin
        if (!rst_n) d1 <= 1'b0;
        else        d1 <= ~d1;
    end
    assign div1 = d1;
endmodule

`default_nettype wire
