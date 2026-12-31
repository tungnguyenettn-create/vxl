# ESP32-CAM OTA Test Bench — PC Tool (`bench.py`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py` and its mock-server `unittest` suite to drive `status`, `stop`, `ota`, `test1` (CSV + jittered golden regression), and `test2` (atomic snapshot + bit-exact `webcam_opt/v2_infer.py` cross-check + side-by-side Pillow PNG preview), plus the final hardware bench verification checklist.

**Architecture:** Single dependency-light CLI script using Python 3 stdlib (`argparse`, `csv`, `http.client`/`urllib`, `json`, `struct`, `time`), `numpy`, `Pillow`, and existing `webcam_opt/v2_infer.py`. Tested end-to-end against an in-process mock `ThreadingHTTPServer` implementing all 5 firmware HTTP endpoints so everything runs without `pytest`, OpenCV, or the physical board.

**Tech Stack:** Python 3.12, stdlib `unittest` + `http.server` + `urllib`, `numpy`, `Pillow` (`PIL`), `webcam_opt/v2_infer.py`. (OpenCV `cv2` is **not** installed on this machine, so `--show` must fail gracefully without crashing.)

**Spec:** `docs/superpowers/specs/2026-12-31-esp32-cam-fpga-test-bench-design.md`

## Global Constraints

- Directory scope: create files only under `person_cnn_accelarator/hardware_test/esp32_cam_bench/` (`tools/bench.py` and `host_test/test_bench_mock.py`).
- No new pip installs required: use stdlib `unittest` (not `pytest`), `numpy`, `Pillow`, and `webcam_opt/v2_infer.py`.
- Exact HTTP API contract matching Firmware Plan:
  - `GET /api/status` → JSON (`fw_ver`, `ota_slot`, `ota_state`, `ip`, `rssi`, `uptime_s`, `mode`, `run_id`, `seq_latest`, `cam_ok`, `spi_rdy_pin`, `stats`, `last_err`).
  - `POST /api/mode` → JSON (`{"mode":"idle"}`, `{"mode":"test1","interval_ms":2000,"jitter_ms":500,"order":"rand"}`, `{"mode":"test2","interval_ms":2000,"preproc":"topcut_norm"}`).
  - `GET /api/results?since=<seq>` → JSON (`run_id`, `dropped`, `results:[{seq, ts_ms, kind, img_idx, img_name, exp_d, exp_person, got_d, got_person, code, first_code, tries, tx_ms, wait_ms, frame_err, crc_ok}]`).
  - `GET /api/cam/latest` → `204` if none; else `200` binary `"CAMB"` (`4 B`) + `meta_len` (`uint32 BE`) + JSON metadata (`seq`, `ts_ms`, `preproc`, `got_d`, `got_person`, `code`, `tries`, `tx_ms`, `wait_ms`, `raw_w=160`, `raw_h=120`, `raw_len=19200`, `packed_len=2048`) + `19200 B` raw grayscale + `2048 B` packed `64×64` 4-bit (low nibble = even index `i`).
  - `POST /ota` → raw binary body (`application/octet-stream`), `Content-Length`, expects `200 {"ok":true,"rebooting":true}`.
- Exact CLI commands matching spec Section 5.7:
  - `bench.py --host <ip> status`
  - `bench.py --host <ip> test1 [--count N] [--duration S] [--interval-ms 2000] [--jitter-ms 500] [--order rand|seq] [--csv test1.csv]`
  - `bench.py --host <ip> test2 [--count N] [--interval-ms 2000] [--preproc topcut_norm|baseline] [--csv test2.csv] [--save-dir out/] [--show]`
  - `bench.py --host <ip> stop`
  - `bench.py --host <ip> ota <path-to-bin>`
- Note: Firmware Plan uses `PLATFORMIO_CORE_DIR=/media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/platformio /home/void-dreamers/.local/bin/pio` for hardware flashing/monitoring.

## Review Focus

1. `GET /api/results` returns `dropped: true` or a changed `run_id` (board rebooted or session restarted) → `bench.py` prints a clear warning, resets `since = 0` on `run_id` change, and keeps logging without silently stalling (Task 2).
2. `GET /api/cam/latest` returns `204` before the first frame finishes, or returns bad magic / truncated bytes → `bench.py` retries cleanly on `204` and raises a clear error on corrupt frames instead of passing garbage to `v2_infer.py` (Task 1 & Task 3).
3. `bench.py ota` completes upload, device reboots, but `fw_ver` is unchanged or `ota_state != "valid"` (rollback happened!) → exit non-zero with an explicit warning (Task 1).
4. `bench.py test2 --show` runs without `cv2` installed → prints a warning that OpenCV is unavailable and continues saving PNG/CSV cleanly (Task 3).
5. `KeyboardInterrupt` (`Ctrl+C`) during `test1`/`test2` → sends `POST /api/mode {"mode":"idle"}`, flushes CSV, prints summary (Task 2 & Task 3).

## File Structure

- `person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py` — HTTP client, binary parser, `v2_infer.py` cross-check, Pillow renderer, CLI entry point
- `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py` — `unittest` suite with in-process mock `ThreadingHTTPServer` covering all 5 endpoints and Review Focus cases

---

### Task 1: HTTP Client, `"CAMB"` Snapshot Parser, `status`, `stop`, and `ota`

**Files:**
- Create: `person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py`
- Test: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py`

**Interfaces:**
- Produces (`tools/bench.py`):
  - `class BenchClient`: `__init__(self, host: str, port: int = 80, timeout: float = 10.0)`, `status() -> dict`, `set_mode(payload: dict) -> dict`, `stop() -> dict`, `results(since: int = 0) -> dict`, `cam_latest() -> dict | None` (`None` on HTTP `204`), `upload_ota(bin_path: str) -> dict`
  - `parse_camb_payload(data: bytes) -> dict` returning `{"meta": dict, "raw": bytes, "packed64": bytes}` (raises `ValueError` on wrong magic, truncated header/JSON/raw/packed64, or mismatched `raw_len`/`packed_len`)
  - `run_ota(client: BenchClient, bin_path: str, wait_s: float = 60.0, poll_interval_s: float = 1.0) -> int` (returns `0` only if `fw_ver` changed and `ota_state == "valid"`; returns non-zero otherwise)
  - `build_parser() -> argparse.ArgumentParser` and `main(argv=None) -> int`

- [ ] **Step 1: Write the failing mock-server tests for `status`, `stop`, `parse_camb_payload`, and `ota` in `host_test/test_bench_mock.py`**

Create `test_bench_mock.py` with a reusable `MockBenchServer` (bound to `127.0.0.1:0`) supporting configurable `status`, `mode`, `results`, `cam/latest`, and `ota` responses, and test:
1. `test_status_and_stop`: `client.status()` parses JSON; `client.stop()` posts `{"mode":"idle"}`.
2. `test_parse_camb_valid_and_corrupt`: valid `"CAMB"` payload parses exact lengths (`19200`, `2048`); bad magic, truncated JSON, and truncated raw payload raise `ValueError`; HTTP `204` returns `None`.
3. `test_ota_success_waits_for_new_fw_ver_and_valid_state`: mock accepts `POST /ota`, transitions `fw_ver` from `"old"` → `"new"` and `ota_state` `"pending_verify"` → `"valid"` across polls → `run_ota(...) == 0`.
4. `test_ota_rollback_or_unchanged_fw_returns_nonzero`: mock keeps old `fw_ver` (or returns `ota_state == "invalid"`) after upload → `run_ota(...) != 0`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'bench'`)

- [ ] **Step 3: Implement `BenchClient`, `parse_camb_payload`, `run_ota`, and `status`/`stop`/`ota` CLI subcommands in `tools/bench.py`**

- Use `http.client.HTTPConnection` for `POST /ota` so exact `Content-Length` is sent with raw binary body (no multipart overhead).
- Wait until `old_fw_ver != new_fw_ver` and `ota_state == "valid"` (note: firmware waits `10 s` before marking valid, so `wait_s = 60.0` comfortably covers reboot + Wi-Fi + 10 s verify). If timeout expires or `fw_ver` stays unchanged once back online after reboot, return `1` with explicit diagnostic message.
- Keep `host` accepting either `192.168.1.50` or `192.168.1.50:8080` so mock tests and alternate ports work cleanly.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py -v`
Expected: PASS (4/4 tests OK)

- [ ] **Step 5: Commit**

```bash
git add -- person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py
git commit -m "feat(bench-pc): add HTTP client, CAMB parser, status, stop, and OTA CLI"
```

---

### Task 2: `test1` Command (Jittered Golden Regression + CSV + `dropped`/`run_id`)

**Files:**
- Modify: `person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py`
- Modify: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py`

**Interfaces:**
- Consumes: `BenchClient` from Task 1
- Produces (`tools/bench.py`):
  - `TEST1_CSV_FIELDS`: `["run_id", "seq", "ts_ms", "img_idx", "img_name", "exp_d", "exp_person", "got_d", "got_person", "code", "first_code", "tries", "tx_ms", "wait_ms", "frame_err", "crc_ok"]`
  - `run_test1(client: BenchClient, count: int | None = None, duration_s: float | None = None, interval_ms: int = 2000, jitter_ms: int = 500, order: str = "rand", csv_path: str | None = None, poll_s: float = 0.5) -> dict` returning summary `{"sent", "pass", "fail", "retried", "dropped_events", "run_id_changes", "by_code"}`

- [ ] **Step 1: Add failing tests for `run_test1` to `host_test/test_bench_mock.py`**

1. `test_test1_writes_csv_and_counts_pass_mismatch_retry`: mock returns 3 records (`RUN_OK`, `RUN_MISMATCH`, and `RUN_OK` with `tries=2, first_code="RUN_TIMEOUT"`) → summary has `sent=3, pass=2, fail=1, retried=1, by_code={"RUN_OK": 2, "RUN_MISMATCH": 1}` and CSV has header + 3 rows matching `TEST1_CSV_FIELDS`.
2. `test_test1_handles_dropped_and_run_id_change`: poll 1 returns `run_id=1, dropped=True, results=[seq=5]`; poll 2 returns `run_id=2, dropped=False, results=[seq=1]` → `dropped_events == 1`, `run_id_changes == 1`, `sent == 2`, client issues `stop()` on completion.
3. `test_test1_keyboard_interrupt_stops_device`: monkeypatch poll/sleep to raise `KeyboardInterrupt` after 1 record → `mock.last_mode == {"mode": "idle"}`, CSV flushed, summary still returned.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py -v`
Expected: FAIL (`AttributeError: module 'bench' has no attribute 'run_test1'`)

- [ ] **Step 3: Implement `run_test1` and wire `test1` subcommand in `tools/bench.py`**

- Post `{"mode":"test1","interval_ms":interval_ms,"jitter_ms":jitter_ms,"order":order}`.
- Track `current_run_id` and `since_seq = 0`. If response `run_id` changes after the first response, log warning, increment `run_id_changes`, and process all returned rows from the new `run_id` (updating `since_seq` to `row["seq"]`). If `dropped` is true, log warning and increment `dropped_events`.
- Flush CSV after every batch (`f.flush()`) so long runs survive abrupt interruption.
- Wrap loop in `try ... finally: client.stop()` (catching `KeyboardInterrupt` cleanly) and print concise summary.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py -v`
Expected: PASS (7/7 tests OK)

- [ ] **Step 5: Commit**

```bash
git add -- person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py
git commit -m "feat(bench-pc): add test1 golden regression runner with CSV and drop handling"
```

---

### Task 3: `test2` Command (`v2_infer.py` Cross-Check + Pillow PNG Preview)

**Files:**
- Modify: `person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py`
- Modify: `person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py`

**Interfaces:**
- Consumes: `BenchClient`, `parse_camb_payload` from Task 1; `webcam_opt/v2_infer.py` (`load_weights()`, `forward()`)
- Produces (`tools/bench.py`):
  - `unpack_packed64(packed: bytes) -> np.ndarray` returning shape `(64, 64)`, dtype `np.int64`, values `0..15` (low nibble = even index `i`)
  - `render_side_by_side(raw: bytes, img64: np.ndarray, meta: dict, d_pc: int, person_pc: int) -> Image.Image` (Pillow RGB image showing raw `160×120` scaled 3× next to `64×64` scaled `×16` grayscale resized nearest-neighbor to `360×360`, plus footer strip with `D_fpga`, `D_pc`, `delta`, `person`, `MATCH`/`DIFF`)
  - `TEST2_CSV_FIELDS`: `["seq", "ts_ms", "preproc", "code", "tries", "tx_ms", "wait_ms", "frame_err", "crc_ok", "got_d", "got_person", "d_pc", "person_pc", "delta"]`
  - `run_test2(client: BenchClient, count: int | None = None, interval_ms: int = 2000, preproc: str = "topcut_norm", csv_path: str | None = None, save_dir: str | None = None, show: bool = False, poll_s: float = 0.5) -> dict` returning `{"frames", "exact_matches", "diffs", "last_delta"}`

- [ ] **Step 1: Add failing tests for `unpack_packed64`, `render_side_by_side`, and `run_test2` in `host_test/test_bench_mock.py`**

1. `test_unpack_and_v2_infer_real_pos00`: read `v2/person_cnn_accelarator_v2/golden_output_mem/real_pos00_in.mem`, pack with `gen_golden_v2.pack_4bit`, unpack with `bench.unpack_packed64`, run `v2_infer.forward`, assert `D_pc == 101376` and `person_pc == 1`.
2. `test_test2_match_and_diff_and_204_retry`: mock returns `204` once, then snapshot seq `1` with `got_d = 101376` (`delta == 0`, `MATCH`), then snapshot seq `2` with `got_d = 101377` (`delta == 1`, `DIFF`). Assert `frames == 2`, `exact_matches == 1`, `diffs == 1`, PNG files created in `save_dir` (including `latest.png`), CSV contains both rows with exact `delta`.
3. `test_test2_show_without_cv2_does_not_crash`: call `run_test2(..., count=1, show=True, save_dir=td)` when `cv2` is unavailable → completes cleanly, saves PNG, warns instead of crashing.
4. `test_render_side_by_side_dimensions`: asserts returned object is a `PIL.Image.Image` in `"RGB"` mode with width > `800` and height > `360`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py -v`
Expected: FAIL (`AttributeError: module 'bench' has no attribute 'unpack_packed64'`)

- [ ] **Step 3: Implement `unpack_packed64`, `render_side_by_side`, `run_test2`, and `test2` subcommand in `tools/bench.py`**

- Load `v2_infer` lazily via `sys.path.insert(0, os.path.join(REPO_DIR, "webcam_opt"))` so `status`/`ota`/`test1` work cleanly without loading model weights.
- In `run_test2`, post `{"mode":"test2","interval_ms":interval_ms,"preproc":preproc}`, poll `client.cam_latest()`, skip `None` (`204`) and unchanged `seq`, compute `d_pc = int(forward(img64[None, :, :], model)[0])`, `person_pc = int(d_pc > model["T"])`, `delta = got_d - d_pc`.
- If `save_dir` is given, save `frame_<seq:06d>.png` and atomically update `latest.png`.
- If `show` is true, try importing `cv2`; on `ImportError`, print a one-time warning and keep running.
- Wrap in `try ... finally: client.stop()`.

- [ ] **Step 4: Run all tests across both plans (PC + firmware host tests)**

Run:
```bash
person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/run_host_tests.sh
python3 -m unittest person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py -v
```
Expected: PASS (firmware 4/4 suites OK, `test_bench_mock.py` 11/11 tests OK)

- [ ] **Step 5: Commit**

```bash
git add -- person_cnn_accelarator/hardware_test/esp32_cam_bench/tools/bench.py person_cnn_accelarator/hardware_test/esp32_cam_bench/host_test/test_bench_mock.py
git commit -m "feat(bench-pc): add test2 live camera cross-check with v2_infer and PNG preview"
```

---

### Task 4: On-Hardware Bring-Up & End-to-End Verification Checklist

*(Manual execution once the ESP32-CAM-MB USB board and FPGA are physically connected.)*

- [ ] **Step 1: Prepare `src/local_config.h` and flash initial firmware once via UART**

Unplug `GPIO2`, pull `GPIO0` low (ESP32-CAM-MB button/jumper), fill real Wi-Fi credentials in `src/local_config.h`, then run:
```bash
cd person_cnn_accelarator/hardware_test/esp32_cam_bench
PLATFORMIO_CORE_DIR=/media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/platformio /home/void-dreamers/.local/bin/pio run -t upload -t monitor
```
Expected: serial log prints assigned IP address, `ota_0`, `spi_rdy_pin`, and `cam_ok=1`.

- [ ] **Step 2: Connect 5 wires permanently, load FPGA `.sof` v2, and check `status`**

Wire `GPIO14→spi_sck`, `GPIO13→spi_mosi`, `GPIO12→spi_miso` (add 10 kΩ pull-down only if flash-voltage boot loop occurs before `.sof` is loaded), `GPIO15→spi_cs`, `GPIO2→spi_result_ready`, plus common 5V/GND. Run:
`python3 tools/bench.py --host <ip> status`
Expected: JSON showing `ota_slot: "ota_0"`, `ota_state: "valid"`, `mode: "idle"`, `cam_ok: true`.

- [ ] **Step 3: Verify OTA update (and optional rollback)**

Rebuild firmware (`pio run`) and push over Wi-Fi without touching `GPIO0`/`GPIO2`:
`python3 tools/bench.py --host <ip> ota .pio/build/esp32cam/firmware.bin`
Expected: exits `0`, `status` now reports `ota_slot: "ota_1"`, new `fw_ver`, `ota_state: "valid"`. (Optional: test a build with wrong Wi-Fi SSID to confirm auto-rollback back to `ota_0` after `~30 s`.)

- [ ] **Step 4: Run Test 1 (20 golden v2 images, `2 s ± 500 ms`) and wire-fault test**

`python3 tools/bench.py --host <ip> test1 --count 100 --csv test1_run.csv`
Expected: `pass=100`, `fail=0`, covering all 7 `person=1` and 13 `person=0` images. Briefly unplug `MISO` or `CS` mid-run: errors increment cleanly with no hang, then recover to `RUN_OK` when replugged.

- [ ] **Step 5: Run Test 2 (live camera → FPGA every 2 s + `v2_infer.py` cross-check)**

`python3 tools/bench.py --host <ip> test2 --count 20 --csv test2_run.csv --save-dir out/`
Expected: `diffs=0` (`delta = D_fpga - D_pc == 0` on all 20 frames); visually inspect `out/latest.png` confirming raw `160×120` and `64×64` 4-bit frames look sane relative to `person` / `D`.
