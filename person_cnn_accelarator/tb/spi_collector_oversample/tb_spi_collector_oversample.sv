`timescale 1ps/1ps
`default_nettype none

// Self-checking SPI mode-0 master bench for spi_collector_oversample.
// Run under Verilator: --binary --timing. Also runs under any 4-state
// simulator that supports <=2005 tasks and delays.
module tb_spi_collector_oversample;

    `include "../sv/tb_wave.svh"


    localparam CLK_HALF = 10000;     // 50 MHz system clock
    localparam SCK_HALF = 200000;   // 2.5 MHz nominal SPI clock
    localparam RS_LV    = 1'b0;     // synchronous active-low reset

    reg clk = 1'b0;
    always #(CLK_HALF) clk = ~clk;

    // SPI pins and stream controls
    reg         rst_n;
    reg         sck;
    reg         mosi;
    reg         cs;
    reg         accept;

    // DUT outputs
    wire        hdr_ok;
    wire        input_first;
    wire        input_last;
    wire        pixel_valid;
    wire [3:0]  pixel;
    wire [5:0]  pos_x;
    wire [5:0]  pos_y;
    wire        err_pulse;
    wire [1:0]  err_code;
    wire [7:0]  err_count;

    spi_collector_oversample #(
        .RS_LV (RS_LV)
    ) dut (
        .clk         (clk),
        .rst_n       (rst_n),
        .sck         (sck),
        .mosi        (mosi),
        .cs          (cs),
        .accept      (accept),
        .hdr_ok      (hdr_ok),
        .input_first (input_first),
        .input_last  (input_last),
        .pixel_valid (pixel_valid),
        .pixel       (pixel),
        .pos_x       (pos_x),
        .pos_y       (pos_y),
        .err_pulse   (err_pulse),
        .err_code    (err_code),
        .err_count   (err_count)
    );

    // ------------------------------------------------------------------
    // Output monitor
    // ------------------------------------------------------------------
    reg        cap_valid;
    reg [3:0]  cap_pixel;
    reg [5:0]  cap_x;
    reg [5:0]  cap_y;
    reg        cap_first;
    reg        cap_last;
    reg        cap_err;
    reg [1:0]  cap_code;
    reg [15:0] beat_count;
    integer    hdr_count;

    initial begin
        cap_valid  = 1'b0;
        cap_err    = 1'b0;
        beat_count = 16'd0;
        hdr_count  = 0;
    end

    always @(posedge clk) begin
        if (hdr_ok)
            hdr_count <= hdr_count + 1;
        if (pixel_valid) begin
            cap_valid <= 1'b1;
            cap_pixel <= pixel;
            cap_x     <= pos_x;
            cap_y     <= pos_y;
            cap_first <= input_first;
            cap_last  <= input_last;
            beat_count <= beat_count + 16'd1;
        end
        if (err_pulse) begin
            cap_err  <= 1'b1;
            cap_code <= err_code;
        end
    end

    // ------------------------------------------------------------------
    // Bookkeeping
    // ------------------------------------------------------------------
    integer fails;
    integer checks;
    integer exp_err;

    initial begin
        fails   = 0;
        checks  = 0;
        exp_err = 0;
    end

    // ------------------------------------------------------------------
    // SPI master BFM
    // ------------------------------------------------------------------
    task spi_begin;
        begin
            cs = 1'b0;
            repeat (5) @(posedge clk);   // CS setup >= 3 clk
        end
    endtask

    task spi_bit;
        input b;
        begin
            mosi = b;
            #(SCK_HALF);
            sck = 1'b1;                  // mode 0: sample on rising edge
            #(SCK_HALF);
            sck = 1'b0;
        end
    endtask

    task spi_extra_edge;
        begin
            mosi = 1'b0;
            #(SCK_HALF);
            sck = 1'b1;
            #(SCK_HALF);
            sck = 1'b0;
        end
    endtask

    task spi_end;
        begin
            repeat (5) @(posedge clk);   // CS hold >= 3 clk
            cs = 1'b1;
            repeat (5) @(posedge clk);   // CS-high gap >= 3 clk
        end
    endtask

    task spi_word;
        input [31:0] w;
        integer i;
        begin
            spi_begin;
            for (i = 31; i >= 0; i = i - 1)
                spi_bit(w[i]);
            spi_end;
        end
    endtask

    // 8-bit start header, one CS-low interval.
    task spi_header;
        integer i;
        begin
            spi_begin;
            for (i = 7; i >= 0; i = i - 1)
                spi_bit((8'hA5 >> i) & 1'b1);
            spi_end;
        end
    endtask

    task spi_word_partial;
        input [31:0] w;
        input integer nbits;
        integer i;
        begin
            spi_begin;
            for (i = 31; i >= 32 - nbits; i = i - 1)
                spi_bit(w[i]);
            spi_end;
        end
    endtask

    task spi_word_extra;
        input [31:0] w;
        integer i;
        begin
            spi_begin;
            for (i = 31; i >= 0; i = i - 1)
                spi_bit(w[i]);
            spi_extra_edge;
            spi_end;
        end
    endtask

    // CRC-4 reference: poly x^4+x+1 (4'h3), init 4'hF, MSB first
    function [3:0] crc4;
        input [23:0] v;
        reg [3:0] c;
        reg       msb;
        integer   i;
        begin
            c = 4'hF;
            for (i = 23; i >= 0; i = i - 1) begin
                msb = c[3];
                c = {c[2:0], 1'b0};
                if (msb ^ v[i])
                    c = c ^ 4'h3;
            end
            crc4 = c;
        end
    endfunction

    // Correct packet model: {byte0, byte1, byte2, {4'b1010, crc4}}
    function [31:0] mk_word;
        input [3:0] p;
        input [5:0] x;
        input [5:0] y;
        reg [23:0] d;
        begin
            d = {2'b01, p, 2'b10,
                 2'b11, x,
                 2'b00, y};
            mk_word = {d, 4'b1010, crc4(d)};
        end
    endfunction

    task send_pkt;
        input [3:0] p;
        input [5:0] x;
        input [5:0] y;
        begin
            spi_word(mk_word(p, x, y));
        end
    endtask

    // ------------------------------------------------------------------
    // Reset and clear helpers
    // ------------------------------------------------------------------
    task do_reset;
        begin
            rst_n  = RS_LV;              // assert synchronous reset
            cs     = 1'b1;
            sck    = 1'b0;
            mosi   = 1'b0;
            accept = 1'b1;
            repeat (5) @(posedge clk);
            rst_n = ~RS_LV;              // release
            repeat (5) @(posedge clk);
        end
    endtask

    task clear_caps;
        begin
            @(negedge clk);
            cap_valid  = 1'b0;
            cap_err    = 1'b0;
            beat_count = 16'd0;
            hdr_count  = 0;
            @(negedge clk);
        end
    endtask

    task chk_hdr;
        input integer id;
        begin
            @(negedge clk);
            if (hdr_count !== 1) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: hdr_ok count got %0d exp 1",
                         $time, id, hdr_count);
            end
            checks = checks + 1;
        end
    endtask

    // ------------------------------------------------------------------
    // Checkers
    // ------------------------------------------------------------------
    task chk_beat;
        input integer id;
        input [3:0]  ep;
        input [5:0]  ex;
        input [5:0]  ey;
        input        ef;
        input        el;
        integer i;
        begin
            i = 0;
            while (!cap_valid && i < 400) begin
                @(posedge clk);
                i = i + 1;
            end
            #1000;                       // let nonblocking captures settle
            if (!cap_valid) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: no pixel_valid", $time, id);
            end else if (cap_pixel !== ep || cap_x !== ex || cap_y !== ey ||
                         cap_first !== ef || cap_last !== el) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: beat got p=%0d x=%0d y=%0d first=%0d last=%0d, exp p=%0d x=%0d y=%0d first=%0d last=%0d",
                         $time, id, cap_pixel, cap_x, cap_y, cap_first, cap_last,
                         ep, ex, ey, ef, el);
            end
            checks = checks + 1;
            @(negedge clk);
            cap_valid = 1'b0;
        end
    endtask

    task chk_err;
        input integer id;
        input [1:0] ec;
        integer i;
        begin
            i = 0;
            while (!cap_err && i < 200) begin
                @(posedge clk);
                i = i + 1;
            end
            #1000;
            if (!cap_err) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: no err_pulse, exp code %0d", $time, id, ec);
            end else if (cap_code !== ec) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: err_code got %0d exp %0d", $time, id, cap_code, ec);
            end
            checks = checks + 1;
            @(negedge clk);
            cap_err = 1'b0;
        end
    endtask

    task chk_no_beat;
        input integer id;
        begin
            repeat (8) @(posedge clk);
            #1000;
            if (cap_valid) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: unexpected pixel_valid", $time, id);
            end
            checks = checks + 1;
            @(negedge clk);
            cap_valid = 1'b0;
        end
    endtask

    task chk_no_err;
        input integer id;
        begin
            repeat (4) @(posedge clk);
            #1000;
            if (cap_err) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: unexpected err_code %0d", $time, id, cap_code);
            end
            checks = checks + 1;
            @(negedge clk);
            cap_err = 1'b0;
        end
    endtask

    task chk_err_count;
        input integer id;
        input [7:0] expc;
        begin
            @(negedge clk);
            if (err_count !== expc) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: err_count got %0d exp %0d", $time, id, err_count, expc);
            end
            checks = checks + 1;
        end
    endtask

    // ------------------------------------------------------------------
    // Test sequence
    // ------------------------------------------------------------------
    integer i;
    reg [31:0] w;
    initial begin
        rst_n  = RS_LV;
        cs     = 1'b1;
        sck    = 1'b0;
        mosi   = 1'b0;
        accept = 1'b1;

        do_reset();
        clear_caps();

        // 1 - reset state
        if (pixel_valid !== 1'b0 || input_first !== 1'b0 || input_last !== 1'b0 ||
            err_pulse !== 1'b0 || err_count !== 8'd0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 1: reset outputs not clear", $time);
        end
        checks = checks + 1;
        chk_err_count(1, 8'd0);

        // 2 - first pixel (0,0) after a start header
        clear_caps();
        spi_header();
        chk_hdr(2);
        send_pkt(4'h5, 6'd0, 6'd0);
        chk_beat(2, 4'h5, 6'd0, 6'd0, 1'b1, 1'b0);
        chk_no_err(2);
        chk_err_count(2, 8'd0);

        // 3 - interior pixel
        clear_caps();
        send_pkt(4'hA, 6'd10, 6'd20);
        chk_beat(3, 4'hA, 6'd10, 6'd20, 1'b0, 1'b0);
        chk_no_err(3);
        chk_err_count(3, 8'd0);

        // 4 - last pixel; short frame intentionally triggers boundary error
        clear_caps();
        send_pkt(4'hF, 6'd63, 6'd63);
        chk_beat(4, 4'hF, 6'd63, 6'd63, 1'b0, 1'b1);
        chk_err(4, 2'b11);
        exp_err = exp_err + 1;
        chk_err_count(4, exp_err[7:0]);

        // 5 - CRC-4 error
        clear_caps();
        w = mk_word(4'h3, 6'd1, 6'd1) ^ 32'h1;
        spi_word(w);
        chk_no_beat(5);
        chk_err(5, 2'b01);
        exp_err = exp_err + 1;
        chk_err_count(5, exp_err[7:0]);

        // 6 - header error
        clear_caps();
        w = mk_word(4'h3, 6'd2, 6'd1) ^ (32'h1 << 31);
        spi_word(w);
        chk_no_beat(6);
        chk_err(6, 2'b01);
        exp_err = exp_err + 1;
        chk_err_count(6, exp_err[7:0]);

        // 7 - sync nibble error (bit 7 is the MSB of 4'b1010)
        clear_caps();
        w = mk_word(4'h3, 6'd3, 6'd1) ^ (32'h1 << 7);
        spi_word(w);
        chk_no_beat(7);
        chk_err(7, 2'b01);
        exp_err = exp_err + 1;
        chk_err_count(7, exp_err[7:0]);

        // 8 - beat refused because accept is low
        clear_caps();
        accept = 1'b0;
        repeat (3) @(posedge clk);
        send_pkt(4'h7, 6'd5, 6'd5);
        accept = 1'b1;
        chk_no_beat(8);
        chk_err(8, 2'b10);
        exp_err = exp_err + 1;
        chk_err_count(8, exp_err[7:0]);

        // 10 - partial packet
        clear_caps();
        spi_word_partial(mk_word(4'h2, 6'd6, 6'd6), 16);
        chk_no_beat(10);
        chk_err(10, 2'b11);
        exp_err = exp_err + 1;
        chk_err_count(10, exp_err[7:0]);

        // 11 - extra SCK edge after bit 31
        clear_caps();
        spi_header();
        chk_hdr(11);
        spi_word_extra(mk_word(4'h2, 6'd7, 6'd6));
        chk_beat(11, 4'h2, 6'd7, 6'd6, 1'b0, 1'b0);
        chk_err(11, 2'b11);
        exp_err = exp_err + 1;
        chk_err_count(11, exp_err[7:0]);

        // 12 - frame resynchronization after a lost interior packet
        do_reset();
        clear_caps();
        exp_err = 0;
        spi_header();
        chk_hdr(12);
        send_pkt(4'h1, 6'd0, 6'd0);                 // frame start
        chk_beat(12, 4'h1, 6'd0, 6'd0, 1'b1, 1'b0);
        w = mk_word(4'h2, 6'd1, 6'd0) ^ 32'h1;
        spi_word(w);                                // lost/corrupt interior packet
        chk_err(12, 2'b01);
        exp_err = exp_err + 1;
        chk_no_beat(12);
        send_pkt(4'h3, 6'd63, 6'd63);               // frame end with counter mismatch
        chk_beat(12, 4'h3, 6'd63, 6'd63, 1'b0, 1'b1);
        chk_err(12, 2'b11);
        exp_err = exp_err + 1;
        spi_header();                               // next frame resynchronizes
        send_pkt(4'h4, 6'd0, 6'd0);
        chk_beat(12, 4'h4, 6'd0, 6'd0, 1'b1, 1'b0);
        chk_no_err(12);
        chk_err_count(12, exp_err[7:0]);

        // 13 - full 64x64 frame in raster order
        do_reset();
        clear_caps();
        exp_err = 0;
        spi_header();
        chk_hdr(13);
        send_pkt(4'h0, 6'd0, 6'd0);
        chk_beat(13, 4'h0, 6'd0, 6'd0, 1'b1, 1'b0);
        clear_caps();
        for (i = 1; i < 4096; i = i + 1) begin
            send_pkt(i[3:0], i[5:0], i[11:6]);
        end
        chk_beat(13, 4'hF, 6'd63, 6'd63, 1'b0, 1'b1);
        chk_no_err(13);
        chk_err_count(13, 8'd0);

        // 14 - back-to-back interior packets
        do_reset();
        clear_caps();
        exp_err = 0;
        spi_header();
        chk_hdr(14);
        for (i = 0; i < 64; i = i + 1) begin
            send_pkt(i[3:0], i[5:0], 6'd7);
        end
        chk_no_err(14);
        chk_err_count(14, 8'd0);
        @(negedge clk);
        if (beat_count !== 16'd64) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 14: beat_count got %0d exp 64", $time, beat_count);
        end
        checks = checks + 1;

        // 15 - a packet without a header is rejected
        do_reset();
        clear_caps();
        exp_err = 0;
        send_pkt(4'h6, 6'd0, 6'd0);
        chk_no_beat(15);
        chk_err(15, 2'b11);
        exp_err = exp_err + 1;
        chk_err_count(15, exp_err[7:0]);
        spi_header();
        chk_hdr(15);
        send_pkt(4'h6, 6'd0, 6'd0);
        chk_beat(15, 4'h6, 6'd0, 6'd0, 1'b1, 1'b0);
        chk_no_err(15);

        // Verdict
        if (fails == 0)
            $display("[FINISH] PASS checks=%0d", checks);
        else
            $display("[FINISH] FAIL fails=%0d checks=%0d", fails, checks);
        $finish;
    end

    // ------------------------------------------------------------------
    // Watchdog
    // ------------------------------------------------------------------
    initial begin
        #(64'd100_000_000_000);   // 100 ms simulated time
        $display("[FINISH] FAIL watchdog timeout");
        $finish;
    end

`TB_WAVE(tb_spi_collector_oversample, "tb/sv/waves/tb_spi_collector_oversample.vcd")

endmodule

`default_nettype wire
