// Verilator C++ bench for spi_result_sender.
// 48-bit packet with CRC-8 (init 8'hFF) and frame_err; a complete read is
// one-shot, abort/retry is supported, and an all-zero readback fails CRC.
#include "Vspi_result_sender.h"
#include "verilated.h"
#include <cstdio>
#include <cstdint>

static Vspi_result_sender* d;
static int fails  = 0;
static int checks = 0;

static void tick() {
    d->clk = 0; d->eval();
    d->clk = 1; d->eval();
}

static void run(int n) {
    for (int i = 0; i < n; i++) tick();
}

static uint8_t crc8(uint32_t r, int p, int fe) {
    uint64_t v = ((uint64_t)r << 8) | ((uint64_t)(p & 1) << 7) |
                 ((uint64_t)(fe & 1) << 6); // {result, person, frame_err, 6'b0}
    uint8_t c = 0xFF;
    for (int i = 39; i >= 0; i--) {
        int msb = (c >> 7) & 1;
        c = (uint8_t)((c << 1) & 0xFF);
        if (msb ^ ((v >> i) & 1)) c ^= 0x07;
    }
    return c;
}

static uint64_t packet(uint32_t r, int p, int fe) {
    return ((uint64_t)r << 16) | ((uint64_t)(p & 1) << 15) |
           ((uint64_t)(fe & 1) << 14) | (uint64_t)crc8(r, p, fe);
}

static void report(int id, const char* what, uint64_t got, uint64_t exp) {
    fails++;
    printf("[ERROR] test %d: %s got=%012llx exp=%012llx\n",
           id, what, (unsigned long long)got, (unsigned long long)exp);
}

static void give_result(uint32_t r, int p, int fe) {
    d->result = r;
    d->person = p;
    d->frame_err = fe;
    d->result_valid = 1;
    tick();
    d->result_valid = 0;
    tick();
    for (int i = 0; i < 20 && !d->result_ready; i++) tick();
}

static void pulse_frame_start() {
    d->frame_start = 1;
    tick();
    d->frame_start = 0;
    run(3);
}

static uint64_t spi_read_raw(int nbits, int half, uint32_t nr = 0, int np = 0,
                             int nfe = 0, bool inject = false) {
    d->sck = 0;
    d->cs = 0;
    run(8);                              // CS setup >= 5 clk
    uint64_t got = 0;
    for (int i = 47; i >= 48 - nbits; i--) {
        if (inject && i == 37) {         // after 10 bits
            d->result = nr;
            d->person = np;
            d->frame_err = nfe;
            d->result_valid = 1;
            tick();
            d->result_valid = 0;
            tick();
        }
        d->sck = 0;
        run(half);
        d->sck = 1;
        d->eval();
        if (d->miso & 1) got |= (1ULL << i);
        run(half);
    }
    d->sck = 0;
    run(8);                              // CS hold
    d->cs = 1;
    run(10);
    return got;
}

static void spi_read(uint64_t exp, int id, int half) {
    uint64_t got = spi_read_raw(48, half);
    checks++;
    if (got != exp) report(id, "packet", got, exp);
    checks++;
    if (d->result_ready != 0) {
        fails++;
        printf("[ERROR] test %d: result_ready kept after complete read\n", id);
    }
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    d = new Vspi_result_sender;

    d->rst_n = 0;
    d->sck = 0;
    d->cs = 1;
    d->frame_start = 0;
    d->result_valid = 0;
    d->result = 0;
    d->person = 0;
    d->frame_err = 0;
    run(5);
    d->rst_n = 1;
    run(5);

    // 1 - reset state
    checks++;
    if (d->result_ready != 0 || d->miso != 0) {
        fails++;
        printf("[ERROR] test 1: reset ready=%d miso=%d\n", d->result_ready, d->miso);
    }

    // 2 - ready set, miso 0 while CS high
    give_result(0xA5A5A5A5u, 1, 0);
    checks++;
    if (d->result_ready != 1) {
        fails++;
        printf("[ERROR] test 2: result_ready not set\n");
    }
    checks++;
    if (d->miso != 0) {
        fails++;
        printf("[ERROR] test 2: miso not 0 while CS high\n");
    }

    // 3 - read pattern, ready kept
    spi_read(packet(0xA5A5A5A5u, 1, 0), 3, 8);

    // 4 - one-shot: a second read returns zero
    {
        uint64_t got = spi_read_raw(48, 8);
        checks++;
        if (got != 0) report(4, "reread", got, 0);
        checks++;
        if (d->result_ready != 0) {
            fails++;
            printf("[ERROR] test 4: result_ready set after one-shot read\n");
        }
    }

    // 5 - frame_start invalidates
    pulse_frame_start();
    checks++;
    if (d->result_ready != 0) {
        fails++;
        printf("[ERROR] test 5: frame_start did not clear ready\n");
    }
    {
        uint64_t got = spi_read_raw(48, 8);
        checks++;
        if (got != 0) report(5, "read after frame_start", got, 0);
    }

    // 6 - zero
    give_result(0x00000000u, 0, 0);
    spi_read(packet(0x00000000u, 0, 0), 6, 8);

    // 7 - all ones with frame_err
    give_result(0xFFFFFFFFu, 1, 1);
    spi_read(packet(0xFFFFFFFFu, 1, 1), 7, 8);

    // 8 - walking
    {
        uint32_t vals[4] = {0x00000001u, 0x00000002u, 0x80000000u, 0x7FFFFFFFu};
        for (int i = 0; i < 4; i++) {
            give_result(vals[i], i & 1, (i >> 1) & 1);
            spi_read(packet(vals[i], i & 1, (i >> 1) & 1), 8, 8);
        }
    }

    // 9 - abort after 10 bits, then retry
    give_result(0xDEADBEEFu, 1, 0);
    (void)spi_read_raw(10, 8);
    checks++;
    if (d->result_ready != 1) {
        fails++;
        printf("[ERROR] test 9: abort cleared result_ready\n");
    }
    spi_read(packet(0xDEADBEEFu, 1, 0), 9, 8);

    // 10 - read while not ready; the all-zero frame must fail CRC
    pulse_frame_start();
    {
        uint64_t got = spi_read_raw(48, 8);
        checks++;
        if (got != 0) report(10, "read while not ready", got, 0);
        checks++;
        if (d->result_ready != 0) {
            fails++;
            printf("[ERROR] test 10: ready set without a result\n");
        }
        checks++;
        if (crc8(0, 0, 0) == (uint8_t)(got & 0xFF)) {
            fails++;
            printf("[ERROR] test 10: all-zero readback passed CRC\n");
        }
    }

    // 11 - a new result after a completed read produces a new packet
    give_result(0x11111111u, 0, 0);
    spi_read(packet(0x11111111u, 0, 0), 11, 8);
    give_result(0x22222222u, 1, 1);
    spi_read(packet(0x22222222u, 1, 1), 11, 8);

    // 12 - back-to-back
    for (int i = 0; i < 8; i++) {
        uint32_t v = 0x10000000u + (uint32_t)i;
        pulse_frame_start();
        give_result(v, i & 1, (i >> 1) & 1);
        spi_read(packet(v, i & 1, (i >> 1) & 1), 12, 8);
    }

    // 13 - maximum SCK, clk/8 (4 clk per half period)
    give_result(0xCAFEBABEu, 1, 0);
    spi_read(packet(0xCAFEBABEu, 1, 0), 13, 4);

    // 14 - stress
    for (int i = 0; i < 32; i++) {
        uint32_t v = 0x0F0F0000u ^ ((uint32_t)i * 0x00010001u);
        pulse_frame_start();
        give_result(v, i & 1, (i >> 1) & 1);
        spi_read(packet(v, i & 1, (i >> 1) & 1), 14, 8);
    }

    if (fails == 0)
        printf("[FINISH] PASS checks=%d\n", checks);
    else
        printf("[FINISH] FAIL fails=%d checks=%d\n", fails, checks);

    delete d;
    return (fails == 0) ? 0 : 1;
}
