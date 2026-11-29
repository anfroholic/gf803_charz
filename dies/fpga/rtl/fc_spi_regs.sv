// SPI slave (mode 0, oversampled in the clk domain) + register file.
// Protocol and every register bit: dies/fpga/rtl/REGMAP.md.
//
// Frame (MSB first, CS_N low for the whole transaction):
//   byte 0  : {W, A[6:0]}     W = 1 write, 0 read
//   word 0..: 32 data bits    MOSI = write data (ignored for reads)
//                             MISO = current value of register A (+ k for word k)
// The address auto-increments after each word. While the command byte is shifted in,
// MISO shifts out the constant 0xA5 (link check). A word is written only when all 32 of
// its bits arrived before CS_N rises.
// MISO changes 2..3 clk after each SCK rising edge, so the master samples on SCK rising
// edges (mode 0) with SCK <= clk/4.
`ifdef SIM
`timescale 1ns/1ps
`endif
`default_nettype none
`include "fpga_defines.vh"

module fc_spi_regs #(
    parameter N  = 14,
    parameter R  = 32,
    parameter M  = 16
) (
    input  wire              clk,
    input  wire              rst_n,
    // SPI, already synchronized to clk
    input  wire              sck_s,
    input  wire              mosi_s,
    input  wire              csn_s,
    output wire              miso,
    // status inputs (synchronous to clk)
    input  wire [N-1:0]      st_done,
    input  wire [N-1:0]      st_armed,
    input  wire [N-1:0]      st_busy,
    input  wire [N-1:0]      st_cmp,
    input  wire [7:0]        st_input,
    input  wire [39:0]       st_bidir,
    input  wire [15:0]       st_sync_cnt,
    // configuration outputs
    output wire [N*32-1:0]   lane_cfg,
    output wire [N-1:0]      lane_restart,   // 1 clk, same edge the lane word changes
    output wire [32*32-1:0]  pin_cfg,
    output wire [40*3-1:0]   pad_mode,
    output wire [31:0]       ctrl,
    output wire              cmd_sync,
    output wire              cmd_clr_done
);
    // ------------------------------------------------------------------ address map
    localparam [6:0] A_ID       = 7'h00;
    localparam [6:0] A_PARAMS   = 7'h01;
    localparam [6:0] A_SCRATCH  = 7'h02;
    localparam [6:0] A_CTRL     = 7'h03;
    localparam [6:0] A_CMD      = 7'h04;
    localparam [6:0] A_LANE_TYPE = 7'h05;
    localparam [6:0] A_ST_DONE  = 7'h08;
    localparam [6:0] A_ST_BUSY  = 7'h09;
    localparam [6:0] A_ST_IN    = 7'h0A;
    localparam [6:0] A_ST_BIDIR = 7'h0B;
    localparam [6:0] A_LANE_ALL = 7'h10;
    localparam [6:0] A_PIN_ALL  = 7'h11;
    localparam [6:0] A_PADMODE  = 7'h18;   // 0x18..0x1C
    localparam [6:0] A_LANE     = 7'h20;   // 0x20..0x2F
    localparam [6:0] A_PIN      = 7'h40;   // 0x40..0x5F

    localparam [31:0] MASK_CTRL = 32'h01FF_0F3F;
`ifdef DUT_BAND_XBAR
    localparam [31:0] MASK_LANE = 32'hFFFF_1FFF;   // v2: ROW in [31:24], COL in [5:0]
`else
    localparam [31:0] MASK_LANE = 32'h00FF_1FFF;
`endif
    localparam [31:0] MASK_PIN  = 32'h0000_1FF3;
    localparam [31:0] MASK_PAD  = 32'h7777_7777;

    localparam [7:0] P_N = N;
    localparam [7:0] P_R = R;
    localparam [7:0] P_M = M;
    localparam [31:0] PARAMS = {P_M, P_R, P_N, `FPGA_RTL_VERSION};
    // LANE_TYPE: [15:0] bit l = lane l is a switched-site lane, [23:16] its rows (F16)
`ifdef DUT_BAND_XBAR
    localparam [31:0] P_SITE_ALL  = `XB_SITE_LANES & ((32'd1 << N) - 32'd1);
    localparam [15:0] P_SITE_MASK = P_SITE_ALL[15:0];
    localparam [7:0]  P_SITE_ROWS = `XB_SITE_ROWS;
`else
    localparam [31:0] P_SITE_ALL  = (32'd1 << N) - 32'd1;   // v1: every lane
    localparam [15:0] P_SITE_MASK = P_SITE_ALL[15:0];
    localparam [7:0]  P_SITE_ROWS = R;
`endif
    localparam [31:0] LANE_TYPE = {8'd0, P_SITE_ROWS, P_SITE_MASK};

    // ------------------------------------------------------------------ SPI engine
    logic        sck_d;
    logic        phase;          // 0 = command byte, 1 = data words
    logic [4:0]  bitcnt;
    logic [30:0] sh_in;
    logic [31:0] sh_out;
    logic        cmd_w;
    logic [6:0]  addr;
    logic        wr_stb;
    logic [6:0]  wr_addr;
    logic [31:0] wr_data;

    wire       sck_rise = sck_s & ~sck_d;
    wire [6:0] cmd_addr = {sh_in[5:0], mosi_s};
    wire [6:0] rd_addr  = phase ? (addr + 7'd1) : cmd_addr;
    logic [31:0] rdata;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            sck_d   <= 1'b0;
            phase   <= 1'b0;
            bitcnt  <= 5'd0;
            sh_in   <= '0;
            sh_out  <= {8'hA5, 24'h0};
            cmd_w   <= 1'b0;
            addr    <= 7'd0;
            wr_stb  <= 1'b0;
            wr_addr <= 7'd0;
            wr_data <= 32'd0;
        end else begin
            sck_d  <= sck_s;
            wr_stb <= 1'b0;
            if (csn_s) begin
                phase  <= 1'b0;
                bitcnt <= 5'd0;
                sh_out <= {8'hA5, 24'h0};
            end else if (sck_rise) begin
                sh_in <= {sh_in[29:0], mosi_s};
                if (!phase) begin
                    if (bitcnt == 5'd7) begin
                        cmd_w  <= sh_in[6];
                        addr   <= cmd_addr;
                        phase  <= 1'b1;
                        bitcnt <= 5'd0;
                        sh_out <= rdata;
                    end else begin
                        bitcnt <= bitcnt + 5'd1;
                        sh_out <= {sh_out[30:0], 1'b0};
                    end
                end else begin
                    if (bitcnt == 5'd31) begin
                        wr_stb  <= cmd_w;
                        wr_addr <= addr;
                        wr_data <= {sh_in, mosi_s};
                        addr    <= addr + 7'd1;
                        bitcnt  <= 5'd0;
                        sh_out  <= rdata;
                    end else begin
                        bitcnt <= bitcnt + 5'd1;
                        sh_out <= {sh_out[30:0], 1'b0};
                    end
                end
            end
        end
    end
    assign miso = sh_out[31];

    // ------------------------------------------------------------------ registers
    logic [31:0]     scratch_q, ctrl_q;
    wire  [N*32-1:0]  lane_flat;
    wire  [32*32-1:0] pin_flat;
    wire  [5*32-1:0]  pad_flat;

    wire wr_lane_all = wr_stb && (wr_addr == A_LANE_ALL);
    wire wr_pin_all  = wr_stb && (wr_addr == A_PIN_ALL);

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            scratch_q <= 32'd0;
            ctrl_q    <= 32'd0;
        end else if (wr_stb) begin
            if (wr_addr == A_SCRATCH) scratch_q <= wr_data;
            if (wr_addr == A_CTRL)    ctrl_q    <= wr_data & MASK_CTRL;
        end
    end

    genvar g;
    generate
        for (g = 0; g < N; g = g + 1) begin : g_lane
            localparam [6:0] A = A_LANE + g;
            wire we = wr_lane_all || (wr_stb && (wr_addr == A));
            logic [31:0] q;
            always_ff @(posedge clk or negedge rst_n) begin
                if (!rst_n)  q <= 32'd0;
                else if (we) q <= wr_data & MASK_LANE;
            end
            assign lane_flat[g*32 +: 32] = q;
            assign lane_restart[g] = we ||
                (wr_stb && (wr_addr == A_CMD) && wr_data[16 + g]);
        end
        for (g = 0; g < 32; g = g + 1) begin : g_pin
            localparam [6:0] A = A_PIN + g;
            logic [31:0] q;
            always_ff @(posedge clk or negedge rst_n) begin
                if (!rst_n) q <= 32'd0;
                else if (wr_pin_all || (wr_stb && (wr_addr == A)))
                    q <= wr_data & MASK_PIN;
            end
            assign pin_flat[g*32 +: 32] = q;
        end
        for (g = 0; g < 5; g = g + 1) begin : g_pad
            localparam [6:0] A = A_PADMODE + g;
            logic [31:0] q;
            always_ff @(posedge clk or negedge rst_n) begin
                if (!rst_n) q <= 32'd0;
                else if (wr_stb && (wr_addr == A)) q <= wr_data & MASK_PAD;
            end
            assign pad_flat[g*32 +: 32] = q;
        end
        for (g = 0; g < 40; g = g + 1) begin : g_padm
            assign pad_mode[g*3 +: 3] = pad_flat[(g/8)*32 + (g%8)*4 +: 3];
        end
    endgenerate

    assign lane_cfg     = lane_flat;
    assign pin_cfg      = pin_flat;
    assign ctrl         = ctrl_q;
    assign cmd_sync     = wr_stb && (wr_addr == A_CMD) && wr_data[0];
    assign cmd_clr_done = wr_stb && (wr_addr == A_CMD) && wr_data[1];

    // ------------------------------------------------------------------ read mux
    wire [15:0] done16, armed16, busy16, cmp16;
    generate
        if (N < 16) begin : g_ext
            assign done16  = {{(16-N){1'b0}}, st_done};
            assign armed16 = {{(16-N){1'b0}}, st_armed};
            assign busy16  = {{(16-N){1'b0}}, st_busy};
            assign cmp16   = {{(16-N){1'b0}}, st_cmp};
        end else begin : g_full
            assign done16  = st_done;
            assign armed16 = st_armed;
            assign busy16  = st_busy;
            assign cmp16   = st_cmp;
        end
    endgenerate

    localparam [6:0] A_LANE_END = A_LANE + N;
    wire [6:0] off_pad  = rd_addr - A_PADMODE;
    wire [6:0] off_lane = rd_addr - A_LANE;
    wire [6:0] off_pin  = rd_addr - A_PIN;
    wire unused_off = ^{off_pad[6:3], off_lane[6:4], off_pin[6:5]};

    always @* begin
        rdata = 32'd0;
        case (rd_addr)
            A_ID:       rdata = `FPGA_CHIP_ID;
            A_PARAMS:   rdata = PARAMS;
            A_LANE_TYPE: rdata = LANE_TYPE;
            A_SCRATCH:  rdata = scratch_q;
            A_CTRL:     rdata = ctrl_q;
            A_ST_DONE:  rdata = {armed16, done16};
            A_ST_BUSY:  rdata = {cmp16, busy16};
            A_ST_IN:    rdata = {st_sync_cnt, st_bidir[39:32], st_input};
            A_ST_BIDIR: rdata = st_bidir[31:0];
            default: begin
                if (rd_addr >= A_PADMODE && rd_addr < A_PADMODE + 7'd5)
                    rdata = pad_flat[off_pad[2:0]*32 +: 32];
                else if (rd_addr >= A_LANE && rd_addr < A_LANE_END)
                    rdata = lane_flat[off_lane[3:0]*32 +: 32];
                else if (rd_addr >= A_PIN && rd_addr < A_PIN + 7'd32)
                    rdata = pin_flat[off_pin[4:0]*32 +: 32];
            end
        endcase
    end
endmodule

`default_nettype wire
