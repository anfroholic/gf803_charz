// Site select for one DUT lane: registered one-hot ROW / COL with break-before-make.
//
// Used by v1 bands and by the switched-site lanes of a v3 band (PLAN.md F16, RW = 8, CW = 6
// so a crossbar-sized address that is out of range selects nothing).
//
// Site (row, col) is driven when en = 1, row < R and col < 2. Any change of the wanted site first
// drives ROW and COL all-zero; the new site is applied only after both have been all-zero
// for >= BBM full clk cycles (this also holds after reset and after a disable/enable).
// ROW and COL are flop outputs with no logic after them.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

module fc_lane_site #(
    parameter R   = 32,          // rows per lane, 2..2**RW
    parameter BBM = 2,           // 1..3
    parameter RW  = 5,           // row address width
    parameter CW  = 1            // column address width (columns >= 2 select nothing)
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire          en,
    input  wire [RW-1:0] row,
    input  wire [CW-1:0] col,
    output logic [R-1:0] row_oh,
    output logic [1:0]   col_oh,
    output wire          settled     // ROW/COL equal the wanted site (or all-zero if none)
);
    localparam [1:0] NEED = BBM - 1;

    logic [R-1:0] row_want;
    wire  [1:0]   col_want = ~en ? 2'b00 : (col == 0) ? 2'b01 : (col == 1) ? 2'b10 : 2'b00;

    // Decode by compare so an out-of-range row (>= R) selects nothing.
    genvar r;
    generate
        for (r = 0; r < R; r = r + 1) begin : g_row
            localparam [RW-1:0] RI = r;
            assign row_want[r] = en & (row == RI);
        end
    endgenerate

    // A row outside 0..R-1 or a column outside 0..1 means "no site": both stay off.
    wire          valid   = |row_want & |col_want;
    wire [R-1:0]  row_eff = valid ? row_want : '0;
    wire [1:0]    col_eff = valid ? col_want : 2'b00;

    wire match = (row_oh == row_eff) && (col_oh == col_eff);
    wire off   = ~|row_oh && ~|col_oh;
    assign settled = match;

    logic [1:0] gap;       // full cycles ROW/COL have been all-zero (saturating)

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            row_oh <= '0;
            col_oh <= 2'b00;
            gap    <= 2'd0;
        end else begin
            gap <= off ? ((gap == 2'd3) ? 2'd3 : gap + 2'd1) : 2'd0;
            if (!match) begin
                if (!off) begin
                    row_oh <= '0;
                    col_oh <= 2'b00;
                end else if (gap >= NEED) begin
                    row_oh <= row_eff;
                    col_oh <= col_eff;
                end
            end
        end
    end
endmodule

`default_nettype wire
