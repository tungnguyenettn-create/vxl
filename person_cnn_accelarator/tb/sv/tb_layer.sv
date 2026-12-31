`timescale 1ns/1ps
// Level 3: per-layer bit-exact check (acc and pooled/non-pooled out taps).
// iverilog port of tb/tb_layer.cpp.
module tb_layer;

    `include "tb_wave.svh"


    `include "tb_dut.svh"

    integer layer;
    integer mask;

    initial begin
        if (!$value$plusargs("IMG=%s", img)) img = "img0000";
        if (!$value$plusargs("LAYER=%d", layer)) layer = -1;
        mask = (layer >= 0 && layer < 5) ? (1 << layer) : 5'h1F;
        run_top(img, mask, 1);
        $display("tb_layer %0s mask=0x%0x: cycles=%0d fails=%0d coverage_ok=%0d",
                 img, mask, R_cycles, R_fails, (R_missing == 0));
        if (R_fails == 0 && R_missing == 0) $display("[FINISH] PASS");
        else $display("[FINISH] FAIL fails=%0d missing=%0d", R_fails, R_missing);
        $finish;
    end

`TB_WAVE(tb_layer, "tb/sv/waves/tb_layer.vcd")

endmodule
