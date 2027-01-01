/* Telemetry over WiFi: ESP32-CAM SoftAP + tiny HTTP server.
 *
 * The ESP32-CAM has no USB, and the FPGA core board has no serial header
 * either, so once the firmware is flashed the log can be read from a phone /
 * laptop on the SoftAP without a USB-TTL adapter:
 *
 *   WiFi   : CONFIG_SPICAM_WIFI_SSID / CONFIG_SPICAM_WIFI_PASS
 *   http://192.168.4.1/          HTML page (live log + status, auto refresh)
 *   http://192.168.4.1/log       full log text (same lines as UART0)
 *   http://192.168.4.1/status    JSON with bench counters and timings
 *
 * UART0 logging stays active (115200 8N1) so `pio device monitor` still works.
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

/* Install the vprintf hook (log mirror into RAM) before any ESP_LOGI. */
void telemetry_log_init(void);

/* Start SoftAP + HTTP server. Safe to call once from app_main; returns
 * ESP_OK when the AP is up (an error only disables the WiFi page, the
 * firmware keeps running). */
esp_err_t telemetry_start(void);

#if defined(CONFIG_SPICAM_WIFI_MODE_STA)
/* STA mode: join CONFIG_SPICAM_WIFI_SSID and serve the same pages on the
 * DHCP address printed in the log. */
esp_err_t telemetry_start_sta(void);
#endif

/* Optional live counters for /status (call from the frame loop). */
void telemetry_set_mode(const char *mode, int spi_hz);
void telemetry_report_frame(int32_t d, bool person,
                            uint32_t ok, uint32_t fail, uint32_t retries,
                            uint32_t persons);
