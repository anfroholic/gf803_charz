// One DUT lane: site select, precharge/force interlock, timing sequencer, trip flop.
//
// Modes (cfg mode field):
//   OFF/SMU (0): no precharge. FSEL/SSEL follow their bits (through the interlock).
//   HOLD    (1): precharge held on.
//   SINGLE  (2): precharge, then wait (ARMED) for the global SYNC pulse. All armed lanes
//                release on the same clk edge; the lane signal (pulse) goes high on that
//                edge and is cleared asynchronously by the first trip of CMP. After the
//                trip is seen the lane re-precharges and re-arms by itself.
//   AUTO    (3): free-running: release; on trip (synchronized) precharge for t_pre cycles
//                and release again. The lane signal toggles once per trip.
// Polarity: pol = 0 (n lane): precharge high, the DUT discharges DF, trip = CMP falling.
//           pol = 1 (p lane): precharge low,  the DUT charges DF,    trip = CMP rising.
//
// The trip flop is the only clock-asynchronous storage here: an async-clear flop set by
// clk at release and cleared by the polarity-corrected CMP. Its D input holds 0 once it
// has been cleared, so comparator chatter after the first trip cannot set it again.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none

`include "fpga_defines.vh"

module fc_lane_engine #(
    parameter R   = `ROWS_PER_LANE,   // v1 only (v2 decode sizes are the XB_* defines)
    parameter BBM = 2,
    parameter SW  = `LANE_SEL_W,
    parameter SITE = 0                // v2/v3 band: 1 = switched-site lane (PLAN.md F16)
) (
    input  wire          clk,
    input  wire          rst_n,
    // configuration (static between writes)
    input  wire [7:0]    cfg_row,      // v1 uses [4:0]
    input  wire [5:0]    cfg_col,      // v1 uses [0]
    input  wire          cfg_sel,
    input  wire          cfg_pol,
    input  wire [1:0]    cfg_mode,
    input  wire          cfg_fsel,
    input  wire          cfg_ssel,
    input  wire          cfg_cen,
    input  wire [7:0]    cfg_tpre,
    input  wire          restart,      // 1 clk: the lane's config word was written
    input  wire          sync_pulse,   // 1 clk: global release (pad SYNC or CMD.SYNC)
    input  wire          clr_done,     // 1 clk: clear the done flag
    // dut_band
    input  wire          cmp,          // raw, asynchronous
    output wire [SW-1:0] sel_oh,       // the lane's dut_band select bus (fpga_defines.vh)
    output wire          fsel,
    output wire          fselb,
    output logic         ssel,
    output logic         sselb,
    output wire          pre,
    output wire          preb,
    output logic         cen,
    // lane pin + status
    output wire          sig,          // SINGLE: trip pulse; otherwise AUTO toggle
    output wire          single,       // lane is in SINGLE mode (pin bypasses prescaler)
    output wire          armed,
    output wire          busy,
    output logic         done
);
    localparam [1:0] M_OFF = 2'd0, M_SINGLE = 2'd2, M_AUTO = 2'd3;   // HOLD = 1
    localparam [1:0] S_IDLE = 2'd0, S_PRE = 2'd1, S_ARMED = 2'd2, S_REL = 2'd3;

    // ---------------------------------------------------------------- site select
    wire site_ok;              // the select bus has reached the configured site
`ifdef DUT_BAND_XBAR
    wire [31:0] unused_r = R;     // R is a v1 parameter
    generate
        if (SITE != 0) begin : g_site
            // switched-site lane: one-hot ROW in select bits 0.., COL[2] right above them
            // (gen/slane.py); the rest of the bus stays low
            localparam SR = `XB_SITE_ROWS;
            wire [SR-1:0] row_oh;
            wire [1:0]    col_oh;
            fc_lane_site #(.R(SR), .BBM(BBM), .RW(8), .CW(6)) u_site (
                .clk(clk), .rst_n(rst_n), .en(cfg_sel), .row(cfg_row), .col(cfg_col),
                .row_oh(row_oh), .col_oh(col_oh), .settled(site_ok));
            assign sel_oh = {{(SW - SR - 2){1'b0}}, col_oh, row_oh};
        end else begin : g_xbar
            wire [`XB_NA-1:0]  ra_oh;
            wire [`XB_NB-1:0]  rb_oh;
            wire [`XB_NCA-1:0] ca_oh;
            wire [`XB_NCB-1:0] cb_oh;
            fc_lane_xsel #(.NA(`XB_NA), .NB(`XB_NB), .NCA(`XB_NCA), .NCB(`XB_NCB), .BBM(BBM)) u_site (
                .clk(clk), .rst_n(rst_n), .en(cfg_sel), .row(cfg_row), .col(cfg_col),
                .ra_oh(ra_oh), .rb_oh(rb_oh), .ca_oh(ca_oh), .cb_oh(cb_oh), .settled(site_ok));
            assign sel_oh = {cb_oh, ca_oh, rb_oh, ra_oh};
        end
    endgenerate
`else
    wire [R-1:0] row_oh;
    wire [1:0]   col_oh;
    wire unused_cfg_site = ^{cfg_row[7:5], cfg_col[5:1]};
    wire [31:0] unused_site = SITE;   // v2/v3 parameter
    fc_lane_site #(.R(R), .BBM(BBM)) u_site (
        .clk(clk), .rst_n(rst_n), .en(cfg_sel), .row(cfg_row[4:0]), .col(cfg_col[0]),
        .row_oh(row_oh), .col_oh(col_oh), .settled(site_ok));
    assign sel_oh = {col_oh, row_oh};
`endif

    // ---------------------------------------------------------------- sequencer
    logic [1:0] state;
    logic [7:0] cnt;           // full cycles PRE has been on with the site settled
    logic [1:0] rel_age;       // full cycles since release (saturating)
    logic       tgl;           // AUTO toggle
    logic       pulse_q;       // trip flop
    wire        pulse_s;       // trip flop, synchronized

    wire pre_done  = pre & site_ok & ({1'b0, cnt} + 9'd1 >= {1'b0, cfg_tpre});
    wire rel_single = (state == S_ARMED) & (cfg_mode == M_SINGLE) & pre & sync_pulse;
    wire rel_auto   = (state == S_PRE)   & (cfg_mode == M_AUTO)   & pre_done;
    wire release_now = ~restart & (rel_single | rel_auto);
    wire tripped    = (state == S_REL) & (rel_age >= 2'd2) & ~pulse_s;

    wire pre_req = ~restart ? (((state == S_PRE) | (state == S_ARMED)) & (cfg_mode != M_OFF)
                               & ~release_now)
                            : (cfg_mode != M_OFF);

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state   <= S_IDLE;
            cnt     <= 8'd0;
            rel_age <= 2'd0;
            tgl     <= 1'b0;
            done    <= 1'b0;
        end else begin
            // t_pre counts from the last config write, with the final site connected
            cnt     <= (pre & site_ok & ~restart) ? ((cnt == 8'hFF) ? 8'hFF : cnt + 8'd1) : 8'd0;
            rel_age <= (state == S_REL) ? ((rel_age == 2'd3) ? 2'd3 : rel_age + 2'd1) : 2'd0;
            if (clr_done) done <= 1'b0;
            if (restart) begin
                state <= S_PRE;
                tgl   <= 1'b0;
                done  <= 1'b0;
            end else begin
                case (state)
                    S_IDLE:  if (cfg_mode != M_OFF) state <= S_PRE;
                    S_PRE: begin
                        if (cfg_mode == M_OFF)                          state <= S_IDLE;
                        else if (rel_auto)                              state <= S_REL;
                        else if (cfg_mode == M_SINGLE && pre_done)      state <= S_ARMED;
                    end
                    S_ARMED: begin
                        if (cfg_mode != M_SINGLE || !pre)               state <= S_PRE;
                        else if (rel_single) begin
                            state <= S_REL;
                            done  <= 1'b0;
                        end
                    end
                    default: begin // S_REL
                        if (cfg_mode != M_SINGLE && cfg_mode != M_AUTO) state <= S_PRE;
                        else if (tripped) begin
                            state <= S_PRE;
                            if (cfg_mode == M_AUTO) tgl  <= ~tgl;
                            else                    done <= 1'b1;
                        end
                    end
                endcase
            end
        end
    end

    // ---------------------------------------------------------------- trip flop
    // trip_raw = 1 when DF has crossed the comparator threshold in the lane's direction.
    wire trip_raw = cfg_pol ? cmp : ~cmp;
    wire pulse_rn = rst_n & ~trip_raw;
    wire pulse_d  = ~restart & (release_now | (pulse_q & (state == S_REL)));

    always_ff @(posedge clk or negedge pulse_rn) begin
        if (!pulse_rn) pulse_q <= 1'b0;
        else           pulse_q <= pulse_d;
    end

    fc_sync2 #(.W(1)) u_psync (.clk(clk), .rst_n(rst_n), .d(pulse_q), .q(pulse_s));

    // ---------------------------------------------------------------- interlocked outputs
    fc_lane_ilock #(.BBM(BBM)) u_ilock (
        .clk(clk), .rst_n(rst_n), .pre_req(pre_req), .fsel_req(cfg_fsel),
        .pre(pre), .preb(preb), .fsel(fsel), .fselb(fselb));

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ssel  <= 1'b0;
            sselb <= 1'b1;
            cen   <= 1'b0;
        end else begin
            ssel  <= cfg_ssel;
            sselb <= ~cfg_ssel;
            cen   <= cfg_cen | (cfg_mode == M_SINGLE) | (cfg_mode == M_AUTO);
        end
    end

    assign single = (cfg_mode == M_SINGLE);
    assign sig    = single ? pulse_q : tgl;
    assign armed  = (state == S_ARMED);
    assign busy   = (state == S_REL);
endmodule

`default_nettype wire
