/* Raw image upload over UART0 (see uart_img.h for the wire format). */
#include "uart_img.h"

#include <stdio.h>
#include <string.h>

#include "driver/uart.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "fpga_spi.h"
#include "frame_prep.h"

static const char *TAG = "uart_img";

#define UART_PORT       UART_NUM_0
#define UART_BAUD       115200
#define UART_LINE_MAX   96
#define MAX_BYTES       (512 * 512)        /* 256 KiB: 640x480 + margin */
#define MAX_W           1024
#define MAX_H           1024
#define RX_TIMEOUT_MS   30000

static uint8_t s_line[UART_LINE_MAX];
static uint32_t s_line_len;
/* The image buffer lives in PSRAM (up to 256 KiB), not in internal DRAM. */
static uint8_t *s_img;
static uint8_t s_packed[CNN_IMG_PIXELS / 2];
static bool s_synced;      /* next line may be a request */

static void write_str(const char *s)
{
    uart_write_bytes(UART_PORT, s, strlen(s));
}

void uart_img_banner(void)
{
    write_str("SPICAM READY\r\n");
}

static uint32_t crc32_le(const uint8_t *p, size_t n)
{
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) {
        c ^= p[i];
        for (int b = 0; b < 8; b++)
            c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return ~c;
}

static int read_exact(uint8_t *dst, size_t n)
{
    size_t got = 0;
    TickType_t start = xTaskGetTickCount();
    while (got < n) {
        int r = uart_read_bytes(UART_PORT, dst + got, n - got, pdMS_TO_TICKS(50));
        if (r > 0) {
            got += (size_t)r;
            start = xTaskGetTickCount();
        } else if ((xTaskGetTickCount() - start) > pdMS_TO_TICKS(RX_TIMEOUT_MS)) {
            return -1;
        }
    }
    return 0;
}

/* Execute "SPICAM RUN <n> <crc> <w> <h>". */
static void execute_run(char *args)
{
    unsigned long nbytes = 0, w = 0, h = 0, crc = 0;
    int used = 0;
    if (!s_img || sscanf(args, "%lu %lx %lu %lu%n", &nbytes, &crc, &w, &h, &used) != 4 ||
        nbytes == 0 || nbytes > MAX_BYTES || w == 0 || h == 0 ||
        w > MAX_W || h > MAX_H || w * h != nbytes) {
        write_str("SPICAM ERR usage\r\n");
        return;
    }

    if (read_exact(s_img, nbytes) != 0) {
        write_str("SPICAM ERR timeout\r\n");
        return;
    }
    if (crc32_le(s_img, nbytes) != (uint32_t)crc) {
        write_str("SPICAM ERR crc\r\n");
        return;
    }
    if (fp_prepare_gray(s_img, (int)w, (int)h, s_packed) != ESP_OK) {
        write_str("SPICAM ERR resize\r\n");
        return;
    }

    cnn_readback_t rb = {0};
    fpga_timing_t t = {0};
    fpga_status_t st = FPGA_SPI_ERROR;
    for (int a = 0; a < 3; a++) {
        st = fpga_run_frame(s_packed, &rb, &t);
        if (st == FPGA_OK || st == FPGA_NOT_IDLE) break;
    }

    char out[96];
    if (st == FPGA_OK) {
        snprintf(out, sizeof out, "SPICAM D %ld %d 0 0 %ld %ld\r\n",
                 (long)rb.result, rb.person ? 1 : 0,
                 (long)t.t_send_us, (long)t.t_wait_us);
    } else if (st == FPGA_BAD_CRC) {
        snprintf(out, sizeof out, "SPICAM D 0 0 1 0 -1 -1\r\n");
    } else if (st == FPGA_FRAME_ERR) {
        snprintf(out, sizeof out, "SPICAM D 0 0 0 1 -1 -1\r\n");
    } else {
        snprintf(out, sizeof out, "SPICAM ERR fpga %d\r\n", (int)st);
    }
    write_str(out);
}

bool uart_img_poll_once(void)
{
    uint8_t c;
    int r = uart_read_bytes(UART_PORT, &c, 1, 0);
    if (r <= 0) return false;

    if (c == '\n' || c == '\r') {
        if (s_line_len == 0) return false;
        s_line[s_line_len] = '\0';
        char *line = (char *)s_line;
        bool request = strncmp(line, "SPICAM ", 7) == 0;
        if (request && s_synced) {
            char *cmd = line + 7;
            if (strncmp(cmd, "RUN ", 4) == 0) {
                execute_run(cmd + 4);
            } else if (strncmp(cmd, "PING", 4) == 0) {
                write_str("SPICAM PONG\r\n");
            } else {
                write_str("SPICAM ERR cmd\r\n");
            }
            s_synced = false;      /* re-banner so the host can resync */
            uart_img_banner();
        }
        s_line_len = 0;
        return request;
    }

    if (s_line_len < UART_LINE_MAX - 1) s_line[s_line_len++] = c;
    else s_line_len = 0;           /* overflow: drop the line */
    return false;
}

/* Installed once from app_main before the first poll. */
void uart_img_init(void)
{
    esp_err_t err = uart_driver_install(UART_PORT, 4096, 0, 0, NULL, 0);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "uart_driver_install: %s", esp_err_to_name(err));
        return;
    }
    uart_config_t cfg = {
        .baud_rate = UART_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    uart_param_config(UART_PORT, &cfg);
    if (!s_img) s_img = heap_caps_malloc(MAX_BYTES, MALLOC_CAP_SPIRAM);
    if (!s_img) {
        ESP_LOGE(TAG, "no PSRAM for the upload buffer");
        return;
    }
    s_synced = true;
    uart_img_banner();
    ESP_LOGI(TAG, "UART0 image upload ready (%d baud)", UART_BAUD);
}
