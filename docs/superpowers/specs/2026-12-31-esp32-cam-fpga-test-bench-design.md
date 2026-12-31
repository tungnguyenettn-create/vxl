# Đặc tả thiết kế: Khung kiểm thử OTA cho ESP32-CAM (AI-Thinker) + FPGA `person_cnn_top`

- **Ngày lập:** 2026-12-31
- **Trạng thái:** Đã qua builder check (chờ người dùng duyệt)
- **Tài liệu liên quan:** `docs/superpowers/specs/2026-12-31-esp32-cam-fpga-low-power-design.pdf` (đặc tả bản demo công suất thấp cuối cùng)
- **Phạm vi:** Project firmware kiểm thử dùng một lần `person_cnn_accelarator/hardware_test/esp32_cam_bench/` (ESP-IDF v5.3.x) + script Python trên PC `bench.py`. Giữ nguyên RTL FPGA `person_cnn_top` và không sửa `person_cnn_accelarator/hardware_test/esp32_cnn_spi/`.
- **Phần cứng mục tiêu:** AI-Thinker ESP32-CAM (OV2640, PSRAM, flash 4 MB) ↔ Cyclone IV E `EP4CE6E22C8` (50 MHz, model **v2**, ngưỡng `T = 12912`, nạp tạm `.sof` qua JTAG).

---

## 1. Mục đích và bối cảnh

Đặc tả công suất thấp hiện có mô tả toàn bộ sản phẩm demo cuối (light sleep, tắt Wi-Fi, SoftAP provisioning, dual-mode SVGA JPEG, latch 15 s). Trong thực tế, việc ghép board AI-Thinker ESP32-CAM với FPGA qua 5 dây khó có thể chạy đúng ngay lần đầu, trong khi thao tác gắn board nguồn/nạp rời (ESP32-CAM-MB) và kéo chân `GPIO0`/`GPIO2` mỗi lần sửa code rất mất công.

Tài liệu này mô tả một **công cụ kiểm thử dùng một lần** (*throwaway test bench*), tối giản tối đa để dựng nhanh, sửa nhanh và dễ dọn bỏ sau khi kiểm chứng xong phần cứng:

- Cắm board nạp UART **đúng 1 lần đầu** để nạp bootloader OTA + firmware nền.
- Từ các lần sau, giữ nguyên 5 dây SPI + nguồn/GND và nạp firmware mới qua **Wi-Fi OTA** (có tự rollback nếu bản mới lỗi).
- Chạy liên tục hai bài kiểm thử chính:
  1. **Test 1:** 20 ảnh golden v2 lưu sẵn trong flash, gửi ngẫu nhiên cách nhau **2 s ± 500 ms** (`1500–2500 ms`), so sánh chính xác `D`, `person`, `frame_err`, `crc8`.
  2. **Test 2:** chụp camera OV2640 mỗi **2 s**, chuyển về ảnh 64×64 4-bit, đẩy vào FPGA và trả kèm cả ảnh gốc, ảnh 64×64 4-bit lẫn kết quả FPGA về PC để đối chiếu trực quan và chạy chéo bit-exact với `webcam_opt/v2_infer.py`.

---

## 2. Mục tiêu, ngoài phạm vi và phản mục tiêu

### 2.1 Mục tiêu

1. **5 dây + nguồn/GND chung**, dùng chân thứ 5 là **`spi_result_ready`** (thay cho `spi_busy` ở bản demo công suất thấp), hạn chế tối đa thao tác kéo chân cao/thấp thủ công.
2. **Wi-Fi bật suốt** trong suốt quá trình test để điều khiển, lấy log/ảnh và đẩy OTA tức thì qua mạng LAN.
3. **HTTP OTA + tự rollback** an toàn trên flash 4 MB (2 slot `ota_0`/`ota_1`), giúp một bản firmware lỗi không buộc phải rút dây nạp lại qua UART.
4. **Test 1 (Golden regression):** nhúng 20 ảnh golden **v2** (đã xác nhận khớp `v2_infer.py` bit-exact), truyền cách nhau ngẫu nhiên `1500–2500 ms`, đối chiếu chính xác từng ảnh, thống kê pass/fail/retry và lưu CSV trên PC.
5. **Test 2 (Live camera → FPGA):** mỗi `2000 ms` thu 1 khung `160×120` grayscale (4:3) từ OV2640, tiền xử lý sang 64×64 4-bit, chạy FPGA, gửi **nguyên tử** (cùng một snapshot) ảnh gốc `160×120`, đúng gói 64×64 4-bit đã đẩy FPGA, và kết quả readback về PC; PC chạy lại `webcam_opt/v2_infer.py` trên đúng mảng 64×64 đó để phân biệt ngay **lỗi dây/SPI/FPGA** với **lỗi ánh sáng/góc camera**.
6. **Gọn nhẹ, tự chứa, dễ bỏ:** toàn bộ firmware + script sinh golden + script PC nằm trong một thư mục riêng (`person_cnn_accelarator/hardware_test/esp32_cam_bench/`), xóa một thư mục là sạch repo.

### 2.2 Ngoài phạm vi (bản test dùng một lần)

- Không triển khai light sleep, deep sleep hay đo dòng công suất ≤ 20% (thuộc bản demo cuối).
- Không xây dựng SoftAP Web Provisioning portal (dùng file cấu hình Wi-Fi local bị `.gitignore`).
- Không nhúng Web UI (HTML/CSS/JS) vào ESP32-CAM.
- Không hỗ trợ mDNS (`.local`), TLS/xác thực người dùng hay nhiều client cùng lúc.
- Không sửa RTL FPGA, không sửa `person_cnn_accelarator/hardware_test/esp32_cnn_spi/`.
- Không dùng khe thẻ nhớ microSD; giữ nguyên `GPIO16` cho PSRAM và không điều khiển `GPIO4` (đèn flash trắng).
- Không tự động nạp FPGA (`.sof` vẫn nạp tạm qua JTAG).

### 2.3 Phản mục tiêu (trường hợp thất bại dù chạy được)

- **Brick qua OTA:** bản firmware lỗi làm mất Wi-Fi hoặc crash sớm nhưng vẫn đánh dấu slot là valid, khiến phải tháo dây nạp UART lại.
- **Treo vô hạn** khi FPGA chưa nạp `.sof`, reset giữa chừng, đứt dây hoặc `spi_result_ready` kẹt mức cao.
- **Báo PASS giả** hoặc nuốt lỗi `frame_err=1`, sai CRC-8, gói toàn `0`, `reserved_ok=0`.
- **Lệch snapshot ở Test 2:** ảnh 64×64 hoặc ảnh `160×120` mà PC nhận về không khớp với đúng ảnh đã tạo ra điểm `D` trên FPGA.
- **Bật nhầm đèn flash trắng (`GPIO4`)** hoặc chiếm mất `GPIO16` (PSRAM).

---

## 3. Ràng buộc phần cứng và hiện trạng repo

### 3.1 FPGA `person_cnn_top` (bản v2)

Đã đối chiếu trực tiếp từ `v2/person_cnn_accelarator_v2/rtl/person_cnn_top.v`, `gap_fc.v`, `person_cnn_accelarator/doc/spi_result_sender.md` và `person_cnn_accelarator/hardware_test/esp32_cnn_spi/main/cnn_proto.h`:

- Clock hệ thống 50 MHz; model **v2** với ngưỡng cứng `T = 32'sd12912` trong `gap_fc.v` (`person = (D > 12912)`). Thời gian tính ~13.80 ms (689,912 cycles ở 50 MHz).
- Giao thức SPI dùng chung một `spi_cs` (Mode 0, MSB first, mặc định **2.5 MHz** = 80 MHz APB / 32; đọc lại tối đa `clk/8 = 6.25 MHz`):
  - Header: `CS` thấp riêng, 8 SCK, `MOSI = 0xA5`.
  - 4096 gói pixel thứ tự raster `(0,0) → (63,63)`, mỗi gói một khoảng `CS` thấp riêng, 32 SCK: `{2'b01, pix[3:0], 2'b10}`, `{2'b11, x[5:0]}`, `{2'b00, y[5:0]}`, `{4'b1010, crc4}` (`crc4` poly `0x3`, init `0xF`).
  - Readback một lần (*one-shot*): `CS` thấp, đúng 48 SCK → `{result[31:0], person, frame_err, 6'b0, crc8}` (`crc8` poly `0x07`, init `0xFF`; gói toàn 0 sai CRC, gói `D = 0` hợp lệ có `crc8 = 0x39`).
  - Timing: `CS` thấp ≥ 5 clk (100 ns) trước cạnh SCK đầu, thấp ≥ 3 clk (60 ns) sau cạnh cuối, cao ≥ 3 clk (60 ns) giữa các giao dịch. Sau cạnh lên `CS` của readback, FPGA vào `T_GAP` bỏ qua SPI trong 100 clk (2 µs).
- Hành vi chân `spi_result_ready`:
  - Bằng `0` sau reset và trong `T_IDLE`, `T_RX`, `T_RUN`, `T_DEC`, `T_GAP`.
  - Bằng `1` khi gói 48-bit đã nạp xong trong `T_RES`; xóa về `0` sau khi đọc đủ 48 bit (`read_done`) hoặc nhận header `0xA5` hợp lệ (`frame_start`).
  - Lưu ý: nếu đọc bỏ lỡ trong `T_RES`, FPGA giữ nguyên `T_RES` và lặng lẽ bỏ qua mọi header `0xA5` về sau.
- Hành vi chân `spi_miso`: bằng `0` trong reset, `S_IDLE`, `S_DONE` và khi `CS` cao (chỉ Hi-Z khi FPGA chưa nạp `.sof`).

### 3.2 Vector golden v2 và mô hình đối chiếu trên PC

Đã kiểm chứng trực tiếp bằng Python trên repo:

- `v2/person_cnn_accelarator_v2/golden_output_mem/` có **60 bộ vector v2** (`20 edge`, `10 real_neg`, `10 real_pos`, `20 rnd`).
- Đã chạy kiểm chứng chéo toàn bộ **60/60 vector** với `webcam_opt/v2_infer.py` (dùng trọng số `v2/person_cnn_rtl_export_new_run/weight_mem`): **`mismatch = 0`**. (Lưu ý định dạng `*_fc.mem`: 29 dòng đầu là tổng GAP, dòng 30 = `acc_fc0`, dòng 31 = `acc_fc1`, dòng 32 cuối cùng = `D`.)
- Toàn bộ `rnd00..rnd19` đều có `person = 0` (`D <= 12912`). Có 8 vector trong 60 có `person = 1`: `edge14_sparse_1pct_15` (`D = 13504`), `real_neg02` (`19232`), `real_pos00` (`101376`), `real_pos02` (`28288`), `real_pos03` (`20448`), `real_pos05` (`22592`), `real_pos08` (`60864`), `real_pos09` (`60768`).
- Lưu ý `esp32_cnn_spi/main/images.h` cũ là bộ vector **v1** (`PERSON_THRESH = 2688`), không dùng mặc định cho RTL v2.

### 3.3 AI-Thinker ESP32-CAM và vấn đề kéo chân

- Flash 4 MB (`CONFIG_ESPTOOLPY_FLASHSIZE_4MB=y`), PSRAM trên `GPIO16`, UART0 trên `GPIO1`/`GPIO3`, `GPIO0` (XCLK camera + strapping download mode), `GPIO4` (LED flash trắng cực sáng), `GPIO32` (OV2640 PWDN), `GPIO33` (LED đỏ active-low).
- Môi trường build theo `HARDWARE_TEST_PLAN_CURRENT.md`: ESP-IDF **v5.3.6** (`CONFIG_FREERTOS_HZ=1000`). Component camera `espressif/esp32-camera` không có sẵn trong lõi IDF nên thêm qua `idf_component.yml`.
- Hành vi `GPIO12` (`MTDI`) khi không có trở kéo xuống 10 kΩ:
  - **Không thể kéo xuống bằng phần mềm kịp lúc boot**, vì ROM đọc `GPIO12` trước khi code chạy.
  - Chip ESP32 có sẵn điện trở kéo xuống yếu nội bộ (~45 kΩ) lúc reset. Khi FPGA đã nạp `.sof` và rảnh, `spi_miso` chủ động lái mức `0`.
  - Rủi ro chỉ xuất hiện nếu board clone AI-Thinker có hàn sẵn pull-up trên bus microSD (`GPIO12`) *và* người dùng cấp nguồn khi FPGA chưa nạp `.sof` (`spi_miso` ở Hi-Z). Cách xử lý thực tế theo thứ tự ưu tiên: (1) nạp `.sof` FPGA trước rồi reset ESP32-CAM; (2) chỉ gắn trở 10 kΩ (`GPIO12 → GND`) nếu gặp boot-loop áp flash; (3) giải pháp cuối không hoàn tác: đốt eFuse `espefuse.py set_flash_voltage 3.3V`.
- Hành vi `GPIO2`: chỉ bắt buộc LOW/thả khi **nạp UART** (`GPIO0 = 0`). Khi boot bình thường từ flash và khi cập nhật **OTA**, `GPIO2` nối `spi_result_ready` không cản boot.

---

## 4. Các phương án đã cân nhắc

| Phương án | Mô tả | Đánh đổi | Quyết định |
|---|---|---|---|
| 1 — Chỉ Web UI nhúng trên ESP32-CAM | Nhúng HTML/JS/CSS vào ESP32 để điều khiển Test 1/2, xem ảnh và upload OTA trên trình duyệt. | Không cần script PC, nhưng tốn công đóng gói/debug frontend trên ESP32, khó lưu CSV dài hạn và không đối chiếu chéo `v2_infer.py`. | Loại |
| **2 — Firmware mỏng + Tool Python trên PC (`bench.py`)** | ESP32 chỉ chạy Wi-Fi, HTTP JSON/binary API, OTA + rollback, SPI 5 dây và OV2640. Toàn bộ điều khiển, CSV, hiển thị ảnh và đối chiếu `v2_infer.py` nằm ở `bench.py`. | **Nhẹ nhất, ít chỗ lỗi nhất và nhanh nhất khi dựng/chỉnh cùng agent**; test trước `bench.py` được bằng mock server không cần board; xóa 1 thư mục là xong. Đổi lại phải chạy script Python trên PC khi test. | **Đã chọn** |
| 3 — REST API + Web UI tối giản + script PC | Làm cả Web UI nhỏ trên ESP32 lẫn script Python dùng chung API. | Tiện cho cả trình duyệt và CLI, nhưng dư thừa công sức cho một công cụ kiểm thử dùng một lần. | Loại |

---

## 5. Thiết kế chi tiết (Phương án 2)

### 5.1 Đấu dây 5 dây (AI-Thinker ESP32-CAM ↔ FPGA)

| ESP32-CAM | FPGA (`person_cnn_top`) | Hướng | Ghi chú |
|---|---|---|---|
| `GPIO14` (HSPI SCK) | `spi_sck` | Ra | `SPI2_HOST`, không dùng microSD |
| `GPIO13` (HSPI MOSI) | `spi_mosi` | Ra | `SPI2_HOST` |
| `GPIO12` (HSPI MISO) | `spi_miso` | Vào | `MTDI`: không kéo bằng phần mềm kịp lúc boot; xem Mục 3.3 |
| `GPIO15` (CS thủ công) | `spi_cs` | Ra | GPIO output, idle HIGH |
| `GPIO2` (Input) | `spi_result_ready` | Vào | Tháo tạm 1 lần duy nhất khi nạp UART lần đầu; bình thường cắm cố định |
| `GND` / `5V` chung | `GND` / `5V` | — | Chung mass; logic 3.3 V hai phía; không cấp nguồn chéo 3V3 |

Không nối `spi_busy`, `rst_n`, `GPIO4` (đèn flash trắng), giữ nguyên `GPIO16` (PSRAM) và `GPIO0`/`GPIO1`/`GPIO3` cho lần nạp UART đầu tiên + log serial dự phòng.

### 5.2 Bố cục thư mục (tự chứa, dễ xóa)

```text
person_cnn_accelarator/hardware_test/esp32_cam_bench/
├── CMakeLists.txt
├── partitions_ota.csv          # nvs, otadata, phy_init, ota_0, ota_1 (4 MB)
├── sdkconfig.defaults          # esp32, 4MB, PSRAM, rollback, FreeRTOS 1kHz
├── tools/
│   ├── gen_golden_v2.py        # sinh main/golden_v2.h (20 ảnh) từ v2 golden_output_mem/
│   └── bench.py                # CLI PC: status, test1, test2, stop, ota, mock
├── main/
│   ├── CMakeLists.txt
│   ├── idf_component.yml       # espressif/esp32-camera
│   ├── local_config.example.h  # mẫu SSID, mật khẩu, IP tĩnh tùy chọn
│   ├── local_config.h          # (.gitignore) cấu hình mạng local khi build
│   ├── cnn_proto.h             # copy từ esp32_cnn_spi/main/cnn_proto.h (không sửa bản gốc)
│   ├── golden_v2.h             # 20 ảnh golden v2 + expected D + expected person
│   ├── fpga_spi.h / fpga_spi.c # driver HSPI 5 dây dùng spi_result_ready
│   ├── cam_preproc.h / .c      # OV2640 QQVGA grayscale + baseline / topcut_norm
│   ├── bench_runner.h / .c     # state machine: IDLE / TEST1 / TEST2 + ring buffer
│   ├── http_ota_api.h / .c     # REST/binary API + POST /ota
│   └── app_main.c              # boot, Wi-Fi STA, rollback check, khởi động server
└── host_test/
    ├── test_proto_and_spi.c    # unit test host: chuẩn hóa 5 dây spi_result_ready + retry
    └── test_bench_mock.py      # test bench.py với mock HTTP server trên PC
```

### 5.3 Phân vùng 4 MB, cấu hình Wi-Fi và OTA + Rollback

**Bảng phân vùng `partitions_ota.csv` (flash 4 MB, không cần partition `factory`):**

| Tên | Loại / Subtype | Offset | Kích thước |
|---|---|---|---|
| `nvs` | `data / nvs` | `0x009000` | `0x006000` (24 KB) |
| `otadata` | `data / ota` | `0x00F000` | `0x002000` (8 KB) |
| `phy_init` | `data / phy` | `0x011000` | `0x001000` (4 KB) |
| `ota_0` | `app / ota_0` | `0x020000` | `0x1E0000` (1.875 MB) |
| `ota_1` | `app / ota_1` | `0x200000` | `0x1E0000` (1.875 MB) |

Tổng dùng tới `0x3E0000` (< `0x400000`). Dư sức chứa ESP-IDF Wi-Fi + `esp_http_server` + `esp32-camera` + 40 KB ảnh golden.

**Cấu hình Wi-Fi đơn giản (bỏ SoftAP provisioning):**
- Điền `WIFI_SSID`, `WIFI_PASS` (và tùy chọn `STATIC_IP`/`GATEWAY`/`NETMASK`) vào `main/local_config.h` (đưa vào `.gitignore`, đi kèm `local_config.example.h`).
- Lưu dự phòng: nếu chưa tồn tại `local_config.h`, build báo lỗi rõ hướng dẫn copy từ `local_config.example.h`.
- Khi boot: kết nối STA, tắt Wi-Fi power save (`WIFI_PS_NONE`) để API/ảnh/OTA phản hồi ổn định, in địa chỉ IP ra UART0 và trả trong `/api/status`. Nếu mất Wi-Fi lúc chạy thì tự reconnect định kỳ (backoff đơn giản).

**Luồng OTA an toàn (`CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`):**
1. PC gửi binary `.bin` qua `POST /ota` (raw body `application/octet-stream`, kèm optional header `X-Image-Size` hoặc dựa vào `Content-Length`).
2. Firmware tạm dừng task Test 1/Test 2 (chuyển về `IDLE` và chờ release SPI/camera lock), ghi từng chunk vào phân vùng OTA kế tiếp qua `esp_ota_begin` → `esp_ota_write` → `esp_ota_end` → `esp_ota_set_boot_partition`, trả HTTP `200 {"ok":true,"rebooting":true}` rồi trễ ~300 ms và gọi `esp_restart()`.
3. Ở lần boot đầu của slot mới (trạng thái `ESP_OTA_IMG_PENDING_VERIFY`):
   - **Thứ tự khởi động an toàn:** init NVS → kết nối Wi-Fi STA → khởi động HTTP server (đặc biệt endpoint `/api/status` và `/ota`) → init SPI/camera nhẹ (không chạy vòng test nặng ngay).
   - Chờ **10 s chạy ổn định** với Wi-Fi đã có IP và HTTP server sống (nếu khởi động Wi-Fi thất bại quá 30 s thì chủ động gọi `esp_ota_mark_app_invalid_rollback_and_reboot()`).
   - Đạt điều kiện mới gọi `esp_ota_mark_app_valid_cancel_rollback()`. Nhờ đó lỗi Wi-Fi hoặc crash/WDT lúc boot sẽ tự động quay về slot cũ mà không cần cắm lại board UART.
   - `firmware_version` lấy từ hash ngắn/build timestamp (`__DATE__ " " __TIME__` hoặc `PROJECT_VER`) để `bench.py ota` xác nhận đúng bản mới đã chạy lên.

### 5.4 Giao thức SPI 5 dây dùng `spi_result_ready`

Dùng lại nguyên vẹn `cnn_proto.h` (`CNN_HEADER = 0xA5`, `cnn_crc4`, `cnn_crc8`, `cnn_build_pixel_packet`, `cnn_parse_readback`). Cấu hình `SPI2_HOST` (HSPI), Mode 0, MSB first, `2.5 MHz`, `SPI_DMA_DISABLED`, `CS` thủ công `GPIO15`, `CS_GAP_US = 1`, `GUARD_US = 6`.

**Đồng bộ rảnh (`prepare_idle`) — bù cho việc không nối `spi_busy`:**
1. Nếu `PIN_RDY (GPIO2) == 1`: đang có gói cũ trong `T_RES` → đọc xả 48-bit (MOSI = 0) + chờ `GUARD_US = 6 µs`. Kiểm tra lại `PIN_RDY == 0`; nếu vẫn bằng `1` → trả lỗi `RDY_STUCK_HIGH`.
2. Riêng **lần đầu sau boot/reboot** (có thể ESP32 reboot đúng lúc FPGA đang tính `T_RUN`/`T_DEC` ~13.8 ms): poll `PIN_RDY` tối đa `25 ms`; nếu lên `1` giữa chừng thì xả 48-bit + `GUARD_US = 6 µs` rồi kiểm tra lại `PIN_RDY == 0`. Nếu vẫn `0` suốt `25 ms` thì coi là `T_IDLE` (hoặc FPGA chưa nạp `.sof` — sẽ bị phát hiện ngay bởi timeout của khung đầu).

**Một lượt chạy khung (`fpga_run_frame`):**
1. Gọi `prepare_idle()`.
2. Gửi header `0xA5` (8 SCK) + 4096 gói pixel thứ tự raster `(0,0) → (63,63)` (ghi nhận `tx_ms`).
3. Chờ `PIN_RDY == 1` bằng polling ngắn (timeout `RESULT_TIMEOUT_MS = 50 ms`, dư ~3.6× so với 13.8 ms tính toán). Hết 50 ms mà `PIN_RDY` vẫn `0` → `RUN_TIMEOUT`.
4. Đọc đúng 48 SCK trên `spi_cs` (one-shot), chờ `GUARD_US = 6 µs`, ghi nhận `wait_ms`.
5. Kiểm tra ngay `PIN_RDY == 0` sau `GUARD_US`: nếu vẫn `1` → `RDY_STUCK_HIGH`.
6. Parse bằng `cnn_parse_readback(rx)`:
   - `!crc_ok || !reserved_ok` → `RUN_BAD_PACKET` (gồm cả gói toàn 0).
   - `frame_err == 1` → `RUN_FRAME_ERR`.
   - Ngược lại → `RUN_OK` với `(result, person)`.
7. Chính sách retry: tối đa `MAX_FRAME_TRIES = 3` (trừ `RDY_STUCK_HIGH` báo ngay để dễ debug phần cứng), giữa các lần thử chờ ngắn ~5 ms rồi chạy lại từ `prepare_idle()`. Lưu mã lỗi lần đầu (`first_code`) và số lần thử (`tries`).

### 5.5 Bài test 1: 20 ảnh golden v2, chu kỳ 2 s ± 500 ms

**Bộ 20 ảnh mặc định (`main/golden_v2.h` sinh bởi `tools/gen_golden_v2.py`):**

- Đọc từ `v2/person_cnn_accelarator_v2/golden_output_mem/`, tự kiểm tra chéo với `webcam_opt/v2_infer.py` lúc sinh file (fail ngay nếu có bất kỳ sai lệch nào).
- Danh sách 20 ảnh (bao phủ cả `person = 0` lẫn `person = 1`, `D` âm/dương, ảnh biên và ảnh sát ngưỡng `T = 12912`):
  - **3 ảnh biên (`edge`):** `edge00_all_zero` (`D = 4832`, `person = 0`), `edge01_all_max_15` (`D = -42816`, `person = 0`), `edge14_sparse_1pct_15` (`D = 13504`, `person = 1` — sát trên ngưỡng).
  - **6 ảnh người (`real_pos`, `person = 1`):** `real_pos00` (`101376`), `real_pos02` (`28288`), `real_pos03` (`20448`), `real_pos05` (`22592`), `real_pos08` (`60864`), `real_pos09` (`60768`).
  - **11 ảnh ngẫu nhiên (`rnd`, `person = 0`):** `rnd00`..`rnd10` (`D` từ `-48736` đến `-20640`).
- Kích thước flash: `20 × 2048 B = 40 KB` (nằm trong `.rodata`).

**Cơ chế chạy:**
- Mặc định chọn chỉ số ảnh ngẫu nhiên (`esp_random() % 20`); có tùy chọn tuần tự `order=seq|rand` khi khởi động Test 1.
- Khoảng nghỉ giữa các lần gửi: ngẫu nhiên đều trong `[interval_ms - jitter_ms, interval_ms + jitter_ms]`, mặc định `2000 ± 500 ms` (`1500–2500 ms`).
- Kiểm tra: `RUN_OK && result == expected_D && person == expected_person`. Nếu `RUN_OK` nhưng sai `D` hoặc `person` → ghi `RUN_MISMATCH` (không retry che giấu lỗi logic!).
- Lưu mỗi lần chạy vào ring buffer 64 bản ghi có `seq` tăng đơn điệu (reset không sao, kèm `run_id` ngẫu nhiên mỗi khi bắt đầu phiên test để `bench.py` nhận ra phiên mới/reboot).
- Cộng dồn bộ đếm tổng và theo từng ảnh: `sent`, `pass`, `fail`, `retried`, `err_timeout`, `err_frame_err`, `err_bad_pkt`, `err_mismatch`, `err_rdy_stuck`, `last_err`.

### 5.6 Bài test 2: Camera OV2640 trực tiếp → FPGA mỗi 2 s

**Lựa chọn tối giản cho bench kiểm tra kết nối:**
- Cấu hình OV2640 cố định ở **`PIXFORMAT_GRAYSCALE`, `FRAMESIZE_QQVGA` (`160×120`, tỉ lệ 4:3)** — bỏ qua việc nén/giải mã JPEG và chuyển chế độ cảm biến vì mục tiêu hiện tại là kiểm tra kết nối & độ hợp lý của kết quả FPGA mỗi 2 s.
- Dùng `fb_count = 1` (hoặc xả 1 khung cũ tùy thực tế `esp_camera` với `CAMERA_GRAB_LATEST`) để mỗi mẫu 2 s là khung mới nhất. Giữ PSRAM bật sẵn trên `GPIO16`.
- Chu kỳ mặc định: `2000 ms` (cấu hình được qua API).

**Tiền xử lý về 64×64 4-bit (`cam_preproc.c`):**
- `baseline`: toàn khung `160×120` → bilinear resize `64×64` → `>> 4`.
- `topcut_norm` (mặc định): cắt bỏ 35% đỉnh ảnh (giảm chói đèn trần theo kinh nghiệm từ `webcam_opt/`) → chuẩn hóa tương phản số nguyên nhẹ → bilinear resize `64×64` → `>> 4`.
- Lưu đúng mảng 64×64 đã nén `2048 B` (4-bit packed, low nibble = pixel chẵn, khớp `cnn_pixel()`) cùng khung `160×120` gốc (`19200 B`) vào cùng **một snapshot buffer** được bảo vệ bởi mutex (chỉ cập nhật trọn vẹn sau khi lượt FPGA xong!).

**Kiểm chứng chéo bit-exact trên PC (`bench.py test2`):**
- `bench.py` tải snapshot nguyên tử (`GET /api/cam/latest`), giải nén `2048 B` thành mảng `(64, 64)` giá trị `0..15`, gọi trực tiếp `webcam_opt/v2_infer.py` (`load_weights()` + `forward()`) để tính `D_pc` và `person_pc`.
- In và ghi CSV cả hai giá trị: `D_fpga`, `D_pc`, `delta = D_fpga - D_pc`, `person_fpga`, `person_pc`, `frame_err`, `crc_ok`, `tx_ms`, `wait_ms`, `tries`.
  - Nếu `delta == 0`: đường truyền SPI và FPGA **chính xác bit-exact 100%** — nếu dự đoán `person` chưa hợp mắt người thì nguyên nhân chắc chắn là ánh sáng/góc camera/tiền xử lý.
  - Nếu `delta != 0`: lỗi nằm ở đường dây SPI, CRC, timing hoặc bitstream FPGA.
- Lưu/cập nhật ảnh xem trước ghép đôi (`raw 160×120` phóng to cạnh `64×64 4-bit` phóng to, kèm dòng chữ overlay `D_fpga`, `D_pc`, `person`, `MATCH/DIFF`) ra file PNG hoặc cửa sổ OpenCV (tùy chọn `--show`).

### 5.7 Hợp đồng HTTP API (ESP32-CAM ↔ `bench.py`)

| Method & Path | Mô tả |
|---|---|
| `GET /api/status` | JSON: `fw_ver`, `ota_slot`, `ota_state`, `ip`, `rssi`, `uptime_s`, `mode` (`idle`/`test1`/`test2`), `run_id`, `seq_latest`, `cam_ok`, `spi_rdy_pin`, `stats` (bộ đếm lỗi/pass/fail/retry), `last_err`. |
| `POST /api/mode` | JSON body: `{"mode":"idle"}`, `{"mode":"test1","interval_ms":2000,"jitter_ms":500,"order":"rand"}`, hoặc `{"mode":"test2","interval_ms":2000,"preproc":"topcut_norm"}`. Trả `200` + trạng thái mới. |
| `GET /api/results?since=<seq>` | JSON: `run_id`, `dropped`, `results: [{seq, ts_ms, kind, img_idx, img_name, exp_d, exp_person, got_d, got_person, code, first_code, tries, tx_ms, wait_ms, frame_err, crc_ok}]`. Dùng chung cho cả Test 1 và bản ghi tóm tắt Test 2. |
| `GET /api/cam/latest` | Binary snapshot nguyên tử (trả `204` nếu chưa có khung nào): header 8 byte `magic="CAMB"` (`4 B`) + `meta_len` (`uint32 BE`), tiếp theo là JSON metadata (cùng các trường `seq`, `ts_ms`, `preproc`, `got_d`, `got_person`, `code`, `tries`, `tx_ms`, `wait_ms`, `raw_w=160`, `raw_h=120`, `raw_len=19200`, `packed_len=2048`), rồi `19200 B` ảnh xám `160×120`, rồi `2048 B` ảnh 64×64 4-bit packed. |
| `POST /ota` | Body nhị phân thô (`firmware.bin`). Dừng test đang chạy, ghi slot OTA kế tiếp, trả `200 {"ok":true,"rebooting":true}` rồi reboot. Nếu lỗi header/flash/kích thước → `400`/`500` JSON mô tả lỗi, không đổi boot partition. |

Các lệnh `bench.py`:
- `bench.py --host <ip> status`
- `bench.py --host <ip> test1 [--count N] [--duration S] [--interval-ms 2000] [--jitter-ms 500] [--order rand|seq] [--csv test1.csv]`
- `bench.py --host <ip> test2 [--count N] [--interval-ms 2000] [--preproc topcut_norm|baseline] [--csv test2.csv] [--save-dir out/] [--show]`
- `bench.py --host <ip> stop`
- `bench.py --host <ip> ota <path-to-bin>` (tự poll `/api/status` chờ reboot xong và xác nhận `fw_ver` mới + `ota_state == valid`).

---

## 6. Chiến lược kiểm thử

1. **Test trên PC (không cần board):**
   - `tools/gen_golden_v2.py` xác nhận 20/20 ảnh khớp `v2_infer.py` (đã xác nhận nguồn 60/60 vector gốc `mismatch = 0`).
   - `host_test/test_proto_and_spi.c` (kế thừa mock từ `esp32_cnn_spi/host_test/`): kiểm tra `prepare_idle` xả `T_RES` qua `spi_result_ready`, phát hiện `RDY_STUCK_HIGH`, retry `RUN_TIMEOUT`/`RUN_FRAME_ERR`/`RUN_BAD_PACKET`, phân biệt `RUN_MISMATCH` với `RUN_OK`.
   - `host_test/test_bench_mock.py`: dựng mock HTTP server giả lập đủ 5 endpoint (`/api/status`, `/api/mode`, `/api/results`, `/api/cam/latest`, `/ota`) để kiểm tra `bench.py` parse đúng CSV, phát hiện `dropped`, giải nén `2048 B` và khớp `v2_infer.py` bit-exact.
2. **Checklist trên phần cứng thật:**
   1. Nạp UART lần đầu (tháo tạm `GPIO2`, kéo `GPIO0` xuống GND), kiểm tra serial in IP + `ota_0`.
   2. Cắm lại 5 dây cố định (gồm `GPIO2 → spi_result_ready`), nạp `.sof` FPGA v2, kiểm tra `bench.py status`.
   3. Thử `bench.py ota` với bản sửa `fw_ver` (và thử 1 bản cố ý sai Wi-Fi/crash nếu muốn kiểm chứng tự rollback về slot cũ).
   4. Chạy `bench.py test1 --count 100` (`2 s ± 500 ms`): kỳ vọng `pass = 100, fail = 0`, cả 7 ảnh `person = 1` và 13 ảnh `person = 0` khớp tuyệt đối.
   5. Rút tạm 1 dây (ví dụ `MISO` hoặc `CS`) khi Test 1 đang chạy → thấy đếm lỗi tăng rõ ràng, không treo; cắm lại → tự quay lại `PASS`.
   6. Chạy `bench.py test2 --count 20 --save-dir out/`: xác nhận `delta = D_fpga - D_pc == 0` ở cả 20 khung, mở ảnh ghép kiểm tra trực quan khung `160×120` và `64×64 4-bit`.

---

## 7. Các chi tiết giao cho người triển khai (Left to the Builder)

- Kích thước stack, mức ưu tiên các task FreeRTOS và thiết kế mutex chia sẻ SPI/camera/snapshot.
- Công thức số nguyên cụ thể cho `topcut_norm` trong `cam_preproc.c` (giữ nhẹ, tránh float nặng).
- Có dùng thêm `GPIO_INTR_POSEDGE` hay polling đơn giản khi chờ `spi_result_ready` (Wi-Fi luôn bật nên polling `esp_rom_delay_us` / `vTaskDelay(1)` rất gọn).
- Kích thước bộ đệm đọc chunk cho `POST /ota` (ví dụ 4 KB) và timeout HTTP server.
- Định dạng xuất PNG ghép đôi ở `bench.py test2` (dùng `Pillow` có sẵn trong môi trường Python, `--show` tùy chọn nếu có OpenCV/Tkinter).
- Đèn LED đỏ `GPIO33` nháy báo trạng thái (nếu muốn nhìn nhanh không cần mở PC).
- Cơ chế xóa/dùng `NVS` hoặc chỉ `local_config.h` cho thông tin Wi-Fi.
