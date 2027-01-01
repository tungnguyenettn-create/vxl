/* app_main: ESP32-CAM -> person_cnn_top (v2, EP4CE6E22C8) over one shared SPI CS.
 *
 * Front-end loop:
 *   OV2640 (GRAYSCALE, 320x240 or 640x480, frame buffers in PSRAM)
 *   -> Pillow-identical bilinear resize to 64x64 -> >> 4 (4-bit grey)
 *   -> 0xA5 header + 4096 x 32-bit pixel packets (CRC-4) -> FPGA
 *   -> wait spi_result_ready -> 48-bit readback (CRC-8) -> PERSON / NO PERSON
 *
 * Modes and parameters are Kconfig options (src/Kconfig.projbuild,
 * "PersonCnn front end"), so the binary can be reconfigured with
 *   pio run -t menuconfig
 * without touching the sources.  See README.md.
 */
#include <stdio.h>
#include <string.h>

#include "esp_err.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "cnn_proto.h"
#include "fpga_spi.h"
#include "frame_prep.h"
#include "pins.h"
#include "telemetry.h"
#include "uart_img.h"

#include "sdkconfig.h"

static const char *TAG = "spicam";

#define MAX_TRIES 3   /* a timeout / rejected packet / bad CRC is cured by resending */

typedef struct {
    uint32_t frames;       /* loop iterations started */
    uint32_t capture_fail; /* camera produced no frame */
    uint32_t runs;         /* successful FPGA frames (readback trustworthy) */
    uint32_t pass;         /* same as runs, kept for the summary line */
    uint32_t retries;
    uint32_t fail_timeout;
    uint32_t fail_frame_err;
    uint32_t fail_crc;
    uint32_t fail_not_idle;
    uint32_t fail_spi;
    int32_t  d_min, d_max;
    int64_t  d_sum;
    int64_t  send_min_us, send_max_us, send_sum_us;
    int64_t  total_min_us, total_max_us, total_sum_us;
    uint32_t persons;
} bench_t;

static void bench_add(bench_t *b, const cnn_readback_t *rb, const fpga_timing_t *t)
{
    b->runs++;
    if (b->runs == 1) {
        b->d_min = b->d_max = rb->result;
        b->send_min_us = b->send_max_us = t->t_send_us;
        b->total_min_us = b->total_max_us = t->t_total_us;
    }
    if (rb->result < b->d_min) b->d_min = rb->result;
    if (rb->result > b->d_max) b->d_max = rb->result;
    b->d_sum += rb->result;
    if (t->t_send_us < b->send_min_us)  b->send_min_us = t->t_send_us;
    if (t->t_send_us > b->send_max_us)  b->send_max_us = t->t_send_us;
    if (t->t_total_us < b->total_min_us) b->total_min_us = t->t_total_us;
    if (t->t_total_us > b->total_max_us) b->total_max_us = t->t_total_us;
    b->send_sum_us += t->t_send_us;
    b->total_sum_us += t->t_total_us;
    if (rb->person) b->persons++;
}

static void bench_fail(bench_t *b, fpga_status_t st)
{
    switch (st) {
    case FPGA_TIMEOUT:   b->fail_timeout++;   break;
    case FPGA_FRAME_ERR: b->fail_frame_err++; break;
    case FPGA_BAD_CRC:   b->fail_crc++;       break;
    case FPGA_NOT_IDLE:  b->fail_not_idle++;  break;
    case FPGA_SPI_ERROR: b->fail_spi++;       break;
    default: break;
    }
}

/* Up to MAX_TRIES sends.  The header restarts T_RX, so resending the whole
 * frame recovers from a lost header, a lost last packet, a rejected packet
 * and a corrupted readback (the read is one-shot: the packet is consumed). */
static fpga_status_t run_with_retry(const uint8_t packed[CNN_IMG_PIXELS / 2],
                                    cnn_readback_t *rb, fpga_timing_t *timing,
                                    unsigned *tries)
{
    fpga_status_t st = FPGA_SPI_ERROR;
    for (unsigned a = 1; a <= MAX_TRIES; a++) {
        if (tries) *tries = a;
        st = fpga_run_frame(packed, rb, timing);
        if (st == FPGA_OK || st == FPGA_NOT_IDLE) break;
        ESP_LOGW(TAG, "attempt %u -> status %d, resending", a, (int)st);
    }
    return st;
}

static void bench_report(const bench_t *b)
{
    int64_t n = b->runs ? (int64_t)b->runs : 1;
    ESP_LOGI(TAG, "[SUMMARY] frames=%lu capture_fail=%lu ok=%lu fail=%lu retries=%lu person=%lu",
             (unsigned long)b->frames, (unsigned long)b->capture_fail,
             (unsigned long)b->runs,
             (unsigned long)(b->runs < b->frames ? b->frames - b->runs - b->capture_fail : 0),
             (unsigned long)b->retries, (unsigned long)b->persons);
    ESP_LOGI(TAG, "[SUMMARY] fail: timeout=%lu frame_err=%lu crc=%lu not_idle=%lu spi=%lu",
             (unsigned long)b->fail_timeout, (unsigned long)b->fail_frame_err,
             (unsigned long)b->fail_crc, (unsigned long)b->fail_not_idle,
             (unsigned long)b->fail_spi);
    if (!b->runs) return;
    ESP_LOGI(TAG, "[SUMMARY] D min=%ld avg=%ld max=%ld (T=%d)",
             (long)b->d_min, (long)(b->d_sum / n), (long)b->d_max, CNN_PERSON_THR);
    ESP_LOGI(TAG, "[SUMMARY] send_us min=%lld avg=%lld max=%lld",
             (long long)b->send_min_us, (long long)(b->send_sum_us / n),
             (long long)b->send_max_us);
    ESP_LOGI(TAG, "[SUMMARY] total_us min=%lld avg=%lld max=%lld (%.1f fps)",
             (long long)b->total_min_us, (long long)(b->total_sum_us / n),
             (long long)b->total_max_us,
             1e6 / ((double)b->total_sum_us / (double)n));
}

#if defined(CONFIG_SPICAM_MODE_BENCH)
static void bench_loop(int frames)
{
    static uint8_t packed[CNN_IMG_PIXELS / 2];
    bench_t b;
    fp_stats_t cam;
    memset(&b, 0, sizeof b);
    memset(&cam, 0, sizeof cam);

    int64_t t0 = esp_timer_get_time();
    for (int i = 0; i < frames; i++) {
        b.frames++;
        if (fp_capture_packed(packed, &cam) != ESP_OK) {
            b.capture_fail++;
            ESP_LOGW(TAG, "capture failed at frame %d", i);
            continue;
        }
        cnn_readback_t rb;
        fpga_timing_t t;
        unsigned tries = 0;
        fpga_status_t st = run_with_retry(packed, &rb, &t, &tries);
        if (st != FPGA_OK) {
            bench_fail(&b, st);
            ESP_LOGE(TAG, "frame %d failed, status %d", i, (int)st);
            continue;
        }
        b.retries += tries - 1;
        b.pass++;
        bench_add(&b, &rb, &t);
        telemetry_report_frame(rb.result, rb.person, b.runs,
                               b.fail_timeout + b.fail_frame_err + b.fail_crc +
                               b.fail_not_idle + b.fail_spi,
                               b.retries, b.persons);
        ESP_LOGI(TAG, "frame %d/%d D=%ld %s%s", i + 1, frames, (long)rb.result,
                 rb.person ? "PERSON" : "no person",
                 tries > 1 ? " (retried)" : "");
    }
    int64_t dt = esp_timer_get_time() - t0;

    ESP_LOGI(TAG, "camera %ux%u captured=%lu, last capture %lld us, last resize %lld us",
             cam.width, cam.height, (unsigned long)cam.frames,
             (long long)cam.last_capture_us, (long long)cam.last_resize_us);
    bench_report(&b);
    ESP_LOGI(TAG, "wall time %.2f s (%.1f fps incl. capture + retries)",
             dt / 1e6, frames ? frames * 1e6 / (double)dt : 0.0);
}

#endif

static void app_run(void)
{
    fpga_set_spi_hz(CONFIG_SPICAM_SPI_HZ);

    ESP_LOGI(TAG, "person_cnn_top v2 front end, ESP32-CAM, SPI %d Hz",
             fpga_get_spi_hz());
    ESP_LOGI(TAG, "pins: SCK=%d MOSI=%d MISO=%d CS=%d ready=%d (spi_busy not wired)",
             PIN_SCK, PIN_MOSI, PIN_MISO, PIN_CS, PIN_READY);

    esp_err_t err;

    /* Telemetry first: the WiFi AP + web page must come up even when the FPGA,
     * camera or SPI init later fails, so the failure is still readable. */
#if defined(CONFIG_SPICAM_MODE_BENCH)
    telemetry_set_mode("bench", CONFIG_SPICAM_SPI_HZ);
#elif defined(CONFIG_SPICAM_MODE_SELFTEST)
    telemetry_set_mode("selftest", CONFIG_SPICAM_SPI_HZ);
#else
    telemetry_set_mode("uart", CONFIG_SPICAM_SPI_HZ);
#endif
#if defined(CONFIG_SPICAM_WIFI)
#if defined(CONFIG_SPICAM_WIFI_MODE_STA)
    err = telemetry_start_sta();
#else
    err = telemetry_start();
#endif
    if (err != ESP_OK) ESP_LOGW(TAG, "telemetry disabled: %s", esp_err_to_name(err));
#endif

    err = fpga_spi_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "FPGA SPI init failed: %s", esp_err_to_name(err));
        return;
    }

#if defined(CONFIG_SPICAM_MODE_UART)
    uart_img_init();
    for (;;) {
        if (!uart_img_poll_once()) vTaskDelay(pdMS_TO_TICKS(2));
    }
    return;
#endif

#if defined(CONFIG_SPICAM_MODE_SELFTEST)
    {
        fpga_timing_t t = {0};
        bool have = CONFIG_SPICAM_GOLDEN_D != 0;
        bool ok = fpga_self_test(have, CONFIG_SPICAM_GOLDEN_D, &t);
        ESP_LOGI(TAG, "selftest %s (send %lld us, wait %lld us)",
                 ok ? "PASS" : "FAIL", (long long)t.t_send_us,
                 (long long)t.t_wait_us);
    }
    return;
#endif

    fp_camera_tuning(CONFIG_SPICAM_XCLK_HZ);
#if defined(CONFIG_SPICAM_SIZE_VGA)
    err = fp_camera_init(FRAMESIZE_LARGE);
#else
    err = fp_camera_init(FRAMESIZE_SMALL);
#endif
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "camera init failed: %s", esp_err_to_name(err));
        return;
    }
#if defined(CONFIG_SPICAM_MODE_BENCH)
    bench_loop(CONFIG_SPICAM_BENCH_FRAMES);
#endif
}

void app_main(void)
{
    telemetry_log_init();
    ESP_LOGI(TAG, "boot: %s", cnn_proto_version());
    app_run();          /* in UART mode this is the request loop, it never returns */
    ESP_LOGI(TAG, "done, idling");
    for (;;) vTaskDelay(pdMS_TO_TICKS(1000));
}
