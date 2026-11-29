// fc_lane_xsel: exhaustive decode, break-before-make and range checks (dut_band v2, F14).
//   iverilog -g2012 -DSIM -Irtl -o x.vvp -s tb_lane_xsel tb/tb_lane_xsel.sv rtl/fc_lane_xsel.sv
`timescale 1ns/1ps
`default_nettype none
module tb_lane_xsel;
    localparam NA = 15, NB = 16, NCA = 6, NCB = 8, BBM = 2;
    logic clk = 0, rst_n = 0, en = 0;
    logic [7:0] row = 0;
    logic [5:0] col = 0;
    wire [NA-1:0] ra; wire [NB-1:0] rb; wire [NCA-1:0] ca; wire [NCB-1:0] cb;
    wire settled;
    fc_lane_xsel #(.NA(NA), .NB(NB), .NCA(NCA), .NCB(NCB), .BBM(BBM)) dut (
        .clk(clk), .rst_n(rst_n), .en(en), .row(row), .col(col),
        .ra_oh(ra), .rb_oh(rb), .ca_oh(ca), .cb_oh(cb), .settled(settled));
    always #5 clk = ~clk;

    int pass = 0, fail = 0;
    task automatic check(input bit ok, input string what);
        if (ok) pass++; else begin fail++; $display("FAIL %s (row=%0d col=%0d ra=%b rb=%b ca=%b cb=%b)",
                                                    what, row, col, ra, rb, ca, cb); end
    endtask

    function automatic int onehot_idx(input logic [31:0] v, input int n);
        int k = -1, cnt = 0;
        for (int i = 0; i < n; i++) if (v[i]) begin k = i; cnt++; end
        return (cnt == 1) ? k : -1;
    endfunction

    // previous outputs, to catch a make-before-break: no cycle may go from one non-zero
    // selection straight to a different non-zero one
    logic [NA+NB+NCA+NCB-1:0] prev;
    int zero_run;
    wire [NA+NB+NCA+NCB-1:0] cur = {ra, rb, ca, cb};
    always @(posedge clk) begin
        if (rst_n) begin
            if (cur != 0 && prev != 0 && cur != prev) begin
                fail++; $display("FAIL make-before-break %h -> %h", prev, cur);
            end
            if (cur != 0 && prev == 0 && zero_run < BBM) begin
                fail++; $display("FAIL gap %0d < BBM before applying a site", zero_run);
            end
            zero_run = (cur == 0) ? zero_run + 1 : 0;
        end
        prev <= cur;
    end

    task automatic go(input int r, input int c);
        row = r; col = c;
        repeat (8) @(posedge clk);
        #1;
    endtask

    initial begin
        prev = 0; zero_run = 0;
        repeat (3) @(posedge clk);
        rst_n = 1;
        repeat (3) @(posedge clk);
        check({ra, rb, ca, cb} == 0, "reset: all zero");
        en = 1;
        // every in-range row with a few columns, every column with a few rows
        for (int r = 0; r < NA * NB; r++) begin
            go(r, r % (NCA * NCB));
            check(onehot_idx(ra, NA) == r / NB && onehot_idx(rb, NB) == r % NB, "row decode");
            check(onehot_idx(ca, NCA) == (r % (NCA * NCB)) / NCB
                  && onehot_idx(cb, NCB) == (r % (NCA * NCB)) % NCB, "col decode");
            check(settled, "settled");
        end
        for (int c = 0; c < NCA * NCB; c++) begin
            go(c * 3 % (NA * NB), c);
            check(onehot_idx(ca, NCA) == c / NCB && onehot_idx(cb, NCB) == c % NCB, "col decode 2");
        end
        // out of range: no site
        go(NA * NB, 0);       check({ra, rb, ca, cb} == 0, "row out of range -> nothing");
        go(255, 5);           check({ra, rb, ca, cb} == 0, "row 255 -> nothing");
        go(5, NCA * NCB);     check({ra, rb, ca, cb} == 0, "col out of range -> nothing");
        go(5, 63);            check({ra, rb, ca, cb} == 0, "col 63 -> nothing");
        go(17, 9);            check(onehot_idx(ra, NA) == 1 && onehot_idx(rb, NB) == 1, "back in range");
        // disable
        en = 0; repeat (4) @(posedge clk); #1;
        check({ra, rb, ca, cb} == 0, "en=0 -> nothing");
        en = 1; go(200, 40);
        check(onehot_idx(ra, NA) == 12 && onehot_idx(rb, NB) == 8 && onehot_idx(ca, NCA) == 5
              && onehot_idx(cb, NCB) == 0, "last site");
        $display("TB_SUMMARY pass=%0d fail=%0d", pass, fail);
        $finish;
    end
endmodule
`default_nettype wire
