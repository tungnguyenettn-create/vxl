// End-to-end SPI bench for person_cnn_top with one shared chip select:
//   header 0xA5 -> 4096 image packets -> CNN -> one 48-bit readback.
// Checks:
//   A  clean frame, one-shot readback (second read returns zero)
//   B  bad header refused, then a clean frame works
//   C  lost first pixel -> frame_err, clean retransmit recovers
//   D  lost middle packet -> frame_err, clean retransmit recovers
//   E  lost last packet -> top stays in T_RX; repeated header resyncs
//   F  packets sent during compute are ignored
//   G  no input accepted until 100 clk after the readback is handled
#include "Vperson_cnn_top.h"
#include "verilated.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <vector>
#include <string>
#include <fstream>
#include <cctype>

static Vperson_cnn_top* d;
static int fails  = 0;
static int checks = 0;

static const int HALF    = 10;   // 10 clk per SCK half period
static const uint8_t HDR = 0xA5;

// ------------------------------------------------------------------ helpers
static void tick() {
    d->clk = 0; d->eval();
    d->clk = 1; d->eval();
}
static void run(int n) { for (int i = 0; i < n; i++) tick(); }

static std::vector<uint64_t> read_hex(const std::string& path) {
    std::ifstream f(path);
    if (!f) { fprintf(stderr, "cannot open %s\n", path.c_str()); exit(2); }
    std::vector<uint64_t> v;
    std::string line;
    while (std::getline(f, line)) {
        while (!line.empty() && isspace((unsigned char)line.back())) line.pop_back();
        size_t p = 0;
        while (p < line.size() && isspace((unsigned char)line[p])) p++;
        if (p == line.size()) continue;
        v.push_back(strtoull(line.c_str() + p, nullptr, 16));
    }
    return v;
}

static void check(int id, bool cond, const char* what) {
    checks++;
    if (!cond) {
        fails++;
        printf("[ERROR] test %d: %s\n", id, what);
    }
}

// CRC-4 over 24 payload bits, poly x^4+x+1, init 4'hF, MSB first.
static uint8_t crc4(uint32_t pay24) {
    uint8_t c = 0x0F;
    for (int i = 23; i >= 0; i--) {
        int msb = (c >> 3) & 1;
        c = (uint8_t)((c << 1) & 0x0F);
        if (msb ^ ((pay24 >> i) & 1)) c ^= 0x03;
    }
    return c;
}

// CRC-8 over 40 bits, poly x^8+x^2+x+1, init 8'hFF, MSB first.
static uint8_t crc8(uint64_t pay40) {
    uint8_t c = 0xFF;
    for (int i = 39; i >= 0; i--) {
        int msb = (c >> 7) & 1;
        c = (uint8_t)((c << 1) & 0xFF);
        if (msb ^ ((pay40 >> i) & 1)) c ^= 0x07;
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

// ------------------------------------------------------------------ SPI master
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

static void spi_send_header(uint8_t h) { spi_send_bits(h, 8); }
static void spi_send_packet(uint32_t w) { spi_send_bits(w, 32); }

// drop_first / drop_last / drop_idx = -1 for none. hdr = 0 sends no header.
static void send_frame(const std::vector<uint64_t>& pix,
                       bool drop_first, bool drop_last, int drop_idx,
                       bool send_hdr = true, uint8_t hdr = HDR) {
    if (send_hdr) spi_send_header(hdr);
    for (int i = 0; i < 4096; i++) {
        if (drop_first && i == 0) continue;
        if (drop_last && i == 4095) continue;
        if (i == drop_idx) continue;
        spi_send_packet(mk_packet((int)(pix[i] & 0xF), i & 63, (i >> 6) & 63));
    }
}

static void send_refused_burst(int n) {
    for (int i = 0; i < n; i++)
        spi_send_packet(mk_packet(i & 0xF, (i * 7) & 63, (i * 3) & 63));
}

// ------------------------------------------------------------------ status
static bool wait_busy_high(int maxc) {
    for (int i = 0; i < maxc; i++) { if (d->busy) return true; tick(); }
    return false;
}
static bool wait_ready(int maxc) {
    for (int i = 0; i < maxc; i++) { if (d->spi_result_ready) return true; tick(); }
    return false;
}

// ------------------------------------------------------------------ SPI out
struct Result {
    uint32_t result;
    int person;
    int frame_err;
    bool crc_ok;
    uint64_t raw;
};

// Read 48 bits with no wait. Returns raw word.
static uint64_t read48_raw() {
    d->spi_sck = 0;
    d->spi_cs = 0;
    run(8);
    uint64_t got = 0;
    for (int i = 47; i >= 0; i--) {
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; d->eval();
        if (d->spi_miso & 1) got |= (1ULL << i);
        run(HALF);
    }
    d->spi_sck = 0;
    run(8);
    d->spi_cs = 1;
    run(10);
    return got;
}

// Read fewer than 48 bits and raise CS: an aborted readback, retryable.
static uint64_t read48_abort(int nbits) {
    d->spi_sck = 0;
    d->spi_cs = 0;
    run(8);
    uint64_t got = 0;
    for (int i = 47; i >= 48 - nbits; i--) {
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; d->eval();
        if (d->spi_miso & 1) got |= (1ULL << i);
        run(HALF);
    }
    d->spi_sck = 0;
    run(8);
    d->spi_cs = 1;
    run(10);
    return got;
}

static Result decode(uint64_t got) {
    Result r{0, 0, 0, false, got};
    r.result    = (uint32_t)(got >> 16);
    r.person    = (int)((got >> 15) & 1);
    r.frame_err = (int)((got >> 14) & 1);
    uint64_t pay = got >> 8;             // 40 bits
    r.crc_ok = (crc8(pay) == (uint8_t)(got & 0xFF));
    return r;
}

static Result read_result(bool wait = true) {
    if (wait && !wait_ready(3000000)) {
        fails++;
        printf("[ERROR] result_ready never asserted\n");
    }
    return decode(read48_raw());
}

// ------------------------------------------------------------------ sequence
int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    d = new Vperson_cnn_top;

    std::string img = "corner0";
    for (int i = 1; i < argc; i++) {
        std::string a = argv[i];
        if (a.rfind("+IMG=", 0) == 0) img = a.substr(5);
    }

    std::vector<uint64_t> pix = read_hex("golden_output_mem/" + img + "_in.mem");
    std::vector<uint64_t> fc  = read_hex("golden_output_mem/" + img + "_fc.mem");
    if (pix.size() != 4096 || fc.size() != 32) {
        printf("bad golden files: pix=%zu fc=%zu\n", pix.size(), fc.size());
        return 2;
    }
    int32_t exp_D = (int32_t)(uint32_t)fc[31];
    int     exp_person = (exp_D > 2688) ? 1 : 0;

    // reset
    d->rst_n = 0; d->spi_sck = 0; d->spi_mosi = 0;
    d->spi_cs = 1; d->dbg_s_c = 0;
    run(10);
    d->rst_n = 1;
    run(20);

    Result r;

    // ---- A0: read before any result -> zeros, CRC invalid --------------
    {
        uint64_t idle = read48_raw();
        check(1, idle == 0, "A0: read before result was not zero");
        check(1, !decode(idle).crc_ok, "A0: all-zero readback passed CRC");
    }
    run(120);

    // ---- A: clean frame, one-shot readback -----------------------------
    run(120);
    send_frame(pix, false, false, -1);
    check(1, wait_ready(3000000), "A: result_ready never asserted");
    check(1, !d->busy, "A: busy still high at result");
    r = read_result(false);
    check(1, r.crc_ok, "A: CRC-8 mismatch");
    check(1, (int32_t)r.result == exp_D, "A: result mismatch");
    check(1, r.person == exp_person, "A: person mismatch");
    check(1, r.frame_err == 0, "A: frame_err set on clean frame");

    // A2: packet consumed, second read returns zero
    check(1, !d->spi_result_ready, "A: result_ready still set after read");
    {
        uint64_t again = read48_raw();
        check(1, again == 0, "A: second readback was not zero");
    }
    check(1, !d->spi_result_ready, "A: result_ready reasserted");

    // ---- B: bad header refused ----------------------------------------
    run(120);
    send_frame(pix, false, false, -1, true, 0x5A);
    run(2000);
    check(2, !d->busy, "B: top started on a bad header");
    check(2, !d->spi_result_ready, "B: result appeared after bad header");
    run(120);
    send_frame(pix, false, false, -1);
    check(2, wait_ready(3000000), "B: clean frame after bad header never finished");
    r = read_result(false);
    check(2, r.crc_ok && (int32_t)r.result == exp_D && r.frame_err == 0,
          "B: clean frame after bad header wrong");

    // ---- C: lost first pixel ------------------------------------------
    run(120);
    send_frame(pix, true, false, -1);
    check(3, wait_ready(3000000), "C: frame with lost first pixel never finished");
    r = read_result(false);
    check(3, r.frame_err == 1, "C: lost first pixel did not set frame_err");
    run(120);
    send_frame(pix, false, false, -1);
    check(3, wait_ready(3000000), "C: clean retransmit never finished");
    r = read_result(false);
    check(3, r.crc_ok && (int32_t)r.result == exp_D && r.frame_err == 0,
          "C: clean retransmit result wrong");

    // ---- D: lost middle packet ----------------------------------------
    run(120);
    send_frame(pix, false, false, 1000);
    check(4, wait_ready(3000000), "D: frame with lost middle packet never finished");
    r = read_result(false);
    check(4, r.frame_err == 1, "D: middle loss did not set frame_err");
    run(120);
    send_frame(pix, false, false, -1);
    check(4, wait_ready(3000000), "D: clean retransmit never finished");
    r = read_result(false);
    check(4, r.crc_ok && (int32_t)r.result == exp_D && r.frame_err == 0,
          "D: clean retransmit result wrong");

    // ---- E: lost last packet, resync with a repeated header ------------
    run(120);
    send_frame(pix, false, true, -1);
    run(5000);
    check(5, !d->spi_result_ready, "E: result appeared without the last packet");
    send_frame(pix, false, false, -1);     // header restarts the frame
    check(5, wait_ready(3000000), "E: resync frame never finished");
    r = read_result(false);
    check(5, r.crc_ok && (int32_t)r.result == exp_D && r.frame_err == 0,
          "E: resync result wrong");

    // ---- F: packets sent during compute are ignored --------------------
    run(120);
    send_frame(pix, false, false, -1);
    check(6, wait_busy_high(3000000), "F: compute never started");
    spi_send_header(HDR);                  // header while busy: must be ignored
    send_refused_burst(10);
    check(6, wait_ready(3000000), "F: result never appeared after burst");
    r = read_result(false);
    check(6, r.crc_ok && (int32_t)r.result == exp_D && r.frame_err == 0,
          "F: burst during compute corrupted the result");

    // ---- G: 100-clk guard after the result is handled ------------------
    run(120);
    send_frame(pix, false, false, -1);
    check(7, wait_ready(3000000), "G: result never appeared");
    spi_send_header(HDR);                  // header while result pending
    run(10);
    check(7, d->spi_result_ready, "G: header in T_RES cleared result_ready");
    r = read_result(false);
    check(7, r.crc_ok && (int32_t)r.result == exp_D, "G: clean result wrong");
    // Immediate header + frame, inside the 100-clk window: must be ignored.
    send_frame(pix, false, false, -1);
    run(2000);
    check(7, !d->spi_result_ready, "G: frame inside the 100-clk guard was accepted");
    run(120);
    send_frame(pix, false, false, -1);
    check(7, wait_ready(3000000), "G: frame after the guard never finished");
    r = read_result(false);
    check(7, r.crc_ok && (int32_t)r.result == exp_D && r.frame_err == 0,
          "G: frame after the guard wrong");

    // ---- H: aborted readback stays retryable ---------------------------
    run(120);
    send_frame(pix, false, false, -1);
    check(8, wait_ready(3000000), "H: result never appeared");
    read48_abort(10);
    check(8, d->spi_result_ready, "H: aborted read cleared result_ready");
    r = read_result(false);
    check(8, r.crc_ok && (int32_t)r.result == exp_D && r.frame_err == 0,
          "H: retry after aborted read wrong");

    if (fails == 0)
        printf("[FINISH] PASS checks=%d\n", checks);
    else
        printf("[FINISH] FAIL fails=%d checks=%d\n", fails, checks);

    delete d;
    return (fails == 0) ? 0 : 1;
}
