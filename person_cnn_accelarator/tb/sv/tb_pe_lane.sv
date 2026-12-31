`timescale 1ns/1ps
// Level 1: pe_lane decode / shift / sign / 24-bit wrap.
// iverilog port of tb/tb_pe_lane.cpp.
module tb_pe_lane;

    `include "tb_wave.svh"


    reg  [3:0]  code;
    reg  [5:0]  x;
    reg  signed [23:0] acc_in;
    wire signed [23:0] acc_out;

    reg [31:0] rnd;
    integer i, fails;
    reg [3:0]  r_code;
    reg [5:0]  r_x;
    reg signed [23:0] r_acc;
    reg signed [23:0] got, exp;

    pe_lane dut (.code(code), .x(x), .acc_in(acc_in), .acc_out(acc_out));

    function signed [23:0] ref_lane;
        input [3:0]  c;
        input [5:0]  xv;
        input signed [23:0] a;
        reg [2:0] e;
        reg       s;
        reg [11:0] mag;
        reg signed [23:0] prod;
        reg signed [23:0] v;
        begin
            e = c[2:0];
            s = c[3];
            prod = 24'sd0;
            if (e != 3'd0) begin
                mag  = {6'b0, xv} << (7 - e);
                prod = s ? -$signed({12'b0, mag}) : $signed({12'b0, mag});
            end
            v = a + prod;
            ref_lane = v;   // 24-bit wrap happens by truncation
        end
    endfunction

    task next_rnd;
        begin
            rnd = rnd * 32'd1103515245 + 32'd12345;
        end
    endtask

    initial begin
        rnd   = 32'd12345;
        fails = 0;
        for (i = 0; i < 100000; i = i + 1) begin
            next_rnd; r_code = rnd[3:0];
            next_rnd;
            r_x = (i < 50000) ? rnd[3:0] : rnd[5:0];
            next_rnd; r_acc = rnd[23:0];

            code = r_code; x = r_x; acc_in = r_acc; #1;
            got = acc_out;
            exp = ref_lane(r_code, r_x, r_acc);
            if ({got[23:0]} !== {exp[23:0]}) begin
                if (fails < 10)
                    $display("PE MISMATCH code=%0x x=%0d acc=%0d exp=%0d got=%0d",
                             r_code, r_x, r_acc, exp, got);
                fails = fails + 1;
            end
        end
        $display("tb_pe_lane: 100000 vectors, %0d fails", fails);
        if (fails == 0) $display("[FINISH] PASS");
        else $display("[FINISH] FAIL fails=%0d", fails);
        $finish;
    end

`TB_WAVE(tb_pe_lane, "tb/sv/waves/tb_pe_lane.vcd")

endmodule
