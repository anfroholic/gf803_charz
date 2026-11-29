// Unit fuzz of one fc_lane_engine: the configuration, restart, SYNC, clear and CMP change
// at random every few cycles (much faster than SPI can), for many cycles. Checks on every
// clk cycle that the hard interlocks hold whatever the inputs do:
//   PRE & FSEL never 1; PRE/PREB, FSEL/FSELB, SSEL/SSELB complementary;
//   every select group (v1 ROW/COL, v2 RA/RB/CA/CB) one-hot-or-zero and all driven
//   together; >= 2 all-zero cycles before any site
//   is driven; PRE rises only after FSEL has been 0 for >= 2 cycles and vice versa;
//   the SINGLE trip pulse rises only on a clk edge (except in the timestep where the
//   mode itself is rewritten: the lane-signal mux switching, a reconfiguration artefact).
// Reset is asserted asynchronously and released just after a clk edge, as the reset
// synchronizer in chip_core does; cycles in reset count as "off" for break-before-make.
// -DFUZZ_SITE (with the v2/v3 crossbar build): the engine runs as a switched-site lane
// (SITE = 1, PLAN.md F16): groups ROW[XB_SITE_ROWS], COL[2], and the rest of the bus stays 0.
// Prints "TB_SUMMARY pass=<n> fail=<n>".
`timescale 1ns/1ps
`default_nettype none
`include "fpga_defines.vh"

module tb_lane_fuzz;
    localparam R = `ROWS_PER_LANE;
    localparam SW = `LANE_SEL_W;
    localparam integer CYCLES = 200000;

    reg clk = 1'b0, rst_n = 1'b0;
    always #20 clk = ~clk;

    reg  [7:0] row; reg [5:0] col; reg sel, pol, fsel, ssel, cen; reg [1:0] mode; reg [7:0] tpre;
    reg  restart = 0, sync_pulse = 0, clr_done = 0, cmp = 0;
    wire [SW-1:0] sel_oh;
    wire w_fsel, w_fselb, w_ssel, w_sselb, w_pre, w_preb, w_cen, sig, single, armed, busy, done;

`ifdef FUZZ_SITE
    localparam SITE = 1;
`else
    localparam SITE = 0;
`endif
    fc_lane_engine #(.R(R), .BBM(2), .SW(SW), .SITE(SITE)) dut (
        .clk(clk), .rst_n(rst_n),
        .cfg_row(row), .cfg_col(col), .cfg_sel(sel), .cfg_pol(pol), .cfg_mode(mode),
        .cfg_fsel(fsel), .cfg_ssel(ssel), .cfg_cen(cen), .cfg_tpre(tpre),
        .restart(restart), .sync_pulse(sync_pulse), .clr_done(clr_done), .cmp(cmp),
        .sel_oh(sel_oh), .fsel(w_fsel), .fselb(w_fselb),
        .ssel(w_ssel), .sselb(w_sselb), .pre(w_pre), .preb(w_preb), .cen(w_cen),
        .sig(sig), .single(single), .armed(armed), .busy(busy), .done(done));

    integer viol = 0, n_rel = 0, n_trip = 0, n_tgl = 0, n_site = 0, n_pre_on = 0, n_fsel_on = 0;
    integer site_zero = 0, pre_zero = 0, fsel_zero = 0, cyc;
    reg [SW-1:0] site_prev = 0;

    // 0: all groups zero; 1: every group exactly one-hot; 2: anything else
    function integer sel_state(input [SW-1:0] v);
        integer q, base, g, n, n_one, n_zero;
        integer gw [0:3];
        begin
`ifdef FUZZ_SITE
            gw[0] = `XB_SITE_ROWS; gw[1] = 2; gw[2] = 0; gw[3] = 0;
            n = 2;
`elsif DUT_BAND_XBAR
            gw[0] = `XB_NA; gw[1] = `XB_NB; gw[2] = `XB_NCA; gw[3] = `XB_NCB;
            n = 4;
`else
            gw[0] = R; gw[1] = 2; gw[2] = 0; gw[3] = 0;
            n = 2;
`endif
            base = 0; n_one = 0; n_zero = 0;
            for (g = 0; g < n; g = g + 1) begin
                q = 0;
                for (integer b = 0; b < gw[g]; b = b + 1) q = q + v[base + b];
                if (q == 1) n_one = n_one + 1;
                if (q == 0) n_zero = n_zero + 1;
                base = base + gw[g];
            end
            q = 0;
            for (integer b = base; b < SW; b = b + 1) q = q + v[b];   // bits past the groups
            sel_state = (q != 0) ? 2 : (n_zero == n) ? 0 : (n_one == n) ? 1 : 2;
        end
    endfunction
    reg pre_prev = 0, fsel_prev = 0, sig_prev = 0, tgl_prev = 0;
    real t_cfg = -1.0;

    task err(input string s);
        begin viol = viol + 1; if (viol < 20) $display("VIOLATION: %s (t=%0t)", s, $time); end
    endtask

    // random stimulus, applied away from the clock edge
    initial begin
        {row, col, sel, pol, fsel, ssel, cen, mode, tpre} = 0;
        #81 rst_n = 1'b1;                                     // just after a clk edge
        for (cyc = 0; cyc < CYCLES; cyc = cyc + 1) begin
            @(posedge clk); #5;
            restart = 0; sync_pulse = 0; clr_done = 0;
            t_cfg = $realtime;
            case ($urandom % 16)
                0, 1: begin                                   // new config + restart
                    row = $urandom; col = $urandom; sel = ($urandom % 4) != 0;
                    pol = $urandom; mode = $urandom; fsel = ($urandom % 4) == 0;
                    ssel = $urandom; cen = $urandom; tpre = $urandom % 6;
                    restart = 1;
                end
                2: fsel = ~fsel;                              // config bit flip without restart
                3: begin row = $urandom; sel = $urandom; end  // site change without restart
                4, 5: sync_pulse = 1;
                6: clr_done = 1;
                7: restart = 1;
                default: ;
            endcase
`ifdef FUZZ_SITE
            // mostly valid site addresses (rows 0..33, columns 0..1), some just out of range
            if (($urandom % 8) != 0) begin row = row % 40; col = col % 3; end
`endif
            if (cyc % 50000 == 25000) begin                   // an asynchronous reset now and then
                #3 rst_n = 0; #1;
                if (w_pre | w_fsel | w_ssel | w_cen | (|sel_oh) | sig)
                    err("outputs not off 1 ns after async reset");
                @(posedge clk); @(posedge clk); #1 rst_n = 1;
            end
        end
        $display("coverage: %0d releases, %0d trips seen, %0d AUTO toggles, %0d site connects, %0d PRE on, %0d FSEL on",
                 n_rel, n_trip, n_tgl, n_site, n_pre_on, n_fsel_on);
        $display("%s: %0d cycles, %0d violations", (viol == 0 && n_rel > 100 && n_tgl > 100) ? "PASS" : "FAIL",
                 CYCLES, viol);
        $display("TB_SUMMARY pass=%0d fail=%0d", (viol == 0 && n_rel > 100 && n_tgl > 100) ? 1 : 0,
                 (viol == 0 && n_rel > 100 && n_tgl > 100) ? 0 : 1);
        $finish;
    end

    // comparator: random asynchronous toggles, sometimes sub-ns glitches
    initial begin
        forever begin
            #($urandom % 300 + 0.37);
            cmp = ~cmp;
            if ($urandom % 8 == 0) begin #0.4 cmp = ~cmp; end
        end
    end

    // the trip pulse may only rise on a clock edge at which the engine released
    always @(posedge sig) if (single && rst_n && $realtime != t_cfg) begin
        if (!($realtime - $floor($realtime / 40.0) * 40.0 == 20.0)) err("SINGLE pulse rose off a clk edge");
    end

    always @(negedge clk) if (!rst_n) begin
        if (w_pre | w_fsel | w_ssel | w_cen | (|sel_oh)) err("outputs on during reset");
        site_zero = site_zero + 1; pre_zero = pre_zero + 1; fsel_zero = fsel_zero + 1;
        site_prev = 0; pre_prev = 0; fsel_prev = 0;
    end else begin
        if (w_pre !== ~w_preb)   err("PRE/PREB");
        if (w_fsel !== ~w_fselb) err("FSEL/FSELB");
        if (w_ssel !== ~w_sselb) err("SSEL/SSELB");
        if (w_pre & w_fsel)      err("PRE and FSEL both on");
        if (sel_state(sel_oh) == 2) err("select groups not one-hot / not driven together");
        if (sel_oh != 0) begin
            if (site_prev == 0) begin
                if (site_zero < 2) err("site on without 2 zero cycles");
                n_site = n_site + 1;
            end else if (site_prev != sel_oh) err("site changed without break");
            site_zero = 0;
        end else site_zero = site_zero + 1;
        site_prev = sel_oh;
        if (w_pre && !pre_prev) begin
            n_pre_on = n_pre_on + 1;
            if (fsel_zero < 2) err("PRE on too soon after FSEL");
        end
        if (w_fsel && !fsel_prev) begin
            n_fsel_on = n_fsel_on + 1;
            if (pre_zero < 2) err("FSEL on too soon after PRE");
        end
        pre_zero  = w_pre  ? 0 : pre_zero + 1;
        fsel_zero = w_fsel ? 0 : fsel_zero + 1;
        pre_prev = w_pre; fsel_prev = w_fsel;
        if (dut.release_now) n_rel = n_rel + 1;
        if (dut.tripped) n_trip = n_trip + 1;
        if (dut.tgl != tgl_prev) n_tgl = n_tgl + 1;
        tgl_prev = dut.tgl;
    end
endmodule

`default_nettype wire
