`timescale 1ps/1ps
`default_nettype none

// Self-checking SPI mode-0 readback bench for spi_result_sender.
// 48-bit packet: {result[31:0], person, frame_err, 6'b0, crc8}.
module tb_spi_result_sender;

    `include "../sv/tb_wave.svh"


    localparam CLK_HALF = 10000;      // 50 MHz system clock
    localparam RS_LV    = 1'b0;      // synchronous active-low reset

    reg clk = 1'b0;
    always #(CLK_HALF) clk = ~clk;

    reg         rst_n;
    reg         sck;
    reg         cs;
    reg         frame_start;
    reg         result_valid;
    reg  [31:0] result;
    reg         person;
    reg         frame_err;
    wire        miso;
    wire        result_ready;
    wire        read_done;

    spi_result_sender #(
        .RS_LV (RS_LV)
    ) dut (
        .clk          (clk),
        .rst_n        (rst_n),
        .sck          (sck),
        .cs           (cs),
        .frame_start  (frame_start),
        .result_valid (result_valid),
        .result       (result),
        .person       (person),
        .frame_err    (frame_err),
        .miso         (miso),
        .result_ready (result_ready),
        .read_done    (read_done)
    );

    integer fails;
    integer checks;

    initial begin
        fails  = 0;
        checks = 0;
    end

    // ------------------------------------------------------------------
    // CRC-8 reference: poly x^8+x^2+x+1, init 8'hFF, over 40 bits
    // ------------------------------------------------------------------
    function [7:0] crc8;
        input [31:0] r;
        input        p;
        input        fe;
        reg [39:0] v;
        reg [7:0]  c;
        reg        msb;
        integer    i;
        begin
            v = {r, p, fe, 6'b0};
            c = 8'hFF;
            for (i = 39; i >= 0; i = i - 1) begin
                msb = c[7];
                c = {c[6:0], 1'b0};
                if (msb ^ v[i])
                    c = c ^ 8'h07;
            end
            crc8 = c;
        end
    endfunction

    function [47:0] mk_packet;
        input [31:0] r;
        input        p;
        input        fe;
        reg [7:0]    c;
        begin
            c = crc8(r, p, fe);
            mk_packet = {r, p, fe, 6'b0, c};
        end
    endfunction

    // ------------------------------------------------------------------
    // Result / frame drivers
    // ------------------------------------------------------------------
    task give_result;
        input [31:0] r;
        input        p;
        input        fe;
        integer i;
        begin
            @(negedge clk);
            result       = r;
            person       = p;
            frame_err    = fe;
            result_valid = 1'b1;
            @(negedge clk);
            result_valid = 1'b0;
            i = 0;
            while (!result_ready && i < 20) begin
                @(posedge clk);
                i = i + 1;
            end
            #1000;
        end
    endtask

    task pulse_frame_start;
        begin
            @(negedge clk);
            frame_start = 1'b1;
            @(negedge clk);
            frame_start = 1'b0;
            repeat (3) @(posedge clk);
            #1000;
        end
    endtask

    // ------------------------------------------------------------------
    // SPI master BFM: read nbits, sample MISO on SCK rising edges
    // ------------------------------------------------------------------
    task spi_read_raw;
        output reg [47:0] got;
        input integer nbits;
        input integer half;
        integer i;
        begin
            sck = 1'b0;
            cs = 1'b0;
            repeat (8) @(posedge clk);      // CS setup
            got = 48'd0;
            for (i = 47; i >= 48 - nbits; i = i - 1) begin
                #(half);
                sck = 1'b1;
                #1000;
                got[i] = miso;
                #(half);
                sck = 1'b0;
            end
            repeat (8) @(posedge clk);      // CS hold
            cs = 1'b1;
            repeat (10) @(posedge clk);
        end
    endtask

    task spi_read;
        input [47:0] exp;
        input integer id;
        input integer half;
        reg [47:0] got;
        begin
            spi_read_raw(got, 48, half);
            checks = checks + 1;
            if (got !== exp) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: packet got=%012h exp=%012h",
                         $time, id, got, exp);
            end
            checks = checks + 1;
            if (result_ready !== 1'b0) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: result_ready kept after complete read", $time, id);
            end
        end
    endtask

    // Read, injecting a new result after 10 bits while cs is low.
    task spi_read_inject;
        input [47:0] exp;
        input [31:0] nr;
        input        np;
        input        nfe;
        input integer id;
        integer i;
        reg [47:0] got;
        begin
            sck = 1'b0;
            cs = 1'b0;
            repeat (8) @(posedge clk);
            got = 48'd0;
            for (i = 47; i >= 0; i = i - 1) begin
                if (i == 37) begin
                    @(negedge clk);
                    result       = nr;
                    person       = np;
                    frame_err    = nfe;
                    result_valid = 1'b1;
                    @(negedge clk);
                    result_valid = 1'b0;
                end
                #(200000);
                sck = 1'b1;
                #1000;
                got[i] = miso;
                #(200000);
                sck = 1'b0;
            end
            repeat (8) @(posedge clk);
            cs = 1'b1;
            repeat (14) @(posedge clk);
            checks = checks + 1;
            if (got !== exp) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: in-flight packet got=%012h exp=%012h",
                         $time, id, got, exp);
            end
            checks = checks + 1;
            if (result_ready !== 1'b0) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: pending result did not keep ready", $time, id);
            end
        end
    endtask

    // ------------------------------------------------------------------
    // Test sequence
    // ------------------------------------------------------------------
    integer i;
    reg [47:0] got;
    reg [31:0] vals [0:3];
    initial begin
        rst_n        = RS_LV;
        sck          = 1'b0;
        cs           = 1'b1;
        frame_start  = 1'b0;
        result_valid = 1'b0;
        result       = 32'd0;
        person       = 1'b0;
        frame_err    = 1'b0;

        repeat (5) @(posedge clk);
        rst_n = ~RS_LV;
        repeat (5) @(posedge clk);

        // 1 - reset state
        checks = checks + 1;
        if (result_ready !== 1'b0 || miso !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 1: reset state ready=%0d miso=%0d",
                     $time, result_ready, miso);
        end

        // 2 - ready set, miso 0 while CS high
        give_result(32'hA5A5A5A5, 1'b1, 1'b0);
        checks = checks + 1;
        if (result_ready !== 1'b1) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 2: result_ready not set", $time);
        end
        checks = checks + 1;
        if (miso !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 2: miso not 0 while CS high", $time);
        end

        // 3 - read the packet; ready must stay 1 after the read
        spi_read(mk_packet(32'hA5A5A5A5, 1'b1, 1'b0), 3, 200000);

        // 4 - one-shot: a second read returns zero
        spi_read_raw(got, 48, 200000);
        checks = checks + 1;
        if (got !== 48'd0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 4: reread got=%012h", $time, got);
        end
        checks = checks + 1;
        if (result_ready !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 4: result_ready set after one-shot read", $time);
        end

        // 5 - frame_start invalidates the result
        pulse_frame_start();
        checks = checks + 1;
        if (result_ready !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 5: frame_start did not clear ready", $time);
        end
        spi_read_raw(got, 48, 200000);
        checks = checks + 1;
        if (got !== 48'd0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 5: read after frame_start got=%012h", $time, got);
        end

        // 6 - zero result after frame start
        give_result(32'h00000000, 1'b0, 1'b0);
        spi_read(mk_packet(32'h00000000, 1'b0, 1'b0), 6, 200000);

        // 7 - all ones with frame_err
        give_result(32'hFFFFFFFF, 1'b1, 1'b1);
        spi_read(mk_packet(32'hFFFFFFFF, 1'b1, 1'b1), 7, 200000);

        // 8 - walking values
        vals[0] = 32'h00000001; vals[1] = 32'h00000002;
        vals[2] = 32'h80000000; vals[3] = 32'h7FFFFFFF;
        for (i = 0; i < 4; i = i + 1) begin
            give_result(vals[i], i[0], i[1]);
            spi_read(mk_packet(vals[i], i[0], i[1]), 8, 200000);
        end

        // 9 - abort after 10 bits, retry same packet
        give_result(32'hDEADBEEF, 1'b1, 1'b0);
        spi_read_raw(got, 10, 200000);
        checks = checks + 1;
        if (result_ready !== 1'b1) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 9: abort cleared result_ready", $time);
        end
        spi_read(mk_packet(32'hDEADBEEF, 1'b1, 1'b0), 9, 200000);

        // 10 - read while not ready
        pulse_frame_start();
        spi_read_raw(got, 48, 200000);
        checks = checks + 1;
        if (got !== 48'd0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 10: read while not ready got=%012h", $time, got);
        end
        checks = checks + 1;
        if (result_ready !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 10: ready set without a result", $time);
        end
        checks = checks + 1;
        if (crc8(32'd0, 1'b0, 1'b0) === got[7:0]) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 10: all-zero readback passed CRC", $time);
        end

        // 11 - a new result after a completed read produces a new packet
        give_result(32'h11111111, 1'b0, 1'b0);
        spi_read(mk_packet(32'h11111111, 1'b0, 1'b0), 11, 200000);
        give_result(32'h22222222, 1'b1, 1'b1);
        spi_read(mk_packet(32'h22222222, 1'b1, 1'b1), 11, 200000);

        // 12 - back-to-back frame/result/read cycles
        for (i = 0; i < 8; i = i + 1) begin
            pulse_frame_start();
            give_result(32'h10000000 + i, i[0], i[1]);
            spi_read(mk_packet(32'h10000000 + i, i[0], i[1]), 12, 200000);
        end

        // 13 - specified SCK rate, 2.5 MHz
        give_result(32'hCAFEBABE, 1'b1, 1'b0);
        spi_read(mk_packet(32'hCAFEBABE, 1'b1, 1'b0), 13, 200000);

        // 14 - stress
        for (i = 0; i < 32; i = i + 1) begin
            pulse_frame_start();
            give_result(32'h0F0F0000 ^ (i * 32'h00010001), i[0], i[1]);
            spi_read(mk_packet(32'h0F0F0000 ^ (i * 32'h00010001), i[0], i[1]), 14, 200000);
        end

        if (fails == 0)
            $display("[FINISH] PASS checks=%0d", checks);
        else
            $display("[FINISH] FAIL fails=%0d checks=%0d", fails, checks);
        $finish;
    end

    // Watchdog
    initial begin
        #(64'd20_000_000_000);   // 20 ms
        $display("[FINISH] FAIL watchdog timeout");
        $finish;
    end

`TB_WAVE(tb_spi_result_sender, "tb/sv/waves/tb_spi_result_sender.vcd")

endmodule

`default_nettype wire
