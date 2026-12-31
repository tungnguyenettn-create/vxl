`timescale 1ns/1ps
// End-to-end SPI protocol bench: header 0xA5 -> 4096 image packets -> CNN ->
// 48-bit readback. 8 scenarios (clean, bad header, lost first/middle/last
// packet, burst during compute, 100-clk guard, aborted readback).
// iverilog port of tb/spi_e2e/tb_spi_e2e.cpp.
module tb_spi_e2e;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    integer fails, checks;
    integer exp_D, exp_person;
    integer res_D, res_person, res_ferr, res_crc;
    integer i, k;
    reg [63:0] rw;
    integer in_drop_first, in_drop_last, in_drop_idx, in_send_hdr;
    integer in_hdr;

    task check;
        input integer id;
        input integer cond;
        input [8*40-1:0] what;
        begin
            checks = checks + 1;
            if (!cond) begin
                fails = fails + 1;
                $display("[ERROR] test %0d: %0s", id, what);
            end
        end
    endtask

    task spi_bits;
        input [63:0] w;
        input integer nbits;
        integer q;
        begin
            spi_cs = 1'b0;
            repeat (8) tick;
            for (q = nbits - 1; q >= 0; q = q - 1) begin
                spi_mosi = w[q];
                spi_sck = 1'b0; repeat (10) tick;
                spi_sck = 1'b1; repeat (10) tick;
            end
            spi_sck = 1'b0;
            repeat (8) tick;
            spi_cs = 1'b1;
            repeat (8) tick;
        end
    endtask

    // drop_* = -1 for none; send_hdr = 0 sends no header.
    task send_frame;
        begin
            if (in_send_hdr) spi_bits(in_hdr[7:0], 8);
            for (i = 0; i < 4096; i = i + 1) begin
                if (!(in_drop_first && i == 0) &&
                    !(in_drop_last && i == 4095) &&
                    !(in_drop_idx >= 0 && i == in_drop_idx))
                    spi_bits(mk_packet(img_pix[i] & 32'hF, i & 63, (i >> 6) & 63), 32);
            end
        end
    endtask

    task send_refused_burst;
        input integer n;
        integer q;
        begin
            for (q = 0; q < n; q = q + 1)
                spi_bits(mk_packet(q & 15, (q * 7) & 63, (q * 3) & 63), 32);
        end
    endtask

    task wait_busy_high;
        input integer maxc;
        begin
            for (k = 0; k < maxc && !busy; k = k + 1) tick;
        end
    endtask

    task wait_ready;
        input integer maxc;
        begin
            for (k = 0; k < maxc && !spi_result_ready; k = k + 1) tick;
        end
    endtask

    task read48_raw;
        output [63:0] got;
        integer q;
        begin
            got = 0;
            spi_sck = 1'b0;
            spi_cs = 1'b0;
            repeat (8) tick;
            for (q = 47; q >= 0; q = q - 1) begin
                spi_sck = 1'b0; repeat (10) tick;
                spi_sck = 1'b1; #1;
                if (spi_miso) got[q] = 1'b1;
                repeat (10) tick;
            end
            spi_sck = 1'b0;
            repeat (8) tick;
            spi_cs = 1'b1;
            repeat (10) tick;
        end
    endtask

    task read48_abort;
        input integer nbits;
        output [63:0] got;
        integer q;
        begin
            got = 0;
            spi_sck = 1'b0;
            spi_cs = 1'b0;
            repeat (8) tick;
            for (q = 47; q >= 48 - nbits; q = q - 1) begin
                spi_sck = 1'b0; repeat (10) tick;
                spi_sck = 1'b1; #1;
                if (spi_miso) got[q] = 1'b1;
                repeat (10) tick;
            end
            spi_sck = 1'b0;
            repeat (8) tick;
            spi_cs = 1'b1;
            repeat (10) tick;
        end
    endtask

    task decode;
        input [63:0] got;
        begin
            res_D      = $signed(got[47:16]);
            res_person = got[15];
            res_ferr   = got[14];
            res_crc    = (crc8(got[47:8]) == got[7:0]);
        end
    endtask

    task read_result_now;
        begin
            read48_raw(rw);
            decode(rw);
        end
    endtask

    task read_result_wait;
        begin
            if (!spi_result_ready) wait_ready(3000000);
            if (!spi_result_ready) begin
                fails = fails + 1;
                $display("[ERROR] result_ready never asserted");
            end
            read_result_now;
        end
    endtask

    initial begin
        fails = 0; checks = 0; cyc = 0; do_taps_g = 0;

        if (!$value$plusargs("IMG=%s", img)) img = "corner0";
        $readmemh($sformatf("golden_output_mem/%0s_in.mem", img), img_pix, 0, 4095);
        $readmemh($sformatf("golden_output_mem/%0s_fc.mem", img), img_fc, 0, 31);
        exp_D = $signed(img_fc[31]);
        exp_person = (exp_D > 2688);

        rst_n = 1'b0;
        spi_sck = 1'b0; spi_mosi = 1'b0; spi_cs = 1'b1; dbg_s_c = 5'd0;
        repeat (10) tick;
        rst_n = 1'b1;
        repeat (20) tick;

        in_drop_first = 0; in_drop_last = 0; in_drop_idx = -1;
        in_send_hdr = 1; in_hdr = 8'hA5;

        // ---- A0: read before any result -> zeros, CRC invalid --------------
        read48_raw(rw);
        check(1, rw == 0, "A0: read before result was not zero");
        decode(rw);
        check(1, !res_crc, "A0: all-zero readback passed CRC");
        repeat (120) tick;

        // ---- A: clean frame, one-shot readback -----------------------------
        repeat (120) tick;
        send_frame;
        wait_ready(3000000);
        check(1, spi_result_ready, "A: result_ready never asserted");
        check(1, !busy, "A: busy still high at result");
        read_result_now;
        check(1, res_crc, "A: CRC-8 mismatch");
        check(1, res_D == exp_D, "A: result mismatch");
        check(1, res_person == exp_person, "A: person mismatch");
        check(1, res_ferr == 0, "A: frame_err set on clean frame");

        check(1, !spi_result_ready, "A: result_ready still set after read");
        read48_raw(rw);
        check(1, rw == 0, "A: second readback was not zero");
        check(1, !spi_result_ready, "A: result_ready reasserted");

        // ---- B: bad header refused ----------------------------------------
        repeat (120) tick;
        in_hdr = 8'h5A;
        send_frame;
        in_hdr = 8'hA5;
        repeat (2000) tick;
        check(2, !busy, "B: top started on a bad header");
        check(2, !spi_result_ready, "B: result appeared after bad header");
        repeat (120) tick;
        send_frame;
        wait_ready(3000000);
        check(2, spi_result_ready, "B: clean frame after bad header never finished");
        read_result_now;
        check(2, res_crc && res_D == exp_D && res_ferr == 0,
              "B: clean frame after bad header wrong");

        // ---- C: lost first pixel ------------------------------------------
        repeat (120) tick;
        in_drop_first = 1;
        send_frame;
        in_drop_first = 0;
        wait_ready(3000000);
        check(3, spi_result_ready, "C: frame with lost first pixel never finished");
        read_result_now;
        check(3, res_ferr == 1, "C: lost first pixel did not set frame_err");
        repeat (120) tick;
        send_frame;
        wait_ready(3000000);
        check(3, spi_result_ready, "C: clean retransmit never finished");
        read_result_now;
        check(3, res_crc && res_D == exp_D && res_ferr == 0,
              "C: clean retransmit result wrong");

        // ---- D: lost middle packet ----------------------------------------
        repeat (120) tick;
        in_drop_idx = 1000;
        send_frame;
        in_drop_idx = -1;
        wait_ready(3000000);
        check(4, spi_result_ready, "D: frame with lost middle packet never finished");
        read_result_now;
        check(4, res_ferr == 1, "D: middle loss did not set frame_err");
        repeat (120) tick;
        send_frame;
        wait_ready(3000000);
        check(4, spi_result_ready, "D: clean retransmit never finished");
        read_result_now;
        check(4, res_crc && res_D == exp_D && res_ferr == 0,
              "D: clean retransmit result wrong");

        // ---- E: lost last packet, resync with a repeated header ------------
        repeat (120) tick;
        in_drop_last = 1;
        send_frame;
        in_drop_last = 0;
        repeat (5000) tick;
        check(5, !spi_result_ready, "E: result appeared without the last packet");
        send_frame;
        wait_ready(3000000);
        check(5, spi_result_ready, "E: resync frame never finished");
        read_result_now;
        check(5, res_crc && res_D == exp_D && res_ferr == 0,
              "E: resync result wrong");

        // ---- F: packets sent during compute are ignored --------------------
        repeat (120) tick;
        send_frame;
        wait_busy_high(3000000);
        check(6, busy, "F: compute never started");
        spi_bits(64'hA5, 8);
        send_refused_burst(10);
        wait_ready(3000000);
        check(6, spi_result_ready, "F: result never appeared after burst");
        read_result_now;
        check(6, res_crc && res_D == exp_D && res_ferr == 0,
              "F: burst during compute corrupted the result");

        // ---- G: 100-clk guard after the result is handled ------------------
        repeat (120) tick;
        send_frame;
        wait_ready(3000000);
        check(7, spi_result_ready, "G: result never appeared");
        spi_bits(64'hA5, 8);
        repeat (10) tick;
        check(7, spi_result_ready, "G: header in T_RES cleared result_ready");
        read_result_now;
        check(7, res_crc && res_D == exp_D, "G: clean result wrong");
        send_frame;
        repeat (2000) tick;
        check(7, !spi_result_ready, "G: frame inside the 100-clk guard was accepted");
        repeat (120) tick;
        send_frame;
        wait_ready(3000000);
        check(7, spi_result_ready, "G: frame after the guard never finished");
        read_result_now;
        check(7, res_crc && res_D == exp_D && res_ferr == 0,
              "G: frame after the guard wrong");

        // ---- H: aborted readback stays retryable ---------------------------
        repeat (120) tick;
        send_frame;
        wait_ready(3000000);
        check(8, spi_result_ready, "H: result never appeared");
        read48_abort(10, rw);
        check(8, spi_result_ready, "H: aborted read cleared result_ready");
        read_result_now;
        check(8, res_crc && res_D == exp_D && res_ferr == 0,
              "H: retry after aborted read wrong");

        if (fails == 0) $display("[FINISH] PASS checks=%0d", checks);
        else $display("[FINISH] FAIL fails=%0d checks=%0d", fails, checks);
        $finish;
    end

`TB_WAVE(tb_spi_e2e, "tb/sv/waves/tb_spi_e2e.vcd")

endmodule
