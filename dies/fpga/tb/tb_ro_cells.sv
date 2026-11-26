// Gate-level check of fc_ro_ring with the PDK's gf180mcu_fd_sc_mcu7t5v0 verilog models
// (compiled WITHOUT `SIM, with iverilog -gspecify so the models' specify delays apply).
// For every cell type used in the RO banks (27 types + the fanout-loaded ring):
//   * en = 0: the ring is static (no edges for 1 us)
//   * en = 1: the ring oscillates (parity / side-input polarity are right)
//   * en = 0 again: it stops
// This also proves every cell name and pin name in fc_ro_ring exists in the PDK.
// Prints "TB_SUMMARY pass=<n> fail=<n>".
`timescale 1ns/1ps
`default_nettype none

module tb_ro_cells;
`ifdef USE_POWER_PINS
    supply1 VDD;
    supply0 VSS;
`endif
    localparam NT = 28;   // 27 cell types + the FO=3 inv_1 ring
    // type, stages, fanout per test ring (bank table values; type 26 = dlyb_1)
    localparam [NT*8-1:0] T_TYPE = {8'd0, 8'd26, 8'd25, 8'd24, 8'd23, 8'd22, 8'd21, 8'd20, 8'd19,
        8'd18, 8'd17, 8'd16, 8'd15, 8'd14, 8'd13, 8'd12, 8'd11, 8'd10, 8'd9, 8'd8, 8'd7, 8'd6,
        8'd5, 8'd4, 8'd3, 8'd2, 8'd1, 8'd0};
    localparam [NT*8-1:0] T_NSTG = {8'd13, 8'd5, 8'd11, 8'd18, 8'd25, 8'd18, 8'd13, 8'd15, 8'd15,
        8'd21, 8'd17, 8'd17, 8'd13, 8'd17, 8'd15, 8'd19, 8'd25, 8'd25, 8'd19, 8'd31, 8'd29, 8'd25,
        8'd43, 8'd29, 8'd45, 8'd45, 8'd41, 8'd33};
    localparam [NT*8-1:0] T_FO = {8'd3, {(NT-1){8'd0}}};

    reg  [NT-1:0] en = '0;
    wire [NT-1:0] out;
    integer edges [0:NT-1];

    genvar g;
    generate
        for (g = 0; g < NT; g = g + 1) begin : g_r
            fc_ro_ring #(.TYPE(T_TYPE[g*8 +: 8]), .NSTG(T_NSTG[g*8 +: 8]), .FO(T_FO[g*8 +: 8])) u_ring (
`ifdef USE_POWER_PINS
                .VDD(VDD), .VSS(VSS),
`endif
                .en(en[g]), .enb(~en[g]), .out(out[g]));
            always @(out[g]) edges[g] = edges[g] + 1;
        end
    endgenerate

    integer i, n_pass = 0, n_fail = 0, e_off, e_on, e_stop;
    initial begin
        for (i = 0; i < NT; i = i + 1) edges[i] = 0;
        #500;
        for (i = 0; i < NT; i = i + 1) begin
            edges[i] = 0;
            #1000 e_off = edges[i];
            en[i] = 1'b1;
            edges[i] = 0;
            #2000 e_on = edges[i];
            en[i] = 1'b0;
            #500 edges[i] = 0;
            #1000 e_stop = edges[i];
            if (e_off == 0 && e_on > 10 && e_stop == 0) begin
                n_pass = n_pass + 1;
                $display("PASS: ring %0d (type %0d, %0d stages, fo %0d): static off, %0d edges in 2 us on (model period ~%0.1f ns), stops",
                         i, T_TYPE[i*8 +: 8], T_NSTG[i*8 +: 8], T_FO[i*8 +: 8], e_on, 4000.0 / e_on);
            end else begin
                n_fail = n_fail + 1;
                $display("FAIL: ring %0d (type %0d): edges off=%0d on=%0d after-stop=%0d",
                         i, T_TYPE[i*8 +: 8], e_off, e_on, e_stop);
            end
        end
        $display("TB_SUMMARY pass=%0d fail=%0d", n_pass, n_fail);
        $finish;
    end
endmodule

`default_nettype wire
