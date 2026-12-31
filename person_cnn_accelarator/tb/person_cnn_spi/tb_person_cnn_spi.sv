`timescale 1ps/1ps
`default_nettype none

// Full-chip SPI end-to-end bench for person_cnn_top with one shared chip select.
// Sequence: header 0xA5 -> 4096 image packets -> CNN -> one 48-bit readback.
// FPGA clk 50 MHz; SCK 2.5 MHz. Golden model: golden_output_mem/corner0_*.
module tb_person_cnn_spi;

    localparam CLK_HALF = 10000;       // 50 MHz
    localparam SCK_HALF = 200000;      // 2.5 MHz
    localparam RS_LV    = 1'b0;
    localparam [7:0] HDR = 8'hA5;

    reg clk = 1'b0;
    always #(CLK_HALF) clk = ~clk;

    reg         rst_n;
    reg         spi_sck, spi_mosi, spi_cs;

    wire        spi_miso, spi_busy, spi_result_ready;
    wire        busy;
    wire        people;
    wire [15:0] dbg_s_data;
    wire signed [31:0] dbg_D, dbg_acc_fc0, dbg_acc_fc1;
    wire        dbg_acc_v;
    wire [2:0]  dbg_acc_layer;
    wire [5:0]  dbg_acc_y, dbg_acc_x, dbg_acc_cbase;
    wire [7:0]  dbg_acc_mask;
    wire [23:0] dbg_acc_d0, dbg_acc_d1, dbg_acc_d2, dbg_acc_d3;
    wire [23:0] dbg_acc_d4, dbg_acc_d5, dbg_acc_d6, dbg_acc_d7;
    wire        dbg_q_v;
    wire [2:0]  dbg_q_layer;
    wire [4:0]  dbg_q_c;
    wire [5:0]  dbg_q_y, dbg_q_x, dbg_q_data;

    person_cnn_top dut (
        .clk(clk), .rst_n(rst_n),
        .spi_sck(spi_sck), .spi_mosi(spi_mosi), .spi_cs(spi_cs),
        .spi_miso(spi_miso),
        .spi_busy(spi_busy), .spi_result_ready(spi_result_ready),
        .busy(busy), .people(people),
        .dbg_s_c(5'd0), .dbg_s_data(dbg_s_data),
        .dbg_D(dbg_D), .dbg_acc_fc0(dbg_acc_fc0), .dbg_acc_fc1(dbg_acc_fc1),
        .dbg_acc_v(dbg_acc_v), .dbg_acc_layer(dbg_acc_layer),
        .dbg_acc_y(dbg_acc_y), .dbg_acc_x(dbg_acc_x),
        .dbg_acc_cbase(dbg_acc_cbase), .dbg_acc_mask(dbg_acc_mask),
        .dbg_acc_d0(dbg_acc_d0), .dbg_acc_d1(dbg_acc_d1),
        .dbg_acc_d2(dbg_acc_d2), .dbg_acc_d3(dbg_acc_d3),
        .dbg_acc_d4(dbg_acc_d4), .dbg_acc_d5(dbg_acc_d5),
        .dbg_acc_d6(dbg_acc_d6), .dbg_acc_d7(dbg_acc_d7),
        .dbg_q_v(dbg_q_v), .dbg_q_layer(dbg_q_layer), .dbg_q_c(dbg_q_c),
        .dbg_q_y(dbg_q_y), .dbg_q_x(dbg_q_x), .dbg_q_data(dbg_q_data)
    );

    // Golden vectors.
    reg [31:0] img [0:4095];
    reg [31:0] fc  [0:31];

    integer fails;
    integer checks;
    integer exp_d;
    integer exp_person;

    initial begin
        fails  = 0;
        checks = 0;
    end

    // ------------------------------------------------------------------
    // CRC models
    // ------------------------------------------------------------------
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
                if (msb ^ v[i]) c = c ^ 4'h3;
            end
            crc4 = c;
        end
    endfunction

    function [7:0] crc8;
        input [39:0] v;
        reg [7:0] c;
        reg       msb;
        integer   i;
        begin
            c = 8'hFF;
            for (i = 39; i >= 0; i = i - 1) begin
                msb = c[7];
                c = {c[6:0], 1'b0};
                if (msb ^ v[i]) c = c ^ 8'h07;
            end
            crc8 = c;
        end
    endfunction

    function [31:0] mk_packet;
        input [3:0] p;
        input [5:0] x;
        input [5:0] y;
        reg [23:0] d;
        begin
            d = {2'b01, p, 2'b10, 2'b11, x, 2'b00, y};
            mk_packet = {d, 4'b1010, crc4(d)};
        end
    endfunction

    // ------------------------------------------------------------------
    // SPI master
    // ------------------------------------------------------------------
    task spi_send_bits;
        input [63:0] w;
        input integer nbits;
        integer i;
        begin
            spi_cs = 1'b0;
            repeat (8) @(posedge clk);
            for (i = nbits - 1; i >= 0; i = i - 1) begin
                spi_mosi = w[i];
                spi_sck = 1'b0;
                #(SCK_HALF);
                spi_sck = 1'b1;
                #(SCK_HALF);
            end
            spi_sck = 1'b0;
            repeat (8) @(posedge clk);
            spi_cs = 1'b1;
            repeat (8) @(posedge clk);
        end
    endtask

    task spi_send_packet;
        input [31:0] w;
        begin
            spi_send_bits({32'd0, w}, 32);
        end
    endtask

    // drop_first / drop_last / drop_idx = -1 for none.
    task send_frame;
        input integer drop_first;
        input integer drop_last;
        input integer drop_idx;
        input integer send_hdr;
        input [7:0]   hdr;
        integer i;
        begin
            if (send_hdr) spi_send_bits({56'd0, hdr}, 8);
            for (i = 0; i < 4096; i = i + 1) begin
                if (!((drop_first && (i == 0)) ||
                      (drop_last && (i == 4095)) ||
                      (i == drop_idx)))
                    spi_send_packet(mk_packet(img[i][3:0], i[5:0], i[11:6]));
            end
        end
    endtask

    task send_refused_burst;
        input integer n;
        integer i;
        begin
            for (i = 0; i < n; i = i + 1)
                spi_send_packet(mk_packet(i[3:0], (i * 7) & 63, (i * 3) & 63));
        end
    endtask

    task spi_read_result;
        output [47:0] got;
        integer i;
        begin
            spi_sck = 1'b0;
            spi_cs  = 1'b0;
            repeat (8) @(posedge clk);
            got = 48'd0;
            for (i = 47; i >= 0; i = i - 1) begin
                #(SCK_HALF);
                spi_sck = 1'b1;
                #1000;
                got[i] = spi_miso;
                #(SCK_HALF);
                spi_sck = 1'b0;
            end
            repeat (8) @(posedge clk);
            spi_cs = 1'b1;
            repeat (10) @(posedge clk);
        end
    endtask

    task spi_read_abort;
        input integer nbits;
        integer i;
        begin
            spi_sck = 1'b0;
            spi_cs  = 1'b0;
            repeat (8) @(posedge clk);
            for (i = 0; i < nbits; i = i + 1) begin
                #(SCK_HALF);
                spi_sck = 1'b1;
                #1000;
                #(SCK_HALF);
                spi_sck = 1'b0;
            end
            repeat (8) @(posedge clk);
            spi_cs = 1'b1;
            repeat (10) @(posedge clk);
        end
    endtask

    // ------------------------------------------------------------------
    // Status helpers
    // ------------------------------------------------------------------
    task wait_busy_high;
        input integer maxc;
        integer i;
        begin
            i = 0;
            while (!busy && (i < maxc)) begin
                @(posedge clk);
                i = i + 1;
            end
        end
    endtask

    task wait_ready;
        input integer maxc;
        integer i;
        begin
            i = 0;
            while (!spi_result_ready && (i < maxc)) begin
                @(posedge clk);
                i = i + 1;
            end
        end
    endtask

    task check_packet;
        input integer id;
        input [47:0] got;
        input integer exd;
        input integer expers;
        input integer exfe;
        reg [7:0]  c;
        reg signed [31:0] dval;
        begin
            c    = crc8(got[47:8]);
            dval = got[47:16];

            checks = checks + 1;
            if (c !== got[7:0]) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: CRC-8 got=%02h exp=%02h",
                         $time, id, got[7:0], c);
            end
            checks = checks + 1;
            if (dval !== exd) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: D got=%0d exp=%0d",
                         $time, id, dval, exd);
            end
            checks = checks + 1;
            if (got[15] !== expers[0]) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: person got=%0d exp=%0d",
                         $time, id, got[15], expers);
            end
            checks = checks + 1;
            if (got[14] !== exfe[0]) begin
                fails = fails + 1;
                $display("[ERROR] time=%0t test %0d: frame_err got=%0d exp=%0d",
                         $time, id, got[14], exfe);
            end
        end
    endtask

    task check_result;
        input integer id;
        input integer exd;
        input integer expers;
        input integer exfe;
        reg [47:0] got;
        begin
            wait_ready(3000000);
            spi_read_result(got);
            check_packet(id, got, exd, expers, exfe);
        end
    endtask

    // ------------------------------------------------------------------
    // Test sequence
    // ------------------------------------------------------------------
    reg [47:0] got_a, got_b;
    initial begin
        // initial values
        rst_n = RS_LV;
        spi_sck = 1'b0; spi_mosi = 1'b0;
        spi_cs = 1'b1;

        $readmemh("golden_output_mem/corner0_in.mem", img);
        $readmemh("golden_output_mem/corner0_fc.mem", fc);

        exp_d = $signed(fc[31]);
        exp_person = (exp_d > 2688) ? 1 : 0;

        repeat (10) @(posedge clk);
        rst_n = ~RS_LV;
        repeat (20) @(posedge clk);

        // ---- 0: read before any result -> zeros, CRC invalid ----------
        spi_read_result(got_a);
        checks = checks + 1;
        if (got_a !== 48'd0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 0: read before result was not zero", $time);
        end
        checks = checks + 1;
        if (crc8(got_a[47:8]) === got_a[7:0]) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 0: all-zero readback passed CRC", $time);
        end
        repeat (120) @(posedge clk);

        // ---- 1: clean frame + one-shot read --------------------------
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        wait_ready(3000000);
        checks = checks + 1;
        if (!spi_result_ready) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 1: result_ready never rose", $time);
        end
        checks = checks + 1;
        if (busy !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 1: busy still high at result", $time);
        end
        spi_read_result(got_a);
        check_packet(1, got_a, exp_d, exp_person, 0);
        repeat (20) @(posedge clk);
        checks = checks + 1;
        if (spi_result_ready !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 1: result_ready not cleared", $time);
        end
        spi_read_result(got_b);
        checks = checks + 1;
        if (got_b !== 48'd0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 1: second readback not zero", $time);
        end

        // ---- 2: bad header refused -----------------------------------
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, 8'h5A);
        repeat (2000) @(posedge clk);
        checks = checks + 1;
        if (busy !== 1'b0 || spi_result_ready !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 2: top started on a bad header", $time);
        end
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        check_result(2, exp_d, exp_person, 0);

        // ---- 3: lost first pixel -------------------------------------
        repeat (120) @(posedge clk);
        send_frame(1, 0, -1, 1, HDR);
        wait_ready(3000000);
        spi_read_result(got_a);
        checks = checks + 1;
        if (got_a[14] !== 1'b1) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 3: lost first pixel did not set frame_err", $time);
        end
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        check_result(3, exp_d, exp_person, 0);

        // ---- 4: lost middle packet -----------------------------------
        repeat (120) @(posedge clk);
        send_frame(0, 0, 1000, 1, HDR);
        wait_ready(3000000);
        spi_read_result(got_a);
        checks = checks + 1;
        if (got_a[14] !== 1'b1) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 4: middle loss did not set frame_err", $time);
        end
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        check_result(4, exp_d, exp_person, 0);

        // ---- 5: lost last packet, resync via repeated header ----------
        repeat (120) @(posedge clk);
        send_frame(0, 1, -1, 1, HDR);
        repeat (5000) @(posedge clk);
        checks = checks + 1;
        if (spi_result_ready !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 5: result appeared without last packet", $time);
        end
        send_frame(0, 0, -1, 1, HDR);        // header restarts the frame
        check_result(5, exp_d, exp_person, 0);

        // ---- 6: packets during compute ignored ------------------------
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        wait_busy_high(3000000);
        checks = checks + 1;
        if (busy !== 1'b1) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 6: compute never started", $time);
        end
        spi_send_bits({56'd0, HDR}, 8);       // header while busy: must be ignored
        send_refused_burst(10);
        check_result(6, exp_d, exp_person, 0);

        // ---- 7: 100-clk guard after the result is handled -------------
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        wait_ready(3000000);
        spi_send_bits({56'd0, HDR}, 8);       // header while result pending
        repeat (10) @(posedge clk);
        checks = checks + 1;
        if (spi_result_ready !== 1'b1) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 7: header in T_RES cleared result_ready", $time);
        end
        spi_read_result(got_a);
        check_packet(7, got_a, exp_d, exp_person, 0);
        // Immediate frame inside the guard window: header refused.
        send_frame(0, 0, -1, 1, HDR);
        repeat (2000) @(posedge clk);
        checks = checks + 1;
        if (spi_result_ready !== 1'b0) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 7: frame inside guard accepted", $time);
        end
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        check_result(7, exp_d, exp_person, 0);

        // ---- 8: aborted readback stays retryable ----------------------
        repeat (120) @(posedge clk);
        send_frame(0, 0, -1, 1, HDR);
        wait_ready(3000000);
        spi_read_abort(10);
        checks = checks + 1;
        if (spi_result_ready !== 1'b1) begin
            fails = fails + 1;
            $display("[ERROR] time=%0t test 8: aborted read cleared result_ready", $time);
        end
        spi_read_result(got_a);
        check_packet(8, got_a, exp_d, exp_person, 0);

        if (fails == 0)
            $display("[FINISH] PASS checks=%0d", checks);
        else
            $display("[FINISH] FAIL fails=%0d checks=%0d", fails, checks);
        $finish;
    end

    // Watchdog: 5 s simulated time.
    initial begin
        #(64'd5_000_000_000_000);
        $display("[FINISH] FAIL watchdog timeout");
        $finish;
    end

endmodule

`default_nettype wire
