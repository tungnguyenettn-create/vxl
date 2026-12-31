// Level 0b: top-level SPI protocol across two frames, plus packets injected
// while the core is computing (must be ignored).
#include "Vperson_cnn_top.h"
#include "tb_common.h"
#include <cstdint>

static Vperson_cnn_top* d;
static long long cyc;

static const int HALF = 10;
static const uint8_t HDR = 0xA5;

static void step() {
    d->clk = 0; d->eval();
    d->clk = 1; d->eval();
    cyc++;
}
static void run(int n) { for (int i = 0; i < n; i++) step(); }

static uint8_t crc4(uint32_t pay24) {
    uint8_t c = 0x0F;
    for (int i = 23; i >= 0; i--) {
        int msb = (c >> 3) & 1;
        c = (uint8_t)((c << 1) & 0x0F);
        if (msb ^ ((pay24 >> i) & 1)) c ^= 0x03;
    }
    return c;
}
static uint32_t mk_packet(int pixel, int x, int y) {
    uint32_t b0 = (1u << 6) | ((uint32_t)(pixel & 0xF) << 2) | 0x2u;
    uint32_t b1 = (3u << 6) | (uint32_t)(x & 0x3F);
    uint32_t b2 = (0u << 6) | (uint32_t)(y & 0x3F);
    uint32_t pay = (b0 << 16) | (b1 << 8) | b2;
    return (pay << 8) | (0xAu << 4) | crc4(pay);
}

static void spi_send_bits(uint64_t w, int nbits) {
    d->spi_cs = 0;
    run(8);
    for (int i = nbits - 1; i >= 0; i--) {
        d->spi_mosi = (w >> i) & 1;
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; run(HALF);
    }
    d->spi_sck = 0;
    run(8);
    d->spi_cs = 1;
    run(8);
}

static void send_image(const std::vector<uint64_t>& pix) {
    spi_send_bits(HDR, 8);
    for (int i = 0; i < 4096; i++)
        spi_send_bits(mk_packet((int)(pix[i] & 0xF), i & 63, (i >> 6) & 63), 32);
}

static bool wait_busy_high(int maxc) {
    for (int i = 0; i < maxc; i++) { if (d->busy) return true; step(); }
    return false;
}
static bool wait_ready(int maxc) {
    for (int i = 0; i < maxc; i++) { if (d->spi_result_ready) return true; step(); }
    return false;
}

// Consume the 48-bit result so the top may leave T_RES.
static void read_result() {
    d->spi_sck = 0;
    d->spi_cs = 0;
    run(8);
    for (int i = 47; i >= 0; i--) {
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; run(HALF);
    }
    d->spi_sck = 0;
    run(8);
    d->spi_cs = 1;
    run(10);
}

static void reset_dut() {
    d->rst_n = 0;
    d->spi_sck = 0; d->spi_mosi = 0; d->spi_cs = 1;
    d->dbg_s_c = 0;
    for (int i = 0; i < 4; i++) step();
    d->rst_n = 1;
    step();
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    auto pa = read_mem_file("golden_output_mem/img0000_in.mem");
    auto fa = read_mem_file("golden_output_mem/img0000_fc.mem");
    auto pb = read_mem_file("golden_output_mem/img0001_in.mem");
    auto fb = read_mem_file("golden_output_mem/img0001_fc.mem");
    d = new Vperson_cnn_top;
    reset_dut();
    int fails = 0;

    if (d->busy) { printf("proto: busy high after reset\n"); fails++; }

    // ---- frame A -------------------------------------------------------
    run(120);
    send_image(pa);
    if (!wait_ready(3000000)) { printf("proto: frame A no result\n"); fails++; }
    long long da = sext(d->dbg_D, 32);
    if (da != sext(fa[31], 32)) { printf("proto: frame A D=%lld exp=%lld\n", da, (long long)sext(fa[31],32)); fails++; }
    if (d->busy) { printf("proto: busy high after frame A\n"); fails++; }
    read_result();

    // ---- frame B: injected packets during compute must be ignored ------
    run(120);
    send_image(pb);
    if (!wait_busy_high(3000000)) { printf("proto: frame B never started compute\n"); fails++; }
    for (int i = 0; i < 8; i++)
        spi_send_bits(mk_packet(i & 0xF, (i * 7) & 63, (i * 3) & 63), 32);
    if (!wait_ready(3000000)) { printf("proto: frame B no result\n"); fails++; }
    long long db = sext(d->dbg_D, 32);
    if (db != sext(fb[31], 32)) { printf("proto: frame B D=%lld exp=%lld\n", db, (long long)sext(fb[31],32)); fails++; }
    if (d->busy) { printf("proto: busy high after frame B\n"); fails++; }
    if (d->people != (sext(fb[31],32) > 2688)) { printf("proto: people wrong\n"); fails++; }
    read_result();

    printf("tb_proto_top: frames A/B D=%lld/%lld, cycles=%lld, fails=%d\n", da, db, cyc, fails);
    delete d;
    return fails == 0 ? 0 : 1;
}
