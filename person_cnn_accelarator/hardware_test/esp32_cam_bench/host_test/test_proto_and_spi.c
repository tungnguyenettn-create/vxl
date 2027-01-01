/* Host test for src/fpga_spi.c (5-wire SPI using spi_result_ready).
 * Reuses stub headers from ../esp32_cnn_spi/host_test/stubs/. */
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <stdlib.h>

#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_timer.h"
#include "esp_rom_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "cnn_proto.h"
#include "fpga_spi.h"

/* ---------------- virtual clock & mock FPGA ---------------- */
static int64_t g_now_us = 0;
static int g_cs = 1;
static int g_rdy = 0;
static int64_t g_cs_last_edge_us = -1000;
static int64_t g_gap_until_us = -1;
static int g_timing_violations = 0;

/* Configurable scenario hooks */
typedef enum {
    ST_IDLE = 0,
    ST_RX,
    ST_RUN,
    ST_RES,
} fpga_st_t;

static fpga_st_t g_st = ST_IDLE;
static int64_t g_run_done_us = -1;
static int g_rx_count = 0;
static int g_dummy_reads = 0;
static int g_null_spi_calls = 0;
static uint8_t g_pkt_tx_log[4096][4];
static int g_hdr_seen = 0;

/* Fault controls per attempt */
static int g_attempt_idx = 0;
static int g_force_rdy_stuck_high = 0;
static int g_force_rdy_stuck_after_read = 0;
static int g_drop_timeout_attempts = 0;
static int g_force_frame_err_attempts = 0;
static int g_force_all_zero_attempts = 0;
static int32_t g_resp_d = 101376;
static bool g_resp_person = true;
static uint8_t g_resp_pkt[6];
static bool g_capture_packets = false;

static void build_readback(int32_t d, bool person, bool frame_err, uint8_t out[6])
{
    uint32_t u = (uint32_t)d;
    out[0] = (uint8_t)(u >> 24);
    out[1] = (uint8_t)(u >> 16);
    out[2] = (uint8_t)(u >> 8);
    out[3] = (uint8_t)(u & 0xFFu);
    out[4] = (uint8_t)((person ? 0x80u : 0x00u) | (frame_err ? 0x40u : 0x00u));
    out[5] = cnn_crc8(out, 5);
}

static void sim_advance_to(int64_t t)
{
    g_now_us = t;
    if (g_st == ST_RUN && g_run_done_us >= 0 && g_now_us >= g_run_done_us) {
        g_st = ST_RES;
        g_rdy = 1;
        g_run_done_us = -1;
    }
}

int64_t esp_timer_get_time(void) { return g_now_us; }
void esp_rom_delay_us(uint32_t us) { sim_advance_to(g_now_us + (int64_t)us); }
void vTaskDelay(uint32_t ticks) { sim_advance_to(g_now_us + (int64_t)ticks * 1000); }

int gpio_reset_pin(int pin) { (void)pin; return 0; }
int gpio_set_direction(int pin, gpio_mode_t m) { (void)pin; (void)m; return 0; }
int gpio_set_pull_mode(int pin, gpio_pull_mode_t m) { (void)pin; (void)m; return 0; }
int gpio_get_level(int pin)
{
    if (pin == FPGA_PIN_RDY) {
        if (g_force_rdy_stuck_high) return 1;
        return g_rdy;
    }
    return 0;
}

int gpio_set_level(int pin, uint32_t level)
{
    if (pin == FPGA_PIN_CS) {
        int nl = level ? 1 : 0;
        if (nl != g_cs) {
            if (nl == 0 && (g_now_us - g_cs_last_edge_us) < 1) {
                g_timing_violations++;
            }
            g_cs = nl;
            g_cs_last_edge_us = g_now_us;
        }
    }
    return 0;
}

esp_err_t spi_bus_initialize(spi_host_device_t h, const spi_bus_config_t *c, int dma) { (void)h; (void)c; (void)dma; return ESP_OK; }
esp_err_t spi_bus_add_device(spi_host_device_t h, const spi_device_interface_config_t *c, spi_device_handle_t *d) {
    (void)h; (void)c; static int dummy; *d = (spi_device_handle_t)&dummy; return ESP_OK;
}
esp_err_t spi_device_acquire_bus(spi_device_handle_t d, uint32_t wait) { (void)d; (void)wait; return ESP_OK; }

esp_err_t spi_device_polling_transmit(spi_device_handle_t d, spi_transaction_t *t)
{
    if (d == NULL) { g_null_spi_calls++; return ESP_FAIL; }
    if (g_cs != 0) g_timing_violations++;
    if (g_now_us < g_gap_until_us) g_timing_violations++;
    if ((g_now_us - g_cs_last_edge_us) < 1) g_timing_violations++;

    sim_advance_to(g_now_us + (int64_t)((t->length * 2 + 4) / 5)); /* ~2.5 MHz */

    if (t->length == 8 && (t->flags & SPI_TRANS_USE_TXDATA)) {
        if (t->tx_data[0] == CNN_HEADER && (g_st == ST_IDLE || g_st == ST_RX)) {
            g_st = ST_RX;
            g_rx_count = 0;
            g_hdr_seen = 1;
            g_attempt_idx++;
        }
    } else if (t->length == 32 && (t->flags & SPI_TRANS_USE_TXDATA)) {
        if (g_st == ST_RX) {
            if (g_capture_packets && g_rx_count < 4096) {
                memcpy(g_pkt_tx_log[g_rx_count], t->tx_data, 4);
            }
            g_rx_count++;
            if (g_rx_count == 4096) {
                if (g_attempt_idx <= g_drop_timeout_attempts) {
                    /* Simulate dropped last packet / no compute start */
                    g_st = ST_RX;
                } else {
                    bool ferr = (g_attempt_idx <= g_force_frame_err_attempts);
                    build_readback(g_resp_d, g_resp_person, ferr, g_resp_pkt);
                    if (g_attempt_idx <= g_force_all_zero_attempts) {
                        memset(g_resp_pkt, 0, 6);
                    }
                    g_st = ST_RUN;
                    g_run_done_us = g_now_us + 13800; /* 13.8 ms */
                }
            }
        }
    } else if (t->length == 48 && t->rx_buffer != NULL) {
        if (g_st == ST_RES) {
            memcpy(t->rx_buffer, g_resp_pkt, 6);
            if (!g_force_rdy_stuck_after_read) {
                g_rdy = 0;
            }
            g_st = ST_IDLE;
            g_gap_until_us = g_now_us + 2;
        } else {
            memset(t->rx_buffer, 0, 6);
            g_dummy_reads++;
        }
    }
    return ESP_OK;
}

static void reset_sim(void)
{
    g_now_us = 1000;
    g_cs = 1;
    g_rdy = 0;
    g_cs_last_edge_us = -1000;
    g_gap_until_us = -1;
    g_timing_violations = 0;
    g_st = ST_IDLE;
    g_run_done_us = -1;
    g_rx_count = 0;
    g_dummy_reads = 0;
    g_hdr_seen = 0;
    g_attempt_idx = 0;
    g_force_rdy_stuck_high = 0;
    g_force_rdy_stuck_after_read = 0;
    g_drop_timeout_attempts = 0;
    g_force_frame_err_attempts = 0;
    g_force_all_zero_attempts = 0;
    g_resp_d = 101376;
    g_resp_person = true;
    memset(g_resp_pkt, 0, sizeof g_resp_pkt);
    g_capture_packets = false;
    fpga_spi_init();
}

static int g_fails = 0;
#define CHECK(cond, msg) do { if (!(cond)) { g_fails++; printf("FAIL: %s\n", msg); } } while (0)

int main(void)
{
    static uint8_t img[2048];
    for (int i = 0; i < 2048; i++) img[i] = (uint8_t)((i * 37) & 0xFF);

    /* 0. Calling before fpga_spi_init() must return FPGA_RUN_SPI without dereferencing NULL */
    g_rdy = 1;
    g_null_spi_calls = 0;
    CHECK(fpga_prepare_idle(false) == FPGA_RUN_SPI && g_null_spi_calls == 0, "null spi handle returns RUN_SPI");
    g_rdy = 0;

    /* 1. Normal frame ok + 8. CRC/4096 raster order */
    reset_sim();
    g_capture_packets = true;
    fpga_frame_result_t r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.code == FPGA_RUN_OK, "normal frame ok");
    CHECK(r.tries == 1, "normal frame tries==1");
    CHECK(r.crc_ok && r.reserved_ok && !r.frame_err, "normal frame flags");
    CHECK(r.result == 101376 && r.person == true, "normal frame values");
    CHECK(r.tx_ms > 0 && r.wait_ms >= 13, "normal frame timings");
    CHECK(g_hdr_seen == 1, "header 0xA5 seen");
    CHECK(g_timing_violations == 0, "no CS/T_GAP timing violations");
    int pkt_bad = 0;
    for (unsigned i = 0; i < 4096; i++) {
        uint8_t exp[4];
        cnn_build_pixel_packet(i, cnn_pixel(img, i), exp);
        if (memcmp(exp, g_pkt_tx_log[i], 4) != 0) pkt_bad++;
    }
    CHECK(pkt_bad == 0, "all 4096 packets match cnn_build_pixel_packet raster order");

    /* 2. D=0 valid packet with crc8=0x39 accepted */
    reset_sim();
    g_resp_d = 0;
    g_resp_person = false;
    r = fpga_run_frame(img, true, 0, false);
    CHECK(r.code == FPGA_RUN_OK && r.raw_rx[5] == 0x39, "D=0 crc8 0x39 accepted");

    /* 3. Stale PIN_RDY==1 at boot drained cleanly */
    reset_sim();
    g_st = ST_RES;
    g_rdy = 1;
    build_readback(-555, false, false, g_resp_pkt);
    g_resp_d = 28288;
    g_resp_person = true;
    r = fpga_run_frame(img, true, 28288, true);
    CHECK(r.code == FPGA_RUN_OK && r.tries == 1 && r.result == 28288, "boot drain stale T_RES");

    /* 4. Delayed PIN_RDY rising during 25 ms boot wait window */
    reset_sim();
    g_st = ST_RUN;
    g_rdy = 0;
    g_run_done_us = g_now_us + 12000;
    build_readback(-111, false, false, g_resp_pkt);
    g_resp_d = 60864;
    g_resp_person = true;
    r = fpga_run_frame(img, true, 60864, true);
    CHECK(r.code == FPGA_RUN_OK && r.tries == 1 && r.result == 60864, "boot wait catches mid-compute result");

    /* 5a. RDY stuck high before send (no retry) */
    reset_sim();
    g_force_rdy_stuck_high = 1;
    r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.code == FPGA_RUN_RDY_STUCK_HIGH && r.tries == 1, "rdy stuck high before send no retry");

    /* 5b. RDY stuck high after readback (no retry) */
    reset_sim();
    g_force_rdy_stuck_after_read = 1;
    r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.code == FPGA_RUN_RDY_STUCK_HIGH && r.tries == 1, "rdy stuck high after read no retry");

    /* 6a. Timeout retry succeeds */
    reset_sim();
    g_drop_timeout_attempts = 1;
    r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.first_code == FPGA_RUN_TIMEOUT && r.code == FPGA_RUN_OK && r.tries == 2, "timeout retry ok");

    /* 6b. frame_err retry succeeds */
    reset_sim();
    g_force_frame_err_attempts = 1;
    r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.first_code == FPGA_RUN_FRAME_ERR && r.code == FPGA_RUN_OK && r.tries == 2, "frame_err retry ok");

    /* 6c. All-zero readback retry succeeds */
    reset_sim();
    g_force_all_zero_attempts = 1;
    r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.first_code == FPGA_RUN_BAD_PACKET && r.code == FPGA_RUN_OK && r.tries == 2, "bad packet retry ok");

    /* 6d. 3 consecutive timeouts fail with tries==3 */
    reset_sim();
    g_drop_timeout_attempts = 5;
    r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.code == FPGA_RUN_TIMEOUT && r.tries == 3, "3 timeouts stop at MAX_FRAME_TRIES");

    /* 7. Mismatch does NOT retry */
    reset_sim();
    g_resp_d = 12345;
    g_resp_person = false;
    r = fpga_run_frame(img, true, 101376, true);
    CHECK(r.code == FPGA_RUN_MISMATCH && r.tries == 1, "mismatch does not retry");

    if (g_fails) {
        printf("TEST_PROTO_AND_SPI FAIL (%d)\n", g_fails);
        return 1;
    }
    printf("TEST_PROTO_AND_SPI PASS\n");
    return 0;
}
