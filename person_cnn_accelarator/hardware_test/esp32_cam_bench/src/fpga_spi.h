#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

/* AI-Thinker ESP32-CAM <-> FPGA person_cnn_top (5-wire, spi_result_ready). */
#define FPGA_PIN_SCK            14
#define FPGA_PIN_MOSI           13
#define FPGA_PIN_MISO           12
#define FPGA_PIN_CS             15
#define FPGA_PIN_RDY            2

#define FPGA_SPI_HZ             2500000
#define FPGA_CS_GAP_US          1
#define FPGA_GUARD_US           6
#define FPGA_BOOT_WAIT_MS       25
#define FPGA_RESULT_TIMEOUT_MS  50
#define FPGA_MAX_FRAME_TRIES    3
#define FPGA_RETRY_GAP_MS       5

typedef enum {
    FPGA_RUN_OK = 0,
    FPGA_RUN_MISMATCH,
    FPGA_RUN_FRAME_ERR,
    FPGA_RUN_TIMEOUT,
    FPGA_RUN_BAD_PACKET,
    FPGA_RUN_SPI,
    FPGA_RUN_RDY_STUCK_HIGH,
} fpga_run_code_t;

typedef struct {
    fpga_run_code_t code;
    fpga_run_code_t first_code;
    int tries;
    int32_t result;
    bool person;
    bool frame_err;
    bool crc_ok;
    bool reserved_ok;
    uint32_t tx_ms;
    uint32_t wait_ms;
    uint8_t raw_rx[6];
} fpga_frame_result_t;

const char *fpga_code_name(fpga_run_code_t c);
esp_err_t fpga_spi_init(void);
fpga_run_code_t fpga_prepare_idle(bool boot_wait);
fpga_frame_result_t fpga_run_frame(const uint8_t packed_img[2048],
                                   bool check_expected,
                                   int32_t exp_d,
                                   bool exp_person);
int fpga_read_rdy_pin(void);
