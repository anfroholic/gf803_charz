// PIPELINE STUB ONLY (dies/fpga/asic/harden.sh STUB=1): instantiates dut_band with every
// digital input low, so floorplan / PDN / pin access can be checked before the real core.
`default_nettype none
module chip_core #(parameter NUM_INPUT_PADS = 8, parameter NUM_BIDIR_PADS = 40,
                   parameter NUM_ANALOG_PADS = 6) (
`ifdef USE_POWER_PINS
    inout  wire VDD, inout wire VSS,
`endif
    input  wire clk, input wire rst_n,
    input  wire [NUM_INPUT_PADS-1:0] input_in, output wire [NUM_INPUT_PADS-1:0] input_pu,
    output wire [NUM_INPUT_PADS-1:0] input_pd,
    input  wire [NUM_BIDIR_PADS-1:0] bidir_in, output wire [NUM_BIDIR_PADS-1:0] bidir_out,
    output wire [NUM_BIDIR_PADS-1:0] bidir_oe, output wire [NUM_BIDIR_PADS-1:0] bidir_cs,
    output wire [NUM_BIDIR_PADS-1:0] bidir_sl, output wire [NUM_BIDIR_PADS-1:0] bidir_ie,
    output wire [NUM_BIDIR_PADS-1:0] bidir_pu, output wire [NUM_BIDIR_PADS-1:0] bidir_pd,
    inout  wire [NUM_ANALOG_PADS-1:0] analog
);
    localparam N = 12, R = 32;
    reg [N*R-1:0] row;
    always @(posedge clk) row <= rst_n ? {row[N*R-2:0], input_in[0]} : '0;
    wire [N-1:0] cmp;
    assign input_pu = '0; assign input_pd = '0;
    assign bidir_oe = '1; assign bidir_cs = '0; assign bidir_sl = '0; assign bidir_ie = '0;
    assign bidir_pu = '0; assign bidir_pd = '0;
    assign bidir_out = {28'd0, cmp ^ row[N*R-1 -: N]};
    dut_band u_band (
`ifdef USE_POWER_PINS
        .VDD(VDD), .VSS(VSS),
`endif
        .FORCE(analog[0]), .SENSE(analog[1]), .AVDD(analog[2]), .VG(analog[3]),
        .VD(analog[4]), .VS(analog[5]),
        .ROW(row), .COL(row[2*N-1:0]), .FSEL(row[N-1:0]), .FSELB(~row[N-1:0]),
        .SSEL(row[2*N-1:N]), .SSELB(~row[2*N-1:N]), .PRE(row[3*N-1:2*N]),
        .PREB(~row[3*N-1:2*N]), .CEN(row[4*N-1:3*N]), .CMP(cmp));
endmodule
`default_nettype wire
