`timescale 1ns/1ps
// Level 5: regression over tb/image_list.txt, plus full-tap rerun on failure.
// iverilog port of tb/tb_regress.cpp. Failures are re-run with taps immediately
// instead of at the end; the verdict is the same.
module tb_regress;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    string  filt;
    string  nm, kd;
    integer fd, r, idx, start, nlimit, nlimit_eff;
    integer image_D, pred;
    integer tested, fails, minc, maxc, sumc, done, cyc_i;

    initial begin
        if (!$value$plusargs("IMG=%s", img)) img = "img0000";
        if (!$value$plusargs("START=%d", start)) start = 0;
        if (!$value$plusargs("N=%d", nlimit)) nlimit = 0;
        if (!$value$plusargs("KIND=%s", filt)) filt = "all";

        fd = $fopen("tb/image_list.txt", "r");
        if (fd == 0) begin
            $display("cannot open tb/image_list.txt");
            $display("[FINISH] FAIL");
            $finish;
        end

        tested = 0; fails = 0; minc = 32'h7FFFFFFF; maxc = 0; sumc = 0;
        idx = 0; done = 0;
        while (!done && $fscanf(fd, "%s %d %d %s", nm, image_D, pred, kd) == 4) begin
            if (filt != "all" && kd != filt) begin
                // filtered out: does not consume a list index
            end else if (idx < start) begin
                idx = idx + 1;
            end else if (nlimit > 0 && idx >= start + nlimit) begin
                done = 1;
            end else begin
                run_top(nm, 0, 0);
                tested = tested + 1;
                if (R_cycles < minc) minc = R_cycles;
                if (R_cycles > maxc) maxc = R_cycles;
                sumc = sumc + R_cycles;
                if (R_fails != 0 || R_people != pred || R_cycles >= 800000) begin
                    fails = fails + 1;
                    $display("FAIL %0s D=%0d pred=%0d cycles=%0d",
                             nm, R_D, pred, R_cycles);
                    run_top(nm, 5'h1F, 1);
                    $display("  taps: fails=%0d coverage_ok=%0d cycles=%0d",
                             R_fails, (R_missing == 0), R_cycles);
                end
                if ((tested % 50) == 0)
                    $display("  %0d/%0d  fails=%0d  cycles(avg=%0d)",
                             tested, (start + nlimit > 0 ? nlimit : -1),
                             fails, sumc / tested);
                idx = idx + 1;
            end
        end
        $fclose(fd);

        if (tested != 0)
            $display("tb_regress: %0d images, %0d fails, cycles min=%0d max=%0d avg=%0d",
                     tested, fails, minc, maxc, sumc / tested);
        else
            $display("tb_regress: no images selected");

        if (fails == 0 && tested > 0) $display("[FINISH] PASS images=%0d", tested);
        else $display("[FINISH] FAIL fails=%0d tested=%0d", fails, tested);
        $finish;
    end

`TB_WAVE(tb_regress, "tb/sv/waves/tb_regress.vcd")

endmodule
