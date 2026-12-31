`timescale 1ns/1ps
// Level 3b: phase 2 (L2 + L3 + L4) stream check against golden taps.
// iverilog port of tb/tb_phase2.cpp.
module tb_phase2;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    initial begin
        if (!$value$plusargs("IMG=%s", img)) img = "img0000";
        run_top(img, 6'h1C, 1);
        $display("tb_phase2 %0s: cycles=%0d fails=%0d coverage_ok=%0d",
                 img, R_cycles, R_fails, (R_missing == 0));
        if (R_fails == 0 && R_missing == 0) $display("[FINISH] PASS");
        else $display("[FINISH] FAIL fails=%0d missing=%0d", R_fails, R_missing);
        $finish;
    end

`TB_WAVE(tb_phase2, "tb/sv/waves/tb_phase2.vcd")

endmodule
