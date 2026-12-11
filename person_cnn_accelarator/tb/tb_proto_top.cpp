// Level 0b: top-level stream protocol across two back-to-back frames and a
// spurious input_first during inference.
#include "Vperson_cnn_top.h"
#include "tb_common.h"
#include <random>
#include <algorithm>

static Vperson_cnn_top* d;
static long long cyc;

static void step(int sample = 0) {
    (void)sample;
    d->clk = 0; d->eval();
    d->clk = 1; d->eval();
    cyc++;
}

static void reset_dut() {
    d->rst_n = 0; d->input_first = d->input_last = d->pixel_valid = 0;
    d->pixel = d->pos_x = d->pos_y = 0; d->dbg_s_c = 0;
    for (int i = 0; i < 4; i++) step();
    d->rst_n = 1;
    step();
}

static long long feed_and_wait(const std::vector<uint64_t>& pix, int inject, bool permute = false) {
    bool busy_seen = false;
    std::vector<int> order(4096);
    for (int i = 0; i < 4096; i++) order[i] = i;
    if (permute) {
        std::mt19937 rng(99);
        std::shuffle(order.begin(), order.end(), rng);
    }
    for (int k = 0; k < 4096; k++) {
        int pos = order[k];
        d->pixel_valid = 1;
        d->pixel = pix[pos] & 0xF;
        d->pos_x = pos & 63; d->pos_y = (pos >> 6) & 63;
        d->input_first = (k == 0);
        d->input_last = (k == 4095);
        step();
        if (permute && (k % 37) == 0) {          // random-order stream with gaps
            d->pixel_valid = 0; d->input_first = 0;
            step(); step();
        }
    }
    d->input_first = 0; d->input_last = 0; d->pixel_valid = 0;
    long long n = 0;
    for (long long i = 0; i < 2000000; i++) {
        d->clk = 0; d->eval();
        if (d->busy) busy_seen = true;
        if (busy_seen && !d->busy) break;
        // spurious restart request while inferring: must be ignored
        if (inject && i == 500) {
            d->input_first = 1; d->pixel_valid = 1; d->pixel = 0xF;
            d->pos_x = 0; d->pos_y = 0;
            d->clk = 1; d->eval();
            d->input_first = 0; d->pixel_valid = 0;
        } else {
            d->clk = 1; d->eval();
        }
        n++; cyc++;
    }
    d->clk = 0; d->eval();
    return n;
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    auto pa = read_mem_file("golden_output_mem/img0000_in.mem");
    auto fa = read_mem_file("golden_output_mem/img0000_fc.mem");
    auto pb = read_mem_file("golden_output_mem/img0001_in.mem");
    auto fb = read_mem_file("golden_output_mem/img0001_fc.mem");
    d = new Vperson_cnn_top;
    reset_dut();
    d->clk = 0; d->eval();
    int fails = 0;

    if (d->busy) { printf("proto: busy high after reset\n"); fails++; }

    feed_and_wait(pa, 0);
    long long da = sext(d->dbg_D, 32);
    if (da != sext(fa[31], 32)) { printf("proto: frame A D=%lld exp=%lld\n", da, (long long)sext(fa[31],32)); fails++; }
    if (d->busy) { printf("proto: busy still high after frame A\n"); fails++; }

    // second frame starts immediately, with a spurious input_first during inference
    feed_and_wait(pb, 1, true);
    long long db = sext(d->dbg_D, 32);
    if (db != sext(fb[31], 32)) { printf("proto: frame B D=%lld exp=%lld\n", db, (long long)sext(fb[31],32)); fails++; }
    if (d->busy) { printf("proto: busy still high after frame B\n"); fails++; }
    if (d->people != (sext(fb[31],32) > 2688)) { printf("proto: people wrong\n"); fails++; }

    printf("tb_proto_top: frames A/B D=%lld/%lld, cycles=%lld, fails=%d\n", da, db, cyc, fails);
    delete d;
    return fails == 0 ? 0 : 1;
}
