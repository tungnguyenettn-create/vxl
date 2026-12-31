`timescale 1ns/1ps
// Level 4: full network through the SPI stream interface, bit-exact tap compare.
// iverilog port of tb/tb_top.cpp.
module tb_top;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    initial begin
        if (!$value$plusargs("IMG=%s", img)) img = "img0000";
        run_top(img, 5'h1F, 1);
        $display("%0s: D=%0d people=%0d cycles=%0d fails=%0d coverage_ok=%0d",
                 img, R_D, R_people, R_cycles, R_fails, (R_missing == 0));
        if (R_cycles >= 800000)
            $display("FAIL: %0d cycles >= 800000", R_cycles);
        if (R_fails == 0 && R_missing == 0 && R_cycles < 800000)
            $display("[FINISH] PASS");
        else
            $display("[FINISH] FAIL fails=%0d missing=%0d cycles=%0d",
                     R_fails, R_missing, R_cycles);
        $finish;
    end

`TB_WAVE(tb_top, "tb/sv/waves/tb_top.vcd")

endmodule
