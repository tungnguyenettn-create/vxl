// Smoke test for the synthesis_ready bundle:
// instantiate person_cnn_top_synth, send corner0 over SPI, read 48-bit result.
#include "Vperson_cnn_top_synth.h"
#include "verilated.h"
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <vector>
#include <string>
#include <fstream>
#include <cctype>

static Vperson_cnn_top_synth* d;
static const int HALF = 10;  // 3 MHz SPI at 60 MHz clk

static void tick() { d->clk = 0; d->eval(); d->clk = 1; d->eval(); }
static void run(int n) { for (int i = 0; i < n; i++) tick(); }

static std::vector<uint64_t> read_hex(const std::string& p) {
    std::ifstream f(p);
    if (!f) { fprintf(stderr, "cannot open %s\n", p.c_str()); exit(2); }
    std::vector<uint64_t> v; std::string l;
    while (std::getline(f, l)) {
        while (!l.empty() && isspace((unsigned char)l.back())) l.pop_back();
        size_t k = 0; while (k < l.size() && isspace((unsigned char)l[k])) k++;
        if (k < l.size()) v.push_back(strtoull(l.c_str() + k, nullptr, 16));
    }
    return v;
}
static uint8_t crc4(uint32_t v) {
    uint8_t c = 0x0F;
    for (int i = 23; i >= 0; i--) {
        int m = (c >> 3) & 1; c = (uint8_t)((c << 1) & 0x0F);
        if (m ^ ((v >> i) & 1)) c ^= 0x03;
    }
    return c;
}
static uint8_t crc8(uint64_t v) {
    uint8_t c = 0xFF;
    for (int i = 39; i >= 0; i--) {
        int m = (c >> 7) & 1; c = (uint8_t)((c << 1) & 0xFF);
        if (m ^ ((v >> i) & 1)) c ^= 0x07;
    }
    return c;
}
static uint32_t pkt(int p, int x, int y) {
    uint32_t b0 = (1u << 6) | ((uint32_t)(p & 0xF) << 2) | 0x2u;
    uint32_t b1 = (3u << 6) | (uint32_t)(x & 0x3F);
    uint32_t b2 = (uint32_t)(y & 0x3F);
    uint32_t pay = (b0 << 16) | (b1 << 8) | b2;
    return (pay << 8) | 0xA0u | crc4(pay);
}
static void send_packet(uint32_t w) {
    d->spi_cs = 0; run(8);
    for (int i = 31; i >= 0; i--) {
        d->spi_mosi = (w >> i) & 1;
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; run(HALF);
    }
    d->spi_sck = 0; run(8);
    d->spi_cs = 1; run(8);
}

static void send_header() {
    d->spi_cs = 0; run(8);
    for (int i = 7; i >= 0; i--) {
        d->spi_mosi = (0xA5 >> i) & 1;
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; run(HALF);
    }
    d->spi_sck = 0; run(8);
    d->spi_cs = 1; run(8);
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    d = new Vperson_cnn_top_synth;

    std::string img = "real_pos00";
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        if (a.rfind("+IMG=", 0) == 0) img = a.substr(5);
    }
    auto pix = read_hex("../golden_output_mem/" + img + "_in.mem");
    auto fc  = read_hex("../golden_output_mem/" + img + "_fc.mem");
    if (pix.size() != 4096 || fc.size() != 32) { printf("bad golden\n"); return 2; }
    int32_t expD = (int32_t)(uint32_t)fc[31];
    int expP = (expD > 12912) ? 1 : 0;

    d->rst_n = 0; d->spi_sck = 0; d->spi_mosi = 0;
    d->spi_cs = 1;
    run(10); d->rst_n = 1; run(20);

    if (d->spi_busy | d->busy | d->spi_result_ready) {
        printf("[ERROR] idle state wrong\n"); return 1;
    }

    send_header();
    for (int i = 0; i < 4096; i++)
        send_packet(pkt((int)(pix[i] & 0xF), i & 63, (i >> 6) & 63));

    bool saw = false, done = false;
    for (int i = 0; i < 3000000; i++) {
        if (d->busy) saw = true;
        if (saw && !d->busy) { done = true; break; }
        tick();
    }
    if (!done) { printf("[ERROR] busy never fell\n"); return 1; }

    for (int i = 0; i < 200 && !d->spi_result_ready; i++) tick();
    if (!d->spi_result_ready) { printf("[ERROR] result_ready never set\n"); return 1; }

    d->spi_cs = 0; run(8);
    uint64_t got = 0;
    for (int i = 47; i >= 0; i--) {
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; d->eval();
        if (d->spi_miso & 1) got |= (1ULL << i);
        run(HALF);
    }
    d->spi_sck = 0; run(8); d->spi_cs = 1; run(10);

    int32_t D = (int32_t)(uint32_t)(got >> 16);
    int p = (int)((got >> 15) & 1);
    int fe = (int)((got >> 14) & 1);
    bool crc_ok = (crc8(got >> 8) == (uint8_t)(got & 0xFF));

    bool ok = crc_ok && D == expD && p == expP && fe == 0;
    printf("synth smoke: D=%d/%d person=%d/%d fe=%d crc=%d -> %s\n",
           D, expD, p, expP, fe, (int)crc_ok, ok ? "PASS" : "FAIL");
    printf(ok ? "[FINISH] PASS\n" : "[FINISH] FAIL\n");
    delete d;
    return ok ? 0 : 1;
}
