#include <stdio.h>
#include <string.h>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_ota_ops.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#include "bench_runner.h"
#include "cam_preproc.h"
#include "fpga_spi.h"
#include "http_ota_api.h"

#if __has_include("local_config.h")
#include "local_config.h"
#else
#error "Copy src/local_config.example.h to src/local_config.h and fill Wi-Fi credentials"
#endif

#if __has_include("build_ver.h")
#include "build_ver.h"
#else
#define BENCH_FW_VER     __DATE__ " " __TIME__
#endif
#define WIFI_GOT_IP_BIT  BIT0

static const char *TAG = "bench_main";
static EventGroupHandle_t s_wifi_ev;
static char s_ip_str[16] = "0.0.0.0";
static bool s_wifi_connected;

static const char *get_ip_str(void)
{
    return s_ip_str;
}

static int get_rssi(void)
{
    wifi_ap_record_t ap;
    if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) return ap.rssi;
    return 0;
}

static void wifi_event_handler(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        s_wifi_connected = false;
        xEventGroupClearBits(s_wifi_ev, WIFI_GOT_IP_BIT);
        ESP_LOGW(TAG, "Wi-Fi disconnected, reconnecting...");
        esp_wifi_connect();
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        const ip_event_got_ip_t *ev = (const ip_event_got_ip_t *)data;
        snprintf(s_ip_str, sizeof s_ip_str, IPSTR, IP2STR(&ev->ip_info.ip));
        s_wifi_connected = true;
        ESP_LOGI(TAG, "Wi-Fi IP: %s", s_ip_str);
        xEventGroupSetBits(s_wifi_ev, WIFI_GOT_IP_BIT);
    }
}

static bool wifi_start_and_wait(uint32_t timeout_ms)
{
    s_wifi_ev = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_t *sta = esp_netif_create_default_wifi_sta();

#if BENCH_USE_STATIC_IP
    ESP_ERROR_CHECK(esp_netif_dhcpc_stop(sta));
    esp_netif_ip_info_t info;
    memset(&info, 0, sizeof info);
    info.ip.addr = esp_ip4addr_aton(BENCH_STATIC_IP);
    info.gw.addr = esp_ip4addr_aton(BENCH_GATEWAY);
    info.netmask.addr = esp_ip4addr_aton(BENCH_NETMASK);
    ESP_ERROR_CHECK(esp_netif_set_ip_info(sta, &info));
#else
    (void)sta;
#endif

    wifi_init_config_t wcfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wcfg));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, &wifi_event_handler, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, &wifi_event_handler, NULL));

    wifi_config_t cfg = { 0 };
    strncpy((char *)cfg.sta.ssid, BENCH_WIFI_SSID, sizeof(cfg.sta.ssid) - 1);
    strncpy((char *)cfg.sta.password, BENCH_WIFI_PASS, sizeof(cfg.sta.password) - 1);
    /* Allow older APs (WPA/WPA2 mixed, TKIP/CCMP, optional PMF, 802.11b/g/n). */
    cfg.sta.threshold.authmode = WIFI_AUTH_WPA_PSK;
    cfg.sta.pmf_cfg.capable = true;
    cfg.sta.pmf_cfg.required = false;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_protocol(WIFI_IF_STA, WIFI_PROTOCOL_11B | WIFI_PROTOCOL_11G | WIFI_PROTOCOL_11N));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &cfg));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));

    EventBits_t bits = xEventGroupWaitBits(s_wifi_ev, WIFI_GOT_IP_BIT, pdFALSE, pdTRUE, pdMS_TO_TICKS(timeout_ms));
    return (bits & WIFI_GOT_IP_BIT) != 0;
}

void app_main(void)
{
    const esp_partition_t *running = esp_ota_get_running_partition();
    esp_ota_img_states_t ota_state = ESP_OTA_IMG_UNDEFINED;
    if (running) esp_ota_get_state_partition(running, &ota_state);
    bool pending_verify = (ota_state == ESP_OTA_IMG_PENDING_VERIFY);

    ESP_LOGI(TAG, "esp32_cam_bench fw='%s' slot=%s pending_verify=%d",
             BENCH_FW_VER, running ? running->label : "?", pending_verify);

    /* 1. NVS */
    esp_err_t nv = nvs_flash_init();
    if (nv == ESP_ERR_NVS_NO_FREE_PAGES || nv == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        nv = nvs_flash_init();
    }
    ESP_ERROR_CHECK(nv);

    /* 2. Wi-Fi STA (always on, rollback if pending-verify fails > 30 s) */
    bool got_ip = wifi_start_and_wait(30000);
    if (!got_ip && pending_verify) {
        ESP_LOGE(TAG, "Wi-Fi failed during pending OTA verify -> rolling back!");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }

    /* 3. HTTP API & /ota server live before touching SPI/camera */
    http_ota_cfg_t hcfg = {
        .fw_ver = BENCH_FW_VER,
        .get_ip = get_ip_str,
        .get_rssi = get_rssi,
    };
    esp_err_t herr = http_ota_api_start(&hcfg);
    if (herr != ESP_OK && pending_verify) {
        ESP_LOGE(TAG, "HTTP server failed during pending OTA verify -> rolling back!");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
    ESP_ERROR_CHECK(herr);

    /* 4. Light SPI + camera init (camera failure does not kill /ota or test1) */
    esp_err_t serr = fpga_spi_init();
    if (serr != ESP_OK) {
        ESP_LOGE(TAG, "fpga_spi_init failed: %s", esp_err_to_name(serr));
    }
    esp_err_t cerr = cam_hw_init();
    bool cam_ok = (cerr == ESP_OK);
    if (!cam_ok) {
        ESP_LOGW(TAG, "cam_hw_init failed (%s) — Test 2 disabled, Test 1/OTA active", esp_err_to_name(cerr));
    }
    ESP_LOGI(TAG, "ready: ip=%s slot=%s spi_rdy=%d cam_ok=%d",
             s_ip_str, running ? running->label : "?", fpga_read_rdy_pin(), cam_ok);

    /* 5. Bench runner (starts in IDLE) */
    ESP_ERROR_CHECK(bench_runner_init(cam_ok));

    /* 6. Confirm OTA image valid only after 10 s stable uptime with IP + HTTP alive */
    if (pending_verify) {
        ESP_LOGI(TAG, "pending verify: waiting 10 s stability window");
        bool stable = true;
        for (int i = 0; i < 10; i++) {
            vTaskDelay(pdMS_TO_TICKS(1000));
            if (!s_wifi_connected) stable = false;
        }
        if (stable) {
            esp_ota_mark_app_valid_cancel_rollback();
            ESP_LOGI(TAG, "OTA image marked VALID");
        } else {
            ESP_LOGE(TAG, "Wi-Fi unstable during verify window -> rolling back!");
            esp_ota_mark_app_invalid_rollback_and_reboot();
        }
    }
}
