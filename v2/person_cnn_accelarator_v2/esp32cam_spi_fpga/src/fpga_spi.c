/* SPI master for person_cnn_top v2 (single shared chip select).
 *
 * Design notes
 *   - SPI2_HOST (HSPI) through the GPIO matrix, because VSPI's native pins are
 *     taken by the camera.  Chip select is a plain GPIO (spics_io_num = -1).
 *   - Polling transactions, no DMA: the largest transfer is 48 bits.
 *   - 2.5 MHz (APB 80 MHz / 32).  The RTL oversamples SCK with the 50 MHz
 *     system clock so the hard limit is clk/4 = 12.5 MHz; 2.5 MHz keeps a 5x
 *     margin for the 3.3 V wires, the GPIO matrix and the level shifters.
 *   - Every CS-low interval carries exactly one transaction.  The collector
 *     decodes an 8-SCK interval as the header and requires 32 (pixel) or 48
 *     (readback) rising edges in every other interval.
 */
#include "fpga_spi.h"

#include <string.h>

#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "pins.h"

static const char *TAG = "fpga_spi";

/* ------------------------------------------------------------------ timing */
/* RTL: CS low >= 3 clk (60 ns @ 50 MHz) before the first SCK edge, >= 3 clk
 * after the last edge, CS high >= 3 clk before the next interval.  1 us gives
 * ~16x margin; the ESP32 GPIO matrix adds only ~25 ns of output delay. */
#define CS_GAP_US            1
/* T_GAP: the top ignores SPI for 100 clk (2 us) after the readback CS rises. */
#define READ_GUARD_US        6
/* spi_busy is not wired on the AI-Thinker header; the ready wait uses one
 * fixed, generous timeout (compute is 13.8 ms, full frame ~115 ms). */
#define RESULT_TIMEOUT_MS    400
#define STATUS_POLL_US       20

static spi_device_handle_t s_spi;
static int s_spi_hz = 2500000;

static inline int64_t now_us(void) { return esp_timer_get_time(); }

/* --------------------------------------------------------------- one xfer */
/* SPI mode 0, MSB first, one transaction inside one CS-low interval. */
static esp_err_t xfer(const void *tx, size_t tx_bits, void *rx, size_t rx_bits)
{
    spi_transaction_t t;
    memset(&t, 0, sizeof t);
    t.length = tx_bits;
    t.rxlength = rx_bits;
    t.tx_buffer = tx;
    t.rx_buffer = rx;

    gpio_set_level(PIN_CS, 0);
    esp_rom_delay_us(CS_GAP_US);
    esp_err_t err = spi_device_polling_transmit(s_spi, &t);
    esp_rom_delay_us(CS_GAP_US);
    gpio_set_level(PIN_CS, 1);
    esp_rom_delay_us(CS_GAP_US);
    return err;
}

static esp_err_t send_header(void)
{
    uint8_t b = CNN_HEADER;
    return xfer(&b, 8, NULL, 0);
}

/* Header + 4096 packets.  The packet must be byte-aligned in memory. */
static esp_err_t send_frame_raw(const uint8_t packed[CNN_IMG_PIXELS / 2])
{
    esp_err_t err = send_header();
    if (err != ESP_OK) return err;

    for (unsigned i = 0; i < CNN_IMG_PIXELS; i++) {
        uint8_t pkt[4];
        cnn_build_pixel_packet(i, cnn_pixel(packed, i), pkt);
        err = xfer(pkt, 32, NULL, 0);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "SPI error %s at packet %u", esp_err_to_name(err), i);
            return err;
        }
    }
    return ESP_OK;
}

/* Exactly 48 SCK, one-shot: the packet is consumed by a complete read. */
static esp_err_t read_result(uint8_t rx[6])
{
    uint8_t tx[6] = {0};
    uint8_t buf[8] = {0};
    esp_err_t err = xfer(tx, 48, buf, 48);
    esp_rom_delay_us(READ_GUARD_US);
    memcpy(rx, buf, 6);
    return err;
}

/* ------------------------------------------------------------------- init */
esp_err_t fpga_spi_init(void)
{
    /* Status inputs first, so a boot glitch cannot drive CS. */
    /* PIN_BUSY is deliberately not configured: GPIO16 is the PSRAM CS. */
    gpio_config_t in = {
        .pin_bit_mask = (1ULL << PIN_MISO) | (1ULL << PIN_READY),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    esp_err_t err = gpio_config(&in);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "gpio_config(status inputs): %s", esp_err_to_name(err));
        return err;
    }

    gpio_config_t cs = {
        .pin_bit_mask = (1ULL << PIN_CS),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,   /* CS idle high before SCK starts */
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    err = gpio_config(&cs);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "gpio_config(CS): %s", esp_err_to_name(err));
        return err;
    }
    gpio_set_level(PIN_CS, 1);

#if SPICAM_HAVE_FPGA_RST
    gpio_config_t rst = {
        .pin_bit_mask = (1ULL << PIN_RST),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    err = gpio_config(&rst);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "gpio_config(RST): %s", esp_err_to_name(err));
        return err;
    }
    gpio_set_level(PIN_RST, 1);
#endif

    spi_bus_config_t bus = {
        .mosi_io_num = PIN_MOSI,
        .miso_io_num = PIN_MISO,
        .sclk_io_num = PIN_SCK,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = 8,
    };
    err = spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_DISABLED);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "spi_bus_initialize: %s", esp_err_to_name(err));
        return err;
    }

    spi_device_interface_config_t dev = {
        .clock_speed_hz = s_spi_hz,
        .mode = 0,               /* CPOL = 0, CPHA = 0, MSB first */
        .spics_io_num = -1,      /* manual chip select on PIN_CS */
        .queue_size = 1,
    };
    err = spi_bus_add_device(SPI2_HOST, &dev, &s_spi);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "spi_bus_add_device: %s", esp_err_to_name(err));
        return err;
    }
    err = spi_device_acquire_bus(s_spi, portMAX_DELAY);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "spi_device_acquire_bus: %s", esp_err_to_name(err));
        return err;
    }

    ESP_LOGI(TAG, "SPI2 ready: %d Hz, SCK=%d MOSI=%d MISO=%d CS=%d",
             s_spi_hz, PIN_SCK, PIN_MOSI, PIN_MISO, PIN_CS);
    ESP_LOGI(TAG, "status: ready=%d (spi_busy not wired)", gpio_get_level(PIN_READY));
    return ESP_OK;
}

void fpga_set_spi_hz(int hz)
{
    if (hz > 0 && hz <= 12500000) s_spi_hz = hz;
}

int fpga_get_spi_hz(void)
{
    return s_spi_hz;
}

void fpga_hw_reset(void)
{
#if SPICAM_HAVE_FPGA_RST
    gpio_set_level(PIN_RST, 0);
    vTaskDelay(pdMS_TO_TICKS(5));
    gpio_set_level(PIN_RST, 1);
    vTaskDelay(pdMS_TO_TICKS(5));
    ESP_LOGI(TAG, "rst_n pulsed (GPIO%d)", PIN_RST);
#else
    ESP_LOGW(TAG, "no FPGA reset line: use the board reset key (SW11) if needed");
#endif
}

/* ------------------------------------------------------------- status pins */
/* spi_result_ready is the only status input (spi_busy is not wired). */
bool fpga_wait_result_ready(uint32_t timeout_ms)
{
    int64_t end = now_us() + (int64_t)timeout_ms * 1000;
    do {
        if (gpio_get_level(PIN_READY) != 0) return true;
        esp_rom_delay_us(STATUS_POLL_US);
    } while (now_us() < end);
    return gpio_get_level(PIN_READY) != 0;
}

bool fpga_prepare_idle(uint32_t timeout_ms)
{
    (void)timeout_ms;
    if (gpio_get_level(PIN_READY) != 0) {
        /* T_RES silently refuses headers: consume the stale packet first. */
        uint8_t rx[6];
        ESP_LOGW(TAG, "stale result pending, draining one packet");
        if (read_result(rx) != ESP_OK) return false;
        if (gpio_get_level(PIN_READY) != 0) {
            ESP_LOGE(TAG, "spi_result_ready still high after the drain read");
            return false;
        }
    }
    return true;
}

/* ------------------------------------------------------------------ frames */
fpga_status_t fpga_send_frame(const uint8_t packed[CNN_IMG_PIXELS / 2])
{
    return send_frame_raw(packed) == ESP_OK ? FPGA_OK : FPGA_SPI_ERROR;
}

fpga_status_t fpga_run_frame(const uint8_t packed[CNN_IMG_PIXELS / 2],
                             cnn_readback_t *rb, fpga_timing_t *timing)
{
    fpga_timing_t t = {0};
    int64_t t0 = now_us();

    if (!fpga_prepare_idle(RESULT_TIMEOUT_MS)) return FPGA_NOT_IDLE;

    int64_t t_send0 = now_us();
    if (send_frame_raw(packed) != ESP_OK) return FPGA_SPI_ERROR;
    t.t_send_us = now_us() - t_send0;

    int64_t t_last = now_us();
    if (!fpga_wait_result_ready(RESULT_TIMEOUT_MS)) {
        ESP_LOGE(TAG, "no spi_result_ready: the whole frame must be resent");
        return FPGA_TIMEOUT;
    }
    t.t_wait_us = now_us() - t_last;

    uint8_t rx[6];
    if (read_result(rx) != ESP_OK) return FPGA_SPI_ERROR;
    t.t_total_us = now_us() - t0;

    cnn_readback_t r = cnn_parse_readback(rx);
    if (timing) *timing = t;
    if (rb) *rb = r;

    if (!r.crc_ok || !r.reserved_ok) {
        ESP_LOGW(TAG, "readback CRC bad: %02X %02X %02X %02X %02X %02X",
                 rx[0], rx[1], rx[2], rx[3], rx[4], rx[5]);
        return FPGA_BAD_CRC;
    }
    if (r.frame_err) {
        ESP_LOGW(TAG, "frame_err=1: at least one packet was rejected");
        return FPGA_FRAME_ERR;
    }
    return FPGA_OK;
}

bool fpga_self_test(bool have_expected, int32_t expected_D, fpga_timing_t *timing)
{
    static const uint8_t zero[CNN_IMG_PIXELS / 2] = {0};
    cnn_readback_t rb;

    fpga_status_t st = fpga_run_frame(zero, &rb, timing);
    if (st != FPGA_OK) {
        ESP_LOGE(TAG, "self-test transport failed (status %d)", (int)st);
        return false;
    }
    ESP_LOGI(TAG, "all-zero image: D=%ld person=%d frame_err=%d",
             (long)rb.result, rb.person, rb.frame_err);
    if (have_expected && rb.result != expected_D) {
        ESP_LOGE(TAG, "expected D=%ld, got %ld", (long)expected_D, (long)rb.result);
        return false;
    }
    return true;
}
