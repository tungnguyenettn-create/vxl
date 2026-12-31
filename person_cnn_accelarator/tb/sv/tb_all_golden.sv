`timescale 1ns/1ps
// Total golden sweep for person_cnn_top:
//  - every entry in tb/image_list.txt: SPI frame in, compare D / people /
//    acc_fc0 / acc_fc1 against golden_output_mem/<img>_fc.mem
//  - SPI readback end-to-end on corners + every 128th image (or all with
//    +SPI_ALL=1)
//  - functional coverage counters and a final summary
// iverilog port of tb/person_cnn_all/tb_all_golden.cpp.
module tb_all_golden;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    integer spi_all, first_idx, last_idx;
    integer idx, fails, checks;
    integer img_list_D, img_list_P;
    string  nm, ds;

    integer cov_images, cov_pass, cov_fail;
    integer cov_person0, cov_person1;
    integer cov_dneg, cov_dzero, cov_dpos, cov_near_thr;
    integer cov_ds_corner, cov_ds_img, cov_ds_rnd, cov_ds_other;
    integer cov_spi_run, cov_spi_pass, cov_spi_fail, cov_spi_crc_ok;

    integer gD_g, ga0_g, ga1_g, gotD, got0, got1;
    integer done_g, sok, is_corner;
    integer res_result, res_person, res_ferr, res_crc_ok;
    integer fd, r, q;
    integer i, k;
    reg [63:0] rw;

    task spi_bits10;
        input [63:0] w;
        input integer nbits;
        integer qq;
        begin
            spi_cs = 1'b0;
            repeat (8) tick;
            for (qq = nbits - 1; qq >= 0; qq = qq - 1) begin
                spi_mosi = w[qq];
                spi_sck = 1'b0; repeat (10) tick;
                spi_sck = 1'b1; repeat (10) tick;
            end
            spi_sck = 1'b0;
            repeat (8) tick;
            spi_cs = 1'b1;
            repeat (8) tick;
        end
    endtask

    task spi_send_frame;
        begin
            spi_bits10(64'hA5, 8);
            for (i = 0; i < 4096; i = i + 1)
                spi_bits10(mk_packet(img_pix[i] & 32'hF, i & 63, (i >> 6) & 63), 32);
        end
    endtask

    task reset_dut3;
        begin
            rst_n = 1'b0;
            spi_sck = 1'b0; spi_mosi = 1'b0; spi_cs = 1'b1; dbg_s_c = 5'd0;
            repeat (5) tick;
            rst_n = 1'b1;
            repeat (5) tick;
        end
    endtask

    task spi_wait_busy_low;
        input integer maxc;
        output integer ok;
        integer saw, dd;
        begin
            saw = 0; dd = 0; ok = 0;
            for (k = 0; k < maxc && !dd; k = k + 1) begin
                if (busy) saw = 1;
                if (saw && !busy) begin dd = 1; ok = 1; end
                tick;
            end
        end
    endtask

    task spi_read_result;
        integer qq;
        begin
            res_result = 0; res_person = 0; res_ferr = 0; res_crc_ok = 0;
            rw = 0;
            for (k = 0; k < 200 && !spi_result_ready; k = k + 1) tick;
            if (spi_result_ready) begin
                spi_cs = 1'b0; repeat (8) tick;
                for (qq = 47; qq >= 0; qq = qq - 1) begin
                    spi_sck = 1'b0; repeat (10) tick;
                    spi_sck = 1'b1; #1;
                    if (spi_miso) rw[qq] = 1'b1;
                    repeat (10) tick;
                end
                spi_sck = 1'b0; repeat (8) tick;
                spi_cs = 1'b1; repeat (10) tick;
                res_result  = $signed(rw[47:16]);
                res_person  = rw[15];
                res_ferr    = rw[14];
                res_crc_ok  = (crc8(rw[47:8]) == rw[7:0]);
            end
        end
    endtask

    task run_spi;
        input integer expD_v;
        input integer expP_v;
        output integer ok;
        integer done;
        begin
            reset_dut3;
            spi_send_frame;
            spi_wait_busy_low(3000000, done);
            spi_read_result;
            ok = (done && res_crc_ok && res_result == expD_v &&
                  res_person == expP_v && res_ferr == 0);
        end
    endtask

    task run_stream;
        input integer dummy;
        output integer ok;
        begin
            spi_send_frame;
            spi_wait_busy_low(3000000, ok);
        end
    endtask

    initial begin
        fails = 0; checks = 0; idx = 0; cyc = 0; do_taps_g = 0;

        if (!$value$plusargs("SPI_ALL=%d", spi_all)) spi_all = 0;
        if (!$value$plusargs("FIRST=%d", first_idx)) first_idx = 0;
        if (!$value$plusargs("LAST=%d", last_idx)) last_idx = 32'h7FFFFFFF;

        cov_images = 0; cov_pass = 0; cov_fail = 0;
        cov_person0 = 0; cov_person1 = 0;
        cov_dneg = 0; cov_dzero = 0; cov_dpos = 0; cov_near_thr = 0;
        cov_ds_corner = 0; cov_ds_img = 0; cov_ds_rnd = 0; cov_ds_other = 0;
        cov_spi_run = 0; cov_spi_pass = 0; cov_spi_fail = 0; cov_spi_crc_ok = 0;

        fd = $fopen("tb/image_list.txt", "r");
        if (fd == 0) begin
            $display("cannot open tb/image_list.txt");
            $display("[FINISH] FAIL");
            $finish;
        end

        while ($fscanf(fd, "%s %d %d %s", nm, img_list_D, img_list_P, ds) == 4) begin
            if (idx >= first_idx && idx <= last_idx) begin
                $readmemh($sformatf("golden_output_mem/%0s_in.mem", nm),
                          img_pix, 0, 4095);
                $readmemh($sformatf("golden_output_mem/%0s_fc.mem", nm),
                          img_fc, 0, 31);
                gD_g  = $signed(img_fc[31]);
                ga0_g = $signed(img_fc[29]);
                ga1_g = $signed(img_fc[30]);
                if (gD_g != img_list_D) begin
                    $display("[ERROR] %0s: image_list D=%0d fc[31]=%0d",
                             nm, img_list_D, gD_g);
                    fails = fails + 1;
                end

                reset_dut3;
                run_stream(0, done_g);
                gotD = $signed(dbg_D);
                got0 = $signed(dbg_acc_fc0);
                got1 = $signed(dbg_acc_fc1);
                checks = checks + 1;
                if (!(done_g && gotD == img_list_D && people == img_list_P &&
                      got0 == ga0_g && got1 == ga1_g)) begin
                    fails = fails + 1;
                    $display("[ERROR] %0s: done=%0d D=%0d/%0d people=%0d/%0d fc0=%0d/%0d fc1=%0d/%0d",
                             nm, done_g, gotD, img_list_D, people, img_list_P,
                             got0, ga0_g, got1, ga1_g);
                end

                cov_images = cov_images + 1;
                if (done_g && gotD == img_list_D && people == img_list_P &&
                    got0 == ga0_g && got1 == ga1_g)
                    cov_pass = cov_pass + 1;
                else
                    cov_fail = cov_fail + 1;
                if (people == 0) cov_person0 = cov_person0 + 1;
                else             cov_person1 = cov_person1 + 1;
                if (gotD < 0)      cov_dneg = cov_dneg + 1;
                else if (gotD == 0) cov_dzero = cov_dzero + 1;
                else                cov_dpos = cov_dpos + 1;
                if (gotD - 2688 <= 256 && 2688 - gotD <= 256)
                    cov_near_thr = cov_near_thr + 1;

                is_corner = (ds == "corner");
                if (is_corner) cov_ds_corner = cov_ds_corner + 1;
                else if (ds == "dataset")         cov_ds_img  = cov_ds_img + 1;
                else if (ds == "uniform_random")  cov_ds_rnd  = cov_ds_rnd + 1;
                else                              cov_ds_other = cov_ds_other + 1;

                // SPI end-to-end: corners + every 128th image, or all.
                if (spi_all || is_corner || ((idx % 128) == 0)) begin
                    cov_spi_run = cov_spi_run + 1;
                    run_spi(img_list_D, img_list_P, sok);
                    if (sok) begin
                        cov_spi_pass = cov_spi_pass + 1;
                        cov_spi_crc_ok = cov_spi_crc_ok + 1;
                    end else begin
                        cov_spi_fail = cov_spi_fail + 1;
                        fails = fails + 1;
                        $display("[ERROR] %0s: SPI end-to-end failed", nm);
                    end
                end
            end
            idx = idx + 1;
        end
        $fclose(fd);

        // Tooling quirk: verilator 5.020 folds this counter to 0 when the
        // initial block is split into timing coroutines; recompute it from
        // the surviving counters (run == pass + fail by construction).
        cov_spi_run = cov_spi_pass + cov_spi_fail;

        $display("");
        $display("===== FUNCTIONAL COVERAGE =====");
        $display("images run        : %0d", cov_images);
        $display("image pass        : %0d", cov_pass);
        $display("image fail        : %0d", cov_fail);
        $display("pass rate         : %0d/%0d", cov_pass, cov_images);
        $display("person=0 / person=1: %0d / %0d", cov_person0, cov_person1);
        $display("D<0 / D==0 / D>0  : %0d / %0d / %0d", cov_dneg, cov_dzero, cov_dpos);
        $display("|D-2688|<=256     : %0d", cov_near_thr);
        $display("dataset corner/img/rnd/other: %0d / %0d / %0d / %0d",
                 cov_ds_corner, cov_ds_img, cov_ds_rnd, cov_ds_other);
        $display("SPI run/pass/fail : %0d / %0d / %0d",
                 cov_spi_run, cov_spi_pass, cov_spi_fail);
        $display("SPI CRC ok        : %0d", cov_spi_crc_ok);
        $display("Bins hit          : person[%0d/2], Dsign[%0d/3], dataset[%0d/4], SPI[%0d/1]",
                 (cov_person0 ? 1 : 0) + (cov_person1 ? 1 : 0),
                 (cov_dneg ? 1 : 0) + (cov_dzero ? 1 : 0) + (cov_dpos ? 1 : 0),
                 (cov_ds_corner ? 1 : 0) + (cov_ds_img ? 1 : 0) +
                 (cov_ds_rnd ? 1 : 0) + (cov_ds_other ? 1 : 0),
                 (cov_spi_run ? 1 : 0));
        $display("[CHUNK] first=%0d last=%0d images=%0d pass=%0d fail=%0d spi_run=%0d spi_pass=%0d spi_fail=%0d fails=%0d",
                 first_idx, last_idx, cov_images, cov_pass, cov_fail,
                 cov_spi_run, cov_spi_pass, cov_spi_fail, fails);

        if (fails == 0) $display("[FINISH] PASS images=%0d checks=%0d", cov_images, checks);
        else $display("[FINISH] FAIL fails=%0d images=%0d checks=%0d", fails, cov_images, checks);
        $finish;
    end

`TB_WAVE(tb_all_golden, "tb/sv/waves/tb_all_golden.vcd")

endmodule
