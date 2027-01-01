#include <stdio.h>
#include <string.h>
#include "bench_runner.h"
#include "golden_v2.h"

#ifndef BENCH_RUNNER_HOST_TEST
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_random.h"
#include "esp_timer.h"

static SemaphoreHandle_t s_state_mutex;
static SemaphoreHandle_t s_hw_mutex;

static inline void lock_state(void)   { if (s_state_mutex) xSemaphoreTake(s_state_mutex, portMAX_DELAY); }
static inline void unlock_state(void) { if (s_state_mutex) xSemaphoreGive(s_state_mutex); }
static inline void lock_hw(void)      { if (s_hw_mutex) xSemaphoreTake(s_hw_mutex, portMAX_DELAY); }
static inline void unlock_hw(void)    { if (s_hw_mutex) xSemaphoreGive(s_hw_mutex); }
#else
static inline void lock_state(void)   {}
static inline void unlock_state(void) {}
static inline void lock_hw(void)      {}
static inline void unlock_hw(void)    {}
#endif

static bench_mode_cfg_t s_cfg;
static bool s_cam_ok;
static uint32_t s_run_id;
static uint32_t s_seq_latest;
static uint32_t s_seq_cursor;
static bench_stats_t s_stats;
static char s_last_err[96];

static bench_result_t s_ring[BENCH_RING_CAP];
static bench_cam_snapshot_t s_stage_snap;
static bench_cam_snapshot_t s_pub_snap;

const char *bench_mode_name(bench_mode_t m)
{
    switch (m) {
    case BENCH_MODE_TEST1: return "test1";
    case BENCH_MODE_TEST2: return "test2";
    default:               return "idle";
    }
}

bool bench_runner_validate_cfg(const bench_mode_cfg_t *cfg, char *err_buf, size_t err_len)
{
    if (!cfg) {
        if (err_buf && err_len) snprintf(err_buf, err_len, "null config");
        return false;
    }
    if (cfg->mode == BENCH_MODE_IDLE) return true;
    if (cfg->mode != BENCH_MODE_TEST1 && cfg->mode != BENCH_MODE_TEST2) {
        if (err_buf && err_len) snprintf(err_buf, err_len, "unknown mode");
        return false;
    }
    if (cfg->interval_ms < 50u || cfg->interval_ms > 60000u) {
        if (err_buf && err_len) snprintf(err_buf, err_len, "interval_ms must be 50..60000");
        return false;
    }
    if (cfg->mode == BENCH_MODE_TEST1) {
        if (cfg->jitter_ms >= cfg->interval_ms) {
            if (err_buf && err_len) snprintf(err_buf, err_len, "jitter_ms must be < interval_ms");
            return false;
        }
        if (cfg->order != BENCH_ORDER_RAND && cfg->order != BENCH_ORDER_SEQ) {
            if (err_buf && err_len) snprintf(err_buf, err_len, "invalid order");
            return false;
        }
    } else if (cfg->mode == BENCH_MODE_TEST2) {
        if (!s_cam_ok) {
            if (err_buf && err_len) snprintf(err_buf, err_len, "camera unavailable");
            return false;
        }
        if (cfg->preproc != CAM_PREPROC_BASELINE && cfg->preproc != CAM_PREPROC_TOPCUT_NORM) {
            if (err_buf && err_len) snprintf(err_buf, err_len, "invalid preproc");
            return false;
        }
    }
    return true;
}

uint32_t bench_runner_next_delay_ms(const bench_mode_cfg_t *cfg, uint32_t rand_u32)
{
    if (!cfg || cfg->mode != BENCH_MODE_TEST1 || cfg->jitter_ms == 0) {
        return cfg ? cfg->interval_ms : 1000u;
    }
    uint32_t span = cfg->jitter_ms * 2u + 1u;
    uint32_t base = cfg->interval_ms - cfg->jitter_ms;
    return base + (rand_u32 % span);
}

bool bench_runner_set_mode(const bench_mode_cfg_t *cfg, char *err_buf, size_t err_len)
{
    lock_state();
    if (!bench_runner_validate_cfg(cfg, err_buf, err_len)) {
        unlock_state();
        return false;
    }
    s_cfg = *cfg;
    if (cfg->mode != BENCH_MODE_IDLE) {
#ifndef BENCH_RUNNER_HOST_TEST
        uint32_t next_id = esp_random();
        while (next_id == 0 || next_id == s_run_id) next_id = esp_random();
        s_run_id = next_id;
#else
        s_run_id++;
#endif
        s_seq_latest = 0;
        s_seq_cursor = 0;
        memset(&s_stats, 0, sizeof s_stats);
        memset(s_ring, 0, sizeof s_ring);
        s_last_err[0] = '\0';
        if (cfg->mode == BENCH_MODE_TEST2) {
            s_pub_snap.valid = false;
        }
    }
    unlock_state();
    return true;
}

void bench_runner_stop_and_quiesce(void)
{
    bench_mode_cfg_t idle = { .mode = BENCH_MODE_IDLE };
    bench_runner_set_mode(&idle, NULL, 0);
    lock_hw();
    unlock_hw();
}

void bench_runner_get_status_snapshot(bench_mode_t *mode,
                                      uint32_t *run_id,
                                      uint32_t *seq_latest,
                                      bool *cam_ok,
                                      bench_stats_t *stats,
                                      char *last_err,
                                      size_t last_err_len)
{
    lock_state();
    if (mode) *mode = s_cfg.mode;
    if (run_id) *run_id = s_run_id;
    if (seq_latest) *seq_latest = s_seq_latest;
    if (cam_ok) *cam_ok = s_cam_ok;
    if (stats) *stats = s_stats;
    if (last_err && last_err_len) {
        strncpy(last_err, s_last_err, last_err_len - 1);
        last_err[last_err_len - 1] = '\0';
    }
    unlock_state();
}

size_t bench_runner_copy_results_since(uint32_t since_seq,
                                       bench_result_t *out,
                                       size_t max_out,
                                       uint32_t *run_id_out,
                                       bool *dropped_out)
{
    lock_state();
    if (run_id_out) *run_id_out = s_run_id;
    uint32_t latest = s_seq_latest;
    uint32_t oldest = (latest > BENCH_RING_CAP) ? (latest - BENCH_RING_CAP + 1u) : 1u;
    bool dropped = (latest > BENCH_RING_CAP) && (since_seq < (latest - BENCH_RING_CAP));
    if (dropped_out) *dropped_out = dropped;

    uint32_t start = (since_seq + 1u > oldest) ? (since_seq + 1u) : oldest;
    size_t count = 0;
    for (uint32_t seq = start; seq <= latest && count < max_out; seq++) {
        out[count++] = s_ring[(seq - 1u) % BENCH_RING_CAP];
    }
    unlock_state();
    return count;
}

bool bench_runner_copy_cam_snapshot(bench_cam_snapshot_t *out)
{
    if (!out) return false;
    lock_state();
    bool valid = s_pub_snap.valid;
    if (valid) memcpy(out, &s_pub_snap, sizeof *out);
    unlock_state();
    return valid;
}

static void record_result_locked(const bench_result_t *rec)
{
    s_seq_latest++;
    bench_result_t r = *rec;
    r.seq = s_seq_latest;
    s_ring[(r.seq - 1u) % BENCH_RING_CAP] = r;

    s_stats.sent++;
    if (r.tries > 1) s_stats.retried++;
    if (r.code == FPGA_RUN_OK) {
        s_stats.pass++;
    } else {
        s_stats.fail++;
        switch (r.code) {
        case FPGA_RUN_TIMEOUT:        s_stats.err_timeout++; break;
        case FPGA_RUN_FRAME_ERR:      s_stats.err_frame_err++; break;
        case FPGA_RUN_BAD_PACKET:     s_stats.err_bad_pkt++; break;
        case FPGA_RUN_MISMATCH:       s_stats.err_mismatch++; break;
        case FPGA_RUN_RDY_STUCK_HIGH: s_stats.err_rdy_stuck++; break;
        default:                      s_stats.err_spi++; break;
        }
        snprintf(s_last_err, sizeof s_last_err, "seq=%lu %s (tries=%d)",
                 (unsigned long)r.seq, fpga_code_name(r.code), r.tries);
    }
}

void bench_runner_step_once(uint32_t now_ms, uint32_t rand_u32)
{
    lock_state();
    bench_mode_cfg_t cfg = s_cfg;
    uint32_t run_id = s_run_id;
    int img_idx = 0;
    if (cfg.mode == BENCH_MODE_TEST1) {
        if (cfg.order == BENCH_ORDER_SEQ) {
            img_idx = (int)(s_seq_cursor % GOLDEN_V2_COUNT);
            s_seq_cursor++;
        } else {
            img_idx = (int)(rand_u32 % GOLDEN_V2_COUNT);
        }
    }
    unlock_state();

    if (cfg.mode == BENCH_MODE_IDLE) return;

    lock_hw();
    lock_state();
    if (s_cfg.mode != cfg.mode || s_run_id != run_id) {
        unlock_state();
        unlock_hw();
        return;
    }
    unlock_state();
    if (cfg.mode == BENCH_MODE_TEST1) {
        int32_t exp_d = GOLDEN_V2_EXPECTED_D[img_idx];
        bool exp_p = GOLDEN_V2_EXPECTED_PERSON[img_idx] != 0;
        fpga_frame_result_t fr = fpga_run_frame(GOLDEN_V2_PACKED[img_idx], true, exp_d, exp_p);

        bench_result_t rec = {
            .ts_ms = now_ms,
            .kind = 1,
            .img_idx = img_idx,
            .exp_d = exp_d,
            .got_d = fr.result,
            .exp_person = exp_p,
            .got_person = fr.person,
            .frame_err = fr.frame_err,
            .crc_ok = fr.crc_ok,
            .code = fr.code,
            .first_code = fr.first_code,
            .tries = fr.tries,
            .tx_ms = fr.tx_ms,
            .wait_ms = fr.wait_ms,
        };
        lock_state();
        if (s_run_id == run_id && s_cfg.mode == BENCH_MODE_TEST1) {
            record_result_locked(&rec);
        }
        unlock_state();
    } else if (cfg.mode == BENCH_MODE_TEST2) {
        bool cap_ok = cam_hw_capture_raw(s_stage_snap.raw);
        if (!cap_ok) {
            lock_state();
            if (s_run_id == run_id && s_cfg.mode == BENCH_MODE_TEST2) {
                snprintf(s_last_err, sizeof s_last_err, "camera capture failed");
            }
            unlock_state();
            unlock_hw();
            return;
        }
        cam_preproc_gray160x120_to_packed64(s_stage_snap.raw, cfg.preproc, s_stage_snap.packed64);
        fpga_frame_result_t fr = fpga_run_frame(s_stage_snap.packed64, false, 0, false);

        bench_result_t rec = {
            .ts_ms = now_ms,
            .kind = 2,
            .img_idx = -1,
            .exp_d = 0,
            .got_d = fr.result,
            .exp_person = false,
            .got_person = fr.person,
            .frame_err = fr.frame_err,
            .crc_ok = fr.crc_ok,
            .code = fr.code,
            .first_code = fr.first_code,
            .tries = fr.tries,
            .tx_ms = fr.tx_ms,
            .wait_ms = fr.wait_ms,
        };
        lock_state();
        if (s_run_id == run_id && s_cfg.mode == BENCH_MODE_TEST2) {
            record_result_locked(&rec);
            s_stage_snap.valid = true;
            s_stage_snap.seq = s_seq_latest;
            s_stage_snap.ts_ms = now_ms;
            s_stage_snap.preproc = cfg.preproc;
            s_stage_snap.got_d = fr.result;
            s_stage_snap.got_person = fr.person;
            s_stage_snap.frame_err = fr.frame_err;
            s_stage_snap.crc_ok = fr.crc_ok;
            s_stage_snap.code = fr.code;
            s_stage_snap.tries = fr.tries;
            s_stage_snap.tx_ms = fr.tx_ms;
            s_stage_snap.wait_ms = fr.wait_ms;
            memcpy(&s_pub_snap, &s_stage_snap, sizeof s_pub_snap);
        }
        unlock_state();
    }
    unlock_hw();
}

#ifndef BENCH_RUNNER_HOST_TEST
static void runner_task(void *arg)
{
    (void)arg;
    for (;;) {
        lock_state();
        bench_mode_cfg_t cfg = s_cfg;
        unlock_state();
        if (cfg.mode == BENCH_MODE_IDLE) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000);
        uint32_t r = esp_random();
        bench_runner_step_once(now_ms, r);

        uint32_t delay_ms = bench_runner_next_delay_ms(&cfg, esp_random());
        uint32_t slept = 0;
        while (slept < delay_ms) {
            lock_state();
            bool still = (s_cfg.mode != BENCH_MODE_IDLE);
            unlock_state();
            if (!still) break;
            uint32_t chunk = (delay_ms - slept > 50u) ? 50u : (delay_ms - slept);
            vTaskDelay(pdMS_TO_TICKS(chunk));
            slept += chunk;
        }
    }
}
#endif

esp_err_t bench_runner_init(bool cam_ok)
{
    s_cam_ok = cam_ok;
    memset(&s_cfg, 0, sizeof s_cfg);
    s_cfg.mode = BENCH_MODE_IDLE;
    s_run_id = 0;
    s_seq_latest = 0;
    s_seq_cursor = 0;
    memset(&s_stats, 0, sizeof s_stats);
    memset(s_ring, 0, sizeof s_ring);
    memset(&s_pub_snap, 0, sizeof s_pub_snap);
    memset(&s_stage_snap, 0, sizeof s_stage_snap);
    s_last_err[0] = '\0';

#ifndef BENCH_RUNNER_HOST_TEST
    if (!s_state_mutex) s_state_mutex = xSemaphoreCreateMutex();
    if (!s_hw_mutex) s_hw_mutex = xSemaphoreCreateMutex();
    if (!s_state_mutex || !s_hw_mutex) return ESP_FAIL;
    BaseType_t ok = xTaskCreate(runner_task, "bench_runner", 6144, NULL, 5, NULL);
    return (ok == pdPASS) ? ESP_OK : ESP_FAIL;
#else
    return ESP_OK;
#endif
}
