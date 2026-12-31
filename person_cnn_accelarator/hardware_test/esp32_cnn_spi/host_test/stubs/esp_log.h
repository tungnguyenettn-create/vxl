#pragma once
#include <stdio.h>
#include <stdlib.h>
#define ESP_LOGI(t, f, ...) printf("I (%s) " f "\n", t, ##__VA_ARGS__)
#define ESP_LOGW(t, f, ...) printf("W (%s) " f "\n", t, ##__VA_ARGS__)
#define ESP_LOGE(t, f, ...) printf("E (%s) " f "\n", t, ##__VA_ARGS__)
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERROR_CHECK(x) do { if ((x) != ESP_OK) { printf("ESP_ERROR_CHECK failed\n"); exit(9); } } while (0)
