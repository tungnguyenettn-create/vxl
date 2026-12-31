# Hardware Test Plan — Chạy ngay, không cần phần cứng ngoài

Date: 2026-12-13.
Phạm vi: chỉ board ESP32 + FPGA + cáp USB. Không logic analyzer, không đổi dây, không trở kéo ngoài, không thao tác chân MISO.

Tài liệu đầy đủ (gồm cả test cần thiết bị đo): `hardware_test/HARDWARE_TEST_PLAN.md`.

## 1. Có thể chạy ngay, không sửa code

| ID | Test | Cách chạy | Kỳ vọng |
|---|---|---|---|
| N1 | B1 — 1000 frame random | Flash firmware hiện tại, đọc log đến `SUMMARY` | `pass=1000 fail=0`, ~176 s |
| N2 | F1 — 20 ảnh hiện có | Cùng run N1, log từng `img <name> ok` | Đủ 20 tên ảnh khác nhau, D/người khớp golden |
| N3 | D1 — reset ESP32 khi có kết quả chưa đọc | Bấm EN ESP32 trong/ngay sau lúc đang readback, lặp 20 lần | Lần boot kế tiếp log `stale spi_result_ready = 1, draining one packet` (nếu gặp đúng thời điểm), ảnh đầu đạt |
| N4 | D4 một phần — reset FPGA giữa run | Firmware hiện tại tự pulse GPIO27 tại iter 500 | 500 frame sau reset vẫn đạt; log reset cho `spi_busy=0 spi_result_ready=0` |

Lệnh:

```bash
cd hardware_test/esp32_cnn_spi
. /home/void-dreamers/.espressif/tools/activate_idf_v5.3.6.sh
idf.py build
idf.py -p /dev/serial/by-id/usb-1a86_USB_Serial-if00-port0 -b 460800 flash
```

Ghi log bằng pyserial (tránh khóa cổng khi flash):

```bash
/home/void-dreamers/.espressif/tools/python/v5.3.6/venv/bin/python - <<'PY'
import serial, time
s = serial.Serial('/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0', 115200, timeout=0.2)
s.setDTR(False); s.setRTS(True); time.sleep(0.15); s.setRTS(False)
t = time.time()
with open('run.log', 'wb') as f:
    while time.time() - t < 220:
        d = s.read(4096)
        if d: f.write(d)
s.close()
PY
```

Không hardcode `ttyUSBn`: số cổng đổi theo thứ tự cắm.

## 2. Cần sửa firmware, vẫn không cần đồ ngoài

Tất cả mục dưới đây chỉ sửa `hardware_test/esp32_cnn_spi/main/main.c` (+ regenerate `main/images.h`), flash lại.

### 2.1 FW1 mở rộng — thống kê

Thêm bộ đếm:

- `first_try_ok`, `retry_count`, `fail_timeout`, `fail_frame_err`, `fail_bad_crc`, `fail_mismatch`, `fail_not_idle`, `fail_spi`;
- thời gian gửi frame và thời gian chờ kết quả: min/avg/max;
- đếm pass theo từng ảnh (`per_image_pass[NUM_IMAGES]`);
- summary một dòng dễ parse:

```
[SUMMARY] sends=1000 first=... retry=... fail=... mismatch=... t_send_ms=min/avg/max t_wait_ms=min/avg/max
```

Dùng cho: B1, B2, F1, F4, và mọi test C/E/F.

### 2.2 FW2 — chế độ inject

Thêm `test_cfg` và hook tại các điểm đã có sẵn:

| Hook | Vị trí | Test |
|---|---|---|
| bỏ header | `run_once`, trước `send_header()` | C1 |
| bỏ gói k | `send_pixel()` | C2, C3, C4 |
| sai CRC-4 gói k | sau `cnn_build_pixel_packet`, lật bit `tx_data[3]` | C5 |
| đổi pixel + CRC hợp lệ | sửa pix rồi build lại gói | C6 |
| 31 hoặc 33 xung | gửi gói bằng `length = 31/33` | C7 |
| flip byte RX | sau `read_packet`, lật 1 bit trong `rx[]` | C8 |
| đọc sớm | gọi `read_packet` trước `wait_result_ready` | C9 |
| gửi gói trong lúc tính | gọi `send_pixel` sau frame thứ k | C10 |
| header khi đang T_RES | gửi `send_header` sau khi result đã có | C11 |
| đọc 24 xung | transaction `length = rxlength = 24` | C12 |
| đọc lần 2 | gọi `read_packet` ngay sau lần đọc đủ | C13 |
| `esp_restart()` | trước/sau gói k hoặc sau 20 xung đọc | D2, D3 |
| pulse `rst_n` | trước khi gửi, sau header, sau gói cuối, trước readback | D4 đủ 3 pha |
| `CS_GAP_US`, `GUARD_US`, nghỉ gói | biến runtime thay cho `#define` | E2, E3, E5, E6 |
| SCK Hz | `spi_bus_t`/device clock thay đổi lúc init | E1 |

Chọn mode bằng menuconfig hoặc một dòng lệnh UART. Đề xuất Kconfig:

```
CONFIG_CNN_TEST_MODE=0        # 0 normal, 1 inject
CONFIG_CNN_INJECT=drop_pkt
CONFIG_CNN_INJECT_INDEX=2000
CONFIG_CNN_SPI_HZ=2500000
CONFIG_CNN_CS_GAP_US=1
CONFIG_CNN_GUARD_US=5
```

### 2.3 F3 — ảnh gần ngưỡng

Sửa `tools/gen_multi_images.py` cho phép thêm `rnd0795` (D=2656), `img0353`, `img0411` (D=2880). Không có golden `D=2688`, nên chỉ kiểm được hai phía của ngưỡng.

### 2.4 F4 — xen kẽ person/non-person

Chọn ảnh theo thứ tự cố định: một ảnh `D>2688`, kế tiếp `D<=2688`, lặp 100 lần. Không dùng `esp_random()` trong mode này.

### 2.5 B2 — soak

Đổi `ITERATIONS 1000` → `50000`. Dự kiến 2.4–3 giờ. Log mỗi giờ tổng hợp retry/fail.

### 2.6 FW3 — UART bridge cho F2

Thêm mode nhận ảnh qua UART thay vì bảng `images.h`:

- PC → ESP32: `A5 5A | len=2048 (2 byte) | 2048 byte packed | crc16`;
- ESP32 → PC: `6 byte readback | flags | retry | ms(2) | crc16`;
- 921600 baud; PC đọc `tb/image_list.txt`, so `D` và `person`;
- dự kiến 1946 ảnh ≈ 7 phút.

Đây là hạng mục code lớn nhất trong phạm vi không cần đồ ngoài.

## 3. Danh sách test chạy được sau khi có firmware

| ID | Test | Điều kiện firmware | Thời gian ước tính |
|---|---|---|---|
| B1 | 1000 frame | hiện tại | ~3 phút |
| B2 | 50000 frame | đổi `ITERATIONS` | 2.4–3 h |
| F1 | 20 ảnh | hiện tại hoặc FW1 | ~3 phút |
| F3 | 2 phía ngưỡng | regenerate images.h | ~1 phút |
| F4 | xen kẽ 100 | FW1 thứ tự cố định | ~30 s |
| F2 | 1946 ảnh | FW3 | ~7 phút |
| C1 | bỏ header | FW2 | ~20 s |
| C2 | bỏ gói cuối | FW2 | ~20 s |
| C3 | bỏ gói đầu | FW2 | ~20 s |
| C4 | bỏ gói 2000 | FW2 | ~20 s |
| C5 | lật CRC-4 | FW2 | ~20 s |
| C6 | pixel + CRC hợp lệ | FW2 | ~20 s |
| C7 | 31/33 xung | FW2 | ~40 s |
| C8 | flip RX buffer | FW2 | ~20 s |
| C9 | đọc sớm | FW2 | ~20 s |
| C10 | gói khi đang tính | FW2 | ~20 s |
| C11 | header khi T_RES | FW2 | ~20 s |
| C12 | đọc 24 xung | FW2 | ~20 s |
| C13 | đọc lần hai | FW2 | ~20 s |
| D2 | restart tại gói 100/2048/4095 | FW2 | ~60 s |
| D3 | restart sau 20 xung đọc | FW2 | ~20 s |
| D4 | reset FPGA 3 pha | FW2 | ~60 s |
| E1 | quét SCK 1/2.5/5/8/10 MHz | FW4 | ~15 phút |
| E2 | CS_GAP 1→0 µs | FW2 | ~3 phút/mức |
| E3 | GUARD 5→0 µs | FW2 | ~3 phút/mức |
| E5 | CS low 10 µs, 1 ms trước SCK | FW2 | ~6 phút |
| E6 | nghỉ gói 100 µs, 10 ms, 100 ms | FW2 | ~10 phút |
| E7 | Wi-Fi (tùy chọn) | code Wi-Fi | ~5 phút |

Sau mỗi test C/D phải chạy 5 ảnh bình thường và đạt, trước khi kết luận PASS.

## 4. Không chạy được trong phạm vi này

| ID | Lý do |
|---|---|
| A1–A5 | cần logic analyzer ≥8 kênh, ≥50 MS/s |
| A2/A3/A5 số đo thật | cần analyzer |
| C14 | cần kéo/ngắt dây MISO |
| E4 | cần thay dây 30 cm |
| E2/E3 ngưỡng ns thật | cần analyzer; firmware chỉ cho biết pass/fail |
| D5 đo CS glitch | cần 10 kΩ + analyzer; chỉ làm được phần "ảnh đầu đạt" bằng rút/cắm nguồn |

## 5. Tiêu chí đạt

1. C6: D sai + `frame_err=0` + CRC đúng phải được báo `mismatch`/FAIL, không bao giờ PASS. Vi phạm = dừng đợt test.
2. Mỗi test C/D: phục hồi trong ≤3 lần gửi lại; 5 ảnh kế tiếp đạt.
3. B2: 0 kết quả sai; dưới 1 retry/1000 ảnh. Ghi số thực tế dù đạt hay không.
4. E1: ghi tần số cao nhất đạt 1000/1000; không giả định 12.5 MHz.
5. F2: 1946/1946 khớp `D` và `person`.

## 6. Thứ tự thực hiện

1. N1–N4 ngay với firmware hiện tại (đã có baseline B1 PASS).
2. FW1 mở rộng + regenerate `images.h` cho F3 → chạy F1, F3, F4, B2.
3. FW2 → chạy C1–C13, D2–D4, E2/E3/E5/E6.
4. FW4 → E1.
5. FW3 → F2.
6. E7 nếu còn thời gian.

## 7. Bảng kết quả

| ID | Kết quả | Số đo | Ghi chú |
|---|---|---|---|
| N1/B1 | PASS (2026-12-13) | 1000/1000, 176.0 s | firmware hiện tại |
| N2/F1 | | | |
| N3/D1 | | | |
| N4/D4 một phần | | | |
| B2 | | | |
| F3 | | | |
| F4 | | | |
| F2 | | | |
| C1 | | | |
| C2 | | | |
| C3 | | | |
| C4 | | | |
| C5 | | | |
| C6 | | | |
| C7 | | | |
| C8 | | | |
| C9 | | | |
| C10 | | | |
| C11 | | | |
| C12 | | | |
| C13 | | | |
| D2 | | | |
| D3 | | | |
| D4 đủ | | | |
| E1 | | | |
| E2 | | | |
| E3 | | | |
| E5 | | | |
| E6 | | | |
| E7 | | | |

Giá trị hợp lệ: `PASS`, `FAIL`, `SKIP (lý do)`.

## 8. Lưu ý vận hành

- `rst_n` = FPGA pin 51 = ESP32 GPIO27; bitstream phải compile với `PIN_51` thì reset mới có tác dụng.
- Dùng `/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0`; cổng `/dev/ttyUSB0` còn lại là UART của FPGA.
- Chỉ một tiến trình được mở cổng ESP32; đóng monitor trước khi flash.
- Log dài (B2) nên ghi ra file, không in toàn bộ ra terminal.
- Khi thấy lỗi lạ: giữ nguyên board, đọc log, không reset trước khi ghi lại mã lỗi.
