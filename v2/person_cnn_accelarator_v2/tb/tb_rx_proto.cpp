// Level 0: rx_buffer stream protocol scenarios with a packed-image memory model.
#include "Vrx_buffer.h"
#include "verilated.h"
#include <cstdio>
#include <cstdint>
#include <vector>
#include <algorithm>
#include <random>

static int fails = 0;
static uint16_t banks[2][1024];
static uint16_t rd_reg;

static void model_step(Vrx_buffer* d, int pos) {
    (void)pos;
    d->rd_word = rd_reg;
    d->clk = 0; d->eval();
    int we0 = d->we0, we1 = d->we1;
    int wa = d->wr_addr;
    uint16_t wd = d->wr_data;
    int rb = d->rd_bank, ra = d->rd_addr;
    uint16_t old = banks[rb][ra];
    d->clk = 1; d->eval();
    if (we0) banks[0][wa] = wd;
    if (we1) banks[1][wa] = wd;
    rd_reg = old;
    d->clk = 0; d->eval();
}

static void wait_ready(Vrx_buffer* d, int maxc) {
    for (int i = 0; i < maxc && !d->frame_ready; i++) model_step(d, 0);
}

static void idle(Vrx_buffer* d, int n) {
    d->pixel_valid = 0; d->input_first = 0; d->input_last = 0;
    for (int i = 0; i < n; i++) model_step(d, 0);
}

static void reset(Vrx_buffer* d) {
    d->rst_n = 0; d->accept = 1;
    d->input_first = d->input_last = d->pixel_valid = 0;
    d->pixel = 0; d->pos_x = 0; d->pos_y = 0; d->rd_word = 0;
    rd_reg = 0; banks[0][0] = banks[1][0] = 0;
    for (int i = 0; i < 3; i++) { d->clk = 0; d->eval(); d->clk = 1; d->eval(); }
    d->rst_n = 1;
    model_step(d, 0);
}

static void feed(Vrx_buffer* d, const std::vector<int>& order, const std::vector<uint8_t>& pix,
                 int gap_every) {
    for (size_t i = 0; i < order.size(); i++) {
        int pos = order[i];
        d->pixel_valid = 1;
        d->pixel = pix[pos];
        d->pos_x = pos & 63;
        d->pos_y = (pos >> 6) & 63;
        d->input_first = (i == 0);
        d->input_last = (i + 1 == order.size());
        model_step(d, pos);
        if (gap_every > 0 && ((int)i % gap_every == 0)) idle(d, 1 + (int)(i % 3));
    }
    d->pixel_valid = 0; d->input_first = 0; d->input_last = 0;
    model_step(d, 0);
}

static int check_mem(const std::vector<uint8_t>& pix, const char* tag) {
    int bad = 0;
    for (int a = 0; a < 4096; a++) {
        int word = a >> 1;
        uint16_t w = banks[word >> 10][word & 1023];
        int got = (a & 1) ? ((w >> 4) & 0xF) : (w & 0xF);
        if (got != (pix[a] & 0xF)) {
            if (bad < 3) printf("RX %s: pos=%d exp=%d got=%d\n", tag, a, pix[a] & 0xF, got);
            bad++;
        }
    }
    if (bad) fails++;
    return bad;
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Vrx_buffer* d = new Vrx_buffer;
    std::vector<uint8_t> A(4096), B(4096), C(4096);
    std::vector<int> raster(4096);
    for (int i = 0; i < 4096; i++) {
        raster[i] = i;
        A[i] = (uint8_t)(i & 0xF);
        B[i] = (uint8_t)((i * 7 + 3) & 0xF);
        C[i] = (uint8_t)((i * 11 + 5) & 0xF);
    }

    reset(d);
    feed(d, raster, A, 0);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX1: frame_ready not set\n"); fails++; }
    check_mem(A, "raster");

    reset(d);
    feed(d, raster, B, 3);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX2: frame_ready not set\n"); fails++; }
    check_mem(B, "gaps");

    std::vector<int> perm = raster;
    std::mt19937 rng(7);
    std::shuffle(perm.begin(), perm.end(), rng);
    reset(d);
    feed(d, perm, C, 0);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX3: frame_ready not set\n"); fails++; }
    check_mem(C, "permutation");

    reset(d);
    for (int i = 0; i < 1000; i++) {
        int pos = perm[i];
        d->pixel_valid = 1; d->pixel = A[pos];
        d->pos_x = pos & 63; d->pos_y = (pos >> 6) & 63;
        d->input_first = (i == 0); d->input_last = 0;
        model_step(d, pos);
    }
    feed(d, raster, B, 0);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX4: frame_ready not set\n"); fails++; }
    check_mem(B, "restart");

    reset(d);
    d->pixel_valid = 1; d->pixel = 1; d->pos_x = 0; d->pos_y = 0;
    d->input_first = 1; d->input_last = 0; model_step(d, 0);
    d->pixel_valid = 0; d->input_first = 0; d->input_last = 1;
    model_step(d, 0); model_step(d, 0);
    if (d->frame_ready) { printf("RX5: completed on last without valid\n"); fails++; }
    feed(d, raster, C, 0);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX5: frame_ready not set after valid last\n"); fails++; }
    check_mem(C, "last-valid");

    reset(d);
    feed(d, raster, A, 0);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX6: first frame not ready\n"); fails++; }
    feed(d, raster, B, 0);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX6: second frame not ready\n"); fails++; }
    check_mem(B, "two-frames");

    reset(d);
    for (int i = 0; i < 100; i++) {
        int pos = raster[i];
        d->pixel_valid = 1; d->pixel = A[pos];
        d->pos_x = pos & 63; d->pos_y = (pos >> 6) & 63;
        d->input_first = (i == 0); d->input_last = 0;
        model_step(d, pos);
    }
    d->rst_n = 0; model_step(d, 0); model_step(d, 0); d->rst_n = 1; model_step(d, 0);
    if (d->frame_ready) { printf("RX7: ready after reset\n"); fails++; }
    feed(d, raster, C, 0);
    wait_ready(d, 20);
    if (!d->frame_ready) { printf("RX7: frame_ready not set after reset\n"); fails++; }
    check_mem(C, "reset");

    printf("tb_rx_proto: 7 scenarios, fails=%d\n", fails);
    delete d;
    return fails == 0 ? 0 : 1;
}
