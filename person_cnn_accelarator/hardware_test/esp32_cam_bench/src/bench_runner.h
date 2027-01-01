#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "fpga_spi.h"
#include "cam_preproc.h"

#define BENCH_RING_CAP 64

typedef enum {
    BENCH_MODE_IDLE = 0,
    BENCH_MODE_TEST1 = 1,
    BENCH_MODE_TEST2 = 2,
} bench_mode_t;

typedef enum {
    BENCH_ORDER_RAND = 0,
    BENCH_ORDER_SEQ = 1,
} bench_order_t;

typedef struct {
    uint32_t sent;
    uint32_t pass;
    uint32_t fail;
    uint32_t retried;
    uint32_t err_timeout;
    uint32_t err_frame_err;
    uint32_t err_bad_pkt;
    uint32_t err_mismatch;
    uint32_t err_rdy_stuck;
    uint32_t err_spi;
} bench_stats_t;

typedef struct {
    uint32_t seq;
    uint32_t ts_ms;
    uint8_t kind; /* 1 = test1, 2 = test2 */
    int img_idx;
    int32_t exp_d;
    int32_t got_d;
    bool exp_person;
    bool got_person;
    bool frame_err;
    bool crc_ok;
    fpga_run_code_t code;
    fpga_run_code_t first_code;
    int tries;
    uint32_t tx_ms;
    uint32_t wait_ms;
} bench_result_t;

typedef struct {
    bench_mode_t mode;
    uint32_t interval_ms;
    uint32_t jitter_ms;
    bench_order_t order;
    cam_preproc_mode_t preproc;
} bench_mode_cfg_t;

typedef struct {
    bool valid;
    uint32_t seq;
    uint32_t ts_ms;
    cam_preproc_mode_t preproc;
    int32_t got_d;
    bool got_person;
    bool frame_err;
    bool crc_ok;
    fpga_run_code_t code;
    int tries;
    uint32_t tx_ms;
    uint32_t wait_ms;
    uint8_t raw[CAM_RAW_LEN];
    uint8_t packed64[CAM_PACKED64_LEN];
} bench_cam_snapshot_t;

const char *bench_mode_name(bench_mode_t m);
esp_err_t bench_runner_init(bool cam_ok);
bool bench_runner_validate_cfg(const bench_mode_cfg_t *cfg, char *err_buf, size_t err_len);
bool bench_runner_set_mode(const bench_mode_cfg_t *cfg, char *err_buf, size_t err_len);
void bench_runner_stop_and_quiesce(void);
void bench_runner_get_status_snapshot(bench_mode_t *mode,
                                      uint32_t *run_id,
                                      uint32_t *seq_latest,
                                      bool *cam_ok,
                                      bench_stats_t *stats,
                                      char *last_err,
                                      size_t last_err_len);
size_t bench_runner_copy_results_since(uint32_t since_seq,
                                       bench_result_t *out,
                                       size_t max_out,
                                       uint32_t *run_id_out,
                                       bool *dropped_out);
bool bench_runner_copy_cam_snapshot(bench_cam_snapshot_t *out);
uint32_t bench_runner_next_delay_ms(const bench_mode_cfg_t *cfg, uint32_t rand_u32);
void bench_runner_step_once(uint32_t now_ms, uint32_t rand_u32);
