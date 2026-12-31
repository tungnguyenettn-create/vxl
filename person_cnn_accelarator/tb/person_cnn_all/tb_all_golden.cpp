// Total golden sweep for person_cnn_top.
//  - Every entry in tb/image_list.txt (1946 images): drive the image through
//    the pixel-stream interface, run the CNN, and compare D / people /
//    acc_fc0 / acc_fc1 against golden_output_mem/<img>_fc.mem.
//  - SPI end-to-end (collector -> top -> sender) on a deterministic sample
//    (all corner* + every 128th image), or on every image with +SPI_ALL=1.
//  - Functional coverage counters and a final summary.
#include "Vperson_cnn_top.h"
#include "verilated.h"
#include "verilated_cov.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <cctype>
#include <string>
#include <vector>
#include <fstream>
#include <algorithm>

static Vperson_cnn_top* d;
static VerilatedContext* ctx;

static long long fails = 0;
static long long checks = 0;

// Functional coverage bins.
struct Cov {
    long long images = 0, pass = 0, fail = 0;
    long long person0 = 0, person1 = 0;
    long long dneg = 0, dzero = 0, dpos = 0;
    long long near_thr = 0;
    long long ds_corner = 0, ds_img = 0, ds_rnd = 0, ds_other = 0;
    long long spi_run = 0, spi_pass = 0, spi_fail = 0;
    long long spi_crc_ok = 0;
} cov;

static const char* GOLD = "golden_output_mem/";

static void tick() { d->clk = 0; d->eval(); d->clk = 1; d->eval(); }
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

static void reset_dut() {
    d->rst_n = 0;
    d->spi_sck = 0; d->spi_mosi = 0; d->spi_cs = 1;
    run(5);
    d->rst_n = 1;
    run(5);
}

// ------------------------------------------------------------------ stream
// The top has a single SPI slave port; every image is fed as header 0xA5 plus
// 4096 pixel packets. Returns true on busy-low completion.
static void spi_send_frame(const std::vector<uint64_t>& pix);
static bool spi_wait_busy_low(int maxc);

static bool run_stream(const std::vector<uint64_t>& pix) {
    spi_send_frame(pix);
    return spi_wait_busy_low(3000000);
}

// ------------------------------------------------------------------ SPI
static uint8_t crc4(uint32_t pay24) {
    uint8_t c = 0x0F;
    for (int i = 23; i >= 0; i--) {
        int msb = (c >> 3) & 1;
        c = (uint8_t)((c << 1) & 0x0F);
        if (msb ^ ((pay24 >> i) & 1)) c ^= 0x03;
    }
    return c;
}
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
static void spi_send_packet(uint32_t w) {
    const int HALF = 10;                 // 3 MHz SCK at 60 MHz clk
    d->spi_cs = 0;
    run(8);
    for (int i = 31; i >= 0; i--) {
        d->spi_mosi = (w >> i) & 1;
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; run(HALF);
    }
    d->spi_sck = 0; run(8);
    d->spi_cs = 1; run(8);
}
static const int SPI_HALF = 10;         // 2.5 MHz SCK at 50 MHz clk

static void spi_send_header() {
    d->spi_cs = 0;
    run(8);
    for (int i = 7; i >= 0; i--) {
        d->spi_mosi = (0xA5 >> i) & 1;
        d->spi_sck = 0; run(SPI_HALF);
        d->spi_sck = 1; run(SPI_HALF);
    }
    d->spi_sck = 0; run(8);
    d->spi_cs = 1; run(8);
}

static void spi_send_frame(const std::vector<uint64_t>& pix) {
    spi_send_header();
    for (int i = 0; i < 4096; i++)
        spi_send_packet(mk_packet((int)(pix[i] & 0xF), i & 63, (i >> 6) & 63));
}
struct SpiRes { uint32_t result; int person; int frame_err; bool crc_ok; };
static SpiRes spi_read_result() {
    SpiRes r{0, 0, 0, false};
    for (int i = 0; i < 200 && !d->spi_result_ready; i++) tick();
    if (!d->spi_result_ready) return r;
    const int HALF = 10;
    d->spi_cs = 0; run(8);
    uint64_t got = 0;
    for (int i = 47; i >= 0; i--) {
        d->spi_sck = 0; run(HALF);
        d->spi_sck = 1; d->eval();
        if (d->spi_miso & 1) got |= (1ULL << i);
        run(HALF);
    }
    d->spi_sck = 0; run(8);
    d->spi_cs = 1; run(10);
    r.result    = (uint32_t)(got >> 16);
    r.person    = (int)((got >> 15) & 1);
    r.frame_err = (int)((got >> 14) & 1);
    r.crc_ok    = (crc8(got >> 8) == (uint8_t)(got & 0xFF));
    return r;
}
static bool spi_wait_busy_low(int maxc) {
    bool saw = false;
    for (int i = 0; i < maxc; i++) {
        if (d->busy) saw = true;
        if (saw && !d->busy) return true;
        tick();
    }
    return false;
}

static bool run_spi(const std::vector<uint64_t>& pix, int64_t expD, int expP) {
    reset_dut();
    spi_send_frame(pix);
    bool ok = spi_wait_busy_low(3000000);
    SpiRes r = spi_read_result();
    return ok && r.crc_ok && ((int32_t)r.result == expD) &&
           (r.person == expP) && (r.frame_err == 0);
}

// ------------------------------------------------------------------ main
int main(int argc, char** argv) {
    bool spi_all = false;
    long long first = 0, last = 0x7fffffffffffffffLL;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "+SPI_ALL=1")) spi_all = true;
        if (!strncmp(argv[i], "+FIRST=", 7)) first = atoll(argv[i] + 7);
        if (!strncmp(argv[i], "+LAST=", 6))  last  = atoll(argv[i] + 6);
    }

    ctx = new VerilatedContext;
    ctx->commandArgs(argc, argv);
    d = new Vperson_cnn_top(ctx);

    std::ifstream list("tb/image_list.txt");
    if (!list) { fprintf(stderr, "cannot open tb/image_list.txt\n"); return 2; }

    std::string name, ds;
    long long expD;
    int expP;
    long long idx = 0;
    while (list >> name >> expD >> expP >> ds) {
        if (idx < first || idx > last) { idx++; continue; }
        std::vector<uint64_t> pix = read_hex(std::string(GOLD) + name + "_in.mem");
        std::vector<uint64_t> fc  = read_hex(std::string(GOLD) + name + "_fc.mem");
        if (pix.size() != 4096 || fc.size() != 32) {
            printf("[ERROR] %s: bad golden sizes pix=%zu fc=%zu\n",
                   name.c_str(), pix.size(), fc.size());
            fails++;
            idx++;
            continue;
        }
        int32_t gD   = (int32_t)(uint32_t)fc[31];
        int32_t ga0  = (int32_t)(uint32_t)fc[29];
        int32_t ga1  = (int32_t)(uint32_t)fc[30];
        if (gD != expD) {
            printf("[ERROR] %s: image_list D=%lld fc[31]=%d\n",
                   name.c_str(), expD, gD);
            fails++;
        }

        reset_dut();
        bool done = run_stream(pix);
        int64_t gotD = (int64_t)(int32_t)d->dbg_D;
        int gotP = d->people;
        int64_t got0 = (int64_t)(int32_t)d->dbg_acc_fc0;
        int64_t got1 = (int64_t)(int32_t)d->dbg_acc_fc1;

        bool ok = done && (gotD == expD) && (gotP == expP) &&
                  (got0 == ga0) && (got1 == ga1);
        checks++;
        if (!ok) {
            fails++;
            printf("[ERROR] %s: done=%d D=%lld/%lld people=%d/%d fc0=%lld/%d fc1=%lld/%d\n",
                   name.c_str(), (int)done, (long long)gotD, expD,
                   gotP, expP, (long long)got0, ga0, (long long)got1, ga1);
        }

        cov.images++;
        if (ok) cov.pass++; else cov.fail++;
        if (gotP == 0) cov.person0++; else cov.person1++;
        if (gotD < 0) cov.dneg++; else if (gotD == 0) cov.dzero++; else cov.dpos++;
        if (llabs(gotD - 2688) <= 256) cov.near_thr++;
        bool is_corner = (name.rfind("corner", 0) == 0);
        if (is_corner) cov.ds_corner++;
        else if (ds == "dataset") cov.ds_img++;
        else if (ds == "uniform_random") cov.ds_rnd++;
        else cov.ds_other++;

        // SPI end-to-end: corners plus a deterministic sample, or all.
        bool do_spi = spi_all || is_corner || ((idx % 128) == 0);
        if (do_spi) {
            cov.spi_run++;
            bool sok = run_spi(pix, expD, expP);
            if (sok) cov.spi_pass++; else { cov.spi_fail++; fails++; }
            if (sok) cov.spi_crc_ok++;
            if (!sok)
                printf("[ERROR] %s: SPI end-to-end failed\n", name.c_str());
        }
        idx++;
    }

    printf("\n===== FUNCTIONAL COVERAGE =====\n");
    printf("images run        : %lld\n", cov.images);
    printf("image pass        : %lld\n", cov.pass);
    printf("image fail        : %lld\n", cov.fail);
    printf("pass rate         : %.2f%%\n",
           cov.images ? 100.0 * (double)cov.pass / (double)cov.images : 0.0);
    printf("person=0 / person=1: %lld / %lld\n", cov.person0, cov.person1);
    printf("D<0 / D==0 / D>0  : %lld / %lld / %lld\n", cov.dneg, cov.dzero, cov.dpos);
    printf("|D-2688|<=256     : %lld\n", cov.near_thr);
    printf("dataset corner/img/rnd/other: %lld / %lld / %lld / %lld\n",
           cov.ds_corner, cov.ds_img, cov.ds_rnd, cov.ds_other);
    printf("SPI run/pass/fail : %lld / %lld / %lld\n",
           cov.spi_run, cov.spi_pass, cov.spi_fail);
    printf("SPI CRC ok        : %lld\n", cov.spi_crc_ok);
    {
        int ph = (cov.person0 ? 1 : 0) + (cov.person1 ? 1 : 0);
        int dh = (cov.dneg ? 1 : 0) + (cov.dzero ? 1 : 0) + (cov.dpos ? 1 : 0);
        int sh = (cov.ds_corner ? 1 : 0) + (cov.ds_img ? 1 : 0) +
                 (cov.ds_rnd ? 1 : 0) + (cov.ds_other ? 1 : 0);
        int ih = (cov.spi_run ? 1 : 0);
        printf("Bins hit          : person[%d/2], Dsign[%d/3], dataset[%d/4], SPI[%d/1]\n",
               ph, dh, sh, ih);
    }

#if VM_COVERAGE
    if (ctx->coveragep()) ctx->coveragep()->write("coverage.dat");
#endif

    printf("[CHUNK] first=%lld last=%lld images=%lld pass=%lld fail=%lld spi_run=%lld spi_pass=%lld spi_fail=%lld fails=%lld\n",
           first, last, cov.images, cov.pass, cov.fail, cov.spi_run, cov.spi_pass, cov.spi_fail, fails);

    if (fails == 0)
        printf("[FINISH] PASS images=%lld checks=%lld\n", cov.images, checks);
    else
        printf("[FINISH] FAIL fails=%lld images=%lld checks=%lld\n",
               fails, cov.images, checks);

    delete d;
    delete ctx;
    return (fails == 0) ? 0 : 1;
}
