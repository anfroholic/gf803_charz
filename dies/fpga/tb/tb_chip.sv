// chip_core system testbench (iverilog -g2012 -DSIM).
// Drives the chip_core ports like the tester: SPI on input_in[2:0], SYNC on input_in[3],
// a pad model on bidir_*, and the behavioural dut_band (tb/dut_band_model.sv).
// Continuous monitors check the dut_band interlocks on every clk cycle.
// Prints "PASS:"/"FAIL:" per check and a summary line "TB_SUMMARY pass=<n> fail=<n>".
`timescale 1ns/1ps
`default_nettype none
`include "fpga_defines.vh"

module tb_chip;
    localparam N    = `N_DUT_LANES;
    localparam R    = `ROWS_PER_LANE;
    localparam M    = `RO_PER_BANK;
    localparam real TCLK = 40.0;          // 25 MHz: the timing-closure target

    // ------------------------------------------------------------------ DUT
    reg         clk = 1'b0;
    reg         rst_n = 1'b0;
    reg  [7:0]  input_in;
    wire [7:0]  input_pu, input_pd;
    wire [39:0] bidir_in, bidir_out, bidir_oe, bidir_cs, bidir_sl, bidir_ie, bidir_pu, bidir_pd;
    wire [5:0]  analog;

    always #(TCLK / 2) clk = ~clk;

    chip_core #(.NUM_INPUT_PADS(8), .NUM_BIDIR_PADS(40), .NUM_ANALOG_PADS(6)) u_core (
        .clk(clk), .rst_n(rst_n),
        .input_in(input_in), .input_pu(input_pu), .input_pd(input_pd),
        .bidir_in(bidir_in), .bidir_out(bidir_out), .bidir_oe(bidir_oe), .bidir_cs(bidir_cs),
        .bidir_sl(bidir_sl), .bidir_ie(bidir_ie), .bidir_pu(bidir_pu), .bidir_pd(bidir_pd),
        .analog(analog));

    // ------------------------------------------------------------------ pad model
    // Pad level: own driver, else the tester's driver, else the weak pull, else float_val.
    // The core sees the level only with ie = 1 (0 otherwise).
    reg  [39:0] ext_en  = '0;
    reg  [39:0] ext_val = '0;
    reg         float_val = 1'b0;
    wire [39:0] pad_lvl;
    genvar gp;
    generate
        for (gp = 0; gp < 40; gp = gp + 1) begin : g_padm
            assign pad_lvl[gp] = bidir_oe[gp] ? bidir_out[gp] :
                                 ext_en[gp]   ? ext_val[gp]   :
                                 bidir_pu[gp] ? 1'b1 : bidir_pd[gp] ? 1'b0 : float_val;
            assign bidir_in[gp] = bidir_ie[gp] & pad_lvl[gp];
        end
    endgenerate

    // ------------------------------------------------------------------ bookkeeping
    integer n_pass = 0, n_fail = 0;
    task check(input cond, input string msg);
        begin
            if (cond === 1'b1) begin
                n_pass = n_pass + 1;
                $display("PASS: %s", msg);
            end else begin
                n_fail = n_fail + 1;
                $display("FAIL: %s  (t=%0t)", msg, $time);
            end
        end
    endtask

    function integer lane_pad(input integer k);
        if (k < 12)      lane_pad = 2 + k;
        else if (k < 20) lane_pad = 16 + (k - 12);
        else             lane_pad = 39 - (k - 20);
    endfunction

    function [31:0] lane_word(input [7:0] row, input [5:0] col, input sel, input pol,
                              input [1:0] mode, input fsel, input ssel, input cen,
                              input [7:0] tpre);
`ifdef DUT_BAND_XBAR
        lane_word = {row, tpre, 3'd0, cen, ssel, fsel, mode, pol, sel, col};
`else
        lane_word = {8'd0, tpre, 3'd0, cen, ssel, fsel, mode, pol, sel, col[0], row[4:0]};
`endif
    endfunction

    // One lane's site from chip_core's select bus (fpga_defines.vh layout), as row * 64 + col;
    // -1: nothing selected; -2: malformed (a group not one-hot, or groups not driven together).
    localparam LSW = `LANE_SEL_W;
`ifdef DUT_BAND_XBAR
    localparam [31:0] LANE_MASK = 32'hFFFF_1FFF;
    localparam [7:0]  EMPTY_ROW = `XB_EMPTY_ROW;   // no lane draws it: column background
`else
    localparam [31:0] LANE_MASK = 32'h00FF_1FFF;
    localparam [7:0]  EMPTY_ROW = 8'd0;      // the empty reference site
`endif
    // switched-site lane (v3, F16): its select bus is one-hot ROW[SR] then COL[2]
`ifdef DUT_BAND_XBAR
    localparam SR = `XB_SITE_ROWS;
    function integer is_site(input integer l);
        is_site = (`XB_SITE_LANES >> l) & 1;
    endfunction
`else
    localparam SR = R;
    function integer is_site(input integer l);
        is_site = 1;
    endfunction
`endif

    function integer site_of(input integer l);
        integer q, n0, n1, n2, n3, a, b, c2, d;
        reg [LSW-1:0] v;
        begin
            v = u_core.b_sel[l*LSW +: LSW];
            n0 = 0; n1 = 0; n2 = 0; n3 = 0; a = 0; b = 0; c2 = 0; d = 0;
`ifdef DUT_BAND_XBAR
            if (is_site(l)) begin
                for (q = 0; q < SR; q = q + 1) if (v[q]) begin n0 = n0 + 1; a = q; end
                for (q = 0; q < 2; q = q + 1)  if (v[SR + q]) begin n1 = n1 + 1; b = q; end
                for (q = SR + 2; q < LSW; q = q + 1) if (v[q]) n2 = n2 + 1;   // must stay low
                if (n0 + n1 + n2 == 0) site_of = -1;
                else if (n0 == 1 && n1 == 1 && n2 == 0) site_of = a * 64 + b;
                else site_of = -2;
            end else begin
                for (q = 0; q < `XB_NA; q = q + 1)  if (v[q]) begin n0 = n0 + 1; a = q; end
                for (q = 0; q < `XB_NB; q = q + 1)  if (v[`XB_NA + q]) begin n1 = n1 + 1; b = q; end
                for (q = 0; q < `XB_NCA; q = q + 1) if (v[`XB_NA + `XB_NB + q]) begin n2 = n2 + 1; c2 = q; end
                for (q = 0; q < `XB_NCB; q = q + 1) if (v[`XB_NA + `XB_NB + `XB_NCA + q]) begin n3 = n3 + 1; d = q; end
                if (n0 + n1 + n2 + n3 == 0) site_of = -1;
                else if (n0 == 1 && n1 == 1 && n2 == 1 && n3 == 1)
                    site_of = (a * `XB_NB + b) * 64 + c2 * `XB_NCB + d;
                else site_of = -2;
            end
`else
            for (q = 0; q < R; q = q + 1) if (v[q]) begin n0 = n0 + 1; a = q; end
            for (q = 0; q < 2; q = q + 1) if (v[R + q]) begin n1 = n1 + 1; b = q; end
            if (n0 + n1 == 0) site_of = -1;
            else if (n0 == 1 && n1 == 1) site_of = a * 64 + b;
            else site_of = -2;
`endif
        end
    endfunction

    function [31:0] pin_word(input [1:0] src, input [3:0] psc, input [3:0] rosel,
                             input roen);
        pin_word = {19'd0, roen, rosel, psc, 2'b00, src};
    endfunction

    // edge recorders on every bidir output
    real    t_rise_first [0:39];
    real    t_rise_last  [0:39];
    real    t_fall_first [0:39];
    integer n_rise [0:39];
    integer n_fall [0:39];
    generate
        for (gp = 0; gp < 40; gp = gp + 1) begin : g_edges
            always @(posedge bidir_out[gp]) begin
                if (n_rise[gp] == 0) t_rise_first[gp] = $realtime;
                t_rise_last[gp] = $realtime;
                n_rise[gp] = n_rise[gp] + 1;
            end
            always @(negedge bidir_out[gp]) begin
                if (n_fall[gp] == 0) t_fall_first[gp] = $realtime;
                n_fall[gp] = n_fall[gp] + 1;
            end
        end
    endgenerate
    task clear_edges;
        integer i;
        for (i = 0; i < 40; i = i + 1) begin
            n_rise[i] = 0; n_fall[i] = 0;
        end
    endtask
    function real period_of(input integer pad);
        if (n_rise[pad] < 2) period_of = -1.0;
        else period_of = (t_rise_last[pad] - t_rise_first[pad]) / (n_rise[pad] - 1);
    endfunction

    // ------------------------------------------------------------------ SPI master
    // Mode 0. MOSI changes after SCK falls; MISO sampled at SCK rising edges.
    reg  [31:0] wbuf [0:63];
    reg  [31:0] rbuf [0:63];
    reg  [7:0]  hdr;
    real        sck_half = 2 * TCLK;           // SCK = clk/4
    wire        miso = bidir_oe[0] ? bidir_out[0] : 1'bz;

    task spi_xfer(input w, input [6:0] a, input integer nw);
        integer i, b;
        reg [7:0] cmd;
        begin
            cmd = {w, a};
            input_in[2] = 1'b0;                    // CS_N
            #(4 * TCLK);
            for (b = 7; b >= 0; b = b - 1) begin
                input_in[1] = cmd[b];
                #(sck_half) input_in[0] = 1'b1;
                hdr[b] = miso;
                #(sck_half) input_in[0] = 1'b0;
            end
            for (i = 0; i < nw; i = i + 1) begin
                for (b = 31; b >= 0; b = b - 1) begin
                    input_in[1] = wbuf[i][b];
                    #(sck_half) input_in[0] = 1'b1;
                    rbuf[i][b] = miso;
                    #(sck_half) input_in[0] = 1'b0;
                end
            end
            #(sck_half) input_in[2] = 1'b1;
            #(5 * TCLK);
        end
    endtask

    task reg_wr(input [6:0] a, input [31:0] d);
        begin wbuf[0] = d; spi_xfer(1'b1, a, 1); end
    endtask
    task reg_rd(input [6:0] a, output [31:0] d);
        begin wbuf[0] = 32'h0; spi_xfer(1'b0, a, 1); d = rbuf[0]; end
    endtask

    // ------------------------------------------------------------------ monitors
    // Checked on every falling clk edge (outputs change on rising edges):
    //  complementary pairs, PRE & FSEL never both 1, ROW/COL one-hot or zero (and both
    //  or neither), break-before-make >= 2 cycles for site changes and PRE <-> FSEL.
    integer mon_viol = 0;
    integer mon_samples = 0;
    reg     mon_en = 1'b0;
    integer site_zero [0:N-1];
    integer site_prev [0:N-1];
    integer pre_zero [0:N-1];
    integer fsel_zero [0:N-1];
    reg     pre_prev [0:N-1];
    reg     fsel_prev [0:N-1];

    task mon_err(input string s);
        begin
            mon_viol = mon_viol + 1;
            if (mon_viol < 20) $display("MONITOR: %s (t=%0t)", s, $time);
        end
    endtask

    integer ml, st;
    reg         pre_s, preb_s, fsel_s, fselb_s, ssel_s, sselb_s;
    initial begin
        for (ml = 0; ml < N; ml = ml + 1) begin
            site_zero[ml] = 0; site_prev[ml] = -1; pre_zero[ml] = 0; fsel_zero[ml] = 0;
            pre_prev[ml] = 1'b0; fsel_prev[ml] = 1'b0;
        end
    end
    always @(negedge clk) if (mon_en) begin
        mon_samples = mon_samples + 1;
        for (ml = 0; ml < N; ml = ml + 1) begin
            pre_s   = u_core.b_pre[ml];   preb_s  = u_core.b_preb[ml];
            fsel_s  = u_core.b_fsel[ml];  fselb_s = u_core.b_fselb[ml];
            ssel_s  = u_core.b_ssel[ml];  sselb_s = u_core.b_sselb[ml];
            if (pre_s !== ~preb_s)   mon_err($sformatf("lane %0d PRE/PREB not complementary", ml));
            if (fsel_s !== ~fselb_s) mon_err($sformatf("lane %0d FSEL/FSELB not complementary", ml));
            if (ssel_s !== ~sselb_s) mon_err($sformatf("lane %0d SSEL/SSELB not complementary", ml));
            if (pre_s & fsel_s)      mon_err($sformatf("lane %0d PRE and FSEL both on", ml));
            st = site_of(ml);
            if (st == -2) mon_err($sformatf("lane %0d select groups not one-hot / not driven together", ml));
            if (st != -1) begin
                if (site_prev[ml] == -1) begin
                    if (site_zero[ml] < 2) mon_err($sformatf("lane %0d site on after %0d zero cycles", ml, site_zero[ml]));
                end else if (site_prev[ml] != st) begin
                    mon_err($sformatf("lane %0d site changed without break", ml));
                end
                site_zero[ml] = 0;
            end else begin
                site_zero[ml] = site_zero[ml] + 1;
            end
            site_prev[ml] = st;
            if (pre_s && !pre_prev[ml] && fsel_zero[ml] < 2)
                mon_err($sformatf("lane %0d PRE on %0d cycles after FSEL off", ml, fsel_zero[ml]));
            if (fsel_s && !fsel_prev[ml] && pre_zero[ml] < 2)
                mon_err($sformatf("lane %0d FSEL on %0d cycles after PRE off", ml, pre_zero[ml]));
            pre_zero[ml]  = pre_s  ? 0 : pre_zero[ml] + 1;
            fsel_zero[ml] = fsel_s ? 0 : fsel_zero[ml] + 1;
            pre_prev[ml]  = pre_s;
            fsel_prev[ml] = fsel_s;
        end
    end

    // ------------------------------------------------------------------ helpers
    reg [31:0] rd, exp32;
    integer    i, k, l, j, pad;
    real       per, expv, tt_max, tt_exp [0:N-1];
    reg [N-1:0] all_n;

    task wait_clk(input integer n);
        repeat (n) @(posedge clk);
    endtask

    task sync_pad_pulse;
        begin
            @(posedge clk); #7;
            input_in[3] = 1'b1;
            #(3 * TCLK);
            input_in[3] = 1'b0;
        end
    endtask

    function real model_tt(input integer lane, input integer row, input integer col);
        if (is_site(lane) ? (row == 0) : (row == EMPTY_ROW)) model_tt = u_core.u_band.t_empty;
        else model_tt = u_core.u_band.t_base[lane] + row * u_core.u_band.t_row
                        + col * u_core.u_band.t_col;
    endfunction

    function real ro_half_ns(input integer bank, input integer idx);
        ro_half_ns = (u_core.u_ro.BANK_HALF_PS[bank*16 +: 16] + 8 * bank + 64 * idx) / 1000.0;
    endfunction

    function integer row_of(input integer lane);   // a distinct non-empty row per lane
        row_of = 1 + ((lane * 3) % ((is_site(lane) ? SR : R) - 1));
    endfunction

    // =================================================================== tests
    initial begin
        input_in = 8'b0000_0100;      // CS_N high
        clear_edges();
        all_n = '1;
        if ($test$plusargs("vcd")) begin
            $dumpfile("tb_chip.vcd");
            $dumpvars(0, tb_chip);
        end
        #(5.3 * TCLK);
        rst_n = 1'b1;
        wait_clk(5);
        mon_en = 1'b1;

        // ---------------------------------------------------------------- 1 SPI + registers
        $display("== 1. SPI and register file");
        reg_rd(7'h00, rd);
        check(rd == `FPGA_CHIP_ID, $sformatf("ID = %08h", rd));
        check(hdr == 8'hA5, $sformatf("command-phase MISO = %02h (0xA5)", hdr));
        reg_rd(7'h01, rd);
        check(rd == {8'(M), 8'(R), 8'(N), `FPGA_RTL_VERSION}, $sformatf("PARAMS = %08h", rd));
        reg_wr(7'h02, 32'hDEAD_BEEF);
        reg_rd(7'h02, rd);
        check(rd == 32'hDEAD_BEEF, "SCRATCH write/readback");
        wbuf[0] = 32'h1234_5678; spi_xfer(1'b1, 7'h02, 1);
        check(rbuf[0] == 32'hDEAD_BEEF, "write returns old value in the same transaction");
        reg_rd(7'h02, rd);
        check(rd == 32'h1234_5678, "SCRATCH second write");
        reg_wr(7'h03, 32'hFFFF_FFFF);
        reg_rd(7'h03, rd);
        check(rd == 32'h01FF_0F3F, $sformatf("CTRL reserved bits read 0 (%08h)", rd));
        reg_wr(7'h03, 32'h0);
        // lanes
        for (l = 0; l < N; l = l + 1) reg_wr(7'h20 + l, 32'hFFFF_FFFF ^ (l << 3));
        exp32 = 1;
        for (l = 0; l < N; l = l + 1) begin
            reg_rd(7'h20 + l, rd);
            if (rd != ((32'hFFFF_FFFF ^ (l << 3)) & LANE_MASK)) exp32 = 0;
        end
        check(exp32[0], "LANE[0..N-1] write/readback, reserved bits 0");
        if (N < 16) begin
            reg_wr(7'h20 + N, 32'hFFFF_FFFF);
            reg_rd(7'h20 + N, rd);
            check(rd == 0, "LANE[N] (not implemented) reads 0");
        end
        reg_wr(7'h10, lane_word(5'd7, 1'b1, 1'b0, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd9));
        exp32 = 1;
        for (l = 0; l < N; l = l + 1) begin
            reg_rd(7'h20 + l, rd);
            if (rd != lane_word(5'd7, 1'b1, 1'b0, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd9)) exp32 = 0;
        end
        check(exp32[0], "LANE_ALL broadcast reaches every lane");
        reg_rd(7'h10, rd);
        check(rd == 0, "LANE_ALL reads 0");
        // pins: burst write 32 words, burst read back
        for (k = 0; k < 32; k = k + 1) wbuf[k] = {k[7:0], 8'h5A, k[7:0], 8'hFF};
        spi_xfer(1'b1, 7'h40, 32);
        for (k = 0; k < 32; k = k + 1) wbuf[k] = 0;
        spi_xfer(1'b0, 7'h40, 32);
        exp32 = 1;
        for (k = 0; k < 32; k = k + 1)
            if (rbuf[k] != ({k[7:0], 8'h5A, k[7:0], 8'hFF} & 32'h0000_1FF3)) exp32 = 0;
        check(exp32[0], "PIN[0..31] burst write + burst read (auto-increment)");
        reg_wr(7'h11, pin_word(2'd0, 4'd0, 4'd0, 1'b0));
        spi_xfer(1'b0, 7'h40, 32);
        exp32 = 1;
        for (k = 0; k < 32; k = k + 1) if (rbuf[k] != 0) exp32 = 0;
        check(exp32[0], "PIN_ALL broadcast clears all pins");
        // pad modes
        for (k = 0; k < 5; k = k + 1) wbuf[k] = 32'hFFFF_FFFF;
        wbuf[0] = 32'hFFFF_FFF0;                   // keep MISO (pad 0) normal
        spi_xfer(1'b1, 7'h18, 5);
        for (k = 0; k < 5; k = k + 1) wbuf[k] = 0;
        spi_xfer(1'b0, 7'h18, 5);
        check(rbuf[0] == 32'h7777_7770 && rbuf[1] == 32'h7777_7777 && rbuf[4] == 32'h7777_7777,
              "PADMODE[0..4] write/readback, reserved bits 0");
        for (k = 0; k < 5; k = k + 1) wbuf[k] = 0;
        spi_xfer(1'b1, 7'h18, 5);
        reg_rd(7'h04, rd);
        check(rd == 0, "CMD reads 0");
        reg_rd(7'h7F, rd);
        check(rd == 0, "unmapped address reads 0");
        // slower SCK
        sck_half = 4 * TCLK;
        reg_rd(7'h00, rd);
        check(rd == `FPGA_CHIP_ID, "ID at SCK = clk/8");
        sck_half = 2 * TCLK + 3.0;
        reg_rd(7'h00, rd);
        check(rd == `FPGA_CHIP_ID, "ID at SCK ~ clk/4 (unaligned)");
        sck_half = 2 * TCLK;

        // ---------------------------------------------------------------- 2 lane decode
        $display("== 2. lane decode");
        reg_wr(7'h10, 32'h0);
        for (l = 0; l < N; l = l + 1)
            reg_wr(7'h20 + l, lane_word(row_of(l), l[0], 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        exp32 = 1;
        for (l = 0; l < N; l = l + 1) begin
            if (site_of(l) != row_of(l) * 64 + l[0]) exp32 = 0;
        end
        check(exp32[0], "every lane: select bus decodes to its row and column");
        check(u_core.b_pre == 0 && u_core.b_fsel == 0 && u_core.b_ssel == 0 && u_core.b_cen == 0,
              "mode OFF: PRE/FSEL/SSEL/CEN all off");
        // change the site of lane 0 (break-before-make checked by the monitor)
        reg_wr(7'h20, lane_word(5'd2, 1'b1, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        check(site_of(0) == 2 * 64 + 1, "lane 0 moved to row 2 col 1");
        reg_wr(7'h10, lane_word(5'd3, 1'b0, 1'b0, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        check(u_core.b_sel == 0, "sel = 0: select bus all zero in every lane");
`ifdef DUT_BAND_XBAR
        reg_wr(7'h20, lane_word(8'd255, 6'd0, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        check(u_core.b_sel == 0, "row >= RA x RB selects nothing");
        reg_wr(7'h20, lane_word(8'd3, 6'd63, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        check(u_core.b_sel == 0, "column >= CA x CB selects nothing");
        reg_wr(7'h20, lane_word(8'(`XB_NA * `XB_NB - 1), 6'd47, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        check(site_of(0) == (`XB_NA * `XB_NB - 1) * 64 + 47,
              $sformatf("last addressable site (row %0d, column 47)", `XB_NA * `XB_NB - 1));
        reg_wr(7'h20, lane_word(8'(`XB_NA * `XB_NB), 6'd0, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        check(u_core.b_sel == 0, "first row past RA x RB selects nothing");
        // v3 switched-site lanes (F16): LANE_TYPE, and lane 6's one-hot ROW / COL decode
        reg_rd(7'h05, rd);
        check(rd == {8'd0, 8'(`XB_SITE_ROWS), 16'(`XB_SITE_LANES & ((1 << N) - 1))},
              $sformatf("LANE_TYPE = %08h", rd));
        if (is_site(6)) begin
            reg_wr(7'h20, lane_word(8'd0, 6'd0, 1'b0, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
            reg_wr(7'h26, lane_word(8'(SR - 1), 6'd1, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
            wait_clk(5);
            check(site_of(6) == (SR - 1) * 64 + 1,
                  $sformatf("site lane 6: last site (row %0d, column 1), ROW/COL one-hot", SR - 1));
            check(u_core.b_sel[6*LSW +: LSW] == ({{(LSW-1){1'b0}}, 1'b1} << (SR - 1)
                                                 | {{(LSW-1){1'b0}}, 1'b1} << (SR + 1)),
                  "site lane 6: ROW[SR-1] at bit SR-1, COL1 at bit SR+1, nothing else");
            reg_wr(7'h26, lane_word(8'(SR), 6'd0, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
            wait_clk(5);
            check(u_core.b_sel == 0, "site lane 6: row >= XB_SITE_ROWS selects nothing");
            reg_wr(7'h26, lane_word(8'd1, 6'd2, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
            wait_clk(5);
            check(u_core.b_sel == 0, "site lane 6: column >= 2 selects nothing (no ROW either)");
            reg_wr(7'h26, lane_word(8'd0, 6'd0, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
            wait_clk(5);
            check(site_of(6) == 0, "site lane 6: row 0 (empty reference site) selectable");
            reg_wr(7'h26, lane_word(8'd0, 6'd0, 1'b0, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
            wait_clk(5);
            check(u_core.b_sel == 0, "site lane 6 deselected");
        end
`else
        if (R < 32) begin
            reg_wr(7'h20, lane_word(R[4:0], 1'b0, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
            wait_clk(5);
            check(u_core.b_sel == 0, "row >= ROWS_PER_LANE selects nothing");
        end
`endif
        reg_wr(7'h20, lane_word(5'd0, 1'b1, 1'b1, 1'b0, 2'd0, 1'b0, 1'b0, 1'b0, 8'd0));
        wait_clk(5);
        check(site_of(0) == 0 * 64 + 1, "row 0 selectable");
        reg_wr(7'h20, 32'h0);

        // ---------------------------------------------------------------- 3 interlocks
        $display("== 3. interlocks");
        reg_wr(7'h20, lane_word(5'd1, 1'b0, 1'b1, 1'b0, 2'd1, 1'b1, 1'b0, 1'b0, 8'd0)); // HOLD + FSEL
        wait_clk(10);
        check(u_core.b_pre[0] == 0 && u_core.b_fsel[0] == 1, "HOLD with FSEL: FORCE wins, PRE stays off");
        reg_wr(7'h20, lane_word(5'd1, 1'b0, 1'b1, 1'b0, 2'd1, 1'b0, 1'b1, 1'b0, 8'd0)); // HOLD
        wait_clk(10);
        check(u_core.b_pre[0] == 1 && u_core.b_fsel[0] == 0 && u_core.b_ssel[0] == 1,
              "HOLD without FSEL: PRE on, SSEL independent");
        reg_wr(7'h20, lane_word(5'd1, 1'b0, 1'b1, 1'b0, 2'd0, 1'b1, 1'b1, 1'b1, 8'd0)); // SMU
        wait_clk(10);
        check(u_core.b_pre[0] == 0 && u_core.b_fsel[0] == 1 && u_core.b_cen[0] == 1,
              "SMU (OFF + fsel/ssel/cen): FSEL on, PRE off, CEN on");
        // CMP debug pin + CMP status bits
        reg_wr(7'h20, lane_word(5'd1, 1'b0, 1'b1, 1'b0, 2'd1, 1'b0, 1'b0, 1'b1, 8'd0)); // HOLD, cen
        reg_wr(7'h03, 32'h0000_0000);                                               // dbg lane 0
        wait_clk(10);
        check(bidir_out[25] == 1 && bidir_oe[25] == 1, "CMP debug pin shows lane 0 CMP (precharged n lane: 1)");
        reg_rd(7'h09, rd);
        check(rd[16] == 1'b1, "ST_BUSY.CMP[0] = 1 (synchronized CMP)");
        reg_wr(7'h03, 32'h0000_0100);                                               // dbg lane 1
        wait_clk(4);
        check(bidir_out[25] == 0, "CMP debug pin follows CTRL.DBG_CMP_LANE (lane 1: 0)");
        reg_wr(7'h20, 32'h0);
        reg_wr(7'h03, 32'h0);

        // random fuzz through SPI: random lane words (single and broadcast) and SYNCs
        for (j = 0; j < 150; j = j + 1) begin
            k = $urandom % (N + 2);
            exp32 = $urandom & 32'h0003_1FFF;          // tpre <= 3
            if (k == N)          reg_wr(7'h10, exp32);
            else if (k == N + 1) reg_wr(7'h04, 32'h1);
            else                 reg_wr(7'h20 + k, exp32);
            wait_clk($urandom % 12);
        end
        reg_wr(7'h10, 32'h0);
        wait_clk(10);
        check(mon_viol == 0, $sformatf("interlock monitor clean after SPI fuzz (%0d samples, %0d violations)",
                                       mon_samples, mon_viol));

        // asynchronous reset in the middle of activity
        reg_wr(7'h10, lane_word(5'd5, 1'b1, 1'b1, 1'b0, 2'd3, 1'b0, 1'b1, 1'b1, 8'd2));   // AUTO everywhere
        reg_wr(7'h11, pin_word(2'd1, 4'd0, 4'd0, 1'b0));
        wait_clk(40);
        #13 rst_n = 1'b0;
        #1;
        check(u_core.b_sel == 0 && u_core.b_pre == 0 && u_core.b_fsel == 0
              && u_core.b_ssel == 0 && u_core.b_cen == 0 && u_core.b_preb == '1 && u_core.b_fselb == '1
              && u_core.b_sselb == '1, "async reset: every dut_band control off within 1 ns, no clock edge");
        check(bidir_out[13:2] == 0, "async reset: lane pins low");
        #(3 * TCLK + 7) rst_n = 1'b1;
        wait_clk(4);
        reg_rd(7'h20, rd);
        check(rd == 0, "after reset: lane registers cleared");
        reg_rd(7'h00, rd);
        check(rd == `FPGA_CHIP_ID, "after reset: ID still reads");

        // ---------------------------------------------------------------- 4 SINGLE
        $display("== 4. SINGLE mode (SYNC-released trip pulses)");
        u_core.u_band.is_p = '0;
        u_core.u_band.is_p[1] = 1'b1;
        if (N > 5) u_core.u_band.is_p[5] = 1'b1;
        u_core.u_band.chatter = '0;
        u_core.u_band.chatter[2] = 1'b1;
        tt_max = 0.0;
        for (l = 0; l < N; l = l + 1) begin
            reg_wr(7'h20 + l, lane_word(row_of(l), l[0], 1'b1, u_core.u_band.is_p[l], 2'd2,
                                        1'b0, 1'b0, 1'b0, 8'd4));
            tt_exp[l] = model_tt(l, row_of(l), l % 2);
            if (tt_exp[l] > tt_max) tt_max = tt_exp[l];
        end
        reg_wr(7'h11, pin_word(2'd1, 4'd5, 4'd0, 1'b0));     // DUT source (prescaler ignored)
        reg_wr(7'h03, 32'h0000_0020);                        // ALERT = ALL_ARMED
        wait_clk(20);
        reg_rd(7'h08, rd);
        check(rd[16 +: N] == all_n, $sformatf("all lanes armed (ST_DONE.ARMED = %04h)", rd[31:16]));
        check(bidir_out[1] == 1, "ALERT(ALL_ARMED) high");
        check(u_core.b_pre == all_n && u_core.b_cen == all_n, "armed lanes hold precharge, CEN forced on");
        reg_wr(7'h03, 32'h0000_0000);                        // ALERT = ALL_DONE
        clear_edges();
        sync_pad_pulse();
        #(tt_max + 2000);
        exp32 = 1;
        for (l = 0; l < N; l = l + 1) begin
            pad = lane_pad(l);
            if (n_rise[pad] != 1 || n_fall[pad] != 1) begin
                exp32 = 0;
                $display("  lane %0d: %0d rises %0d falls", l, n_rise[pad], n_fall[pad]);
            end else if ((t_fall_first[pad] - t_rise_first[pad]) - tt_exp[l] > 0.01 ||
                         tt_exp[l] - (t_fall_first[pad] - t_rise_first[pad]) > 0.01) begin
                exp32 = 0;
                $display("  lane %0d: width %0.3f expected %0.3f", l,
                         t_fall_first[pad] - t_rise_first[pad], tt_exp[l]);
            end
            if (t_rise_first[pad] != t_rise_first[lane_pad(0)]) begin
                exp32 = 0;
                $display("  lane %0d released at %0.3f, lane 0 at %0.3f", l, t_rise_first[pad],
                         t_rise_first[lane_pad(0)]);
            end
        end
        check(exp32[0], "every lane: one pulse, rises on the common release edge, width = trip time (+-10 ps)");
        check(n_fall[lane_pad(2)] == 1, "chattering comparator (lane 2): pulse stays low after the first trip");
        check(u_core.u_band.n_trips[1] >= 1, "p lane (lane 1, pol = 1) trips on CMP rising");
        check(t_rise_first[lane_pad(0)] > 0 && (((t_rise_first[lane_pad(0)] - TCLK / 2.0) / TCLK)
              == $floor((t_rise_first[lane_pad(0)] - TCLK / 2.0) / TCLK)), "release is a clk rising edge");
        reg_rd(7'h08, rd);
        check(rd[0 +: N] == all_n, $sformatf("ST_DONE.DONE = %04h (all lanes)", rd[15:0]));
        reg_rd(7'h09, rd);
        check(rd[0 +: N] == 0, "ST_BUSY.BUSY = 0 after all trips");
        check(bidir_out[1] == 1, "ALERT(ALL_DONE) high");
        reg_rd(7'h0A, rd);
        check(rd[31:16] == 1, $sformatf("ST_IN.SYNC_COUNT = %0d", rd[31:16]));
        // second shot, released by CMD.SYNC, lanes re-armed by themselves
        wait_clk(20);
        reg_rd(7'h08, rd);
        check(rd[16 +: N] == all_n && rd[0 +: N] == all_n, "lanes re-armed after the trip; DONE kept until next release");
        clear_edges();
        reg_wr(7'h04, 32'h1);
        wait_clk(2);
        check(bidir_out[1] == 0, "ALERT(ALL_DONE) falls at the release");
        #(tt_max + 2000);
        exp32 = 1;
        for (l = 0; l < N; l = l + 1)
            if (n_rise[lane_pad(l)] != 1 || n_fall[lane_pad(l)] != 1) exp32 = 0;
        check(exp32[0], "second shot by CMD.SYNC: one pulse per lane");
        reg_wr(7'h04, 32'h2);
        reg_rd(7'h08, rd);
        check(rd[0 +: N] == 0, "CMD.CLR_DONE clears DONE");
        // a lane on the empty site is the last to finish; ALERT waits for it
        u_core.u_band.t_empty = 20000.0;
        reg_wr(7'h20, lane_word(EMPTY_ROW, 1'b0, 1'b1, 1'b0, 2'd2, 1'b0, 1'b0, 1'b0, 8'd4));
        wait_clk(20);
        clear_edges();
        reg_wr(7'h04, 32'h1);
        #(tt_max + 1000);
        reg_rd(7'h09, rd);
        check(rd[0] == 1'b1 && bidir_out[1] == 0, "empty-site lane 0 still busy, ALERT(ALL_DONE) low");
        #(u_core.u_band.t_empty);
        check(bidir_out[1] == 1, "ALERT(ALL_DONE) high once the empty-site lane trips");
        per = t_fall_first[lane_pad(0)] - t_rise_first[lane_pad(0)];
        check(per > u_core.u_band.t_empty - 0.01 && per < u_core.u_band.t_empty + 0.01,
              "empty-site pulse width = model leakage time");
        // SYNC while a lane is still precharging: that lane is not released
        reg_wr(7'h20, lane_word(5'd1, 1'b0, 1'b1, 1'b0, 2'd2, 1'b0, 1'b0, 1'b0, 8'd255));
        clear_edges();
        reg_wr(7'h04, 32'h1);
        #(tt_max + 1000);
        $display("  lane0 rises %0d, lane1 rises %0d", n_rise[lane_pad(0)], n_rise[lane_pad(1)]);
        check(n_rise[lane_pad(0)] == 0 && n_rise[lane_pad(1)] == 1,
              "SYNC during precharge: that lane stays armed-pending, others release");
        reg_wr(7'h10, 32'h0);
        reg_wr(7'h11, 32'h0);
        u_core.u_band.chatter = '0;
        u_core.u_band.is_p = '0;

        // ---------------------------------------------------------------- 5 AUTO
        $display("== 5. AUTO mode (free-running)");
        for (l = 0; l < N; l = l + 1)
            reg_wr(7'h20 + l, lane_word(row_of(l), l[0], 1'b1, 1'b0, 2'd3, 1'b0, 1'b0, 1'b0, 8'd3));
        reg_wr(7'h11, pin_word(2'd1, 4'd0, 4'd0, 1'b0));
        wait_clk(100);
        clear_edges();
        #(20000);
        exp32 = 1;
        for (l = 0; l < N; l = l + 1) begin
            expv = 2.0 * TCLK * ($ceil(model_tt(l, row_of(l), l % 2) / TCLK) + 3 + 3);
            per  = period_of(lane_pad(l));
            if (per < expv - 0.01 || per > expv + 0.01) begin
                exp32 = 0;
                $display("  lane %0d: period %0.2f expected %0.2f", l, per, expv);
            end
        end
        check(exp32[0], "AUTO: pin period = 2 * (ceil(t_trip/Tclk) + 3 + t_pre) * Tclk on every lane");
        reg_wr(7'h40 + 2, pin_word(2'd1, 4'd3, 4'd0, 1'b0));   // lane 2 through /8
        wait_clk(20);
        clear_edges();
        #(60000);
        expv = 8 * 2.0 * TCLK * ($ceil(model_tt(2, row_of(2), 0) / TCLK) + 6);
        per  = period_of(lane_pad(2));
        check(per > expv - 0.01 && per < expv + 0.01, $sformatf("AUTO through prescaler /8: %0.1f ns (exp %0.1f)", per, expv));
        reg_wr(7'h10, 32'h0);
        reg_wr(7'h11, 32'h0);

        // ---------------------------------------------------------------- 6 RO banks
        $display("== 6. RO banks");
        reg_wr(7'h11, pin_word(2'd2, 4'd0, 4'd0, 1'b1));       // every pin: its bank, RO 0
        wait_clk(10);
        clear_edges();
        #(3000);
        exp32 = 1;
        for (k = 0; k < 32; k = k + 1) begin
            expv = 4.0 * ro_half_ns(k, 0);                  // first /2 stage
            per  = period_of(lane_pad(k));
            if (per < expv * 0.999 || per > expv * 1.001) begin
                exp32 = 0;
                $display("  pin %0d: period %0.3f expected %0.3f", k, per, expv);
            end
        end
        check(exp32[0], "all 32 pins: bank k, RO 0, /2 -> pin k (bank-to-pin map)");
        reg_wr(7'h11, 32'h0);
        reg_wr(7'h40 + 5, pin_word(2'd2, 4'd0, 4'd7, 1'b1));
        wait_clk(10); clear_edges(); #(3000);
        expv = 4.0 * ro_half_ns(5, 7);
        per  = period_of(lane_pad(5));
        check(per > expv * 0.999 && per < expv * 1.001, $sformatf("bank 5 RO 7 selected: %0.3f ns (exp %0.3f)", per, expv));
        reg_wr(7'h40 + 5, pin_word(2'd2, 4'd0, 4'(M - 1), 1'b1));
        wait_clk(10); clear_edges(); #(3000);
        expv = 4.0 * ro_half_ns(5, M - 1);
        per  = period_of(lane_pad(5));
        check(per > expv * 0.999 && per < expv * 1.001, $sformatf("bank 5 RO %0d selected: %0.3f ns", M - 1, per));
        reg_wr(7'h40 + 5, pin_word(2'd2, 4'd4, 4'd7, 1'b1));
        wait_clk(10); clear_edges(); #(8000);
        expv = 16 * 4.0 * ro_half_ns(5, 7);
        per  = period_of(lane_pad(5));
        check(per > expv * 0.999 && per < expv * 1.001, $sformatf("bank 5 prescaler /16: %0.2f ns (exp %0.2f)", per, expv));
        check(u_core.u_ro.g_bank[5].u_bank.g_ro[3].u_ring.osc === 1'b0 &&
              u_core.u_ro.g_bank[5].u_bank.g_ro[7].u_ring.en === 1'b1 &&
              u_core.u_ro.g_bank[5].u_bank.g_ro[3].u_ring.en === 1'b0,
              "only the selected ring of the bank is enabled");
        reg_wr(7'h40 + 5, pin_word(2'd2, 4'd0, 4'd7, 1'b0));
        wait_clk(10); clear_edges(); #(2000);
        check(n_rise[lane_pad(5)] == 0, "RO_EN = 0: pin stops");
        // long ring (bank 31) on pin 31 = bidir[28]
        reg_wr(7'h40 + 31, pin_word(2'd2, 4'd0, 4'd0, 1'b1));
        wait_clk(10); clear_edges(); #(3000);
        expv = 4.0 * ro_half_ns(31, 0);
        per  = period_of(28);
        check(per > expv * 0.999 && per < expv * 1.001, $sformatf("bank 31 (long inv_1) on bidir[28]: %0.2f ns", per));
        // debug pin
        reg_wr(7'h40 + 9, pin_word(2'd0, 4'd0, 4'd2, 1'b1));      // enable bank 9 RO 2, pin output 0
        reg_wr(7'h03, {7'd0, 1'b1, 3'd0, 5'd9, 16'h0});           // DBG_RO_EN, bank 9, tap 0
        wait_clk(10); clear_edges(); #(2000);
        expv = 2.0 * ro_half_ns(9, 2);
        per  = period_of(24);
        check(per > expv * 0.999 && per < expv * 1.001 && n_rise[lane_pad(9)] == 0,
              $sformatf("RO debug pin, raw: %0.3f ns (exp %0.3f); lane pin src 0 stays 0", per, expv));
        reg_wr(7'h03, {7'd0, 1'b1, 3'd3, 5'd9, 16'h0});           // tap 3 = /8
        wait_clk(10); clear_edges(); #(4000);
        expv = 16.0 * ro_half_ns(9, 2);
        per  = period_of(24);
        check(per > expv * 0.999 && per < expv * 1.001, $sformatf("RO debug pin /8: %0.3f ns", per));
        reg_wr(7'h03, 32'h0);
        wait_clk(10); clear_edges(); #(1000);
        check(n_rise[24] == 0 && bidir_out[24] == 0, "RO debug pin off when DBG_RO_EN = 0");
        reg_wr(7'h11, 32'h0);

        // ---------------------------------------------------------------- 7 clk source
        $display("== 7. clk source");
        reg_wr(7'h40 + 0, pin_word(2'd3, 4'd0, 4'd0, 1'b0));
        reg_wr(7'h40 + 20, pin_word(2'd3, 4'd4, 4'd0, 1'b0));
        wait_clk(40); clear_edges(); #(20000);
        per = period_of(lane_pad(0));
        check(per > 2 * TCLK - 0.001 && per < 2 * TCLK + 0.001, "pin 0: clk / 2 (source 3 is clk/2)");
        per = period_of(lane_pad(20));
        check(per > 32 * TCLK - 0.001 && per < 32 * TCLK + 0.001, "pin 20 (bidir[39]): clk / 32");
        reg_wr(7'h11, 32'h0);
        wait_clk(4);
        check(bidir_out[2] == 0 && bidir_out[39] == 0, "source 0: constant 0");

        // ---------------------------------------------------------------- 8 loopbacks
        $display("== 8. soft loopbacks");
        check(bidir_oe[14] == 0 && bidir_oe[15] == 0 && bidir_oe[26] == 0 && bidir_oe[27] == 0,
              "loopback pads Hi-Z by default");
        reg_wr(7'h03, 32'h0000_0006);
        ext_en[14] = 1'b1; ext_en[26] = 1'b1;
        ext_val[14] = 1'b1; ext_val[26] = 1'b0;
        #1;
        check(bidir_oe[15] && bidir_out[15] == 1 && bidir_oe[27] && bidir_out[27] == 0,
              "loopback enabled: bidir[15] = bidir[14], bidir[27] = bidir[26]");
        ext_val[14] = 1'b0; ext_val[26] = 1'b1;
        #0.001;
        check(bidir_out[15] == 0 && bidir_out[27] == 1, "loopback is combinational (no clock)");
        reg_wr(7'h03, 32'h0);
        check(bidir_oe[15] == 0 && bidir_oe[27] == 0, "loopback disabled: second pad Hi-Z");
        ext_en = '0;

        // ---------------------------------------------------------------- 9 pad test modes
        $display("== 9. pad test modes");
        for (j = 1; j < 8; j = j + 1) begin
            for (k = 0; k < 5; k = k + 1) wbuf[k] = {8{1'b0, j[2:0]}};
            wbuf[0][3:0] = 4'd0;                           // MISO stays normal
            spi_xfer(1'b1, 7'h18, 5);
            wait_clk(2);
            exp32 = 1;
            for (pad = 1; pad < 40; pad = pad + 1) begin
                case (j)
                    1: if (!(bidir_oe[pad] == 0 && bidir_ie[pad] == 1 && !bidir_pu[pad] && !bidir_pd[pad] && !bidir_cs[pad])) exp32 = 0;
                    2: if (!(bidir_oe[pad] == 1 && bidir_out[pad] == 0 && bidir_ie[pad] == 1)) exp32 = 0;
                    3: if (!(bidir_oe[pad] == 1 && bidir_out[pad] == 1 && bidir_ie[pad] == 1)) exp32 = 0;
                    4: if (!(bidir_oe[pad] == 0 && bidir_pu[pad] && !bidir_pd[pad] && bidir_ie[pad])) exp32 = 0;
                    5: if (!(bidir_oe[pad] == 0 && bidir_pd[pad] && !bidir_pu[pad] && bidir_ie[pad])) exp32 = 0;
                    6: if (!(bidir_oe[pad] == 0 && bidir_cs[pad] && bidir_ie[pad])) exp32 = 0;
                    7: if (!(bidir_ie[pad] == 1 && bidir_oe[pad] == (pad == 14 || pad == 15 || pad == 26 || pad == 27 ? 0 : 1))) exp32 = 0;
                endcase
            end
            check(exp32[0], $sformatf("PADMODE %0d applied to pads 1..39", j));
            if (j == 1) begin
                ext_en = {40{1'b1}}; ext_en[0] = 1'b0;
                ext_val = 40'hA5_C3A5_5A3C;
                wait_clk(4);
                reg_rd(7'h0B, rd);
                exp32 = ext_val[31:0]; exp32[0] = 1'b0;           // pad 0 is MISO (ie = 0)
                check(rd == exp32, $sformatf("Hi-Z: ST_BIDIR = %08h reads the tester's levels", rd));
                reg_rd(7'h0A, rd);
                check(rd[15:8] == ext_val[39:32], "Hi-Z: ST_IN[15:8] = bidir_in[39:32]");
                ext_en = '0;
            end
            if (j == 4 || j == 5) begin
                wait_clk(4);
                reg_rd(7'h0B, rd);
                check(rd[31:1] == (j == 4 ? 31'h7FFF_FFFF : 31'h0),
                      $sformatf("%s: released pads read %s", j == 4 ? "pull-up" : "pull-down", j == 4 ? "1" : "0"));
            end
        end
        for (k = 0; k < 5; k = k + 1) wbuf[k] = 0;
        spi_xfer(1'b1, 7'h18, 5);
        reg_wr(7'h03, 32'h1);
        check(bidir_sl == {40{1'b1}}, "CTRL.SLEW sets slow slew on every pad");
        reg_wr(7'h03, 32'h0);
        check(bidir_sl == 0 && bidir_cs == 0 && bidir_pu == 0 && bidir_pd == 0, "normal: sl/cs/pu/pd = 0");
        check(input_pu == 0 && input_pd == 0, "input pads: no pulls");
        check(bidir_oe[0] == 0, "MISO Hi-Z while CS_N is high");
        reg_wr(7'h03, 32'h8);
        check(bidir_oe[0] == 1, "CTRL.MISO_DRIVE: MISO driven with CS_N high");
        reg_wr(7'h03, 32'h0);

        // ---------------------------------------------------------------- 10 inputs, ALERT
        $display("== 10. spare inputs, ALERT = SYNC");
        input_in[7:4] = 4'b1010;
        reg_rd(7'h0A, rd);
        check(rd[7:4] == 4'b1010 && rd[3] == 1'b0, $sformatf("ST_IN spare inputs = %b", rd[7:4]));
        input_in[7:4] = 4'b0101;
        reg_rd(7'h0A, rd);
        check(rd[7:4] == 4'b0101, "ST_IN spare inputs follow the pads");
        reg_wr(7'h03, 32'h0000_0030);
        @(posedge clk); #7 input_in[3] = 1'b1;
        wait_clk(4);
        check(bidir_out[1] == 1, "ALERT(SYNC) follows the SYNC pad");
        input_in[3] = 1'b0;
        wait_clk(4);
        check(bidir_out[1] == 0, "ALERT(SYNC) low again");
        reg_wr(7'h03, 32'h0);

        // ---------------------------------------------------------------- end
        wait_clk(10);
        check(mon_viol == 0, $sformatf("interlock monitor: %0d samples, %0d violations", mon_samples, mon_viol));
        $display("TB_SUMMARY N=%0d R=%0d pass=%0d fail=%0d", N, R, n_pass, n_fail);
        $finish;
    end

    initial begin
        #(50_000_000);
        $display("FAIL: global timeout");
        $display("TB_SUMMARY N=%0d R=%0d pass=%0d fail=%0d", N, R, n_pass, n_fail + 1);
        $finish;
    end
endmodule

`default_nettype wire
