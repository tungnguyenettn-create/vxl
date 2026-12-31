`timescale 1ns/1ps
// Level 2: requant (acc*M+Bq, 41-bit, sign/overflow clamp) + 2x2 max pooling.
// iverilog port of tb/tb_requant_pool.cpp.
module tb_requant_pool;

    `include "tb_wave.svh"


    `include "tb_common.svh"

    reg  signed [23:0] acc;
    reg  signed [15:0] m;
    reg  signed [29:0] bq;
    reg         [4:0]  sh;
    wire        [5:0]  q;
    reg         [5:0]  pa, pb, pc, pd;
    wire        [5:0]  py;

    requant_pool_top dut (
        .acc(acc), .m(m), .bq(bq), .sh(sh), .q(q),
        .pa(pa), .pb(pb), .pc(pc), .pd(pd), .py(py)
    );

    reg signed [23:0] acc_arr [0:32767];
    reg        [5:0] out_arr [0:8191];
    reg        [5:0] qbuf    [0:32767];
    reg        [15:0] mf      [0:31];
    reg        [29:0] bf      [0:31];

    integer L, i, c, y, x, szi, idx, qidx, fails;
    integer C, H, W, OH, OW, pool, sz;
    integer got, exp;

    function [5:0] ref_requant;
        input signed [63:0] a;
        input signed [63:0] mv;
        input signed [63:0] bv;
        input integer       shv;
        reg signed [63:0] total;
        reg        [40:0] bits;
        reg        [63:0] ovmask;
        begin
            total = a * mv + bv;
            bits  = total[40:0];                      // wrap to 41 bits
            total = $signed({{23{bits[40]}}, bits});  // re-sign
            if (total < 0) begin
                ref_requant = 6'd0;
            end else begin
                ovmask = ~((64'd1 << (shv + 6)) - 64'd1);
                if ((total & ovmask) != 0)
                    ref_requant = 6'd63;
                else
                    ref_requant = total[shv +: 6];
            end
        end
    endfunction

    task load_layer;
        input integer Lv;
        begin
            C = L_C(Lv); H = L_H(Lv); W = L_W(Lv);
            OH = L_OH(Lv); OW = L_OW(Lv); pool = L_POOL(Lv);
            sz = C * H * W;
            $readmemh($sformatf("golden_output_mem/img0000_acc_L%0d.mem", Lv),
                      acc_arr, 0, sz - 1);
            $readmemh($sformatf("golden_output_mem/img0000_out_L%0d.mem", Lv),
                      out_arr, 0, C * OH * OW - 1);
            $readmemh($sformatf("weight_mem/bn_M_L%0d.mem", Lv), mf, 0, C - 1);
            $readmemh($sformatf("weight_mem/bn_B_L%0d.mem", Lv), bf, 0, C - 1);
        end
    endtask

    initial begin
        fails = 0;
        for (L = 0; L < 5; L = L + 1) begin
            load_layer(L);
            if (L == 0)      sh = 5'd19;
            else if (L == 1) sh = 5'd21;
            else if (L == 2) sh = 5'd22;
            else if (L == 3) sh = 5'd22;
            else             sh = 5'd23;

            for (i = 0; i < sz; i = i + 1) begin
                acc = acc_arr[i];
                m   = mf[i / (H * W)];
                bq  = bf[i / (H * W)];
                #1;
                got = q;
                exp = ref_requant($signed(acc_arr[i]),
                                  $signed(mf[i / (H * W)]),
                                  $signed(bf[i / (H * W)]), sh);
                if (got != exp) begin
                    if (fails < 10)
                        $display("REQUANT MISMATCH L%0d idx=%0d exp=%0d got=%0d",
                                 L, i, exp, got);
                    fails = fails + 1;
                end
                qbuf[i] = got;
            end

            qidx = 0;
            if (pool != 0) begin
                for (c = 0; c < C; c = c + 1)
                    for (y = 0; y < H; y = y + 2)
                        for (x = 0; x < W; x = x + 2) begin
                            idx = (c * H + y) * W + x;
                            pa = qbuf[idx];
                            pb = qbuf[idx + 1];
                            pc = qbuf[idx + W];
                            pd = qbuf[idx + W + 1];
                            #1;
                            if (py !== out_arr[qidx]) begin
                                if (fails < 10)
                                    $display("POOL/OUT MISMATCH L%0d idx=%0d exp=%0d got=%0d",
                                             L, qidx, out_arr[qidx], py);
                                fails = fails + 1;
                            end
                            qidx = qidx + 1;
                        end
            end else begin
                for (i = 0; i < sz; i = i + 1) begin
                    if (qbuf[i] !== out_arr[i]) begin
                        if (fails < 10)
                            $display("POOL/OUT MISMATCH L%0d idx=%0d exp=%0d got=%0d",
                                     L, i, out_arr[i], qbuf[i]);
                        fails = fails + 1;
                    end
                end
            end
        end
        $display("tb_requant_pool: fails=%0d", fails);
        if (fails == 0) $display("[FINISH] PASS");
        else $display("[FINISH] FAIL fails=%0d", fails);
        $finish;
    end

`TB_WAVE(tb_requant_pool, "tb/sv/waves/tb_requant_pool.vcd")

endmodule
