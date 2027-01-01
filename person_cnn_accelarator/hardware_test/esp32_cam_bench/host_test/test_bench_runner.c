#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

#include "bench_runner.h"
#include "golden_v2.h"

/* Fake FPGA and camera hooks for deterministic host testing */
static fpga_frame_result_t g_fake_res;
static int g_fake_cam_calls = 0;
static uint8_t g_fake_raw_fill = 0x50;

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

fpga_frame_result_t fpga_run_frame(const uint8_t packed_img[2048],
                                   bool check_expected,
                                   int32_t exp_d,
                                   bool exp_person)
{
    (void)packed_img;
    fpga_frame_result_t out = g_fake_res;
    if (out.code == FPGA_RUN_OK && check_expected) {
        out.result = exp_d;
        out.person = exp_person;
    }
    return out;
}

bool cam_hw_capture_raw(uint8_t raw_out[CAM_RAW_LEN])
{
    g_fake_cam_calls++;
    memset(raw_out, g_fake_raw_fill, CAM_RAW_LEN);
    return true;
}

static int g_fails = 0;
#define CHECK(cond, msg) do { if (!(cond)) { g_fails++; printf("FAIL: %s\n", msg); } } while (0)

static void set_fake_ok(int tries, fpga_run_code_t first_code)
{
    memset(&g_fake_res, 0, sizeof g_fake_res);
    g_fake_res.code = FPGA_RUN_OK;
    g_fake_res.first_code = first_code;
    g_fake_res.tries = tries;
    g_fake_res.crc_ok = true;
    g_fake_res.reserved_ok = true;
    g_fake_res.tx_ms = 80;
    g_fake_res.wait_ms = 14;
}

int main(void)
{
    char err[128];

    /* 1. Validation rejects bad ranges */
    bench_runner_init(false);
    bench_mode_cfg_t cfg = { .mode = BENCH_MODE_TEST1, .interval_ms = 40, .jitter_ms = 0, .order = BENCH_ORDER_SEQ };
    CHECK(!bench_runner_validate_cfg(&cfg, err, sizeof err), "interval_ms < 50 rejected");
    cfg.interval_ms = 2000; cfg.jitter_ms = 2000;
    CHECK(!bench_runner_validate_cfg(&cfg, err, sizeof err), "jitter_ms >= interval_ms rejected");
    cfg.jitter_ms = 500;
    CHECK(bench_runner_validate_cfg(&cfg, err, sizeof err), "2000 +/- 500 accepted");
    cfg.mode = BENCH_MODE_TEST2;
    CHECK(!bench_runner_validate_cfg(&cfg, err, sizeof err), "TEST2 rejected when cam_ok=false");

    /* 2. Jitter bounds */
    cfg.mode = BENCH_MODE_TEST1;
    cfg.interval_ms = 2000;
    cfg.jitter_ms = 500;
    int oob = 0;
    for (uint32_t i = 0; i < 1000; i++) {
        uint32_t d = bench_runner_next_delay_ms(&cfg, i * 2654435761u);
        if (d < 1500 || d > 2500) oob++;
    }
    CHECK(oob == 0, "jitter stays in [1500, 2500]");

    /* 3. TEST1 sequential cycling + error stats */
    bench_runner_init(true);
    CHECK(bench_runner_set_mode(&cfg, err, sizeof err), "enter TEST1");
    for (int i = 0; i < 22; i++) {
        if (i == 1) {
            set_fake_ok(2, FPGA_RUN_TIMEOUT);
        } else if (i == 2) {
            memset(&g_fake_res, 0, sizeof g_fake_res);
            g_fake_res.code = FPGA_RUN_MISMATCH;
            g_fake_res.first_code = FPGA_RUN_MISMATCH;
            g_fake_res.tries = 1;
            g_fake_res.crc_ok = true;
        } else if (i == 3) {
            memset(&g_fake_res, 0, sizeof g_fake_res);
            g_fake_res.code = FPGA_RUN_TIMEOUT;
            g_fake_res.first_code = FPGA_RUN_TIMEOUT;
            g_fake_res.tries = 3;
        } else if (i == 4) {
            memset(&g_fake_res, 0, sizeof g_fake_res);
            g_fake_res.code = FPGA_RUN_RDY_STUCK_HIGH;
            g_fake_res.first_code = FPGA_RUN_RDY_STUCK_HIGH;
            g_fake_res.tries = 1;
        } else {
            set_fake_ok(1, FPGA_RUN_OK);
        }
        bench_runner_step_once((uint32_t)(i * 2000), (uint32_t)i);
    }
    bench_mode_t mode;
    uint32_t run_id1 = 0, seq_latest = 0;
    bool cam_ok = false;
    bench_stats_t st;
    char last_err[96];
    bench_runner_get_status_snapshot(&mode, &run_id1, &seq_latest, &cam_ok, &st, last_err, sizeof last_err);
    CHECK(st.sent == 22 && st.pass == 19 && st.fail == 3 && st.retried == 2, "stats sent/pass/fail/retried");
    CHECK(st.err_mismatch == 1 && st.err_timeout == 1 && st.err_rdy_stuck == 1, "per-error stats");
    CHECK(seq_latest == 22 && strlen(last_err) > 0, "seq_latest and last_err populated");

    bench_result_t recs[64];
    uint32_t out_rid = 0;
    bool dropped = false;
    size_t n = bench_runner_copy_results_since(0, recs, 64, &out_rid, &dropped);
    CHECK(n == 22 && !dropped && out_rid == run_id1, "copy 22 results no drop");
    CHECK(recs[0].img_idx == 0 && recs[19].img_idx == 19 && recs[20].img_idx == 0 && recs[21].img_idx == 1,
          "sequential wraps 0..19 -> 0,1");

    /* 4. Ring buffer wrap sets dropped=true */
    set_fake_ok(1, FPGA_RUN_OK);
    for (int i = 22; i < 70; i++) {
        bench_runner_step_once((uint32_t)(i * 2000), (uint32_t)i);
    }
    n = bench_runner_copy_results_since(0, recs, 64, &out_rid, &dropped);
    CHECK(n == 64 && dropped && recs[0].seq == 7 && recs[63].seq == 70, "ring wrap keeps 7..70 and sets dropped");
    n = bench_runner_copy_results_since(69, recs, 64, &out_rid, &dropped);
    CHECK(n == 1 && !dropped && recs[0].seq == 70, "since=69 returns only seq=70 no drop");

    /* 5. New session changes run_id and resets stats */
    bench_mode_cfg_t idle = { .mode = BENCH_MODE_IDLE };
    bench_runner_set_mode(&idle, err, sizeof err);
    CHECK(bench_runner_set_mode(&cfg, err, sizeof err), "re-enter TEST1");
    uint32_t run_id2 = 0;
    bench_runner_get_status_snapshot(&mode, &run_id2, &seq_latest, &cam_ok, &st, last_err, sizeof last_err);
    CHECK(run_id2 != run_id1 && seq_latest == 0 && st.sent == 0, "new session changes run_id and resets stats");

    /* 6. TEST2 atomic snapshot */
    bench_cam_snapshot_t snap;
    CHECK(!bench_runner_copy_cam_snapshot(&snap), "no snapshot before first TEST2 frame");
    bench_mode_cfg_t t2 = { .mode = BENCH_MODE_TEST2, .interval_ms = 2000, .preproc = CAM_PREPROC_BASELINE };
    CHECK(bench_runner_set_mode(&t2, err, sizeof err), "enter TEST2");
    g_fake_raw_fill = 0x80;
    set_fake_ok(1, FPGA_RUN_OK);
    g_fake_res.result = 22222;
    g_fake_res.person = true;
    bench_runner_step_once(1000, 0);
    CHECK(bench_runner_copy_cam_snapshot(&snap), "snapshot available after TEST2 step");
    CHECK(snap.valid && snap.seq == 1 && snap.got_d == 22222 && snap.got_person == true, "snapshot metadata exact");
    CHECK(snap.raw[0] == 0x80 && snap.raw[CAM_RAW_LEN - 1] == 0x80, "snapshot raw exact");
    CHECK((snap.packed64[0] & 0x0F) == 0x8, "snapshot packed64 matches 0x80>>4");

    if (g_fails) {
        printf("TEST_BENCH_RUNNER FAIL (%d)\n", g_fails);
        return 1;
    }
    printf("TEST_BENCH_RUNNER PASS\n");
    return 0;
}
