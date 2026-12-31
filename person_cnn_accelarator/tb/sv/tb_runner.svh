// Shared top-level runner for the iverilog benches (port of tb/tb_runner.h).
// Include inside a testbench module that has:
//   clk, rst_n, spi_sck, spi_mosi, spi_cs, spi_miso, spi_busy,
//   spi_result_ready, busy, people, dbg_s_c, dbg_s_data, dbg_D,
//   dbg_acc_fc0, dbg_acc_fc1, dbg_acc_v, dbg_acc_layer, dbg_acc_y,
//   dbg_acc_x, dbg_acc_cbase, dbg_acc_mask, dbg_acc_d0..d7,
//   dbg_q_v, dbg_q_layer, dbg_q_c, dbg_q_y, dbg_q_x, dbg_q_data

`ifndef TB_RUNNER_SVH
`define TB_RUNNER_SVH

reg signed [23:0] acc_exp [0:64831];
reg       [64831:0] acc_seen;
reg        [5:0] q_exp [0:22015];
reg       [22015:0] q_seen;
integer acc_hits [0:4];
integer q_hits   [0:4];

reg  [31:0] img_pix [0:4095];
reg  [31:0] img_fc  [0:31];

integer g_fail;
integer g_missing;
integer cyc;
integer do_taps_g;
integer layer_mask_g;
integer R_cycles;
integer R_fails;
integer R_missing;
integer R_D;
integer R_people;

// Task-local temporaries (Verilog tasks can be static; keep them module scope).
integer t_i, t_j, t_L, t_l, t_c, t_y, t_x, t_sz, t_idx, t_val;
integer t_a0, t_a1, t_expD, t_expa0, t_expa1;
integer t_saw_busy, t_done, t_infer;
integer t_what_l, t_what_c, t_what_y, t_what_x, t_exp, t_got;

task report_mismatch;
    input [8*16-1:0] what;
    input integer layer;
    input integer c;
    input integer y;
    input integer x;
    input integer exp;
    input integer got;
    input integer cycle;
    begin
        $display("MISMATCH %0s layer=%0d c=%0d y=%0d x=%0d exp=%0d got=%0d cycle=%0d",
                 what, layer, c, y, x, exp, got, cycle);
        g_fail = g_fail + 1;
        if (g_fail > 20) begin
            $display("too many mismatches, aborting");
            $finish;
        end
    end
endtask

task load_layer_golden;
    input string name;
    begin
        for (t_L = 0; t_L < 5; t_L = t_L + 1) begin
            t_sz = L_C(t_L) * L_H(t_L) * L_W(t_L);
            $readmemh($sformatf("golden_output_mem/%0s_acc_L%0d.mem", name, t_L),
                      acc_exp, ACC_BASE(t_L), ACC_BASE(t_L) + t_sz - 1);
            t_sz = L_C(t_L) * L_OH(t_L) * L_OW(t_L);
            $readmemh($sformatf("golden_output_mem/%0s_out_L%0d.mem", name, t_L),
                      q_exp, Q_BASE(t_L), Q_BASE(t_L) + t_sz - 1);
        end
    end
endtask

task sample_taps_mask;
    begin
        if (dbg_acc_v && ((layer_mask_g >> dbg_acc_layer) & 1)) begin
            t_L    = dbg_acc_layer;
            t_c    = dbg_acc_cbase;
            t_y    = dbg_acc_y;
            t_x    = dbg_acc_x;
            for (t_l = 0; t_l < 8; t_l = t_l + 1) begin
                if ((dbg_acc_mask >> t_l) & 1) begin
                    t_idx = ACC_BASE(t_L) + (t_c + t_l) * L_H(t_L) * L_W(t_L)
                            + t_y * L_W(t_L) + t_x;
                    case (t_l)
                        0: t_val = $signed(dbg_acc_d0);
                        1: t_val = $signed(dbg_acc_d1);
                        2: t_val = $signed(dbg_acc_d2);
                        3: t_val = $signed(dbg_acc_d3);
                        4: t_val = $signed(dbg_acc_d4);
                        5: t_val = $signed(dbg_acc_d5);
                        6: t_val = $signed(dbg_acc_d6);
                        default: t_val = $signed(dbg_acc_d7);
                    endcase
                    if (acc_seen[t_idx]) begin
                        report_mismatch("acc-duplicate", t_L, t_c + t_l, t_y, t_x,
                                        $signed(acc_exp[t_idx]), t_val, cyc);
                    end else begin
                        acc_seen[t_idx] = 1'b1;
                        acc_hits[t_L] = acc_hits[t_L] + 1;
                        if ($signed(acc_exp[t_idx]) != t_val)
                            report_mismatch("acc", t_L, t_c + t_l, t_y, t_x,
                                            $signed(acc_exp[t_idx]), t_val, cyc);
                    end
                end
            end
        end
        if (dbg_q_v && ((layer_mask_g >> dbg_q_layer) & 1)) begin
            t_L = dbg_q_layer;
            t_c = dbg_q_c;
            t_y = dbg_q_y;
            t_x = dbg_q_x;
            t_idx = Q_BASE(t_L) + t_c * L_OH(t_L) * L_OW(t_L)
                    + t_y * L_OW(t_L) + t_x;
            if (q_seen[t_idx]) begin
                report_mismatch("q-duplicate", t_L, t_c, t_y, t_x,
                                q_exp[t_idx], dbg_q_data, cyc);
            end else begin
                q_seen[t_idx] = 1'b1;
                q_hits[t_L] = q_hits[t_L] + 1;
                if (q_exp[t_idx] != dbg_q_data)
                    report_mismatch("q", t_L, t_c, t_y, t_x,
                                    q_exp[t_idx], dbg_q_data, cyc);
            end
        end
    end
endtask

task tick;
    begin
        clk = 1'b0; #1;
        if (do_taps_g) sample_taps_mask;
        clk = 1'b1; #1;
        cyc = cyc + 1;
    end
endtask

task spi_send_bits;
    input [63:0] w;
    input integer nbits;
    integer k;
    begin
        spi_cs = 1'b0;
        for (k = 0; k < 8; k = k + 1) tick;
        for (k = nbits - 1; k >= 0; k = k - 1) begin
            spi_mosi = w[k];
            spi_sck  = 1'b0;
            repeat (4) tick;
            spi_sck  = 1'b1;
            repeat (4) tick;
        end
        spi_sck = 1'b0;
        for (k = 0; k < 8; k = k + 1) tick;
        spi_cs = 1'b1;
        for (k = 0; k < 8; k = k + 1) tick;
    end
endtask

task run_top;
    input string img;
    input integer layer_mask;
    input integer do_taps;
    begin
        $readmemh($sformatf("golden_output_mem/%0s_in.mem", img), img_pix,
                  0, 4095);
        $readmemh($sformatf("golden_output_mem/%0s_fc.mem", img), img_fc,
                  0, 31);
        for (t_L = 0; t_L < 5; t_L = t_L + 1) begin
            acc_hits[t_L] = 0;
            q_hits[t_L]   = 0;
        end
        acc_seen = 0;
        q_seen   = 0;
        g_fail    = 0;
        g_missing = 0;
        do_taps_g    = do_taps;
        layer_mask_g = layer_mask;
        if (do_taps) load_layer_golden(img);

        clk = 1'b0; rst_n = 1'b0;
        spi_sck = 1'b0; spi_mosi = 1'b0; spi_cs = 1'b1;
        dbg_s_c = 5'd0;
        for (t_i = 0; t_i < 5; t_i = t_i + 1) begin
            clk = 1'b0; #1; clk = 1'b1; #1;
        end
        rst_n = 1'b1;

        cyc = 0;
        spi_send_bits(64'hA5, 8);
        for (t_i = 0; t_i < 4096; t_i = t_i + 1) begin
            spi_send_bits(mk_packet(img_pix[t_i] & 32'hF, t_i & 63,
                                    (t_i >> 6) & 63), 32);
        end

        t_infer     = 0;
        t_saw_busy  = 0;
        t_done      = 0;
        for (t_i = 0; t_i < 2000000 && !t_done; t_i = t_i + 1) begin
            clk = 1'b0; #1;
            if (do_taps_g) sample_taps_mask;
            if (busy) t_saw_busy = 1;
            if (t_saw_busy && !busy) begin
                t_done = 1;
            end else if (t_i > 0) begin
                t_infer = t_infer + 1;
            end
            clk = 1'b1; #1;
            cyc = cyc + 1;
        end
        clk = 1'b0; #1;
        if (!t_done) begin
            $display("%0s: timeout waiting busy low", img);
            g_fail = g_fail + 1;
        end

        R_people = people;
        R_D      = $signed(dbg_D);
        t_a0     = $signed(dbg_acc_fc0);
        t_a1     = $signed(dbg_acc_fc1);
        t_expD   = $signed(img_fc[31]);
        t_expa0  = $signed(img_fc[29]);
        t_expa1  = $signed(img_fc[30]);
        if (R_D != t_expD)
            report_mismatch("D", 0, 0, 0, 0, t_expD, R_D, cyc);
        if (t_a0 != t_expa0)
            report_mismatch("acc_fc0", 0, 0, 0, 0, t_expa0, t_a0, cyc);
        if (t_a1 != t_expa1)
            report_mismatch("acc_fc1", 0, 0, 0, 0, t_expa1, t_a1, cyc);
        if (R_people != (t_expD > 2688))
            report_mismatch("people", 0, 0, 0, 0, (t_expD > 2688),
                            R_people, cyc);

        for (t_c = 0; t_c < 29; t_c = t_c + 1) begin
            dbg_s_c = t_c[4:0]; #1;
            if ({16'b0, dbg_s_data} != img_fc[t_c]) begin
                report_mismatch("S", 4, t_c, 0, 0, img_fc[t_c],
                                {16'b0, dbg_s_data}, cyc);
            end
        end

        if (do_taps) begin
            for (t_L = 0; t_L < 5; t_L = t_L + 1) begin
                if ((layer_mask >> t_L) & 1) begin
                    if (acc_hits[t_L] != L_C(t_L) * L_H(t_L) * L_W(t_L))
                        g_missing = g_missing + 1;
                    if (q_hits[t_L] != L_C(t_L) * L_OH(t_L) * L_OW(t_L))
                        g_missing = g_missing + 1;
                end
            end
        end
        R_cycles  = t_infer;
        R_fails   = g_fail;
        R_missing = g_missing;
    end
endtask

`endif
