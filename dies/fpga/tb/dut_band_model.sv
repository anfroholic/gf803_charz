// Behavioural model of the dut_band analog macro for the chip_core testbenches.
// Same module name and ports as rtl/dut_band_bb.v; compiled instead of the black box.
//
// Per lane, the DF node is modelled by one bit `above` (DF above the comparator trip):
//  * PRE rising (precharge to VD): after 2 ns, above = 1 for an n lane, 0 for a p lane.
//  * PRE falling (release): the selected DUT discharges (n) / charges (p) DF; after
//    trip_time(lane) ns `above` flips. No site selected: never trips. Row 0 (the empty
//    reference site): trips only after t_empty (leakage).
//  * CMP = CEN & above. With chatter[l] set the comparator bounces 5 times (1.5 ns pulses)
//    right after each trip.
// trip_time = t_base[l] + r * t_row + c * t_col.
`timescale 1ns/1ps
`default_nettype none
`include "fpga_defines.vh"

module dut_band (
`ifdef USE_POWER_PINS
    inout  wire VDD,
    inout  wire VSS,
`endif
    inout  wire AVDD,
    inout  wire FORCE,
    inout  wire SENSE,
    inout  wire VG,
    inout  wire VD,
    inout  wire VS,
    input  wire [`N_DUT_LANES*`ROWS_PER_LANE-1:0] ROW,
    input  wire [`N_DUT_LANES*2-1:0]              COL,
    input  wire [`N_DUT_LANES-1:0]                FSEL,
    input  wire [`N_DUT_LANES-1:0]                FSELB,
    input  wire [`N_DUT_LANES-1:0]                SSEL,
    input  wire [`N_DUT_LANES-1:0]                SSELB,
    input  wire [`N_DUT_LANES-1:0]                PRE,
    input  wire [`N_DUT_LANES-1:0]                PREB,
    input  wire [`N_DUT_LANES-1:0]                CEN,
    output wire [`N_DUT_LANES-1:0]                CMP
);
    localparam N = `N_DUT_LANES;
    localparam R = `ROWS_PER_LANE;

    // ---- knobs, set by the testbench through hierarchical references
    reg  [N-1:0] is_p;
    reg  [N-1:0] chatter;
    real         t_base [0:N-1];
    real         t_row, t_col, t_empty;
    integer      n_trips [0:N-1];

    reg  [N-1:0] above;
    assign CMP = CEN & above;

    integer i;
    initial begin
        is_p    = '0;
        chatter = '0;
        above   = '0;
        t_row   = 10.0;
        t_col   = 5.0;
        t_empty = 4000.0;
        for (i = 0; i < N; i = i + 1) begin
            t_base[i]  = 200.3 + 37.0 * i;   // .3 keeps every trip off the 40 ns clk grid
            n_trips[i] = 0;
        end
    end

    // trip time of the site selected in lane l; < 0: nothing selected
    function real trip_time(input integer l);
        integer r, c, rs, cs;
        begin
            rs = -1; cs = -1;
            for (r = 0; r < R; r = r + 1) if (ROW[l*R + r]) rs = r;
            for (c = 0; c < 2; c = c + 1) if (COL[l*2 + c]) cs = c;
            if (rs < 0 || cs < 0)  trip_time = -1.0;
            else if (rs == 0)      trip_time = t_empty;
            else                   trip_time = t_base[l] + rs * t_row + cs * t_col;
        end
    endfunction

    genvar g;
    generate
        for (g = 0; g < N; g = g + 1) begin : g_lane
            real tt;
            always @(posedge PRE[g]) begin
                #2;
                if (PRE[g]) above[g] = !is_p[g];
            end
            always @(negedge PRE[g]) begin
                tt = trip_time(g);
                fork : w
                    begin
                        if (tt >= 0.0) begin
                            #(tt);
                            above[g] = is_p[g];
                            n_trips[g] = n_trips[g] + 1;
                            if (chatter[g]) begin
                                repeat (5) begin
                                    #1.5 above[g] = !is_p[g];
                                    #1.5 above[g] = is_p[g];
                                end
                            end
                        end else begin
                            @(posedge PRE[g]);
                        end
                        disable w;
                    end
                    begin
                        @(posedge PRE[g]);
                        disable w;
                    end
                join
            end
        end
    endgenerate
endmodule

`default_nettype wire
