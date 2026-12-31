# ESP32-CAM OTA Test Bench — Firmware Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the disposable, self-contained AI-Thinker ESP32-CAM firmware in `person_cnn_accelarator/hardware_test/esp32_cam_bench/` using PlatformIO (`espidf`) with 5-wire `spi_result_ready` SPI, 20 v2 golden images, OV2640 QQVGA grayscale capture, HTTP JSON/binary API, and safe dual-slot OTA with auto-rollback.

**Architecture:** Single self-contained PlatformIO ESP-IDF project (`src/` instead of `main/` to match PlatformIO defaults) exposing the 5 HTTP endpoints fixed by the spec. Pure-C modules (`cnn_proto.h`, `fpga_spi.c`, `cam_preproc.c`, `bench_runner.c`) are decoupled from hardware/Wi-Fi so every core state machine and timing rule is verified via `gcc` host tests before flashing the board. The companion PC CLI (`tools/bench.py`) is planned separately in `docs/superpowers/plans/2027-01-01-esp32-cam-bench-pc-tool.md`.

**Tech Stack:** PlatformIO Core 6.2.0 (`/home/void-dreamers/.local/bin/pio`), `espressif32` platform with `framework = espidf` (ESP-IDF v5.3.x), `espressif/esp32-camera`, `esp_http_server`, `esp_ota_ops`, `cJSON`, `gcc` (host tests), Python 3 stdlib + `unittest` + `numpy` (`gen_golden_v2.py`).

**Spec:** `docs/superpowers/specs/2026-12-31-esp32-cam-fpga-test-bench-design.md`

## Global Constraints

- Directory scope: create everything under `person_cnn_accelarator/hardware_test/esp32_cam_bench/`; do **not** modify RTL FPGA or `person_cnn_accelarator/hardware_test/esp32_cnn_spi/`.
- PlatformIO environment: run `pio` with `PLATFORMIO_CORE_DIR=/media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/platformio` (`espressif32` packages are not yet installed; first `pio run` requires network access to download `espressif32` and `espressif/esp32-camera`).
- Layout adaptation from spec: PlatformIO `espidf` uses `src/` (`src/CMakeLists.txt`, `src/idf_component.yml`, `src/local_config.h`, ...) plus top-level `platformio.ini` and `CMakeLists.txt`. All other filenames match the spec.
- Hardware wiring (5 wires + common 5V/GND, 3.3V logic): `GPIO14`=`spi_sck`, `GPIO13`=`spi_mosi`, `GPIO12`=`spi_miso`, `GPIO15`=`spi_cs`, `GPIO2`=`spi_result_ready`. Do not wire `spi_busy` or `rst_n`. Leave `GPIO16` free (PSRAM) and never drive `GPIO4` (white flash LED).
- Model & protocol: **v2**, `T = 12912`, `person = (D > 12912)`, `SPI2_HOST` (HSPI), Mode 0, MSB first, `2.5 MHz`, `SPI_DMA_DISABLED`, manual CS, `CS_GAP_US = 1`, `GUARD_US = 6`, `RESULT_TIMEOUT_MS = 50`, `MAX_FRAME_TRIES = 3`, boot-only `prepare_idle` poll window `25 ms`.
- Flash layout (4 MB, no `factory` partition): `nvs` `0x009000` (`0x006000`), `otadata` `0x00F000` (`0x002000`), `phy_init` `0x011000` (`0x001000`), `ota_0` `0x020000` (`0x1E0000`), `ota_1` `0x200000` (`0x1E0000`). Enable `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`, `CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y`, `CONFIG_FREERTOS_HZ=1000`, PSRAM enabled.
- Wi-Fi & OTA safety: always on (`WIFI_PS_NONE`), no SoftAP provisioning, credentials in gitignored `src/local_config.h` (with `#error` if missing); boot order `NVS → Wi-Fi STA → HTTP server → light SPI/camera init`; wait `10 s` stable uptime with IP + HTTP server alive before `esp_ota_mark_app_valid_cancel_rollback()`; if Wi-Fi fails > `30 s` during pending-verify boot, call `esp_ota_mark_app_invalid_rollback_and_reboot()`.
- HTTP API contract (shared with PC plan): `GET /api/status` (lowercase `ota_state`: `"valid"`, `"pending_verify"`, `"invalid"`, `"aborted"`, `"undefined"`), `POST /api/mode`, `GET /api/results?since=<seq>`, `GET /api/cam/latest` (binary `"CAMB"` + `uint32 BE meta_len` + JSON + `19200 B` raw gray + `2048 B` packed `64×64` 4-bit low-nibble-even, or `204` if empty), `POST /ota` (raw binary body, stops active test, replies `200 {"ok":true,"rebooting":true}` then reboots after `~300 ms`).

## Review Focus

1. Truncated/invalid OTA body or mid-upload drop on `POST /ota` → returns `400`/`500` JSON, aborts OTA handle without calling `esp_ota_set_boot_partition()`, and keeps HTTP server serving (Task 5).
2. ESP32 reboots while FPGA is mid-compute (no `spi_busy` wire) → first `prepare_idle()` polls `GPIO2` up to `25 ms`, drains the rising 48-bit packet + `6 µs` guard so the next `0xA5` header is not silently ignored in `T_RES` (Task 2).
3. `spi_result_ready` stuck HIGH (shorted/miswired pin) → returns `RDY_STUCK_HIGH` immediately with no hang and no retries (Task 2).
4. Flat/dark camera frame (all identical pixels, e.g., covered lens) in `topcut_norm` → integer contrast stretch must not divide by zero or overflow `uint8_t` (Task 3).
5. `POST /api/mode` with `jitter_ms >= interval_ms`, `interval_ms < 50`, unknown `mode`, or malformed JSON → returns HTTP `400` JSON without underflowing wait intervals or crashing (Task 4 & Task 5).

## File Structure

- `person_cnn_accelarator/hardware_test/esp32_cam_bench/platformio.ini` — PlatformIO `esp32cam` + `espidf` build/upload config
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/CMakeLists.txt` — ESP-IDF top-level project file
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/partitions_ota.csv` — 4 MB dual-OTA partition table
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/sdkconfig.defaults` — ESP32 target, 4 MB, PSRAM, rollback, 1 kHz tick
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/CMakeLists.txt` — registers firmware sources and IDF components
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/idf_component.yml` — pulls `espressif/esp32-camera`
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/local_config.example.h` — template for Wi-Fi SSID/password/optional static IP
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cnn_proto.h` — verbatim copy of `esp32_cnn_spi/main/cnn_proto.h`
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/gen_golden_v2.py` — generates `src/golden_v2.h` and cross-checks `webcam_opt/v2_infer.py`
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/golden_v2.h` — generated 20-image v2 golden table (`40 KB`)
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/fpga_spi.h`, `src/fpga_spi.c` — 5-wire HSPI driver using `spi_result_ready`
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.h`, `src/cam_preproc.c` — pure-C preprocessing + OV2640 QQVGA capture
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/bench_runner.h`, `src/bench_runner.c` — `IDLE`/`TEST1`/`TEST2` state machine, 64-entry ring buffer, atomic snapshot
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/http_ota_api.h`, `src/http_ota_api.c` — 5 HTTP endpoints + safe OTA streaming
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/app_main.c` — Wi-Fi STA, safe boot ordering, rollback confirmation
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_gen_golden_v2.py` — `unittest` checks for golden generator
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_proto_and_spi.c` — host simulation for 5-wire `fpga_spi.c`
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_cam_preproc.c` — host checks for `baseline` and `topcut_norm`
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_runner.c` — host checks for ring buffer, validation, jitter, atomic snapshot
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/run_host_tests.sh` — single command running all firmware host tests
- `.gitignore` — ignore `esp32_cam_bench/src/local_config.h`, `.pio/`, `build/`, `managed_components/`, `sdkconfig`

---

### Task 1: Project Scaffold, Config Files, and `gen_golden_v2.py`

**Files:**
- Modify: `.gitignore`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/platformio.ini`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/CMakeLists.txt`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/partitions_ota.csv`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/sdkconfig.defaults`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/CMakeLists.txt`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/idf_component.yml`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/local_config.example.h`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cnn_proto.h` (copy verbatim from `person_cnn_accelarator/hardware_test/esp32_cnn_spi/main/cnn_proto.h`)
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/gen_golden_v2.py`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/golden_v2.h` (generated)
- Test: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_gen_golden_v2.py`

**Interfaces:**
- Produces:
  - `src/golden_v2.h` exporting:
    - `#define GOLDEN_V2_W 64`, `#define GOLDEN_V2_H 64`, `#define GOLDEN_V2_PIXELS 4096`, `#define GOLDEN_V2_PACKED_LEN 2048`, `#define GOLDEN_V2_COUNT 20`, `#define GOLDEN_V2_THRESH 12912`
    - `static const char *const GOLDEN_V2_NAMES[GOLDEN_V2_COUNT]`
    - `static const int32_t GOLDEN_V2_EXPECTED_D[GOLDEN_V2_COUNT]`
    - `static const uint8_t GOLDEN_V2_EXPECTED_PERSON[GOLDEN_V2_COUNT]`
    - `static const uint8_t GOLDEN_V2_PACKED[GOLDEN_V2_COUNT][GOLDEN_V2_PACKED_LEN]`
  - `tools/gen_golden_v2.py`: `DEFAULT_NAMES` (20 names from spec Section 5.5), `pack_4bit(pixels: list[int]) -> bytes`, `check_one_vector(golden_dir: str, name: str, model=None, expected_d_override=None) -> tuple[bytes, int, int]`, `generate_header(golden_dir: str, out_path: str, verify_infer: bool = True) -> dict`

- [ ] **Step 1: Write `.gitignore` entries and project config files**

Append to `.gitignore`:
```gitignore
# ESP32-CAM disposable test bench
**/esp32_cam_bench/.pio/
**/esp32_cam_bench/build/
**/esp32_cam_bench/src/local_config.h
**/esp32_cam_bench/managed_components/
**/esp32_cam_bench/sdkconfig
```

Create `platformio.ini`:
```ini
[env:esp32cam]
platform = espressif32
board = esp32cam
framework = espidf
board_build.partitions = partitions_ota.csv
board_build.flash_size = 4MB
monitor_speed = 115200
upload_speed = 460800
```

Create `CMakeLists.txt` (`cmake_minimum_required(VERSION 3.16)`, `include($ENV{IDF_PATH}/tools/cmake/project.cmake)`, `project(esp32_cam_bench)`), `partitions_ota.csv` with the exact offsets/sizes from Global Constraints, `sdkconfig.defaults` (`CONFIG_IDF_TARGET="esp32"`, `CONFIG_FREERTOS_HZ=1000`, `CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y`, `CONFIG_PARTITION_TABLE_CUSTOM=y`, `CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="partitions_ota.csv"`, `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`, `CONFIG_SPIRAM=y`, `CONFIG_SPIRAM_ALLOW_BSS_SEG_EXTERNAL_MEMORY=y`, `CONFIG_ESP_HTTP_SERVER_ENABLE_ERROR_HANDLER=y`), `src/idf_component.yml` (`espressif/esp32-camera: "^2.0.10"`), `src/local_config.example.h` (defines `BENCH_WIFI_SSID`, `BENCH_WIFI_PASS`, `BENCH_USE_STATIC_IP 0`, `BENCH_STATIC_IP`, `BENCH_GATEWAY`, `BENCH_NETMASK`), and copy `esp32_cnn_spi/main/cnn_proto.h` to `src/cnn_proto.h`.

Create initial `src/CMakeLists.txt` registering `app_main.c`, `fpga_spi.c`, `cam_preproc.c`, `bench_runner.c`, `http_ota_api.c` with `INCLUDE_DIRS "."` and `REQUIRES driver esp_timer esp_rom esp_wifi esp_event esp_netif nvs_flash esp_http_server app_update esp_psram json esp32-camera`.

- [ ] **Step 2: Write the failing test `host_test/test_gen_golden_v2.py`**

```python
import os
import re
import sys
import tempfile
import unittest

BENCH_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DIR = os.path.abspath(os.path.join(BENCH_DIR, "..", "..", ".."))
sys.path.insert(0, os.path.join(BENCH_DIR, "tools"))

import gen_golden_v2 as gen


class TestGenGoldenV2(unittest.TestCase):
    def test_pack_4bit_low_nibble_even(self):
        self.assertEqual(gen.pack_4bit([0x3, 0xC, 0xF, 0x0]), bytes([0xC3, 0x0F]))

    def test_default_20_images_match_v2_infer_and_spec(self):
        gdir = os.path.join(REPO_DIR, "v2", "person_cnn_accelarator_v2", "golden_output_mem")
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "golden_v2.h")
            meta = gen.generate_header(gdir, out, verify_infer=True)
            self.assertEqual(meta["count"], 20)
            self.assertEqual(meta["pos"], 7)
            self.assertEqual(meta["neg"], 13)
            self.assertEqual(meta["mismatch"], 0)
            text = open(out, encoding="utf-8").read()
            self.assertIn("#define GOLDEN_V2_THRESH 12912", text)
            self.assertIn('"edge14_sparse_1pct_15"', text)
            self.assertIn("13504", text)
            self.assertIn("101376", text)
            self.assertIn("-48384", text)
            self.assertEqual(len(re.findall(r"0x[0-9a-fA-F]{2}", text)), 20 * 2048)

    def test_detects_mismatch_when_expected_d_corrupted(self):
        gdir = os.path.join(REPO_DIR, "v2", "person_cnn_accelarator_v2", "golden_output_mem")
        with self.assertRaises(ValueError):
            gen.check_one_vector(gdir, "rnd00", expected_d_override=-999)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_gen_golden_v2.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'gen_golden_v2'`

- [ ] **Step 4: Implement `tools/gen_golden_v2.py` and generate `src/golden_v2.h`**

In `tools/gen_golden_v2.py`:
- `DEFAULT_NAMES`: exact 20 names from spec Section 5.5 (`edge00_all_zero`, `edge01_all_max_15`, `edge14_sparse_1pct_15`, `real_pos00`, `real_pos02`, `real_pos03`, `real_pos05`, `real_pos08`, `real_pos09`, `rnd00`..`rnd10`).
- Read `<name>_in.mem` (4096 hex nibbles `0..f`) and `<name>_fc.mem` (signed 32-bit `D` is the **last** non-empty line, line 32).
- `pack_4bit(pixels)`: validate even length and values in `0..15`, emit `pixels[i] | (pixels[i+1] << 4)`.
- `check_one_vector(golden_dir, name, model=None, expected_d_override=None)`: loads `webcam_opt/v2_infer.py` (`load_weights()`, `forward()`), raises `ValueError` if `D_inf != D_mem`.
- `generate_header(golden_dir, out_path, verify_infer=True)`: writes `src/golden_v2.h` matching the Interfaces block and returns `{"count", "pos", "neg", "mismatch"}`.
- CLI `__main__`: defaults `--golden-dir v2/person_cnn_accelarator_v2/golden_output_mem` and `--out person_cnn_accelarator/hardware_test/esp32_cam_bench/src/golden_v2.h`.

Generate `src/golden_v2.h`:
Run: `python3 person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/gen_golden_v2.py`

- [ ] **Step 5: Run test to verify it passes**

Run: `python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_gen_golden_v2.py -v`
Expected: PASS (3/3 tests OK; 20 images, 7 pos, 13 neg, 0 mismatch)

- [ ] **Step 6: Commit**

```bash
git add -- .gitignore person_cnn_accelarator/hardware_test/esp32_cam_bench
git commit -m "feat(bench): scaffold PlatformIO ESP32-CAM OTA project and golden v2 generator"
```

---

### Task 2: 5-Wire HSPI Driver (`fpga_spi`) Using `spi_result_ready`

**Files:**
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/fpga_spi.h`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/fpga_spi.c`
- Test: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_proto_and_spi.c`

**Interfaces:**
- Consumes: `src/cnn_proto.h` (`CNN_HEADER`, `cnn_pixel`, `cnn_build_pixel_packet`, `cnn_parse_readback`, `cnn_readback_t`)
- Produces (`src/fpga_spi.h`):
  - Pins: `FPGA_PIN_SCK 14`, `FPGA_PIN_MOSI 13`, `FPGA_PIN_MISO 12`, `FPGA_PIN_CS 15`, `FPGA_PIN_RDY 2`
  - Constants: `FPGA_SPI_HZ 2500000`, `FPGA_CS_GAP_US 1`, `FPGA_GUARD_US 6`, `FPGA_BOOT_WAIT_MS 25`, `FPGA_RESULT_TIMEOUT_MS 50`, `FPGA_MAX_FRAME_TRIES 3`, `FPGA_RETRY_GAP_MS 5`
  - `typedef enum { FPGA_RUN_OK = 0, FPGA_RUN_MISMATCH, FPGA_RUN_FRAME_ERR, FPGA_RUN_TIMEOUT, FPGA_RUN_BAD_PACKET, FPGA_RUN_SPI, FPGA_RUN_RDY_STUCK_HIGH } fpga_run_code_t;`
  - `typedef struct { fpga_run_code_t code; fpga_run_code_t first_code; int tries; int32_t result; bool person; bool frame_err; bool crc_ok; bool reserved_ok; uint32_t tx_ms; uint32_t wait_ms; uint8_t raw_rx[6]; } fpga_frame_result_t;`
  - `const char *fpga_code_name(fpga_run_code_t c);`
  - `esp_err_t fpga_spi_init(void);`
  - `fpga_run_code_t fpga_prepare_idle(bool boot_wait);`
  - `fpga_frame_result_t fpga_run_frame(const uint8_t packed_img[2048], bool check_expected, int32_t exp_d, bool exp_person);`
  - `int fpga_read_rdy_pin(void);`

- [ ] **Step 1: Write the failing host test `host_test/test_proto_and_spi.c`**

Build a self-contained behavioral mock FPGA implementing the stubs from `../esp32_cnn_spi/host_test/stubs/` (include via `-I../esp32_cnn_spi/host_test/stubs` so `esp32_cnn_spi/` stays untouched). Track virtual time (`esp_timer_get_time`, `esp_rom_delay_us`, `vTaskDelay`), enforce `CS` setup/hold/high `>= 1 us` and `T_GAP` guard `>= 2 us` after 48-bit readback, and verify these 8 scenarios:
1. `test_normal_frame_ok`: valid `D = 101376, person = 1`, `code == FPGA_RUN_OK`, `tries == 1`, `crc_ok && reserved_ok && !frame_err`, `tx_ms` / `wait_ms` populated.
2. `test_d_zero_crc_39_accepted`: genuine `D = 0` packet with `crc8 = 0x39` returns `FPGA_RUN_OK`.
3. `test_boot_drain_stale_rdy_high`: `PIN_RDY == 1` before first frame → `fpga_prepare_idle(true)` issues one 48-bit dummy read + `>= 6 us` guard, clears `T_RES`, and next frame passes on `tries == 1`.
4. `test_boot_wait_mid_compute`: `PIN_RDY` starts `0` at boot and rises at `t = 12 ms` (within `25 ms` window) → `fpga_prepare_idle(true)` catches it, drains 48 bits + guard, returns `FPGA_RUN_OK` on the subsequent frame.
5. `test_rdy_stuck_high_no_retry`: (a) `PIN_RDY` stuck `1` before send AND (b) `PIN_RDY` stays `1` after readback + `6 us` guard → returns `FPGA_RUN_RDY_STUCK_HIGH` with `tries == 1`.
6. `test_timeout_frame_err_bad_pkt_retry`: (a) no `PIN_RDY` within `50 ms` on attempt 1 → `first_code == FPGA_RUN_TIMEOUT`, succeeds attempt 2 (`tries == 2`); (b) `frame_err == 1` on attempt 1 → `first_code == FPGA_RUN_FRAME_ERR`, succeeds attempt 2; (c) all-zero 48-bit readback on attempt 1 → `first_code == FPGA_RUN_BAD_PACKET`, succeeds attempt 2; (d) 3 consecutive timeouts → `code == FPGA_RUN_TIMEOUT`, `tries == 3`.
7. `test_mismatch_does_not_retry`: valid CRC, `!frame_err`, `result != exp_d` (or `person != exp_person`) with `check_expected == true` → `code == FPGA_RUN_MISMATCH`, `tries == 1`.
8. `test_crc_and_4096_raster_order`: asserts header `0xA5` (8 bits) followed by 4096 32-bit packets matching `cnn_build_pixel_packet(i, ...)`.

- [ ] **Step 2: Run host test to verify it fails**

Run: `gcc -std=gnu11 -Wall -Wextra -Wno-unused-parameter -Iperson_cnn_accelarator/hardware_test/esp32_cnn_spi/host_test/stubs -Iperson_cnn_accelarator/hardware_test/esp32_cam_bench/src -o /tmp/test_proto_and_spi person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_proto_and_spi.c person_cnn_accelarator/hardware_test/esp32_cam_bench/src/fpga_spi.c`
Expected: FAIL (`src/fpga_spi.c: No such file or directory`)

- [ ] **Step 3: Implement `src/fpga_spi.h` and `src/fpga_spi.c`**

Follow spec Section 5.4 exactly:
- `fpga_spi_init()`: configures `FPGA_PIN_CS` as output idle HIGH, `FPGA_PIN_RDY` as input with `GPIO_PULLDOWN_ONLY`, initializes `SPI2_HOST` with `SPI_DMA_DISABLED`, adds device (`2.5 MHz`, Mode 0, `spics_io_num = -1`, `queue_size = 1`), acquires bus.
- `fpga_prepare_idle(bool boot_wait)`: if `boot_wait`, poll `FPGA_PIN_RDY` for up to `FPGA_BOOT_WAIT_MS` (`25 ms`) checking every `100 us`; if `FPGA_PIN_RDY == 1` (immediately or during wait), clock one 48-bit dummy read (MOSI = 0) + `esp_rom_delay_us(FPGA_GUARD_US)` (`6 us`); if still `1`, return `FPGA_RUN_RDY_STUCK_HIGH`. Track `s_boot_sync_done` internally so `fpga_run_frame` passes `boot_wait = !s_boot_sync_done` on its first call.
- `fpga_run_frame(...)`: loops up to `FPGA_MAX_FRAME_TRIES = 3`, records `first_code` on attempt 1, delays `FPGA_RETRY_GAP_MS` (`5 ms`) between retries, returns immediately on `FPGA_RUN_OK`, `FPGA_RUN_MISMATCH`, or `FPGA_RUN_RDY_STUCK_HIGH`. Sets `tx_ms` around `0xA5` + 4096 packets and `wait_ms` around `PIN_RDY` wait + readback. Poll `PIN_RDY` with `esp_rom_delay_us(50)`.
- `fpga_code_name()`: maps enum values to exact strings (`"RUN_OK"`, `"RUN_MISMATCH"`, `"RUN_FRAME_ERR"`, `"RUN_TIMEOUT"`, `"RUN_BAD_PACKET"`, `"RUN_SPI"`, `"RDY_STUCK_HIGH"`).

- [ ] **Step 4: Run host test to verify it passes**

Run: `gcc -std=gnu11 -Wall -Wextra -Wno-unused-parameter -Iperson_cnn_accelarator/hardware_test/esp32_cnn_spi/host_test/stubs -Iperson_cnn_accelarator/hardware_test/esp32_cam_bench/src -o /tmp/test_proto_and_spi person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_proto_and_spi.c person_cnn_accelarator/hardware_test/esp32_cam_bench/src/fpga_spi.c && /tmp/test_proto_and_spi`
Expected: PASS (all 8 scenarios, exit code 0)

- [ ] **Step 5: Commit**

```bash
git add -- person_cnn_accelarator/hardware_test/esp32_cam_bench/src/fpga_spi.h person_cnn_accelarator/hardware_test/esp32_cam_bench/src/fpga_spi.c person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_proto_and_spi.c
git commit -m "feat(bench): add 5-wire HSPI driver using spi_result_ready with host tests"
```

---

### Task 3: Camera Driver & Pure-C Preprocessing (`cam_preproc`)

**Files:**
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.h`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.c`
- Test: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_cam_preproc.c`

**Interfaces:**
- Produces (`src/cam_preproc.h`):
  - Constants: `CAM_RAW_W 160`, `CAM_RAW_H 120`, `CAM_RAW_LEN 19200`, `CAM_PACKED64_LEN 2048`
  - `typedef enum { CAM_PREPROC_BASELINE = 0, CAM_PREPROC_TOPCUT_NORM = 1 } cam_preproc_mode_t;`
  - `const char *cam_preproc_name(cam_preproc_mode_t m);`
  - `bool cam_preproc_parse(const char *s, cam_preproc_mode_t *out);`
  - `void cam_preproc_gray160x120_to_packed64(const uint8_t *raw, cam_preproc_mode_t mode, uint8_t packed_out[CAM_PACKED64_LEN]);`
  - `esp_err_t cam_hw_init(void);` (guarded with `#ifndef CAM_PREPROC_HOST_TEST`)
  - `bool cam_hw_capture_raw(uint8_t raw_out[CAM_RAW_LEN]);` (guarded with `#ifndef CAM_PREPROC_HOST_TEST`)

- [ ] **Step 1: Write the failing host test `host_test/test_cam_preproc.c`**

Compile `src/cam_preproc.c` with `-DCAM_PREPROC_HOST_TEST` and verify:
1. `test_baseline_uniform_value`: input filled with `0xA3` → every unpacked 4-bit pixel in `packed_out` equals `0xA3 >> 4 == 0xA`.
2. `test_baseline_nibble_packing_and_ramp`: horizontal ramp `0..255` left-to-right → verifies low nibble = even pixel `i`, high nibble = odd pixel `i`, monotonically non-decreasing across each row.
3. `test_topcut_ignores_bright_ceiling`: rows `0..41` (top 35%) set to `255`, rows `42..119` set to a gradient `20..180` → `CAM_PREPROC_TOPCUT_NORM` produces output identical to setting rows `0..41` to `0`.
4. `test_topcut_flat_frame_no_div_zero`: all pixels `0`, all `128`, and all `255` → finishes cleanly with bounded `0..15` values (no crash, no SIGFPE, uniform output).
5. `test_parse_modes`: `"baseline"` → `CAM_PREPROC_BASELINE`, `"topcut_norm"` → `CAM_PREPROC_TOPCUT_NORM`, `"invalid"` → `false`.

- [ ] **Step 2: Run host test to verify it fails**

Run: `gcc -std=gnu11 -Wall -Wextra -DCAM_PREPROC_HOST_TEST -Iperson_cnn_accelarator/hardware_test/esp32_cam_bench/src -o /tmp/test_cam_preproc person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_cam_preproc.c person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.c`
Expected: FAIL (`src/cam_preproc.c: No such file or directory`)

- [ ] **Step 3: Implement `src/cam_preproc.h` and `src/cam_preproc.c`**

- Pure-C integer bilinear resize (`Q8` fixed-point coordinates, no float) into `64×64`, then pack two 4-bit pixels (`gray >> 4`) per byte with low nibble = even index `i`.
- `CAM_PREPROC_TOPCUT_NORM`: start at row `y0 = (CAM_RAW_H * 35 + 50) / 100` (`42`), compute `min_v`/`max_v` over rows `42..119`; if `span = max_v - min_v > 0`, stretch `(p - min_v) * 255 / span` (integer math, clamped `0..255`), else keep `p` unchanged. Then bilinear resize rows `42..119` to `64×64` and `>> 4`.
- Hardware section (`#ifndef CAM_PREPROC_HOST_TEST`): AI-Thinker OV2640 pin map (`PWDN=32`, `RESET=-1`, `XCLK=0`, `SIOD=26`, `SIOC=27`, `D7..D0 = 35,34,39,36,21,19,18,5`, `VSYNC=25`, `HREF=23`, `PCLK=22`, `XCLK_FREQ=20000000`), `PIXFORMAT_GRAYSCALE`, `FRAMESIZE_QQVGA`, `fb_count = 1`, `grab_mode = CAMERA_GRAB_LATEST`. Do **not** touch `GPIO4` or `GPIO16`. `cam_hw_capture_raw()` grabs a frame via `esp_camera_fb_get()`, verifies `fb->len == CAM_RAW_LEN`, copies into `raw_out`, and always returns `fb` via `esp_camera_fb_return(fb)`.

- [ ] **Step 4: Run host test to verify it passes**

Run: `gcc -std=gnu11 -Wall -Wextra -DCAM_PREPROC_HOST_TEST -Iperson_cnn_accelarator/hardware_test/esp32_cam_bench/src -o /tmp/test_cam_preproc person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_cam_preproc.c person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.c && /tmp/test_cam_preproc`
Expected: PASS (5/5 scenarios)

- [ ] **Step 5: Commit**

```bash
git add -- person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.h person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.c person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_cam_preproc.c
git commit -m "feat(bench): add OV2640 QQVGA capture and integer preprocessing with host tests"
```

---

### Task 4: Test Runner State Machine, Ring Buffer, and Atomic Snapshot (`bench_runner`)

**Files:**
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/bench_runner.h`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/bench_runner.c`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_runner.c`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/run_host_tests.sh`

**Interfaces:**
- Consumes: `fpga_spi.h`, `cam_preproc.h`, `golden_v2.h`
- Produces (`src/bench_runner.h`):
  - `typedef enum { BENCH_MODE_IDLE = 0, BENCH_MODE_TEST1 = 1, BENCH_MODE_TEST2 = 2 } bench_mode_t;`
  - `typedef enum { BENCH_ORDER_RAND = 0, BENCH_ORDER_SEQ = 1 } bench_order_t;`
  - `typedef struct { uint32_t sent, pass, fail, retried, err_timeout, err_frame_err, err_bad_pkt, err_mismatch, err_rdy_stuck, err_spi; } bench_stats_t;`
  - `typedef struct { uint32_t seq, ts_ms; uint8_t kind; int img_idx; int32_t exp_d, got_d; bool exp_person, got_person, frame_err, crc_ok; fpga_run_code_t code, first_code; int tries; uint32_t tx_ms, wait_ms; } bench_result_t;`
  - `typedef struct { bench_mode_t mode; uint32_t interval_ms, jitter_ms; bench_order_t order; cam_preproc_mode_t preproc; } bench_mode_cfg_t;`
  - `typedef struct { bool valid; uint32_t seq, ts_ms; cam_preproc_mode_t preproc; int32_t got_d; bool got_person, frame_err, crc_ok; fpga_run_code_t code; int tries; uint32_t tx_ms, wait_ms; uint8_t raw[CAM_RAW_LEN]; uint8_t packed64[CAM_PACKED64_LEN]; } bench_cam_snapshot_t;`
  - `esp_err_t bench_runner_init(bool cam_ok);` (starts FreeRTOS task on ESP32; no-op thread start under `#ifdef BENCH_RUNNER_HOST_TEST`)
  - `bool bench_runner_validate_cfg(const bench_mode_cfg_t *cfg, char *err_buf, size_t err_len);`
  - `bool bench_runner_set_mode(const bench_mode_cfg_t *cfg, char *err_buf, size_t err_len);`
  - `void bench_runner_stop_and_quiesce(void);`
  - `void bench_runner_get_status_snapshot(bench_mode_t *mode, uint32_t *run_id, uint32_t *seq_latest, bool *cam_ok, bench_stats_t *stats, char *last_err, size_t last_err_len);`
  - `size_t bench_runner_copy_results_since(uint32_t since_seq, bench_result_t *out, size_t max_out, uint32_t *run_id_out, bool *dropped_out);`
  - `bool bench_runner_copy_cam_snapshot(bench_cam_snapshot_t *out);`
  - `uint32_t bench_runner_next_delay_ms(const bench_mode_cfg_t *cfg, uint32_t rand_u32);`
  - `void bench_runner_step_once(uint32_t now_ms, uint32_t rand_u32);`

- [ ] **Step 1: Write the failing host test `host_test/test_bench_runner.c`**

Compile `src/bench_runner.c` with `-DBENCH_RUNNER_HOST_TEST` and fake `fpga_run_frame` / `cam_hw_capture_raw` stubs, verifying:
1. `test_validate_cfg_rejects_bad_ranges`: `interval_ms = 40` → false; `jitter_ms = 2000, interval_ms = 2000` → false; valid `2000 ± 500` → true; `BENCH_MODE_TEST2` when `cam_ok == false` → false.
2. `test_jitter_bounds`: across 1000 `rand_u32` inputs, `bench_runner_next_delay_ms` stays within `[1500, 2500]`.
3. `test_test1_seq_and_stats`: stepping 22 times in `BENCH_ORDER_SEQ` cycles indices `0..19, 0, 1`, updates `pass`, `fail`, `retried`, `err_mismatch`, `err_timeout`, `err_rdy_stuck`, and populates `last_err`.
4. `test_ring_buffer_wrap_sets_dropped`: pushing 70 records keeps the latest 64; `copy_results_since(0, ...)` sets `*dropped_out = true` and returns seqs `7..70`; `copy_results_since(69, ...)` sets `*dropped_out = false` and returns seq `70`.
5. `test_test2_snapshot_atomic_update`: snapshot stays `valid == false` before first capture; after step 1, `copy_cam_snapshot` returns exact matching `raw`, `packed64`, `got_d`, `got_person`, and `seq`.
6. `test_new_session_changes_run_id`: switching `IDLE → TEST1 → IDLE → TEST1` changes `run_id` and resets `seq_latest` to `0` and stats to zero.

- [ ] **Step 2: Run host test to verify it fails**

Run: `gcc -std=gnu11 -Wall -Wextra -DBENCH_RUNNER_HOST_TEST -DCAM_PREPROC_HOST_TEST -Iperson_cnn_accelarator/hardware_test/esp32_cnn_spi/host_test/stubs -Iperson_cnn_accelarator/hardware_test/esp32_cam_bench/src -o /tmp/test_bench_runner person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_runner.c person_cnn_accelarator/hardware_test/esp32_cam_bench/src/bench_runner.c person_cnn_accelarator/hardware_test/esp32_cam_bench/src/cam_preproc.c`
Expected: FAIL (`src/bench_runner.c: No such file or directory`)

- [ ] **Step 3: Implement `src/bench_runner.h`, `src/bench_runner.c`, and `host_test/run_host_tests.sh`**

- Ring buffer capacity `64`. Keep `raw` (`19200 B`) and `packed64` (`2048 B`) in a single static `bench_cam_snapshot_t` struct updated inside `s_state_mutex` *after* `fpga_run_frame()` returns so readers never observe torn image/score pairs.
- Validate cfg: `BENCH_MODE_IDLE` always valid; `interval_ms >= 50 && interval_ms <= 60000`; for `TEST1`, `jitter_ms < interval_ms`; for `TEST2`, `cam_ok` must be true.
- Under FreeRTOS (non-host build): hold `s_hw_mutex` during each `fpga_run_frame()` / `cam_hw_capture_raw()` call so `bench_runner_stop_and_quiesce()` sets mode to `IDLE` and acquires/releases `s_hw_mutex` before returning (guaranteeing flash OTA never races SPI/camera!).
- Create `host_test/run_host_tests.sh` (`chmod +x`) running all 4 host test suites (`test_gen_golden_v2.py`, `test_proto_and_spi.c`, `test_cam_preproc.c`, `test_bench_runner.c`).

- [ ] **Step 4: Run all host tests to verify they pass**

Run: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/run_host_tests.sh`
Expected: PASS (all 4 suites exit 0)

- [ ] **Step 5: Commit**

```bash
git add -- person_cnn_accelarator/hardware_test/esp32_cam_bench/src/bench_runner.h person_cnn_accelarator/hardware_test/esp32_cam_bench/src/bench_runner.c person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_runner.c person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/run_host_tests.sh
git commit -m "feat(bench): add test runner FSM, 64-entry ring buffer, and atomic camera snapshot"
```

---

### Task 5: HTTP JSON/Binary API, `POST /ota`, Wi-Fi STA, Rollback, and PlatformIO Build

**Files:**
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/http_ota_api.h`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/http_ota_api.c`
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/src/app_main.c`

**Interfaces:**
- Consumes: `bench_runner.h`, `fpga_spi.h`, `cam_preproc.h`, `golden_v2.h`, `local_config.h` (user-created from `local_config.example.h`)
- Produces (`src/http_ota_api.h`):
  - `typedef struct { const char *fw_ver; const char *(*get_ip)(void); int (*get_rssi)(void); } http_ota_cfg_t;`
  - `esp_err_t http_ota_api_start(const http_ota_cfg_t *cfg);`
- Exact HTTP routes matching spec Section 5.7:
  - `GET /api/status`
  - `POST /api/mode`
  - `GET /api/results` (query param `since=<seq>`, defaults to `0`)
  - `GET /api/cam/latest` (8-byte header `"CAMB"` + `uint32 BE meta_len` + JSON metadata + `19200 B` raw gray + `2048 B` packed `64×64` 4-bit; `204` if no frame yet)
  - `POST /ota` (raw binary body, stops active test via `bench_runner_stop_and_quiesce()`, streams into next OTA partition with `4 KB` buffer, validates `Content-Length > 0` and exact byte count received before calling `esp_ota_end()` and `esp_ota_set_boot_partition()`, returns `200 {"ok":true,"rebooting":true}` then schedules `esp_restart()` in `300 ms`; aborts OTA via `esp_ota_abort()` and returns `400`/`500` JSON on truncated/corrupt/oversized input)

- [ ] **Step 1: Implement `src/http_ota_api.h` and `src/http_ota_api.c`**

- Use `esp_http_server` with `lru_purge_enable = true`, `stack_size = 8192`, `recv_wait_timeout = 15`, `send_wait_timeout = 15`, and `cJSON`.
- Implement exact JSON keys from spec Section 5.7 (`fw_ver`, `ota_slot`, `ota_state`, `ip`, `rssi`, `uptime_s`, `mode`, `run_id`, `seq_latest`, `cam_ok`, `spi_rdy_pin`, `stats`, `last_err`). Emit `ota_state` as lowercase `"valid"`, `"pending_verify"`, `"invalid"`, `"aborted"`, or `"undefined"` (matching `bench.py ota`).
- In `POST /api/mode`: parse JSON strictly, validate via `bench_runner_set_mode()`, return `400 {"ok":false,"error":"..."}` on malformed JSON, unknown mode, or invalid `interval_ms`/`jitter_ms`/`order`/`preproc`.
- In `GET /api/cam/latest`: hold snapshot in PSRAM or static buffer protected by lock (never on task stack), stream `"CAMB"` + `uint32 BE meta_len` + JSON + `19200 B` + `2048 B` with `httpd_resp_send_chunk`.
- In `POST /ota`: check `req->content_len > 0` and `<= next_part->size`; call `bench_runner_stop_and_quiesce()`; stream in `4096 B` heap buffer; verify `total_read == req->content_len`; on any recv error, timeout, `esp_ota_write` error, or `esp_ota_end` error, call `esp_ota_abort()`, leave boot partition untouched, and respond `400`/`500` JSON. Only on success call `esp_ota_set_boot_partition()`, send `200 {"ok":true,"rebooting":true}`, and trigger a one-shot `esp_timer` (`300 ms`) calling `esp_restart()`.

- [ ] **Step 2: Implement `src/app_main.c`**

- Check `#if __has_include("local_config.h")` → include it, else `#error "Copy src/local_config.example.h to src/local_config.h and fill Wi-Fi credentials"`.
- Set `BENCH_FW_VER` from `__DATE__ " " __TIME__` so every rebuild automatically yields a fresh `fw_ver` for OTA verification.
- Strict boot order for rollback safety:
  1. `nvs_flash_init()` (erase & re-init only on `ESP_ERR_NVS_NO_FREE_PAGES` / `NEW_VERSION_FOUND`).
  2. Connect Wi-Fi STA (`WIFI_PS_NONE`, optional static IP if `BENCH_USE_STATIC_IP == 1`, reconnect loop on disconnect).
  3. Wait up to `30 s` for `IP_EVENT_STA_GOT_IP`. If `esp_ota_get_state_partition(running, &state)` is `ESP_OTA_IMG_PENDING_VERIFY` and Wi-Fi fails after `30 s`, call `esp_ota_mark_app_invalid_rollback_and_reboot()`.
  4. Start `http_ota_api_start(...)` (so `/api/status` and `/ota` are live immediately!).
  5. Light init: `fpga_spi_init()` and `cam_hw_init()` (log error & set `cam_ok = false` instead of aborting if camera init fails, so Test 1 and `/ota` still work!).
  6. Start `bench_runner_init(cam_ok)`.
  7. If `ESP_OTA_IMG_PENDING_VERIFY`, wait `10 s` verifying Wi-Fi IP & HTTP server stay alive, then call `esp_ota_mark_app_valid_cancel_rollback()`.

- [ ] **Step 3: Build firmware with PlatformIO using a temporary `local_config.h` (never commit `local_config.h`)**

Copy `src/local_config.example.h` to `src/local_config.h`, then run (requires network access for first-time `espressif32` + `esp32-camera` download):
```bash
cd person_cnn_accelarator/hardware_test/esp32_cam_bench
PLATFORMIO_CORE_DIR=/media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/platformio /home/void-dreamers/.local/bin/pio run
```
Expected: `SUCCESS`, generating `.pio/build/esp32cam/firmware.bin` sized well under `1920 KB` (`0x1E0000`). Confirm `src/local_config.h` is ignored by `git status`.

- [ ] **Step 4: Re-run `host_test/run_host_tests.sh` to confirm zero regressions**

Run: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/run_host_tests.sh`
Expected: PASS (all 4 suites exit 0)

- [ ] **Step 5: Commit**

```bash
git add -- person_cnn_accelarator/hardware_test/esp32_cam_bench/src/http_ota_api.h person_cnn_accelarator/hardware_test/esp32_cam_bench/src/http_ota_api.c person_cnn_accelarator/hardware_test/esp32_cam_bench/src/app_main.c
git commit -m "feat(bench): add HTTP API, safe OTA rollback, and PlatformIO ESP-IDF app_main"
```
