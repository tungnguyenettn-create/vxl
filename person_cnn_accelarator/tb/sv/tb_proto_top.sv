`timescale 1ns/1ps
// Level 0b: top-level SPI protocol across two frames, plus packets injected
// while the core is computing (must be ignored).
// iverilog port of tb/tb_proto_top.cpp.
module tb_proto_top;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    reg [31:0] fca [0:31];
    reg [31:0] fcb [0:31];

    integer i, k, fails;
    integer da, db, expa, expb;
    reg [63:0] got;

    task spi_bits10;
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

    task send_image;
        begin
            spi_bits10(64'hA5, 8);
            for (i = 0; i < 4096; i = i + 1)
                spi_bits10(mk_packet(img_pix[i] & 32'hF, i & 63, (i >> 6) & 63), 32);
        end
    endtask

    task wait_busy_high;
        input integer maxc;
        begin
            for (k = 0; k < maxc && !busy; k = k + 1) tick;
        end
    endtask

    task wait_ready2;
        input integer maxc;
        begin
            for (k = 0; k < maxc && !spi_result_ready; k = k + 1) tick;
        end
    endtask

    task read_result;
        integer q;
        begin
            spi_sck = 1'b0;
            spi_cs = 1'b0;
            repeat (8) tick;
            for (q = 47; q >= 0; q = q - 1) begin
                spi_sck = 1'b0; repeat (10) tick;
                spi_sck = 1'b1; repeat (10) tick;
            end
            spi_sck = 1'b0;
            repeat (8) tick;
            spi_cs = 1'b1;
            repeat (10) tick;
        end
    endtask

    task reset_dut2;
        begin
            rst_n = 1'b0;
            spi_sck = 1'b0; spi_mosi = 1'b0; spi_cs = 1'b1;
            dbg_s_c = 5'd0;
            repeat (4) tick;
            rst_n = 1'b1;
            tick;
        end
    endtask

    initial begin
        fails = 0;
        cyc   = 0;
        do_taps_g = 0;

        $readmemh("golden_output_mem/img0000_in.mem", img_pix, 0, 4095);
        $readmemh("golden_output_mem/img0000_fc.mem", fca, 0, 31);
        reset_dut2;

        if (busy) begin $display("proto: busy high after reset"); fails = fails + 1; end
        repeat (120) tick;

        send_image;
        wait_ready2(3000000);
        if (!spi_result_ready) begin $display("proto: frame A no result"); fails = fails + 1; end
        da = $signed(dbg_D);
        expa = $signed(fca[31]);
        if (da != expa) begin
            $display("proto: frame A D=%0d exp=%0d", da, expa); fails = fails + 1;
        end
        if (busy) begin $display("proto: busy high after frame A"); fails = fails + 1; end
        read_result;

        repeat (120) tick;
        $readmemh("golden_output_mem/img0001_in.mem", img_pix, 0, 4095);
        $readmemh("golden_output_mem/img0001_fc.mem", fcb, 0, 31);
        send_image;
        wait_busy_high(3000000);
        if (!busy) begin $display("proto: frame B never started compute"); fails = fails + 1; end
        for (i = 0; i < 8; i = i + 1)
            spi_bits10(mk_packet(i & 15, (i * 7) & 63, (i * 3) & 63), 32);
        wait_ready2(3000000);
        if (!spi_result_ready) begin $display("proto: frame B no result"); fails = fails + 1; end
        db = $signed(dbg_D);
        expb = $signed(fcb[31]);
        if (db != expb) begin
            $display("proto: frame B D=%0d exp=%0d", db, expb); fails = fails + 1;
        end
        if (busy) begin $display("proto: busy high after frame B"); fails = fails + 1; end
        if (people != (expb > 2688)) begin $display("proto: people wrong"); fails = fails + 1; end
        read_result;

        $display("tb_proto_top: frames A/B D=%0d/%0d, cycles=%0d, fails=%0d",
                 da, db, cyc, fails);
        if (fails == 0) $display("[FINISH] PASS");
        else $display("[FINISH] FAIL fails=%0d", fails);
        $finish;
    end

`TB_WAVE(tb_proto_top, "tb/sv/waves/tb_proto_top.vcd")

endmodule
