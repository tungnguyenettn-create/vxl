#pragma once
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <cctype>
#include <string>
#include <vector>
#include <fstream>

static std::vector<uint64_t> read_mem_file(const std::string& path) {
    std::ifstream f(path);
    if (!f) { fprintf(stderr, "cannot open %s\n", path.c_str()); exit(2); }
    std::vector<uint64_t> v;
    std::string line;
    while (std::getline(f, line)) {
        while (!line.empty() && isspace((unsigned char)line.back())) line.pop_back();
        size_t p = 0; while (p < line.size() && isspace((unsigned char)line[p])) p++;
        if (p == line.size()) continue;
        v.push_back(strtoull(line.c_str() + p, nullptr, 16));
    }
    return v;
}

static int64_t sext(uint64_t v, int bits) {
    uint64_t m = (1ULL << bits) - 1;
    v &= m;
    if (v & (1ULL << (bits - 1))) return (int64_t)(v | ~m);
    return (int64_t)v;
}

struct LayerDims { int C, H, W, OH, OW; bool pool; };

static const LayerDims LD[5] = {
    { 8, 64, 64, 32, 32, true },
    {16, 32, 32, 16, 16, true },
    {23, 16, 16, 16, 16, false},
    {31, 16, 16,  8,  8, true },
    {29,  8,  8,  8,  8, false},
};

struct LayerCheck {
    std::vector<int64_t> acc_exp, q_exp;
    std::vector<char> acc_seen, q_seen;
    int acc_hits = 0, q_hits = 0;
};

static int g_fail = 0;

static bool report_mismatch(const char* what, int layer, int c, int y, int x,
                            int64_t exp, int64_t got, long long cyc) {
    printf("MISMATCH %s layer=%d c=%d y=%d x=%d exp=%lld got=%lld cycle=%lld\n",
           what, layer, c, y, x, (long long)exp, (long long)got, (long long)cyc);
    g_fail++;
    if (g_fail > 20) { printf("too many mismatches, aborting\n"); exit(1); }
    return false;
}

static void load_layer_golden(LayerCheck lc[5], const std::string& name) {
    for (int L = 0; L < 5; L++) {
        const LayerDims& D = LD[L];
        char path[256];
        snprintf(path, sizeof path, "golden_output_mem/%s_acc_L%d.mem", name.c_str(), L);
        auto a = read_mem_file(path);
        lc[L].acc_exp.resize(a.size());
        for (size_t i = 0; i < a.size(); i++) lc[L].acc_exp[i] = sext(a[i], 24);
        lc[L].acc_seen.assign(a.size(), 0);
        snprintf(path, sizeof path, "golden_output_mem/%s_out_L%d.mem", name.c_str(), L);
        auto q = read_mem_file(path);
        lc[L].q_exp.resize(q.size());
        for (size_t i = 0; i < q.size(); i++) lc[L].q_exp[i] = (int64_t)q[i];
        lc[L].q_seen.assign(q.size(), 0);
        if ((int)a.size() != D.C * D.H * D.W) { printf("bad acc size L%d\n", L); exit(2); }
        if ((int)q.size() != D.C * D.OH * D.OW) { printf("bad out size L%d\n", L); exit(2); }
    }
}

template <typename T>
static void sample_taps(T* d, long long cyc, LayerCheck lc[5]) {
    if (d->dbg_acc_v) {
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
    if (d->dbg_q_v) {
        int L = d->dbg_q_layer;
        int cbase = d->dbg_q_cbase;
        int y = d->dbg_q_y, x = d->dbg_q_x;
        int64_t vals[8] = { (int64_t)d->dbg_q_d0, (int64_t)d->dbg_q_d1,
                            (int64_t)d->dbg_q_d2, (int64_t)d->dbg_q_d3,
                            (int64_t)d->dbg_q_d4, (int64_t)d->dbg_q_d5,
                            (int64_t)d->dbg_q_d6, (int64_t)d->dbg_q_d7 };
        for (int l = 0; l < 8; l++) {
            if (!((d->dbg_q_mask >> l) & 1)) continue;
            int c = cbase + l;
            long idx = (long)c * LD[L].OH * LD[L].OW + (long)y * LD[L].OW + x;
            if (lc[L].q_seen[idx]) { report_mismatch("q-duplicate", L, c, y, x, lc[L].q_exp[idx], vals[l], cyc); continue; }
            lc[L].q_seen[idx] = 1; lc[L].q_hits++;
            if (lc[L].q_exp[idx] != vals[l]) report_mismatch("q", L, c, y, x, lc[L].q_exp[idx], vals[l], cyc);
        }
    }
}
