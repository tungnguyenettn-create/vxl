#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "esp_attr.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"

#include "cnn_proto.h"
#include "fpga_spi.h"

static spi_device_handle_t s_spi;
static bool s_boot_sync_done;

static inline int64_t now_us(void)
{
    return esp_timer_get_time();
}

const char *fpga_code_name(fpga_run_code_t c)
{
    switch (c) {
    case FPGA_RUN_OK:             return "RUN_OK";
    case FPGA_RUN_MISMATCH:       return "RUN_MISMATCH";
    case FPGA_RUN_FRAME_ERR:      return "RUN_FRAME_ERR";
    case FPGA_RUN_TIMEOUT:        return "RUN_TIMEOUT";
    case FPGA_RUN_BAD_PACKET:     return "RUN_BAD_PACKET";
    case FPGA_RUN_SPI:            return "RUN_SPI";
    case FPGA_RUN_RDY_STUCK_HIGH: return "RDY_STUCK_HIGH";
    default:                      return "UNKNOWN";
    }
}

int fpga_read_rdy_pin(void)
{
    return gpio_get_level(FPGA_PIN_RDY);
}

esp_err_t fpga_spi_init(void)
{
    s_boot_sync_done = false;
    gpio_reset_pin(FPGA_PIN_CS);
    gpio_set_level(FPGA_PIN_CS, 1);
    gpio_set_direction(FPGA_PIN_CS, GPIO_MODE_OUTPUT);

    gpio_reset_pin(FPGA_PIN_RDY);
    gpio_set_direction(FPGA_PIN_RDY, GPIO_MODE_INPUT);
    gpio_set_pull_mode(FPGA_PIN_RDY, GPIO_PULLDOWN_ONLY);

    spi_bus_config_t bus = {
        .mosi_io_num = FPGA_PIN_MOSI,
        .miso_io_num = FPGA_PIN_MISO,
        .sclk_io_num = FPGA_PIN_SCK,
        .quadwp_io_num = -1,
        .quadhd_io_num = -1,
        .max_transfer_sz = 8,
    };
    esp_err_t err = spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_DISABLED);
    if (err != ESP_OK) return err;

    spi_device_interface_config_t dev = {
        .clock_speed_hz = FPGA_SPI_HZ,
        .mode = 0,
        .spics_io_num = -1,
        .queue_size = 1,
    };
    err = spi_bus_add_device(SPI2_HOST, &dev, &s_spi);
    if (err != ESP_OK) return err;
    return spi_device_acquire_bus(s_spi, portMAX_DELAY);
}

static bool spi_xfer(spi_transaction_t *t)
{
    if (!s_spi) return false;
    gpio_set_level(FPGA_PIN_CS, 0);
    esp_rom_delay_us(FPGA_CS_GAP_US);
    esp_err_t err = spi_device_polling_transmit(s_spi, t);
    esp_rom_delay_us(FPGA_CS_GAP_US);
    gpio_set_level(FPGA_PIN_CS, 1);
    esp_rom_delay_us(FPGA_CS_GAP_US);
    return err == ESP_OK;
}

static bool spi_read_48(uint8_t rx[6])
{
    WORD_ALIGNED_ATTR uint8_t buf[8] = { 0 };
    spi_transaction_t t = {
        .length = 48,
        .rxlength = 48,
        .rx_buffer = buf,
    };
    bool ok = spi_xfer(&t);
    esp_rom_delay_us(FPGA_GUARD_US);
    if (ok) memcpy(rx, buf, 6);
    return ok;
}

static bool send_header(void)
{
    spi_transaction_t t = { .length = 8, .flags = SPI_TRANS_USE_TXDATA };
    t.tx_data[0] = CNN_HEADER;
    return spi_xfer(&t);
}

static bool send_frame(const uint8_t packed_img[2048])
{
    if (!send_header()) return false;
    for (unsigned i = 0; i < 4096u; i++) {
        spi_transaction_t t = { .length = 32, .flags = SPI_TRANS_USE_TXDATA };
        cnn_build_pixel_packet(i, cnn_pixel(packed_img, i), t.tx_data);
        if (!spi_xfer(&t)) return false;
    }
    return true;
}

static bool wait_rdy_high(int timeout_ms)
{
    int64_t end = now_us() + (int64_t)timeout_ms * 1000;
    while (now_us() < end) {
        if (gpio_get_level(FPGA_PIN_RDY)) return true;
        esp_rom_delay_us(50);
    }
    return gpio_get_level(FPGA_PIN_RDY) != 0;
}

fpga_run_code_t fpga_prepare_idle(bool boot_wait)
{
    if (!s_spi) return FPGA_RUN_SPI;
    if (boot_wait) {
        int64_t end = now_us() + (int64_t)FPGA_BOOT_WAIT_MS * 1000;
        while (now_us() < end) {
            if (gpio_get_level(FPGA_PIN_RDY)) break;
            esp_rom_delay_us(100);
        }
    }
    if (gpio_get_level(FPGA_PIN_RDY)) {
        uint8_t dummy[6];
        if (!spi_read_48(dummy)) return FPGA_RUN_SPI;
        if (gpio_get_level(FPGA_PIN_RDY)) return FPGA_RUN_RDY_STUCK_HIGH;
    }
    return FPGA_RUN_OK;
}

static fpga_frame_result_t run_attempt(const uint8_t packed_img[2048],
                                       bool check_expected,
                                       int32_t exp_d,
                                       bool exp_person)
{
    fpga_frame_result_t out;
    memset(&out, 0, sizeof out);

    bool boot_wait = !s_boot_sync_done;
    s_boot_sync_done = true;

    fpga_run_code_t idle = fpga_prepare_idle(boot_wait);
    if (idle != FPGA_RUN_OK) {
        out.code = idle;
        return out;
    }

    int64_t t0 = now_us();
    if (!send_frame(packed_img)) {
        out.code = FPGA_RUN_SPI;
        return out;
    }
    int64_t t_tx_end = now_us();
    out.tx_ms = (uint32_t)((t_tx_end - t0) / 1000);

    if (!wait_rdy_high(FPGA_RESULT_TIMEOUT_MS)) {
        out.wait_ms = (uint32_t)((now_us() - t_tx_end) / 1000);
        out.code = FPGA_RUN_TIMEOUT;
        return out;
    }

    if (!spi_read_48(out.raw_rx)) {
        out.wait_ms = (uint32_t)((now_us() - t_tx_end) / 1000);
        out.code = FPGA_RUN_SPI;
        return out;
    }
    out.wait_ms = (uint32_t)((now_us() - t_tx_end) / 1000);

    if (gpio_get_level(FPGA_PIN_RDY)) {
        out.code = FPGA_RUN_RDY_STUCK_HIGH;
        return out;
    }

    cnn_readback_t r = cnn_parse_readback(out.raw_rx);
    out.result = r.result;
    out.person = r.person;
    out.frame_err = r.frame_err;
    out.crc_ok = r.crc_ok;
    out.reserved_ok = r.reserved_ok;

    if (!r.crc_ok || !r.reserved_ok) {
        out.code = FPGA_RUN_BAD_PACKET;
        return out;
    }
    if (r.frame_err) {
        out.code = FPGA_RUN_FRAME_ERR;
        return out;
    }
    if (check_expected && (r.result != exp_d || r.person != exp_person)) {
        out.code = FPGA_RUN_MISMATCH;
        return out;
    }
    out.code = FPGA_RUN_OK;
    return out;
}

fpga_frame_result_t fpga_run_frame(const uint8_t packed_img[2048],
                                   bool check_expected,
                                   int32_t exp_d,
                                   bool exp_person)
{
    fpga_frame_result_t res;
    memset(&res, 0, sizeof res);
    for (int attempt = 1; attempt <= FPGA_MAX_FRAME_TRIES; attempt++) {
        fpga_frame_result_t cur = run_attempt(packed_img, check_expected, exp_d, exp_person);
        if (attempt == 1) res.first_code = cur.code;
        cur.first_code = res.first_code;
        cur.tries = attempt;
        res = cur;

        if (cur.code == FPGA_RUN_OK ||
            cur.code == FPGA_RUN_MISMATCH ||
            cur.code == FPGA_RUN_RDY_STUCK_HIGH) {
            break;
        }
        if (attempt < FPGA_MAX_FRAME_TRIES) {
            vTaskDelay(pdMS_TO_TICKS(FPGA_RETRY_GAP_MS));
        }
    }
    return res;
}
