/* Copy to src/local_config.h (gitignored) and fill in your Wi-Fi credentials. */
#pragma once

#define BENCH_WIFI_SSID      "YOUR_WIFI_SSID"
#define BENCH_WIFI_PASS      "YOUR_WIFI_PASSWORD"

/* Optional static IP so the address stays fixed across OTA reboots. */
#define BENCH_USE_STATIC_IP  0
#define BENCH_STATIC_IP      "192.168.1.50"
#define BENCH_GATEWAY        "192.168.1.1"
#define BENCH_NETMASK        "255.255.255.0"
