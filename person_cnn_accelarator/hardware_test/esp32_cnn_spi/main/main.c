/* ESP32-WROOM-32 (DevKit) SPI master for person_cnn_top on the FPGA,
 * single shared chip select (merged-CS RTL).
 *
 *  - SPI3 (VSPI, native pins), mode 0, MSB first, 2.5 MHz, no DMA.
 *  - ONE chip select (GPIO, manual) for header, pixel packets and readback.
 *  - Frame:   CS low + 8 SCK  = 0xA5 header, then 4096 x (CS low + 32 SCK) pixel packets.
 *  - Result:  after spi_result_ready = 1, CS low + exactly 48 SCK. The read is ONE-SHOT:
 *             a complete read consumes the packet, so a CRC failure cannot be repaired by
 *             rereading, the whole frame is resent instead.
 *  - After the readback CS rise the FPGA ignores SPI for 100 clk (2 us): we wait 6 us.
 *
 * Wiring (ESP32-WROOM-32 DevKit; no strapping pins used, GPIO6-11 are flash):
 *   GPIO18 SCK  -> spi_sck       GPIO23 MOSI -> spi_mosi
 *   GPIO17 CS   -> spi_cs        GPIO19 MISO <- spi_miso
 *   GPIO21 <- spi_busy           GPIO22 <- spi_result_ready
 *   GPIO27 -> rst_n (FPGA pin 51), active low: driven low 5 ms at boot
 *   GND common, 3.3 V logic on both sides.
 */
#include <stdio.h>
#include <string.h>
#include <inttypes.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_rom_sys.h"
#include "esp_attr.h"
#include "esp_random.h"
#include "esp_system.h"
#include "nvs_flash.h"
#include "nvs.h"

#include "cnn_proto.h"
#include "images.h"

static const char *TAG = "cnn_spi";

/* ---- pins ---------------------------------------------------------------- */
#define SPI_HOST    SPI3_HOST   /* VSPI */
#define PIN_SCK     18
#define PIN_MOSI    23
#define PIN_MISO    19
#define PIN_CS      17          /* the single shared chip select (GPIO, manual) */
#define PIN_BUSY    21          /* spi_busy: high only while the CNN computes */
#define PIN_READY   22          /* spi_result_ready: packet waiting, cleared by a complete read */
#define PIN_RST     27          /* FPGA rst_n (pin 51), active low */

/* ---- protocol timing ----------------------------------------------------- */
#define SPI_HZ              2500000
#define CS_GAP_US           1      /* CS setup/hold/high gap, RTL needs >= 3 clk (60 ns) */
#define GUARD_US            5      /* extra wait after the readback CS rise (RTL: 100 clk = 2 us) */
#define BUSY_WAIT_MS        200    /* max wait for a running inference to finish */
#define RESULT_TIMEOUT_MS   50     /* counted from the last pixel packet; inference is 13.7 ms */
#define MAX_FRAME_TRIES     3
#define ITERATIONS          1000   /* frames sent in the random-image regression */
#define READBACK_GAP_MS     15     /* idle time between the readback and the next frame */

/* Minimal on-board test suite (no external instruments), see
 * hardware_test/HARDWARE_TEST_PLAN_CURRENT.md. Set to 0 for the plain
 * 1000-frame random regression. */
#define RUN_MIN_SUITE       1
#define SUITE_NORMAL_AFTER  5      /* clean frames required after each injected fault */

/* ---- fault injection (minimal suite) ------------------------------------ */
typedef enum { INJ_NONE = 0, INJ_DROP, INJ_CRC, INJ_PIXEL, INJ_RESTART } inj_t;
static inj_t    g_inj;
static unsigned g_inj_idx;
static int      g_reset_pkt = -1;   /* pulse rst_n when this packet index is sent */

static spi_device_handle_t spi;

static inline int64_t now_us(void) { return esp_timer_get_time(); }

static bool wait_level(int pin, int level, int timeout_ms)
{
    int64_t end = now_us() + (int64_t)timeout_ms * 1000;
    while (now_us() < end) {
        if (gpio_get_level(pin) == level) return true;
        esp_rom_delay_us(20);
    }
    return gpio_get_level(pin) == level;
}

static void spi_setup(void)
{
    gpio_reset_pin(PIN_CS);
    gpio_set_level(PIN_CS, 1);                       /* idle high before enabling the driver */
    gpio_set_direction(PIN_CS, GPIO_MODE_OUTPUT);
    gpio_reset_pin(PIN_BUSY);
    gpio_set_direction(PIN_BUSY, GPIO_MODE_INPUT);
    gpio_set_pull_mode(PIN_BUSY, GPIO_PULLDOWN_ONLY);
    gpio_reset_pin(PIN_READY);
    gpio_set_direction(PIN_READY, GPIO_MODE_INPUT);
    gpio_set_pull_mode(PIN_READY, GPIO_PULLDOWN_ONLY);
    gpio_reset_pin(PIN_RST);
    gpio_set_level(PIN_RST, 1);                      /* idle high before driving */
    gpio_set_direction(PIN_RST, GPIO_MODE_OUTPUT);

    spi_bus_config_t bus = {
        .mosi_io_num = PIN_MOSI,
        .miso_io_num = PIN_MISO,
        .sclk_io_num = PIN_SCK,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = 8,
    };
    ESP_ERROR_CHECK(spi_bus_initialize(SPI_HOST, &bus, SPI_DMA_DISABLED));

    spi_device_interface_config_t dev = {
        .clock_speed_hz = SPI_HZ,   /* 80 MHz APB / 32 = exactly 2.5 MHz */
        .mode = 0,                  /* CPOL = 0, CPHA = 0 */
        .spics_io_num = -1,         /* chip select is manual */
        .queue_size = 1,
    };
    ESP_ERROR_CHECK(spi_bus_add_device(SPI_HOST, &dev, &spi));
    ESP_ERROR_CHECK(spi_device_acquire_bus(spi, portMAX_DELAY));
}

/* Pulse FPGA rst_n (active low). Async reset: the RTL returns to T_IDLE as
 * soon as the pin rises, but the ESP32 idles 5 ms after release to be safe. */
static void fpga_reset(void)
{
    gpio_set_level(PIN_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(5));
    ESP_LOGI(TAG, "rst_n held low: spi_busy=%d spi_result_ready=%d",
             gpio_get_level(PIN_BUSY), gpio_get_level(PIN_READY));
    gpio_set_level(PIN_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(5));
}

/* One CS-low interval containing exactly one SPI transaction. */
static bool xfer(spi_transaction_t *t)
{
    gpio_set_level(PIN_CS, 0);
    esp_rom_delay_us(CS_GAP_US);            /* CS low >= 3 clk before the first SCK edge */
    esp_err_t err = spi_device_polling_transmit(spi, t);
    esp_rom_delay_us(CS_GAP_US);            /* CS low >= 3 clk after the last edge */
    gpio_set_level(PIN_CS, 1);
    esp_rom_delay_us(CS_GAP_US);            /* CS high >= 3 clk before the next interval */
    return err == ESP_OK;
}

static bool send_header(void)
{
    spi_transaction_t t = { .length = 8, .flags = SPI_TRANS_USE_TXDATA };
    t.tx_data[0] = CNN_HEADER;
    return xfer(&t);
}

static bool send_pixel(unsigned img, unsigned i)
{
    if (g_inj == INJ_RESTART && i == g_inj_idx) esp_restart();
    if (g_inj == INJ_DROP && i == g_inj_idx) return true;   /* pretend sent */

    uint8_t pix = cnn_pixel(IMG_PACKED[img], i);
    if (g_inj == INJ_PIXEL && i == g_inj_idx) pix ^= 0x5;

    spi_transaction_t t = { .length = 32, .flags = SPI_TRANS_USE_TXDATA };
    cnn_build_pixel_packet(i, pix, t.tx_data);
    if (g_inj == INJ_CRC && i == g_inj_idx) t.tx_data[3] ^= 0x04;  /* flip CRC-4 bit */
    return xfer(&t);
}

/* Exactly 48 SCK on the shared CS. Consumes the packet in the FPGA. */
static bool read_packet(uint8_t rx[6])
{
    WORD_ALIGNED_ATTR uint8_t buf[8] = { 0 };
    spi_transaction_t t = { .length = 48, .rxlength = 48, .rx_buffer = buf };
    bool ok = xfer(&t);
    esp_rom_delay_us(GUARD_US);             /* T_GAP: FPGA refuses all SPI for 100 clk after CS rise */
    if (ok) memcpy(rx, buf, 6);
    return ok;
}

/* Read fewer than 48 bits, then release CS (C12). */
static bool read_partial(uint8_t rx[6], unsigned bits)
{
    WORD_ALIGNED_ATTR uint8_t buf[8] = { 0 };
    spi_transaction_t t = { .length = bits, .rxlength = bits, .rx_buffer = buf };
    bool ok = xfer(&t);
    esp_rom_delay_us(GUARD_US);
    if (ok) memcpy(rx, buf, 6);
    return ok;
}

/* Bring the FPGA to T_IDLE: not computing and no unread result.
 * A stale unread packet (ESP32 rebooted, earlier run aborted) leaves the FPGA in T_RES,
 * where a new header would be refused silently, so drain it with a dummy read first. */
static bool prepare_idle(void)
{
    if (!wait_level(PIN_BUSY, 0, BUSY_WAIT_MS)) {
        ESP_LOGE(TAG, "spi_busy stuck at 1 for %d ms", BUSY_WAIT_MS);
        return false;
    }
    if (gpio_get_level(PIN_READY)) {
        uint8_t rx[6];
        ESP_LOGW(TAG, "stale spi_result_ready = 1, draining one packet");
        if (!read_packet(rx)) return false;
        ESP_LOGW(TAG, "drained %02X %02X %02X %02X %02X %02X", rx[0], rx[1], rx[2], rx[3], rx[4], rx[5]);
        if (gpio_get_level(PIN_READY)) {
            ESP_LOGE(TAG, "spi_result_ready still 1 after the read");
            return false;
        }
    }
    return true;
}

/* Wait for spi_result_ready. Do NOT use "busy == 0" as done: busy is low in T_RX and only
 * rises some clk after the last packet, so right after the last packet it still reads 0. */
static bool wait_result_ready(void)
{
    int64_t end = now_us() + (int64_t)RESULT_TIMEOUT_MS * 1000;
    int extend = 3;
    for (;;) {
        if (gpio_get_level(PIN_READY)) return true;
        if (now_us() >= end) {
            if (gpio_get_level(PIN_BUSY) && extend-- > 0) {   /* still computing: keep waiting */
                end += (int64_t)RESULT_TIMEOUT_MS * 1000;
                continue;
            }
            return false;
        }
        esp_rom_delay_us(20);
    }
}

typedef enum { RUN_OK, RUN_MISMATCH, RUN_FRAME_ERR, RUN_TIMEOUT, RUN_BAD_PACKET, RUN_SPI, RUN_NOT_IDLE } run_t;

/* Header + all 4096 pixel packets. Returns false only on an SPI error. */
static bool send_frame(unsigned img)
{
    if (!send_header()) return false;
    for (unsigned i = 0; i < IMG_PIXELS; i++) {      /* raster order, (0,0) first, (63,63) last */
        if (g_reset_pkt >= 0 && (int)i == g_reset_pkt) {
            g_reset_pkt = -1;
            ESP_LOGW(TAG, "inject: pulsing rst_n while receiving at packet %u", i);
            gpio_set_level(PIN_RST, 0);
            vTaskDelay(pdMS_TO_TICKS(2));
            gpio_set_level(PIN_RST, 1);
            vTaskDelay(pdMS_TO_TICKS(5));
        }
        if (!send_pixel(img, i)) {
            ESP_LOGE(TAG, "SPI transmit failed at pixel %u", i);
            return false;
        }
    }
    return true;
}

static run_t run_once(unsigned img)
{
    if (!prepare_idle()) return RUN_NOT_IDLE;

    int64_t t0 = now_us();
    if (!send_frame(img)) return RUN_SPI;
    int64_t t_last = now_us();
    ESP_LOGD(TAG, "header + 4096 packets sent: %.1f ms (ideal at 2.5 MHz: 52.4 ms)", (t_last - t0) / 1000.0);

    if (!wait_result_ready()) {
        ESP_LOGE(TAG, "no spi_result_ready within %d ms (busy=%d)", RESULT_TIMEOUT_MS, gpio_get_level(PIN_BUSY));
        return RUN_TIMEOUT;       /* frame lost: resend header + whole frame (header restarts T_RX) */
    }
    ESP_LOGD(TAG, "result_ready after %.1f ms (inference ~13.7 ms expected)", (now_us() - t_last) / 1000.0);

    uint8_t rx[6];
    if (!read_packet(rx)) return RUN_SPI;              /* one-shot: the packet is gone after this */
    cnn_readback_t r = cnn_parse_readback(rx);
    ESP_LOGD(TAG, "readback %02X %02X %02X %02X %02X %02X  crc_ok=%d", rx[0], rx[1], rx[2], rx[3], rx[4], rx[5], r.crc_ok);

    /* CRC-8 init is 0xFF, so an all-zero frame (second read of a consumed packet, MISO stuck low)
     * fails the CRC; a genuine D = 0 packet carries crc8 = 0x39 and is accepted. */
    if (!r.crc_ok || !r.reserved_ok) return RUN_BAD_PACKET;

    int32_t exp_d = IMG_EXPECTED_D[img];
    int exp_person = exp_d > PERSON_THRESH;
    ESP_LOGD(TAG, "result=%" PRId32 " person=%d frame_err=%d  (golden: %" PRId32 ", %d)",
             r.result, r.person, r.frame_err, exp_d, exp_person);
    if (r.frame_err) return RUN_FRAME_ERR;
    return (r.result == exp_d && r.person == exp_person) ? RUN_OK : RUN_MISMATCH;
}

/* ================= minimal on-board test suite ========================= */
static int  g_suite_pass, g_suite_fail;

static void report(const char *id, bool ok, const char *detail)
{
    if (ok) g_suite_pass++; else g_suite_fail++;
    ESP_LOGI(TAG, "[MINSUITE] %s %s%s%s", id, ok ? "PASS" : "FAIL",
             detail && detail[0] ? " : " : "", detail ? detail : "");
}

/* Run one frame with the normal retry policy; returns the number of tries. */
static int frame_retries(unsigned img, run_t *first, run_t *last)
{
    run_t res = RUN_SPI;
    int tries = 0;
    for (int a = 1; a <= MAX_FRAME_TRIES; a++) {
        res = run_once(img);
        tries = a;
        if (a == 1) *first = res;
        if (res == RUN_OK || res == RUN_MISMATCH || res == RUN_NOT_IDLE) break;
        ESP_LOGW(TAG, "resend after code %d (attempt %d)", res, a);
    }
    *last = res;
    return tries;
}

static int normal_frames(int n)
{
    int fails = 0;
    for (int i = 0; i < n; i++) {
        run_t f, l;
        frame_retries(0, &f, &l);
        if (l != RUN_OK) fails++;
        vTaskDelay(pdMS_TO_TICKS(READBACK_GAP_MS));
    }
    return fails;
}

static int img_index(const char *name)
{
    for (int i = 0; i < NUM_IMAGES; i++)
        if (strcmp(IMG_NAMES[i], name) == 0) return i;
    return -1;
}

/* One fault, then back-to-back clean frames. */
static void inject_case(const char *id, inj_t kind, unsigned idx, unsigned img,
                        run_t expect_first, bool expect_ok_after)
{
    /* The injection applies to the first attempt only; the retry is clean. */
    g_inj = kind;
    g_inj_idx = idx;
    run_t first = run_once(img);
    g_inj = INJ_NONE;

    run_t last = first;
    int tries = 1;
    while (last != RUN_OK && last != RUN_MISMATCH && last != RUN_NOT_IDLE &&
           tries < MAX_FRAME_TRIES) {
        last = run_once(img);
        tries++;
    }

    bool ok = (first == expect_first) &&
              (expect_ok_after ? (last == RUN_OK && tries <= MAX_FRAME_TRIES)
                               : (last == RUN_MISMATCH));
    int nf = normal_frames(SUITE_NORMAL_AFTER);
    char d[96];
    snprintf(d, sizeof d, "first=%d last=%d tries=%d clean_fails=%d", first, last, tries, nf);
    report(id, ok && nf == 0, d);
}

/* C6: one packet with a legal CRC but a different pixel value. D may not move
 * for every pixel, so try several positions; any MISMATCH proves the check. */
static void test_c6(void)
{
    static const unsigned cand[] = { 1000, 1500, 2000, 2500, 3000, 3500 };
    bool ok = false;
    for (unsigned k = 0; k < sizeof cand / sizeof cand[0] && !ok; k++) {
        g_inj = INJ_PIXEL;
        g_inj_idx = cand[k];
        run_t f, l;
        int tries = frame_retries(1 /* img0000 */, &f, &l);
        g_inj = INJ_NONE;
        if (f == RUN_MISMATCH) {
            ESP_LOGI(TAG, "[MINSUITE] C6 mismatch detected at pixel %u (tries=%d)",
                     cand[k], tries);
            ok = true;
        } else {
            ESP_LOGW(TAG, "[MINSUITE] C6 pixel %u did not move D (code %d), next",
                     cand[k], f);
        }
    }
    int nf = normal_frames(SUITE_NORMAL_AFTER);
    report("C6", ok && nf == 0, ok ? "valid CRC, D != golden" : "no MISMATCH seen");
}

/* C12: release CS after 24 clocks, then read the full 48-bit packet. */
static void test_c12(void)
{
    unsigned img = 1;   /* img0000 */
    bool ok = false;
    if (prepare_idle() && send_frame(img) && wait_result_ready()) {
        uint8_t part[6], full[6];
        bool p = read_partial(part, 24);
        bool still = gpio_get_level(PIN_READY) != 0;
        bool f = read_packet(full);
        cnn_readback_t r = cnn_parse_readback(full);
        int32_t exp = IMG_EXPECTED_D[img];
        ok = p && still && f && r.crc_ok && r.reserved_ok && !r.frame_err &&
             r.result == exp && r.person == (exp > PERSON_THRESH);
        ESP_LOGI(TAG, "[MINSUITE] C12 partial24: xfer=%d ready_left=%d full_crc=%d",
                 p, still, r.crc_ok);
    }
    int nf = normal_frames(SUITE_NORMAL_AFTER);
    report("C12", ok && nf == 0, ok ? "packet survived partial read" : "read failed");
}

/* D4: reset rst_n while receiving, computing, and with a pending result. */
static void test_d4(void)
{
    unsigned img = 1;
    run_t first, last;
    int tries;

    g_reset_pkt = 2000;
    tries = frame_retries(img, &first, &last);
    g_reset_pkt = -1;
    report("D4-recv", (first == RUN_TIMEOUT) && (last == RUN_OK) && (tries <= 2),
           "rst during RX");

    if (prepare_idle() && send_frame(img)) {
        gpio_set_level(PIN_RST, 0);
        vTaskDelay(pdMS_TO_TICKS(2));
        gpio_set_level(PIN_RST, 1);
        vTaskDelay(pdMS_TO_TICKS(5));
        bool timed_out = !wait_result_ready();
        tries = frame_retries(img, &first, &last);
        report("D4-run", timed_out && (last == RUN_OK),
               timed_out ? "no result after rst during run" : "result still arrived");
    } else {
        report("D4-run", false, "send failed");
    }

    if (prepare_idle() && send_frame(img) && wait_result_ready()) {
        gpio_set_level(PIN_RST, 0);
        vTaskDelay(pdMS_TO_TICKS(2));
        gpio_set_level(PIN_RST, 1);
        vTaskDelay(pdMS_TO_TICKS(5));
        uint8_t rx[6];
        bool rd = read_packet(rx);
        cnn_readback_t r = cnn_parse_readback(rx);
        tries = frame_retries(img, &first, &last);
        report("D4-res", rd && !r.crc_ok && (last == RUN_OK),
               rd ? "pending packet cleared by rst" : "read failed");
    } else {
        report("D4-res", false, "no pending result");
    }
}

/* D2: restart the ESP32 while sending. Progress is stored in NVS because it
 * must survive esp_restart(); the build seed resets it on every reflash. */
typedef struct { uint32_t seed, round, mask; } d2_state_t;
static d2_state_t g_d2;
static const unsigned d2_pkts[3] = { 100, 2048, 4095 };

static uint32_t str_hash(const char *s)
{
    uint32_t h = 2166136261u;
    while (*s) { h ^= (uint8_t)*s++; h *= 16777619u; }
    return h;
}

static void d2_state_load(uint32_t seed)
{
    nvs_handle_t h;
    g_d2.seed = seed; g_d2.round = 0; g_d2.mask = 0;
    if (nvs_open("cnn", NVS_READWRITE, &h) != ESP_OK) return;
    size_t len = sizeof g_d2;
    if (nvs_get_blob(h, "d2", &g_d2, &len) != ESP_OK || len != sizeof g_d2 ||
        g_d2.seed != seed) {
        g_d2.seed = seed; g_d2.round = 0; g_d2.mask = 0;
        nvs_set_blob(h, "d2", &g_d2, sizeof g_d2);
        nvs_commit(h);
    }
    nvs_close(h);
}

static void d2_state_save(void)
{
    nvs_handle_t h;
    if (nvs_open("cnn", NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_blob(h, "d2", &g_d2, sizeof g_d2);
    nvs_commit(h);
    nvs_close(h);
}

static void d2_step(void)
{
    unsigned img = 1;   /* img0000 */
    run_t f, l;
    frame_retries(img, &f, &l);
    if (l == RUN_OK) g_d2.mask |= (1u << g_d2.round);
    ESP_LOGI(TAG, "[MINSUITE] D2 round %lu boot recovery: code=%d",
             (unsigned long)g_d2.round, l);

    unsigned pkt = d2_pkts[g_d2.round];
    ESP_LOGW(TAG, "[MINSUITE] D2 injecting esp_restart at packet %u", pkt);
    g_d2.round++;
    d2_state_save();
    g_inj = INJ_RESTART;
    g_inj_idx = pkt;
    run_once(img);
    g_inj = INJ_NONE;
    ESP_LOGE(TAG, "[MINSUITE] D2 restart injection did not fire (round %lu)",
             (unsigned long)g_d2.round);
}

static void run_min_suite(void)
{
    ESP_LOGI(TAG, "[MINSUITE] start: %d images", NUM_IMAGES);
    g_suite_pass = g_suite_fail = 0;

    /* D2 recovery results collected across the three reboots. */
    report("D2", g_d2.mask == 0x7u, g_d2.mask == 0x7u ? "3 restarts recovered"
                                                     : "boot recovery result missing");
    for (unsigned i = 0; i < g_d2.round; i++)
        ESP_LOGI(TAG, "[MINSUITE] D2 round %u recovery %s", i,
                 (g_d2.mask >> i) & 1 ? "PASS" : "FAIL");

    /* Baseline. If the ESP32 rebooted in the middle of a frame (D2), one more
     * FPGA reset may be needed before the first clean frame. */
    run_t f, l;
    int t = frame_retries(1, &f, &l);
    if (l == RUN_NOT_IDLE) {
        ESP_LOGW(TAG, "[MINSUITE] BASE stuck after boot, pulsing rst_n again");
        fpga_reset();
        t = frame_retries(1, &f, &l);
    }
    report("BASE", l == RUN_OK && t == 1, "first frame after boot");

    inject_case("C2", INJ_DROP, 4095, 1, RUN_TIMEOUT, true);
    inject_case("C3", INJ_DROP, 0,    1, RUN_FRAME_ERR, true);
    inject_case("C5", INJ_CRC,  1000, 1, RUN_FRAME_ERR, true);
    test_c6();
    test_c12();
    test_d4();

    /* F1: every image once. */
    int f1_fail = 0;
    for (int i = 0; i < NUM_IMAGES; i++) {
        run_t a, b;
        int tr = frame_retries(i, &a, &b);
        if (b != RUN_OK) { f1_fail++; ESP_LOGE(TAG, "[MINSUITE] F1 %s code=%d", IMG_NAMES[i], b); }
        if (tr > 1) ESP_LOGW(TAG, "[MINSUITE] F1 %s retried %d", IMG_NAMES[i], tr);
        vTaskDelay(pdMS_TO_TICKS(READBACK_GAP_MS));
    }
    report("F1", f1_fail == 0, f1_fail == 0 ? "25/25 images" : "image mismatch");

    /* F3: both sides of the person threshold. */
    static const char *f3_names[3] = { "rnd0795", "img0353", "img0411" };
    int f3_fail = 0;
    for (int k = 0; k < 3; k++) {
        int idx = img_index(f3_names[k]);
        if (idx < 0) { f3_fail++; continue; }
        for (int r = 0; r < 10; r++) {
            run_t a, b;
            frame_retries(idx, &a, &b);
            if (b != RUN_OK) f3_fail++;
        }
    }
    report("F3", f3_fail == 0, "2656->0, 2880->1");

    /* F4: alternate person / non-person, 100 frames. */
    int pidx[64], nidx[64], np = 0, nn = 0;
    for (int i = 0; i < NUM_IMAGES && (np < 64 || nn < 64); i++) {
        if (IMG_EXPECTED_D[i] > PERSON_THRESH) { if (np < 64) pidx[np++] = i; }
        else                                   { if (nn < 64) nidx[nn++] = i; }
    }
    int f4_fail = 0;
    for (int k = 0; k < 100; k++) {
        unsigned img = (k & 1) ? (unsigned)nidx[(k / 2) % nn]
                               : (unsigned)pidx[(k / 2) % np];
        run_t a, b;
        frame_retries(img, &a, &b);
        if (b != RUN_OK) f4_fail++;
        vTaskDelay(pdMS_TO_TICKS(READBACK_GAP_MS));
    }
    report("F4", f4_fail == 0, "50 person + 50 non-person alternating");

    ESP_LOGI(TAG, "[MINSUITE] SUMMARY pass=%d fail=%d", g_suite_pass, g_suite_fail);
    if (g_suite_fail)
        ESP_LOGE(TAG, "[MINSUITE] RESULT FAIL");
    else
        ESP_LOGI(TAG, "[MINSUITE] RESULT PASS");
}

void app_main(void)
{
    ESP_LOGI(TAG, "ESP32 -> person_cnn_top, single-CS SPI %d Hz, %d images, %d sends",
             SPI_HZ, NUM_IMAGES, ITERATIONS);
#if RUN_MIN_SUITE
    vTaskDelay(pdMS_TO_TICKS(2000));   /* give the serial logger time to attach */
#endif
    spi_setup();

    ESP_LOGI(TAG, "pulsing FPGA rst_n on GPIO%d (low 5 ms)", PIN_RST);
    fpga_reset();
    ESP_LOGI(TAG, "after reset: spi_busy=%d spi_result_ready=%d",
             gpio_get_level(PIN_BUSY), gpio_get_level(PIN_READY));

#if RUN_MIN_SUITE
    esp_err_t nv = nvs_flash_init();
    if (nv == ESP_ERR_NVS_NO_FREE_PAGES || nv == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }
    d2_state_load(str_hash(__DATE__ " " __TIME__));
    if (g_d2.round < 3) {
        d2_step();                       /* reboots; the next boot continues */
    } else {
        run_min_suite();
    }
#else
    unsigned pass = 0, fail = 0;
    int64_t t_start = now_us();

    for (int iter = 0; iter < ITERATIONS; iter++) {
        if (iter == ITERATIONS / 2) {                /* reset recovery midway */
            ESP_LOGI(TAG, "iter %d: pulsing rst_n again", iter);
            fpga_reset();
        }
        unsigned img = esp_random() % NUM_IMAGES;
        run_t res = RUN_SPI;

        for (int attempt = 1; attempt <= MAX_FRAME_TRIES; attempt++) {
            res = run_once(img);
            /* Every failure except a valid-but-different result is cured by
             * resending the frame: timeout / frame_err / bad CRC. */
            if (res == RUN_OK || res == RUN_MISMATCH || res == RUN_NOT_IDLE) break;
            ESP_LOGW(TAG, "iter %d img %s attempt %d -> code %d, resending",
                     iter, IMG_NAMES[img], attempt, res);
        }

        if (res == RUN_OK) {
            pass++;
            ESP_LOGI(TAG, "iter %d/%d img %s ok", iter + 1, ITERATIONS, IMG_NAMES[img]);
        } else {
            fail++;
            ESP_LOGE(TAG, "iter %d/%d img %s FAIL code %d (golden D=%" PRId32 ")",
                     iter + 1, ITERATIONS, IMG_NAMES[img], res, IMG_EXPECTED_D[img]);
        }

        vTaskDelay(pdMS_TO_TICKS(READBACK_GAP_MS));
    }

    ESP_LOGI(TAG, "SUMMARY sends=%d pass=%u fail=%u time=%.1f s",
             ITERATIONS, pass, fail, (now_us() - t_start) / 1e6);
    if (fail)
        ESP_LOGE(TAG, "FAIL: %u of %d frames mismatched golden", fail, ITERATIONS);
    else
        ESP_LOGI(TAG, "PASS: all %d frames matched golden", ITERATIONS);
#endif

    while (1) vTaskDelay(pdMS_TO_TICKS(1000));
}
