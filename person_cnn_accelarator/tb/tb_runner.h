#pragma once
#include "Vperson_cnn_top.h"
#include "tb_common.h"

// Sample only layers whose bit is set in layer_mask (bit L = layer L).
template <typename T>
static void sample_taps_mask(T* d, long long cyc, LayerCheck lc[5], unsigned layer_mask) {
    if (d->dbg_acc_v && ((layer_mask >> d->dbg_acc_layer) & 1)) {
        int L = d->dbg_acc_layer;
        int cbase = d->dbg_acc_cbase;
        int y = d->dbg_acc_y, x = d->dbg_acc_x;
        int64_t vals[8] = { sext(d->dbg_acc_d0,24), sext(d->dbg_acc_d1,24),
                            sext(d->dbg_acc_d2,24), sext(d->dbg_acc_d3,24),
                            sext(d->dbg_acc_d4,24), sext(d->dbg_acc_d5,24),
                            sext(d->dbg_acc_d6,24), sext(d->dbg_acc_d7,24) };
        for (int l = 0; l < 8; l++) {
            if (!((d->dbg_acc_mask >> l) & 1)) continue;
            int c = cbase + l;
            long idx = (long)c * LD[L].H * LD[L].W + (long)y * LD[L].W + x;
            if (lc[L].acc_seen[idx]) { report_mismatch("acc-duplicate", L, c, y, x, lc[L].acc_exp[idx], vals[l], cyc); continue; }
            lc[L].acc_seen[idx] = 1; lc[L].acc_hits++;
            if (lc[L].acc_exp[idx] != vals[l]) report_mismatch("acc", L, c, y, x, lc[L].acc_exp[idx], vals[l], cyc);
        }
    }
    if (d->dbg_q_v && ((layer_mask >> d->dbg_q_layer) & 1)) {
        int L = d->dbg_q_layer;
        int c = d->dbg_q_c;
        int y = d->dbg_q_y, x = d->dbg_q_x;
        int64_t val = d->dbg_q_data;
        long idx = (long)c * LD[L].OH * LD[L].OW + (long)y * LD[L].OW + x;
        if (lc[L].q_seen[idx]) { report_mismatch("q-duplicate", L, c, y, x, lc[L].q_exp[idx], val, cyc); }
        else {
            lc[L].q_seen[idx] = 1; lc[L].q_hits++;
            if (lc[L].q_exp[idx] != val) report_mismatch("q", L, c, y, x, lc[L].q_exp[idx], val, cyc);
        }
    }
}

struct RunResult { long long D; int people; long long cycles; int fails; int missing; };

// Feed one image through the stream interface and (optionally) check taps,
// FC outputs and S for the selected layers.
static RunResult run_top(const std::string& img, unsigned layer_mask, bool do_taps) {
    RunResult R{0, 0, 0, 0, 0};
    auto pin = read_mem_file("golden_output_mem/" + img + "_in.mem");
    auto fc = read_mem_file("golden_output_mem/" + img + "_fc.mem");
    if (pin.size() != 4096 || fc.size() != 32) { printf("bad golden input\n"); exit(2); }

    LayerCheck lc[5];
    if (do_taps) load_layer_golden(lc, img);

    Vperson_cnn_top* d = new Vperson_cnn_top;
    d->clk = 0; d->rst_n = 0;
    d->input_first = d->input_last = d->pixel_valid = 0;
    d->pixel = d->pos_x = d->pos_y = 0;
    d->dbg_s_c = 0;
    for (int i = 0; i < 5; i++) { d->clk = 0; d->eval(); d->clk = 1; d->eval(); }
    d->rst_n = 1;

    long long cyc = 0;
    for (int i = 0; i < 4096; i++) {
        d->pixel_valid = 1;
        d->pixel       = pin[i] & 0xF;
        d->pos_x       = i & 63;
        d->pos_y       = (i >> 6) & 63;
        d->input_first = (i == 0);
        d->input_last  = (i == 4095);
        d->clk = 0; d->eval();
        if (do_taps) sample_taps_mask(d, cyc, lc, layer_mask);
        d->clk = 1; d->eval();
        cyc++;
    }
    d->input_first = 0; d->input_last = 0;

    long long infer_cycles = 0;
    bool saw_busy = false, busy_low_after = false;
    for (long long i = 0; i < 2000000; i++) {
        d->clk = 0; d->eval();
        if (do_taps) sample_taps_mask(d, cyc, lc, layer_mask);
        if (d->busy) saw_busy = true;
        if (saw_busy && !d->busy) { busy_low_after = true; break; }
        if (i > 0) infer_cycles++;
        d->clk = 1; d->eval();
        cyc++;
    }
    d->clk = 0; d->eval();
    if (!busy_low_after) { printf("%s: timeout waiting busy low\n", img.c_str()); R.fails++; }

    R.people = d->people;
    R.D = sext(d->dbg_D, 32);
    long long a0 = sext(d->dbg_acc_fc0, 32);
    long long a1 = sext(d->dbg_acc_fc1, 32);
    long long expD  = sext(fc[31], 32);
    long long expa0 = sext(fc[29], 32);
    long long expa1 = sext(fc[30], 32);
    if (R.D != expD)  report_mismatch("D", 0, 0, 0, 0, expD, R.D, cyc);
    if (a0 != expa0) report_mismatch("acc_fc0", 0, 0, 0, 0, expa0, a0, cyc);
    if (a1 != expa1) report_mismatch("acc_fc1", 0, 0, 0, 0, expa1, a1, cyc);
    if (R.people != (expD > 2688)) report_mismatch("people", 0, 0, 0, 0, expD > 2688, R.people, cyc);

    for (int c = 0; c < 29; c++) {
        d->dbg_s_c = c; d->eval();
        long got = d->dbg_s_data;
        long exp = (long)fc[c];
        if (got != exp) { report_mismatch("S", 4, c, 0, 0, exp, got, cyc); break; }
    }

    if (do_taps) {
        for (int L = 0; L < 5; L++) {
            if (!((layer_mask >> L) & 1)) continue;
            if (lc[L].acc_hits != (int)lc[L].acc_exp.size()) { R.missing++; }
            if (lc[L].q_hits != (int)lc[L].q_exp.size()) { R.missing++; }
        }
    }
    R.cycles = infer_cycles;
    R.fails = g_fail;
    delete d;
    return R;
}

static std::string arg_val(int argc, char** argv, const char* key, const std::string& def) {
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        if (a.rfind(key, 0) == 0) return a.substr(strlen(key));
    }
    return def;
}
