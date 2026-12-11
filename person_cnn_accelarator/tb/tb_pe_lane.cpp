// Level 1: pe_lane decode / shift / sign / 24-bit wrap.
#include "Vpe_lane.h"
#include "verilated.h"
#include <cstdio>
#include <cstdint>
#include <cstdlib>

static int64_t ref_lane(int code, int x, int64_t acc) {
    int e = code & 7, s = (code >> 3) & 1;
    int64_t prod = 0;
    if (e) prod = (int64_t)x << (7 - e);
    if (s) prod = -prod;
    int64_t v = (acc + prod) & 0xFFFFFF;
    if (v & 0x800000) v -= 0x1000000;
    return v;
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Vpe_lane* d = new Vpe_lane;
    uint32_t s = 12345;
    auto rnd = [&]() { s = s * 1103515245u + 12345u; return s >> 8; };
    int fails = 0;
    for (int i = 0; i < 100000; i++) {
        int code = rnd() & 0xF;
        int x = (i < 50000) ? (rnd() & 0xF) : (rnd() & 0x3F);
        int64_t acc = (int64_t)(rnd() & 0xFFFFFF);
        if (acc & 0x800000) acc -= 0x1000000;
        d->code = code; d->x = x; d->acc_in = acc; d->eval();
        int64_t got = (int64_t)d->acc_out;   // port is signed 24
        int64_t exp = ref_lane(code, x, acc);
        if ((int64_t)((d->acc_out) & 0xFFFFFF) != (exp & 0xFFFFFF)) {
            if (fails < 10) printf("PE MISMATCH code=%x x=%d acc=%lld exp=%lld got=%lld\n",
                                   code, x, (long long)acc, (long long)exp, (long long)got);
            fails++;
        }
    }
    printf("tb_pe_lane: %d vectors, %d fails\n", 100000, fails);
    delete d;
    return fails == 0 ? 0 : 1;
}
