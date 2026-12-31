/* Host simulation: runs main/main.c unchanged against stub ESP-IDF headers and a behavioural
 * model of the merged single-CS person_cnn_top SPI front end.
 *
 * Model: T_IDLE -> T_RX -> T_RUN (13.71 ms, busy=1) -> T_RES (result_ready=1) -> T_GAP (100 clk) -> T_IDLE
 *   - header 0xA5 (8 bit) accepted only in T_IDLE / T_RX, restarts the frame
 *   - 32-bit pixel packets accepted only in T_RX (rejected in T_IDLE, flagged as violation elsewhere)
 *   - 48-bit readback only in T_RES; a complete read (CS rise after 48 bits) consumes the packet
 *   - virtual clock: every SPI transaction costs 8 us call overhead + bits / 2.5 MHz,
 *     esp_rom_delay_us advances it too, so the CS setup / hold / gap / guard times are checked.
 *
 * usage: ./sim_fpga <mode>
 *   0 normal                          -> 1 header accepted, 1 readback
 *   1 one readback bit flipped        -> CRC fail, packet is gone, whole frame resent
 *   2 pixel packet 1000 corrupted     -> frame_err = 1, whole frame resent
 *   3 last packet (63,63) lost        -> no result, timeout, header restarts T_RX
 *   4 stale unread result at start    -> drained by a dummy read, then normal
 *   5 first header lost               -> all pixels rejected in T_IDLE, timeout, resend
 *   6 first readback all zeros        -> rejected although CRC-8 is valid, frame resent
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_rom_sys.h"
#include "cnn_proto.h"
#include "image.h"

#define PIN_CS 17
#define PIN_BUSY 21
#define PIN_READY 22

#define OVERHEAD_NS 8000          /* assumed spi_device_polling_transmit call overhead */
#define BIT_NS 400                /* 2.5 MHz */
#define MIN_CS_NS 100             /* >= 3-5 FPGA clk; real margin is 1 us */
#define GUARD_NS 2000             /* 100 clk at 50 MHz */
#define RUN_NS 13710000           /* 685,319 clk */

typedef enum { ST_IDLE, ST_RX, ST_RUN, ST_RES, ST_GAP } st_t;
static st_t st = ST_IDLE;
static int mode;
static int lvl[40];
static int64_t now_ns;
static int64_t run_end_ns, gap_end_ns, t_cs_fall = -1, t_cs_rise = -1, t_last_edge;
static int errors, headers_ok, headers_sent, reads_done, rejected;
static int txns_in_interval;
static bool read_complete;

static uint8_t img[IMG_PIXELS], written[IMG_PIXELS], tx_pkt[6];
static bool frame_err;
static unsigned next_expected;
static int32_t res_D;

#define VIOL(...) do { errors++; printf("MODEL VIOLATION @%.3f ms: ", now_ns / 1e6); printf(__VA_ARGS__); printf("\n"); } while (0)

int64_t esp_timer_get_time(void) { return now_ns / 1000; }
void esp_rom_delay_us(uint32_t us) { now_ns += (int64_t)us * 1000; }

static void build_tx(void)
{
    uint8_t p[6] = { (uint8_t)(res_D >> 24), (uint8_t)(res_D >> 16), (uint8_t)(res_D >> 8), (uint8_t)res_D,
                     (uint8_t)(((res_D > 2688) << 7) | (frame_err << 6)), 0 };
    p[5] = cnn_crc8(p, 5);
    memcpy(tx_pkt, p, 6);
}

static void tick(void)
{
    if (st == ST_RUN && now_ns >= run_end_ns) { st = ST_RES; build_tx(); }
    if (st == ST_GAP && now_ns >= gap_end_ns) st = ST_IDLE;
}

int gpio_reset_pin(int p) { (void)p; return 0; }
int gpio_set_direction(int p, gpio_mode_t m) { (void)p; (void)m; return 0; }
int gpio_set_pull_mode(int p, gpio_pull_mode_t m) { (void)p; (void)m; return 0; }

int gpio_get_level(int p)
{
    tick();
    if (p == PIN_BUSY) return st == ST_RUN;
    if (p == PIN_READY) return st == ST_RES;
    return lvl[p];
}

static void cs_fall(void)
{
    tick();
    if (t_cs_rise >= 0 && now_ns - t_cs_rise < MIN_CS_NS) VIOL("CS high gap %lld ns < %d ns", (long long)(now_ns - t_cs_rise), MIN_CS_NS);
    if (st == ST_GAP) VIOL("CS fell inside the 100-clk guard after a readback");
    t_cs_fall = now_ns;
    txns_in_interval = 0;
}

static void cs_rise(void)
{
    if (txns_in_interval != 1) VIOL("%d transactions in one CS interval", txns_in_interval);
    else if (now_ns - t_last_edge < MIN_CS_NS) VIOL("CS hold after last SCK edge %lld ns", (long long)(now_ns - t_last_edge));
    t_cs_rise = now_ns;
    if (read_complete) {                       /* read_done: packet consumed, 100-clk guard starts */
        read_complete = false;
        st = ST_GAP;
        gap_end_ns = now_ns + GUARD_NS;
        reads_done++;
    }
}

int gpio_set_level(int p, uint32_t l)
{
    if (p == PIN_CS) {
        if (l == 0 && lvl[PIN_CS] == 1) cs_fall();
        else if (l == 1 && lvl[PIN_CS] == 0) cs_rise();
    }
    lvl[p] = (int)l;
    return 0;
}

esp_err_t spi_bus_initialize(spi_host_device_t h, const spi_bus_config_t *c, int dma)
{ (void)h; (void)dma; if (c->max_transfer_sz < 6) VIOL("max_transfer_sz too small"); return 0; }
esp_err_t spi_bus_add_device(spi_host_device_t h, const spi_device_interface_config_t *c, spi_device_handle_t *d)
{
    (void)h;
    if (c->clock_speed_hz != 2500000 || c->mode != 0 || c->spics_io_num != -1) VIOL("device config");
    *d = (spi_device_handle_t)1;
    return 0;
}
esp_err_t spi_device_acquire_bus(spi_device_handle_t d, uint32_t w) { (void)d; (void)w; return 0; }

static void on_header(uint8_t b)
{
    int n = headers_sent++;
    if (mode == 5 && n == 0) return;                  /* lost on the wire */
    tick();
    if (b != CNN_HEADER) { VIOL("header byte 0x%02X", b); return; }
    if (st == ST_IDLE || st == ST_RX) {
        st = ST_RX; headers_ok++;
        frame_err = false; next_expected = 0;
        memset(written, 0, sizeof written);
    } else {
        VIOL("header refused: FPGA in state %d (not IDLE/RX)", st);
    }
}

static void on_pixel(uint8_t b[4])
{
    tick();
    unsigned x = b[1] & 63, y = b[2] & 63, idx = y * 64 + x;
    if (mode == 2 && idx == 1000 && headers_ok == 1) b[3] ^= 0x01;        /* bad CRC-4 */
    if (mode == 3 && idx == IMG_PIXELS - 1 && headers_ok == 1) return;    /* lost on the wire */

    if (st == ST_IDLE) { rejected++; return; }                            /* no header: rejected */
    if (st != ST_RX) { VIOL("pixel packet while FPGA in state %d", st); return; }

    uint32_t sr = ((uint32_t)b[0] << 24) | ((uint32_t)b[1] << 16) | ((uint32_t)b[2] << 8) | b[3];
    uint8_t c3[3] = { b[0], b[1], b[2] };
    bool valid = ((sr >> 30) & 3) == 1 && ((sr >> 24) & 3) == 2 && ((sr >> 22) & 3) == 3 &&
                 ((sr >> 14) & 3) == 0 && ((sr >> 4) & 0xF) == 0xA && (sr & 0xF) == cnn_crc4(c3, 3);
    if (!valid) { frame_err = true; return; }
    unsigned px = (sr >> 26) & 0xF;
    if (idx != next_expected && !frame_err) VIOL("raster order broken at %u without prior error", idx);
    next_expected = idx + 1;
    img[idx] = (uint8_t)px; written[idx] = 1;
    if (idx == IMG_PIXELS - 1) {                                          /* input_last -> T_RUN */
        bool all = true, same = true;
        for (unsigned i = 0; i < IMG_PIXELS; i++) { all &= written[i]; same &= img[i] == cnn_pixel(IMG_PACKED, i); }
        res_D = (all && same) ? EXPECTED_RESULT : 12345;
        st = ST_RUN; run_end_ns = now_ns + RUN_NS;
    }
}

static void on_read(spi_transaction_t *t)
{
    tick();
    if (st != ST_RES) { VIOL("readback while spi_result_ready = 0 (state %d)", st); memset(t->rx_buffer, 0, 6); return; }
    uint8_t out[6];
    memcpy(out, tx_pkt, 6);
    if (mode == 1 && reads_done == 0) out[2] ^= 0x10;
    if (mode == 6 && reads_done == 0) memset(out, 0, 6);
    memcpy(t->rx_buffer, out, 6);
    read_complete = true;
}

esp_err_t spi_device_polling_transmit(spi_device_handle_t d, spi_transaction_t *t)
{
    (void)d;
    if (lvl[PIN_CS] != 0) { VIOL("transaction with CS high"); return 0; }
    if (now_ns - t_cs_fall < MIN_CS_NS) VIOL("CS setup before first SCK %lld ns", (long long)(now_ns - t_cs_fall));
    now_ns += OVERHEAD_NS + (int64_t)t->length * BIT_NS;
    t_last_edge = now_ns;
    txns_in_interval++;

    if (t->length == 8) {
        if (!(t->flags & SPI_TRANS_USE_TXDATA)) VIOL("header needs inline tx data");
        on_header(t->tx_data[0]);
    } else if (t->length == 32) {
        uint8_t b[4]; memcpy(b, t->tx_data, 4);
        on_pixel(b);
    } else if (t->length == 48 && t->rxlength == 48) {
        on_read(t);
    } else {
        VIOL("unexpected transaction of %zu bits", t->length);
    }
    return 0;
}

void vTaskDelay(uint32_t ticks)
{
    (void)ticks;
    static const int exp[7][3] = {          /* headers accepted, readbacks, rejected pixels */
        {1, 1, 0}, {2, 2, 0}, {2, 2, 0}, {2, 1, 0}, {1, 2, 0}, {1, 1, IMG_PIXELS}, {2, 2, 0} };
    printf("\n[sim] mode %d: headers accepted=%d, readbacks=%d, rejected pixels=%d, violations=%d, virtual time %.1f ms\n",
           mode, headers_ok, reads_done, rejected, errors, now_ns / 1e6);
    bool ok = errors == 0 && headers_ok == exp[mode][0] && reads_done == exp[mode][1] && rejected == exp[mode][2];
    printf("[sim] %s (expected %d, %d, %d)\n", ok ? "SIM OK" : "SIM FAILED", exp[mode][0], exp[mode][1], exp[mode][2]);
    exit(ok ? 0 : 1);
}

void app_main(void);
int main(int argc, char **argv)
{
    mode = argc > 1 ? atoi(argv[1]) : 0;
    if (mode < 0 || mode > 6) { printf("mode 0..6\n"); return 2; }
    lvl[PIN_CS] = 1;
    if (mode == 4) { st = ST_RES; res_D = 777; frame_err = false; build_tx(); }   /* stale unread packet */
    app_main();
    return 0;
}
