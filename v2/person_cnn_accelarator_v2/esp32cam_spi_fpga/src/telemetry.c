#include "telemetry.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_event.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

static const char *TAG = "telem";

/* -------------------------------------------------------------------------
 * Log mirror: every ESP_LOG / printf line goes both to UART0 (original
 * vprintf) and into a RAM ring buffer that /log and the HTML page read.
 * ------------------------------------------------------------------------- */
#define TELEM_RING_SIZE 8192

static char s_ring[TELEM_RING_SIZE];
static size_t s_head;   /* next write index */
static size_t s_len;    /* valid bytes, saturates at TELEM_RING_SIZE */
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static vprintf_like_t s_orig_vprintf;

static void ring_push(const char *p, size_t n)
{
    if (n == 0) return;
    portENTER_CRITICAL(&s_mux);
    for (size_t i = 0; i < n; i++) {
        s_ring[s_head] = p[i];
        s_head = (s_head + 1) % TELEM_RING_SIZE;
        if (s_len < TELEM_RING_SIZE) s_len++;
    }
    portEXIT_CRITICAL(&s_mux);
}

static size_t ring_copy(char *dst, size_t cap)
{
    portENTER_CRITICAL(&s_mux);
    size_t n = s_len < cap ? s_len : cap;
    size_t start = (s_head + TELEM_RING_SIZE - s_len) % TELEM_RING_SIZE;
    size_t first = TELEM_RING_SIZE - start;
    if (first > n) first = n;
    memcpy(dst, &s_ring[start], first);
    if (n > first) memcpy(dst + first, &s_ring[0], n - first);
    portEXIT_CRITICAL(&s_mux);
    return n;
}

static int telemetry_vprintf(const char *fmt, va_list args)
{
    char buf[256];
    va_list copy;
    va_copy(copy, args);
    int n = vsnprintf(buf, sizeof buf, fmt, copy);
    va_end(copy);
    if (n > 0) {
        size_t m = (size_t)n < sizeof buf ? (size_t)n : sizeof buf - 1;
        ring_push(buf, m);
    }
    if (s_orig_vprintf) return s_orig_vprintf(fmt, args);
    return vprintf(fmt, args);
}

void telemetry_log_init(void)
{
    if (s_orig_vprintf == NULL) s_orig_vprintf = esp_log_set_vprintf(telemetry_vprintf);
}

/* -------------------------------------------------------------------------
 * Live status (written by the frame loop, read by /status)
 * ------------------------------------------------------------------------- */
typedef struct {
    char     mode[16];
    int      spi_hz;
    int32_t  last_d;
    bool     last_person;
    uint32_t ok, fail, retries, persons;
} telem_stats_t;

static volatile telem_stats_t s_stats;

void telemetry_set_mode(const char *mode, int spi_hz)
{
    strncpy(s_stats.mode, mode, sizeof s_stats.mode - 1);
    s_stats.mode[sizeof s_stats.mode - 1] = '\0';
    s_stats.spi_hz = spi_hz;
}

void telemetry_report_frame(int32_t d, bool person,
                            uint32_t ok, uint32_t fail, uint32_t retries,
                            uint32_t persons)
{
    s_stats.last_d = d;
    s_stats.last_person = person;
    s_stats.ok = ok;
    s_stats.fail = fail;
    s_stats.retries = retries;
    s_stats.persons = persons;
}

/* -------------------------------------------------------------------------
 * HTTP handlers
 * ------------------------------------------------------------------------- */
static const char s_page[] =
    "<!doctype html><html><head><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>SPICAM telemetry</title>"
    "<style>body{font-family:monospace;margin:1em;background:#111;color:#ddd}"
    "pre{white-space:pre-wrap;font-size:13px}#st{color:#8f8}</style></head>"
    "<body><h3>SPICAM bench telemetry</h3><div id=st>...</div>"
    "<pre id=log></pre><script>"
    "async function tick(){try{"
    "let s=await(await fetch('/status')).json();"
    "document.getElementById('st').textContent=JSON.stringify(s);"
    "let t=await(await fetch('/log')).text();"
    "let p=document.getElementById('log');"
    "let atBottom=p.scrollTop+p.clientHeight>=p.scrollHeight-20;"
    "p.textContent=t;if(atBottom)p.scrollTop=p.scrollHeight;"
    "}catch(e){document.getElementById('st').textContent='no link: '+e}}"
    "tick();setInterval(tick,1000);</script></body></html>";

static esp_err_t h_root(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    return httpd_resp_send(req, s_page, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t h_log(httpd_req_t *req)
{
    char *buf = malloc(TELEM_RING_SIZE);
    if (!buf) return httpd_resp_send_500(req);
    size_t n = ring_copy(buf, TELEM_RING_SIZE);
    httpd_resp_set_type(req, "text/plain; charset=utf-8");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    /* chunked: the bench log is longer than the 4 KB header block */
    int off = 0;
    esp_err_t err = ESP_OK;
    while (off < (int)n) {
        int chunk = (int)n - off;
        if (chunk > 2048) chunk = 2048;
        err = httpd_resp_send_chunk(req, buf + off, chunk);
        if (err != ESP_OK) { free(buf); return err; }
        off += chunk;
    }
    err = httpd_resp_send_chunk(req, NULL, 0);
    free(buf);
    return err;
}

static esp_err_t h_status(httpd_req_t *req)
{
    char buf[320];
    int n = snprintf(buf, sizeof buf,
                     "{\"mode\":\"%s\",\"spi_hz\":%d,\"uptime_s\":%lld,"
                     "\"heap_free\":%u,\"ok\":%lu,\"fail\":%lu,"
                     "\"retries\":%lu,\"persons\":%lu,\"last_d\":%ld,"
                     "\"last_person\":%s}\n",
                     (const char *)s_stats.mode, s_stats.spi_hz,
                     (long long)(esp_timer_get_time() / 1000000),
                     (unsigned)esp_get_free_heap_size(),
                     (unsigned long)s_stats.ok, (unsigned long)s_stats.fail,
                     (unsigned long)s_stats.retries, (unsigned long)s_stats.persons,
                     (long)s_stats.last_d, s_stats.last_person ? "true" : "false");
    httpd_resp_set_type(req, "application/json");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_send(req, buf, n);
}

/* ---- AP diagnostics: log every WiFi event the SoftAP produces ---- */
static void ap_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base != WIFI_EVENT) return;
    switch (id) {
    case WIFI_EVENT_AP_START:
        ESP_LOGI(TAG, "AP started");
        break;
    case WIFI_EVENT_AP_STOP:
        ESP_LOGW(TAG, "AP stopped");
        break;
    case WIFI_EVENT_AP_STACONNECTED: {
        wifi_event_ap_staconnected_t *ev = (wifi_event_ap_staconnected_t *)data;
        ESP_LOGI(TAG, "client joined %02x:%02x:%02x:%02x:%02x:%02x aid=%d",
                 ev->mac[0], ev->mac[1], ev->mac[2], ev->mac[3], ev->mac[4], ev->mac[5],
                 ev->aid);
        break;
    }
    case WIFI_EVENT_AP_STADISCONNECTED: {
        wifi_event_ap_stadisconnected_t *ev = (wifi_event_ap_stadisconnected_t *)data;
        ESP_LOGI(TAG, "client left %02x:%02x:%02x:%02x:%02x:%02x aid=%d",
                 ev->mac[0], ev->mac[1], ev->mac[2], ev->mac[3], ev->mac[4], ev->mac[5],
                 ev->aid);
        break;
    }
    default:
        ESP_LOGI(TAG, "wifi event %d", (int)id);
        break;
    }
}

static const char *auth_name(wifi_auth_mode_t m)
{
    switch (m) {
    case WIFI_AUTH_OPEN:       return "OPEN";
    case WIFI_AUTH_WPA2_PSK:   return "WPA2";
    case WIFI_AUTH_WPA_WPA2_PSK: return "WPA/WPA2";
    default:                   return "other";
    }
}

static httpd_uri_t s_uris[] = {
    { .uri = "/",       .method = HTTP_GET, .handler = h_root   },
    { .uri = "/log",    .method = HTTP_GET, .handler = h_log    },
    { .uri = "/status", .method = HTTP_GET, .handler = h_status },
};

esp_err_t telemetry_start(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        err = nvs_flash_init();
    }
    if (err != ESP_OK) {
        /* WiFi still works without NVS for a plain AP; keep going. */
        ESP_LOGW(TAG, "nvs: %s (continuing)", esp_err_to_name(err));
    }

    err = esp_netif_init();
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "esp_netif_init: %s", esp_err_to_name(err));
        return err;
    }
    err = esp_event_loop_create_default();
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "event loop: %s", esp_err_to_name(err));
        return err;
    }

    esp_netif_create_default_wifi_ap();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_wifi_init: %s", esp_err_to_name(err));
        return err;
    }
    esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, ap_event, NULL, NULL);

    wifi_config_t wc = {0};
    const char *ssid = CONFIG_SPICAM_WIFI_SSID;
    const char *pass = CONFIG_SPICAM_WIFI_PASS;
    strncpy((char *)wc.ap.ssid, ssid, sizeof wc.ap.ssid);
    wc.ap.ssid_len = strlen((char *)wc.ap.ssid);
#if defined(CONFIG_SPICAM_WIFI_AUTH_OPEN)
    wc.ap.authmode = WIFI_AUTH_OPEN;
    (void)pass;
#else
    if (strlen(pass) >= 8) {
        strncpy((char *)wc.ap.password, pass, sizeof wc.ap.password);
        wc.ap.authmode = WIFI_AUTH_WPA2_PSK;
    } else {
        wc.ap.authmode = WIFI_AUTH_OPEN;
    }
#endif
#if defined(CONFIG_SPICAM_WIFI_MODE_AP)
    wc.ap.channel = CONFIG_SPICAM_WIFI_CHANNEL;
#else
    wc.ap.channel = 1;
#endif
#if defined(CONFIG_SPICAM_WIFI_MODE_AP)
    wc.ap.max_connection = CONFIG_SPICAM_WIFI_MAX_STA;
#else
    wc.ap.max_connection = 2;
#endif

    err = esp_wifi_set_mode(WIFI_MODE_AP);
    if (err != ESP_OK) { ESP_LOGE(TAG, "set_mode: %s", esp_err_to_name(err)); return err; }
    err = esp_wifi_set_config(WIFI_IF_AP, &wc);
    if (err != ESP_OK) { ESP_LOGE(TAG, "set_config: %s", esp_err_to_name(err)); return err; }

    /* Prove what the driver actually accepted before starting the radio. */
    wifi_config_t chk = {0};
    if (esp_wifi_get_config(WIFI_IF_AP, &chk) == ESP_OK) {
        ESP_LOGI(TAG, "AP config ssid=\"%s\" auth=%s ch=%u max_sta=%u",
                 (char *)chk.ap.ssid, auth_name(chk.ap.authmode),
                 (unsigned)chk.ap.channel, (unsigned)chk.ap.max_connection);
    }

    err = esp_wifi_set_bandwidth(WIFI_IF_AP, WIFI_BW_HT20);
    if (err != ESP_OK) ESP_LOGW(TAG, "set_bandwidth: %s", esp_err_to_name(err));
    esp_wifi_set_ps(WIFI_PS_NONE);
#if defined(CONFIG_SPICAM_WIFI_TX_POWER)
    {
        int8_t dbm = (int8_t)CONFIG_SPICAM_WIFI_TX_POWER;
        err = esp_wifi_set_max_tx_power(dbm);
        if (err != ESP_OK) ESP_LOGW(TAG, "tx_power: %s", esp_err_to_name(err));
        else ESP_LOGI(TAG, "tx power %d dBm", (int)dbm);
    }
#endif

    err = esp_wifi_start();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_wifi_start: %s", esp_err_to_name(err));
        return err;
    }
    wifi_mode_t mode = WIFI_MODE_NULL;
    if (esp_wifi_get_mode(&mode) == ESP_OK) {
        ESP_LOGI(TAG, "wifi mode now %d (2 = AP)", (int)mode);
    }

    httpd_config_t hc = HTTPD_DEFAULT_CONFIG();
    hc.lru_purge_enable = true;
    hc.stack_size = 6144;
    httpd_handle_t server = NULL;
    err = httpd_start(&server, &hc);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "httpd: %s", esp_err_to_name(err));
        return err;
    }
    for (size_t i = 0; i < sizeof s_uris / sizeof s_uris[0]; i++) {
        httpd_register_uri_handler(server, &s_uris[i]);
    }

    ESP_LOGI(TAG, "WiFi AP \"%s\" %s, log: http://192.168.4.1/", ssid,
             wc.ap.authmode == WIFI_AUTH_OPEN ? "(open)" : "(WPA2)");
    return ESP_OK;
}

/* ---- optional STA mode: telemetry goes to an existing WiFi network ---- */
#if defined(CONFIG_SPICAM_WIFI_MODE_STA)
static volatile bool s_got_ip;
static volatile esp_ip4_addr_t s_ip;

static void sta_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        vTaskDelay(pdMS_TO_TICKS(1000));
        esp_wifi_connect();
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *ev = (ip_event_got_ip_t *)data;
        s_ip = ev->ip_info.ip;
        s_got_ip = true;
        ESP_LOGI(TAG, "WiFi STA connected, log: http://" IPSTR "/",
                 IP2STR(&ev->ip_info.ip));
    }
}

esp_err_t telemetry_start_sta(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    if (err != ESP_OK) return err;

    ESP_ERROR_CHECK(esp_netif_init());
    err = esp_event_loop_create_default();
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) return err;
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) return err;
    esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, sta_event, NULL, NULL);
    esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP, sta_event, NULL, NULL);

    wifi_config_t wc = {0};
    strncpy((char *)wc.sta.ssid, CONFIG_SPICAM_WIFI_SSID, sizeof wc.sta.ssid);
    strncpy((char *)wc.sta.password, CONFIG_SPICAM_WIFI_PASS, sizeof wc.sta.password);
    wc.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());

    httpd_config_t hc = HTTPD_DEFAULT_CONFIG();
    hc.lru_purge_enable = true;
    hc.stack_size = 6144;
    httpd_handle_t server = NULL;
    err = httpd_start(&server, &hc);
    if (err != ESP_OK) return err;
    for (size_t i = 0; i < sizeof s_uris / sizeof s_uris[0]; i++) {
        httpd_register_uri_handler(server, &s_uris[i]);
    }
    ESP_LOGI(TAG, "WiFi STA joining \"%s\" (IP will be logged when connected)",
             CONFIG_SPICAM_WIFI_SSID);
    /* Do not block the frame loop: keep trying in the background. */
    while (!s_got_ip) vTaskDelay(pdMS_TO_TICKS(200));
    return ESP_OK;
}
#endif
