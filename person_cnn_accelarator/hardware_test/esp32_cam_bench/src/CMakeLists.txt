idf_component_register(
    SRCS "app_main.c" "fpga_spi.c" "cam_preproc.c" "bench_runner.c" "http_ota_api.c"
    INCLUDE_DIRS "."
    REQUIRES driver esp_timer esp_rom esp_wifi esp_event esp_netif nvs_flash esp_http_server app_update esp_psram cjson esp32-camera
)
