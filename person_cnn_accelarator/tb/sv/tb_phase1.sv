`timescale 1ns/1ps
// Level 3b: phase 1 (L0 + L1) stream check against golden taps.
// iverilog port of tb/tb_phase1.cpp.
module tb_phase1;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    initial begin
        if (!$value$plusargs("IMG=%s", img)) img = "img0000";
        run_top(img, 6'h03, 1);
        $display("tb_phase1 %0s: cycles=%0d fails=%0d coverage_ok=%0d",
                 img, R_cycles, R_fails, (R_missing == 0));
        if (R_fails == 0 && R_missing == 0) $display("[FINISH] PASS");
        else $display("[FINISH] FAIL fails=%0d missing=%0d", R_fails, R_missing);
        $finish;
    end

`TB_WAVE(tb_phase1, "tb/sv/waves/tb_phase1.vcd")

endmodule
