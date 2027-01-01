#pragma once
#include "esp_err.h"

typedef struct {
    const char *fw_ver;
    const char *(*get_ip)(void);
    int (*get_rssi)(void);
} http_ota_cfg_t;

esp_err_t http_ota_api_start(const http_ota_cfg_t *cfg);
