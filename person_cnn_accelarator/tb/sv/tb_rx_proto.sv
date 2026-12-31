`timescale 1ns/1ps
// Level 0: rx_buffer stream protocol scenarios with a packed-image memory model.
// iverilog port of tb/tb_rx_proto.cpp. Pixel order is an LCG shuffle instead of
// std::mt19937/std::shuffle; the scenario intent is identical.
module tb_rx_proto;

    `include "tb_wave.svh"


    reg clk, rst_n, accept;
    reg input_first, input_last, pixel_valid;
    reg [3:0] pixel;
    reg [5:0] pos_x, pos_y;
    wire frame_ready;
    reg  [8:0] rd_word;
    wire [9:0] rd_addr;
    wire rd_bank;
    wire we0, we1;
    wire [9:0] wr_addr;
    wire [8:0] wr_data;

    rx_buffer dut (
        .clk(clk), .rst_n(rst_n), .accept(accept),
        .input_first(input_first), .input_last(input_last),
        .pixel_valid(pixel_valid), .pixel(pixel), .pos_x(pos_x), .pos_y(pos_y),
        .frame_ready(frame_ready), .rd_word(rd_word),
        .rd_addr(rd_addr), .rd_bank(rd_bank),
        .we0(we0), .we1(we1), .wr_addr(wr_addr), .wr_data(wr_data)
    );

    reg [15:0] banks [0:2047];
    reg  [8:0] rd_reg;
    integer fails;

    reg [3:0]  pixA [0:4095];
    reg [3:0]  pixB [0:4095];
    reg [3:0]  pixC [0:4095];
    integer    raster [0:4095];
    integer    perm   [0:4095];

    integer i, j, pos, n, seed, chk;

    function [3:0] pix_val;
        input integer sel;
        input integer p;
        begin
            case (sel)
                0: pix_val = pixA[p];
                1: pix_val = pixB[p];
                default: pix_val = pixC[p];
            endcase
        end
    endfunction

    function integer ord_val;
        input integer sel;
        input integer p;
        begin
            if (sel == 2) ord_val = perm[p];
            else          ord_val = raster[p];
        end
    endfunction

    task model_step;
        reg [15:0] old;
        reg we0_s, we1_s;
        reg [9:0] wa;
        reg [8:0] wd;
        begin
            rd_word = rd_reg;
            clk = 1'b0; #1;
            old    = banks[rd_bank * 1024 + rd_addr];
            we0_s  = we0;
            we1_s  = we1;
            wa     = wr_addr;
            wd     = wr_data;
            clk = 1'b1; #1;
            if (we0_s) banks[wa]        = wd;
            if (we1_s) banks[1024 + wa] = wd;
            rd_reg = old;
            clk = 1'b0; #1;
        end
    endtask

    task wait_ready;
        input integer maxc;
        integer k;
        begin
            for (k = 0; k < maxc && !frame_ready; k = k + 1) model_step;
        end
    endtask

    task idle;
        input integer cnt;
        integer k;
        begin
            pixel_valid = 0; input_first = 0; input_last = 0;
            for (k = 0; k < cnt; k = k + 1) model_step;
        end
    endtask

    task reset_dut;
        begin
            rst_n = 1'b0; accept = 1'b1;
            input_first = 0; input_last = 0; pixel_valid = 0;
            pixel = 0; pos_x = 0; pos_y = 0; rd_word = 0;
            rd_reg = 0;
            banks[0] = 0; banks[1024] = 0;
            repeat (3) begin clk = 1'b0; #1; clk = 1'b1; #1; end
            rst_n = 1'b1;
            model_step;
        end
    endtask

    // order_sel: 0 = raster, 1 = raster, 2 = perm
    task feed;
        input integer order_sel;
        input integer pix_sel;
        input integer gap_every;
        integer k, gp;
        begin
            for (k = 0; k < 4096; k = k + 1) begin
                pos = ord_val(order_sel, k);
                pixel_valid = 1'b1;
                pixel = pix_val(pix_sel, pos);
                pos_x = pos & 63;
                pos_y = (pos >> 6) & 63;
                input_first = (k == 0);
                input_last  = (k + 1 == 4096);
                model_step;
                if (gap_every > 0 && (k % gap_every) == 0)
                    idle(1 + (k % 3));
            end
            pixel_valid = 0; input_first = 0; input_last = 0;
            model_step;
        end
    endtask

    function integer check_mem;
        input integer pix_sel;
        input [8*16-1:0] tag;
        integer a, word, got, bad;
        reg [15:0] w;
        begin
            bad = 0;
            for (a = 0; a < 4096; a = a + 1) begin
                word = a >> 1;
                w = banks[(word >> 10) * 1024 + (word & 1023)];
                got = (a & 1) ? ((w >> 4) & 4'hF) : (w & 4'hF);
                if (got != pix_val(pix_sel, a)) begin
                    if (bad < 3)
                        $display("RX %0s: pos=%0d exp=%0d got=%0d",
                                 tag, a, pix_val(pix_sel, a), got);
                    bad = bad + 1;
                end
            end
            if (bad != 0) fails = fails + 1;
            check_mem = bad;
        end
    endfunction

    initial begin
        fails = 0;
        for (i = 0; i < 4096; i = i + 1) begin
            raster[i] = i;
            pixA[i] = i[3:0];
            pixB[i] = (i * 7 + 3) & 15;
            pixC[i] = (i * 11 + 5) & 15;
            perm[i] = i;
        end
        // LCG Fisher-Yates permutation.
        seed = 32'd12345;
        for (i = 4095; i > 0; i = i - 1) begin
            seed = seed * 32'd1103515245 + 32'd12345;
            j = (seed >> 8) % (i + 1);
            pos = perm[i]; perm[i] = perm[j]; perm[j] = pos;
        end

        reset_dut;
        feed(0, 0, 0);
        wait_ready(20);
        if (!frame_ready) begin $display("RX1: frame_ready not set"); fails = fails + 1; end
        chk = check_mem(0, "raster");

        reset_dut;
        feed(0, 1, 3);
        wait_ready(20);
        if (!frame_ready) begin $display("RX2: frame_ready not set"); fails = fails + 1; end
        chk = check_mem(1, "gaps");

        reset_dut;
        feed(2, 2, 0);
        wait_ready(20);
        if (!frame_ready) begin $display("RX3: frame_ready not set"); fails = fails + 1; end
        chk = check_mem(2, "permutation");

        reset_dut;
        for (i = 0; i < 1000; i = i + 1) begin
            pos = perm[i];
            pixel_valid = 1'b1; pixel = pixA[pos];
            pos_x = pos & 63; pos_y = (pos >> 6) & 63;
            input_first = (i == 0); input_last = 0;
            model_step;
        end
        feed(0, 1, 0);
        wait_ready(20);
        if (!frame_ready) begin $display("RX4: frame_ready not set"); fails = fails + 1; end
        chk = check_mem(1, "restart");

        reset_dut;
        pixel_valid = 1'b1; pixel = 4'd1; pos_x = 0; pos_y = 0;
        input_first = 1; input_last = 0; model_step;
        pixel_valid = 0; input_first = 0; input_last = 1;
        model_step; model_step;
        if (frame_ready) begin $display("RX5: completed on last without valid"); fails = fails + 1; end
        feed(0, 2, 0);
        wait_ready(20);
        if (!frame_ready) begin $display("RX5: frame_ready not set after valid last"); fails = fails + 1; end
        chk = check_mem(2, "last-valid");

        reset_dut;
        feed(0, 0, 0);
        wait_ready(20);
        if (!frame_ready) begin $display("RX6: first frame not ready"); fails = fails + 1; end
        feed(0, 1, 0);
        wait_ready(20);
        if (!frame_ready) begin $display("RX6: second frame not ready"); fails = fails + 1; end
        chk = check_mem(1, "two-frames");

        reset_dut;
        for (i = 0; i < 100; i = i + 1) begin
            pos = raster[i];
            pixel_valid = 1'b1; pixel = pixA[pos];
            pos_x = pos & 63; pos_y = (pos >> 6) & 63;
            input_first = (i == 0); input_last = 0;
            model_step;
        end
        rst_n = 0; model_step; model_step; rst_n = 1; model_step;
        if (frame_ready) begin $display("RX7: ready after reset"); fails = fails + 1; end
        feed(0, 2, 0);
        wait_ready(20);
        if (!frame_ready) begin $display("RX7: frame_ready not set after reset"); fails = fails + 1; end
        chk = check_mem(2, "reset");

        $display("tb_rx_proto: 7 scenarios, fails=%0d", fails);
        if (fails == 0) $display("[FINISH] PASS");
        else $display("[FINISH] FAIL fails=%0d", fails);
        $finish;
    end

`TB_WAVE(tb_rx_proto, "tb/sv/waves/tb_rx_proto.vcd")

endmodule
