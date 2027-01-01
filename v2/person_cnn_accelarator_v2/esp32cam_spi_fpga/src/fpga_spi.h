/* SPI master driver for person_cnn_top (v2) on EP4CE6E22C8.
 *
 * One shared chip select (GPIO, manual) carries three kinds of transaction,
 * each inside its own CS-low interval:
 *   - 8-bit header   0xA5      (starts / restarts a frame)
 *   - 32-bit pixel packets     (4096 of them, raster order)
 *   - 48-bit readback          (one per frame, consumes the result)
 *
 * Hardware timings from the RTL (spi_collector_oversample.v,
 * spi_result_sender.v, person_cnn_top.v):
 *   CS low >= 3 clk before the first SCK edge, >= 3 clk after the last one,
 *   CS high >= 3 clk between intervals            (60 ns each at 50 MHz)
 *   SCK <= clk/4 = 12.5 MHz;  2.5 MHz is used here
 *   after the readback CS rises the top ignores SPI for 100 clk (2 us)
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "cnn_proto.h"

typedef enum {
    FPGA_OK = 0,        /* a trustworthy readback was received */
    FPGA_TIMEOUT,       /* no spi_result_ready: header or last packet lost */
    FPGA_FRAME_ERR,     /* the collector rejected a packet during this frame */
    FPGA_BAD_CRC,       /* readback CRC-8 or reserved bits wrong */
    FPGA_SPI_ERROR,     /* esp_err_t failure of the SPI driver */
    FPGA_NOT_IDLE,      /* stale result packet could not be drained */
} fpga_status_t;

typedef struct {
    int64_t t_send_us;   /* header + 4096 packets */
    int64_t t_wait_us;   /* last packet -> result_ready */
    int64_t t_total_us;  /* whole frame: prepare + send + wait + readback */
} fpga_timing_t;

/* Configure the SPI bus/device (SPI2_HOST = HSPI, mode 0, 2.5 MHz, no DMA)
 * and the status GPIOs.  Call once from app_main. */
esp_err_t fpga_spi_init(void);

/* Optional hardware reset of the FPGA (see SPICAM_HAVE_FPGA_RST in pins.h). */
void fpga_hw_reset(void);

/* Block until spi_result_ready is high.  spi_busy (PIN_49) is not wired on
 * the AI-Thinker ESP32-CAM; only the ready line is polled. */
bool fpga_wait_result_ready(uint32_t timeout_ms);

/* Bring the FPGA to T_IDLE: if a result packet is still pending (T_RES),
 * consume it with one 48-bit read before starting a new frame. */
bool fpga_prepare_idle(uint32_t timeout_ms);

/* Header + 4096 pixel packets.  packed[] holds two 4-bit pixels per byte,
 * low nibble = even index, exactly what cnn_pixel() expects. */
fpga_status_t fpga_send_frame(const uint8_t packed[CNN_IMG_PIXELS / 2]);

/* One full inference: prepare, send, wait for the result, read it back and
 * check CRC-8, reserved bits and frame_err.  FPGA_OK means *rb is trustworthy
 * (whether the value is the expected one is the caller's decision). */
fpga_status_t fpga_run_frame(const uint8_t packed[CNN_IMG_PIXELS / 2],
                             cnn_readback_t *rb, fpga_timing_t *timing);

/* Transport self-test: send the all-zero image and compare the result with
 * the value produced by the golden model (tools/gen_self_test.py), when one
 * is supplied. */
bool fpga_self_test(bool have_expected, int32_t expected_D, fpga_timing_t *timing);

/* Configuration knobs (compile-time defaults are in fpga_spi.c). */
void fpga_set_spi_hz(int hz);
int  fpga_get_spi_hz(void);
