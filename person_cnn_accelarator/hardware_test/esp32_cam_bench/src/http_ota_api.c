#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/param.h>

#include "cJSON.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#include "bench_runner.h"
#include "cam_preproc.h"
#include "fpga_spi.h"
#include "golden_v2.h"
#include "http_ota_api.h"

static const char *TAG = "http_ota";
static http_ota_cfg_t s_cfg;
static esp_timer_handle_t s_reboot_timer;
static SemaphoreHandle_t s_snap_http_mutex;
static bench_cam_snapshot_t s_http_snap;
static bench_result_t s_http_results[BENCH_RING_CAP];

static const char *ota_state_str(esp_ota_img_states_t st)
{
    switch (st) {
    case ESP_OTA_IMG_VALID:          return "valid";
    case ESP_OTA_IMG_PENDING_VERIFY: return "pending_verify";
    case ESP_OTA_IMG_INVALID:        return "invalid";
    case ESP_OTA_IMG_ABORTED:        return "aborted";
    default:                         return "undefined";
    }
}

static esp_err_t send_json_error(httpd_req_t *req, const char *status, const char *msg)
{
    cJSON *root = cJSON_CreateObject();
    cJSON_AddBoolToObject(root, "ok", false);
    cJSON_AddStringToObject(root, "error", msg ? msg : "error");
    char *txt = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    httpd_resp_set_status(req, status);
    httpd_resp_set_type(req, "application/json");
    esp_err_t err = httpd_resp_send(req, txt ? txt : "{\"ok\":false}", HTTPD_RESP_USE_STRLEN);
    free(txt);
    return err;
}

static esp_err_t send_status_json(httpd_req_t *req)
{
    bench_mode_t mode;
    uint32_t run_id, seq_latest;
    bool cam_ok;
    bench_stats_t st;
    char last_err[96];
    bench_runner_get_status_snapshot(&mode, &run_id, &seq_latest, &cam_ok, &st, last_err, sizeof last_err);

    const esp_partition_t *running = esp_ota_get_running_partition();
    esp_ota_img_states_t ota_st = ESP_OTA_IMG_UNDEFINED;
    if (running) {
        esp_ota_get_state_partition(running, &ota_st);
    }

    cJSON *root = cJSON_CreateObject();
    cJSON_AddStringToObject(root, "fw_ver", s_cfg.fw_ver ? s_cfg.fw_ver : "unknown");
    cJSON_AddStringToObject(root, "ota_slot", running ? running->label : "unknown");
    cJSON_AddStringToObject(root, "ota_state", ota_state_str(ota_st));
    cJSON_AddStringToObject(root, "ip", (s_cfg.get_ip && s_cfg.get_ip()) ? s_cfg.get_ip() : "0.0.0.0");
    cJSON_AddNumberToObject(root, "rssi", s_cfg.get_rssi ? s_cfg.get_rssi() : 0);
    cJSON_AddNumberToObject(root, "uptime_s", (double)(esp_timer_get_time() / 1000000));
    cJSON_AddStringToObject(root, "mode", bench_mode_name(mode));
    cJSON_AddNumberToObject(root, "run_id", run_id);
    cJSON_AddNumberToObject(root, "seq_latest", seq_latest);
    cJSON_AddBoolToObject(root, "cam_ok", cam_ok);
    cJSON_AddNumberToObject(root, "spi_rdy_pin", fpga_read_rdy_pin());

    cJSON *stats = cJSON_AddObjectToObject(root, "stats");
    cJSON_AddNumberToObject(stats, "sent", st.sent);
    cJSON_AddNumberToObject(stats, "pass", st.pass);
    cJSON_AddNumberToObject(stats, "fail", st.fail);
    cJSON_AddNumberToObject(stats, "retried", st.retried);
    cJSON_AddNumberToObject(stats, "err_timeout", st.err_timeout);
    cJSON_AddNumberToObject(stats, "err_frame_err", st.err_frame_err);
    cJSON_AddNumberToObject(stats, "err_bad_pkt", st.err_bad_pkt);
    cJSON_AddNumberToObject(stats, "err_mismatch", st.err_mismatch);
    cJSON_AddNumberToObject(stats, "err_rdy_stuck", st.err_rdy_stuck);
    cJSON_AddNumberToObject(stats, "err_spi", st.err_spi);
    cJSON_AddStringToObject(root, "last_err", last_err);

    char *txt = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (!txt) return send_json_error(req, "500 Internal Server Error", "oom");
    httpd_resp_set_type(req, "application/json");
    esp_err_t err = httpd_resp_send(req, txt, HTTPD_RESP_USE_STRLEN);
    free(txt);
    return err;
}

static esp_err_t handle_status(httpd_req_t *req)
{
    return send_status_json(req);
}

static esp_err_t handle_mode(httpd_req_t *req)
{
    if (req->content_len <= 0 || req->content_len > 512) {
        return send_json_error(req, "400 Bad Request", "invalid content length");
    }
    char body[513];
    int total = 0;
    while (total < req->content_len) {
        int n = httpd_req_recv(req, body + total, req->content_len - total);
        if (n <= 0) return send_json_error(req, "400 Bad Request", "incomplete body");
        total += n;
    }
    body[total] = '\0';

    cJSON *root = cJSON_Parse(body);
    if (!root || !cJSON_IsObject(root)) {
        if (root) cJSON_Delete(root);
        return send_json_error(req, "400 Bad Request", "malformed json");
    }

    const cJSON *j_mode = cJSON_GetObjectItemCaseSensitive(root, "mode");
    if (!cJSON_IsString(j_mode) || !j_mode->valuestring) {
        cJSON_Delete(root);
        return send_json_error(req, "400 Bad Request", "missing mode");
    }

    bench_mode_cfg_t cfg = {
        .mode = BENCH_MODE_IDLE,
        .interval_ms = 2000,
        .jitter_ms = 500,
        .order = BENCH_ORDER_RAND,
        .preproc = CAM_PREPROC_TOPCUT_NORM,
    };

    if (strcmp(j_mode->valuestring, "idle") == 0) {
        cfg.mode = BENCH_MODE_IDLE;
    } else if (strcmp(j_mode->valuestring, "test1") == 0) {
        cfg.mode = BENCH_MODE_TEST1;
    } else if (strcmp(j_mode->valuestring, "test2") == 0) {
        cfg.mode = BENCH_MODE_TEST2;
        cfg.jitter_ms = 0;
    } else {
        cJSON_Delete(root);
        return send_json_error(req, "400 Bad Request", "unknown mode");
    }

    const cJSON *j_iv = cJSON_GetObjectItemCaseSensitive(root, "interval_ms");
    if (j_iv != NULL) {
        double d = j_iv->valuedouble;
        if (!cJSON_IsNumber(j_iv) || !isfinite(d) || d < 0.0 || d > 60000.0 || floor(d) != d) {
            cJSON_Delete(root);
            return send_json_error(req, "400 Bad Request", "invalid interval_ms");
        }
        cfg.interval_ms = (uint32_t)d;
    }

    const cJSON *j_jit = cJSON_GetObjectItemCaseSensitive(root, "jitter_ms");
    if (j_jit != NULL) {
        double d = j_jit->valuedouble;
        if (!cJSON_IsNumber(j_jit) || !isfinite(d) || d < 0.0 || d > 60000.0 || floor(d) != d) {
            cJSON_Delete(root);
            return send_json_error(req, "400 Bad Request", "invalid jitter_ms");
        }
        cfg.jitter_ms = (uint32_t)d;
    }

    const cJSON *j_ord = cJSON_GetObjectItemCaseSensitive(root, "order");
    if (j_ord != NULL) {
        if (!cJSON_IsString(j_ord)) {
            cJSON_Delete(root);
            return send_json_error(req, "400 Bad Request", "invalid order");
        }
        if (strcmp(j_ord->valuestring, "rand") == 0) cfg.order = BENCH_ORDER_RAND;
        else if (strcmp(j_ord->valuestring, "seq") == 0) cfg.order = BENCH_ORDER_SEQ;
        else {
            cJSON_Delete(root);
            return send_json_error(req, "400 Bad Request", "invalid order");
        }
    }

    const cJSON *j_pre = cJSON_GetObjectItemCaseSensitive(root, "preproc");
    if (j_pre != NULL) {
        if (!cJSON_IsString(j_pre) || !cam_preproc_parse(j_pre->valuestring, &cfg.preproc)) {
            cJSON_Delete(root);
            return send_json_error(req, "400 Bad Request", "invalid preproc");
        }
    }

    cJSON_Delete(root);

    char err_msg[96];
    if (!bench_runner_set_mode(&cfg, err_msg, sizeof err_msg)) {
        return send_json_error(req, "400 Bad Request", err_msg);
    }
    return send_status_json(req);
}

static esp_err_t handle_results(httpd_req_t *req)
{
    uint32_t since = 0;
    char qbuf[64];
    if (httpd_req_get_url_query_str(req, qbuf, sizeof qbuf) == ESP_OK) {
        char val[24];
        if (httpd_query_key_value(qbuf, "since", val, sizeof val) == ESP_OK) {
            since = (uint32_t)strtoul(val, NULL, 10);
        }
    }

    uint32_t run_id = 0;
    bool dropped = false;
    xSemaphoreTake(s_snap_http_mutex, portMAX_DELAY);
    size_t n = bench_runner_copy_results_since(since, s_http_results, BENCH_RING_CAP, &run_id, &dropped);

    cJSON *root = cJSON_CreateObject();
    cJSON_AddNumberToObject(root, "run_id", run_id);
    cJSON_AddBoolToObject(root, "dropped", dropped);
    cJSON *arr = cJSON_AddArrayToObject(root, "results");

    for (size_t i = 0; i < n; i++) {
        const bench_result_t *r = &s_http_results[i];
        cJSON *o = cJSON_CreateObject();
        cJSON_AddNumberToObject(o, "seq", r->seq);
        cJSON_AddNumberToObject(o, "ts_ms", r->ts_ms);
        cJSON_AddStringToObject(o, "kind", (r->kind == 2) ? "test2" : "test1");
        cJSON_AddNumberToObject(o, "img_idx", r->img_idx);
        const char *name = (r->kind == 1 && r->img_idx >= 0 && r->img_idx < GOLDEN_V2_COUNT)
                           ? GOLDEN_V2_NAMES[r->img_idx] : "";
        cJSON_AddStringToObject(o, "img_name", name);
        cJSON_AddNumberToObject(o, "exp_d", r->exp_d);
        cJSON_AddNumberToObject(o, "exp_person", r->exp_person ? 1 : 0);
        cJSON_AddNumberToObject(o, "got_d", r->got_d);
        cJSON_AddNumberToObject(o, "got_person", r->got_person ? 1 : 0);
        cJSON_AddStringToObject(o, "code", fpga_code_name(r->code));
        cJSON_AddStringToObject(o, "first_code", fpga_code_name(r->first_code));
        cJSON_AddNumberToObject(o, "tries", r->tries);
        cJSON_AddNumberToObject(o, "tx_ms", r->tx_ms);
        cJSON_AddNumberToObject(o, "wait_ms", r->wait_ms);
        cJSON_AddBoolToObject(o, "frame_err", r->frame_err);
        cJSON_AddBoolToObject(o, "crc_ok", r->crc_ok);
        cJSON_AddItemToArray(arr, o);
    }
    xSemaphoreGive(s_snap_http_mutex);

    char *txt = cJSON_PrintUnformatted(root);
    cJSON_Delete(root);
    if (!txt) return send_json_error(req, "500 Internal Server Error", "oom");
    httpd_resp_set_type(req, "application/json");
    esp_err_t err = httpd_resp_send(req, txt, HTTPD_RESP_USE_STRLEN);
    free(txt);
    return err;
}

static esp_err_t handle_cam_latest(httpd_req_t *req)
{
    xSemaphoreTake(s_snap_http_mutex, portMAX_DELAY);
    if (!bench_runner_copy_cam_snapshot(&s_http_snap)) {
        xSemaphoreGive(s_snap_http_mutex);
        httpd_resp_set_status(req, "204 No Content");
        return httpd_resp_send(req, NULL, 0);
    }

    cJSON *meta = cJSON_CreateObject();
    cJSON_AddNumberToObject(meta, "seq", s_http_snap.seq);
    cJSON_AddNumberToObject(meta, "ts_ms", s_http_snap.ts_ms);
    cJSON_AddStringToObject(meta, "preproc", cam_preproc_name(s_http_snap.preproc));
    cJSON_AddNumberToObject(meta, "got_d", s_http_snap.got_d);
    cJSON_AddNumberToObject(meta, "got_person", s_http_snap.got_person ? 1 : 0);
    cJSON_AddStringToObject(meta, "code", fpga_code_name(s_http_snap.code));
    cJSON_AddNumberToObject(meta, "tries", s_http_snap.tries);
    cJSON_AddNumberToObject(meta, "tx_ms", s_http_snap.tx_ms);
    cJSON_AddNumberToObject(meta, "wait_ms", s_http_snap.wait_ms);
    cJSON_AddBoolToObject(meta, "frame_err", s_http_snap.frame_err);
    cJSON_AddBoolToObject(meta, "crc_ok", s_http_snap.crc_ok);
    cJSON_AddNumberToObject(meta, "raw_w", CAM_RAW_W);
    cJSON_AddNumberToObject(meta, "raw_h", CAM_RAW_H);
    cJSON_AddNumberToObject(meta, "raw_len", CAM_RAW_LEN);
    cJSON_AddNumberToObject(meta, "packed_len", CAM_PACKED64_LEN);

    char *meta_txt = cJSON_PrintUnformatted(meta);
    cJSON_Delete(meta);
    if (!meta_txt) {
        xSemaphoreGive(s_snap_http_mutex);
        return send_json_error(req, "500 Internal Server Error", "oom");
    }

    uint32_t mlen = (uint32_t)strlen(meta_txt);
    uint8_t hdr[8] = {
        'C', 'A', 'M', 'B',
        (uint8_t)(mlen >> 24), (uint8_t)(mlen >> 16),
        (uint8_t)(mlen >> 8),  (uint8_t)(mlen & 0xFFu),
    };

    httpd_resp_set_type(req, "application/octet-stream");
    esp_err_t err = httpd_resp_send_chunk(req, (const char *)hdr, 8);
    if (err == ESP_OK) err = httpd_resp_send_chunk(req, meta_txt, (ssize_t)mlen);
    if (err == ESP_OK) err = httpd_resp_send_chunk(req, (const char *)s_http_snap.raw, CAM_RAW_LEN);
    if (err == ESP_OK) err = httpd_resp_send_chunk(req, (const char *)s_http_snap.packed64, CAM_PACKED64_LEN);
    if (err == ESP_OK) err = httpd_resp_send_chunk(req, NULL, 0);

    free(meta_txt);
    xSemaphoreGive(s_snap_http_mutex);
    return err;
}

static void reboot_timer_cb(void *arg)
{
    (void)arg;
    esp_restart();
}

static esp_err_t send_ota_error(httpd_req_t *req, const char *status, const char *msg)
{
    /* Close socket so unread raw firmware bytes are not parsed as a pipelined request. */
    httpd_resp_set_hdr(req, "Connection", "close");
    return send_json_error(req, status, msg);
}

static esp_err_t handle_ota(httpd_req_t *req)
{
    const esp_partition_t *update = esp_ota_get_next_update_partition(NULL);
    if (!update) {
        return send_ota_error(req, "500 Internal Server Error", "no OTA partition");
    }
    if (req->content_len <= 0 || (size_t)req->content_len > update->size) {
        return send_ota_error(req, "400 Bad Request", "invalid firmware size");
    }

    bench_runner_stop_and_quiesce();
    /* Stop camera DMA task before flash writes to avoid TG1WDT resets during OTA. */
    cam_hw_deinit();

    uint8_t *buf = malloc(4096);
    if (!buf) {
        return send_ota_error(req, "500 Internal Server Error", "oom");
    }

    esp_ota_handle_t ota = 0;
    /* Erase incrementally (4 KB sectors) instead of blocking cache for >3 s. */
    esp_err_t err = esp_ota_begin(update, OTA_WITH_SEQUENTIAL_WRITES, &ota);
    if (err != ESP_OK) {
        free(buf);
        return send_ota_error(req, "500 Internal Server Error", "ota_begin failed");
    }

    int total = 0;
    while (total < req->content_len) {
        int want = MIN(4096, req->content_len - total);
        int n = httpd_req_recv(req, (char *)buf, want);
        if (n <= 0) {
            if (n == HTTPD_SOCK_ERR_TIMEOUT) {
                esp_ota_abort(ota);
                free(buf);
                return send_ota_error(req, "400 Bad Request", "ota recv timeout");
            }
            esp_ota_abort(ota);
            free(buf);
            return send_ota_error(req, "400 Bad Request", "ota recv aborted");
        }
        err = esp_ota_write(ota, buf, (size_t)n);
        if (err != ESP_OK) {
            esp_ota_abort(ota);
            free(buf);
            return send_ota_error(req, "500 Internal Server Error", "ota_write failed");
        }
        total += n;
    }
    free(buf);

    if (total != req->content_len) {
        esp_ota_abort(ota);
        return send_ota_error(req, "400 Bad Request", "truncated firmware");
    }

    err = esp_ota_end(ota);
    if (err != ESP_OK) {
        return send_ota_error(req, "400 Bad Request", "ota_end validation failed");
    }

    err = esp_ota_set_boot_partition(update);
    if (err != ESP_OK) {
        return send_ota_error(req, "500 Internal Server Error", "set_boot_partition failed");
    }

    ESP_LOGI(TAG, "OTA ok (%d bytes) -> %s, rebooting in 300 ms", total, update->label);
    httpd_resp_set_type(req, "application/json");
    httpd_resp_send(req, "{\"ok\":true,\"rebooting\":true}", HTTPD_RESP_USE_STRLEN);

    esp_timer_start_once(s_reboot_timer, 300000);
    return ESP_OK;
}

esp_err_t http_ota_api_start(const http_ota_cfg_t *cfg)
{
    if (!cfg) return ESP_ERR_INVALID_ARG;
    s_cfg = *cfg;
    if (!s_snap_http_mutex) s_snap_http_mutex = xSemaphoreCreateMutex();
    if (!s_reboot_timer) {
        esp_timer_create_args_t targs = {
            .callback = reboot_timer_cb,
            .name = "ota_reboot",
        };
        ESP_ERROR_CHECK(esp_timer_create(&targs, &s_reboot_timer));
    }

    httpd_config_t hc = HTTPD_DEFAULT_CONFIG();
    hc.lru_purge_enable = true;
    hc.stack_size = 8192;
    hc.recv_wait_timeout = 15;
    hc.send_wait_timeout = 15;

    httpd_handle_t srv = NULL;
    esp_err_t err = httpd_start(&srv, &hc);
    if (err != ESP_OK) return err;

    static const httpd_uri_t routes[] = {
        { .uri = "/api/status",     .method = HTTP_GET,  .handler = handle_status },
        { .uri = "/api/mode",       .method = HTTP_POST, .handler = handle_mode },
        { .uri = "/api/results",    .method = HTTP_GET,  .handler = handle_results },
        { .uri = "/api/cam/latest", .method = HTTP_GET,  .handler = handle_cam_latest },
        { .uri = "/ota",            .method = HTTP_POST, .handler = handle_ota },
    };
    for (size_t i = 0; i < sizeof routes / sizeof routes[0]; i++) {
        err = httpd_register_uri_handler(srv, &routes[i]);
        if (err != ESP_OK) return err;
    }
    return ESP_OK;
}
