# Hardware Test Plan — ESP32 ↔ person_cnn_top

Date: 2026-12-13.
Board: Cyclone IV E EP4CE6E22C8N + ESP32-WROOM-32 DevKit.
Golden source: `golden_output_mem/` (1942 ảnh dataset + random, 4 ảnh corner), sinh bởi `golden_model_mem.py`.

## 1. Mục tiêu

Kiểm tra trên board thật những gì testbench RTL không kiểm được:

- đường SPI chạy ổn định dài hạn;
- hệ thống tự phục hồi sau lỗi gói, lỗi đọc, reset từng phía;
- kết quả đúng với nhiều ảnh và nhiều lớp.

Khối tính toán không test lại: golden lấy từ testbench (đã chạy ~1900 ảnh). Sai khác trên board chỉ có thể do đường truyền, reset hoặc firmware.

### Tiêu chí đạt bắt buộc

1. Không có kết quả sai nào mà `frame_err = 0` và CRC-8 đúng. Vi phạm = FAIL toàn bộ đợt test.
2. Mọi lỗi gây ra phải phục hồi bằng gửi lại, tối đa 3 lần, không cần reset FPGA (trừ D4 ghi rõ).
3. Không kẹt vĩnh viễn: sau mỗi test lỗi, ít nhất 5 ảnh bình thường phải đạt.
4. Soak: 0 kết quả sai, dưới 1 lần gửi lại trên 1000 ảnh. Ghi số thực tế, đạt hay không đạt.

### Ngoài phạm vi

Đóng timing, đo metastability trực tiếp, kiểm chứng hình thức. Soak chỉ là bằng chứng thống kê.

## 2. Cấu hình hiện tại

| Hạng mục | Giá trị |
|---|---|
| SCK | 2.5 MHz, mode 0, MSB first |
| SPI pins | SCK GPIO18, MOSI GPIO23, MISO GPIO19, CS GPIO17 |
| Status pins | spi_busy GPIO21, spi_result_ready GPIO22 |
| FPGA reset | `rst_n` = FPGA pin 51, do ESP32 GPIO27 điều khiển (active low) |
| Clock | 50 MHz (X2), SDC 20 ns |
| Ngưỡng person | `D > 2688` |
| ESP32 serial | CH340, dùng `/dev/serial/by-id/usb-1a86_USB_Serial-if00-port0` |
| FPGA UART | CH340 còn lại, hiện `/dev/ttyUSB0` |

Kết quả baseline ngày 2026-12-13, firmware hiện tại:

```
1000 frame random từ 20 ảnh: pass=1000 fail=0, 176.0 s
gửi 4096 gói: 147.5 ms;  result_ready: 13.7 ms
rgpio27 reset: spi_busy=0, spi_result_ready=0 khi giữ low; reset giữa run hoạt động
```

Dữ liệu golden:

- `golden_output_mem/images.json`: `name`, `D`, ngưỡng `T=2688`.
- `golden_output_mem/<name>_fc.mem`: 32 dòng; **dòng cuối** là `D` signed 32-bit. Không dùng số dòng cố định.
- `tb/image_list.txt`: 1946 dòng `name D person kind`.
- `corner0`: `D = -48992` (0xFFFF40A0), person = 0.
- Không có ảnh nào có `D` trong khoảng 2680–2700. Gần ngưỡng nhất: `rnd0795 D=2656` (0), `img0353`/`img0411 D=2880` (1). `D = 2688` không tồn tại trong bộ golden.

## 3. Điều chỉnh so với bản đề xuất

| Mục | Đề xuất gốc | Điều chỉnh | Lý do |
|---|---|---|---|
| A2 | Thực tế 60–120 ms | 140–160 ms | Đo được 147.5 ms; overhead phần mềm ~23 µs/gói |
| B1 | ~10 phút | ~3 phút + log | 176 ms/frame |
| B2 | 1.5–2 giờ | 2.4–3 giờ | 50.000 × 176 ms = 2.44 h |
| F2 | 4–5 phút | ~7 phút | 1946 × (176 ms + UART ~22 ms + round trip) |
| F3 | D trong 2680–2700 | Dùng 2656 và 2880 | Không có golden trong khoảng yêu cầu |
| D4 | Bấm nút reset FPGA | Pulse GPIO27 từ ESP32 | `rst_n` đã đổi sang pin 51; nút SW11 (pin 88) không còn nối reset |
| D5 | Chỉ cần khi thấy CS glitch | Bắt buộc gắn 10 kΩ CS→3V3 trước khi đo | GPIO17 nổi trong lúc boot; glitch là ngoài phạm vi RTL |
| E1 | Giới hạn thiết kế 12.5 MHz | Xem là giả thuyết cần đo | 50 MHz clk chỉ có 2 clk mỗi nửa chu kỳ tại 12.5 MHz |
| E7 | Test bắt buộc | Tùy chọn | Tăng độ phức tạp firmware, không kiểm chức năng CNN |
| A1–A5 | Bắt buộc | BLOCKED nếu không có logic analyzer | Không thay bằng firmware được |

## 4. Firmware cần xây

Code hiện tại: `hardware_test/esp32_cnn_spi/main/main.c` đã có FW1 một phần (1000 frame random 20 ảnh, đếm pass/fail, reset GPIO27 ở boot và giữa run) nhưng chưa có thống kê retry/thời gian, chưa có chế độ gây lỗi, chưa có UART bridge.

| ID | Nội dung | Dùng cho |
|---|---|---|
| FW1 | Mở rộng vòng lặp: đếm đạt lần 1, số retry theo loại lỗi (`timeout`, `frame_err`, `bad_crc`, `mismatch`, `not_idle`), thời gian gửi/đọc min–avg–max, đếm theo từng ảnh, summary dạng máy đọc được | B1, B2, F1, F4 |
| FW2 | Chế độ inject qua Kconfig hoặc lệnh UART: bỏ header, bỏ/corrupt gói k, sai CRC-4, đổi pixel + CRC hợp lệ, 31/33 xung, flip byte RX, đọc sớm, đọc 24 xung, `esp_restart()` tại gói k hoặc sau 20 xung đọc, pulse `rst_n` theo pha, đổi `CS_GAP_US`/`GUARD_US`/nghỉ giữa gói | C*, D2, D3, D4, E2, E3, E5, E6 |
| FW3 | UART bridge 921600: PC gửi 2048 byte ảnh packed, ESP32 trả 6 byte readback + trạng thái + số retry + thời gian; PC đối chiếu golden | F2 |
| FW4 | Chọn SCK lúc chạy: 1, 2.5, 5, 8, 10 MHz (APB 80 MHz chia 80/32/16/10/8) | E1 |

Thiết kế FW2/FW3 gợi ý:

- Một biến `test_cfg` gồm `mode`, `inject_packet`, `inject_delta`, `spi_hz`, `cs_gap_us`, `guard_us`, `pkt_gap_us`.
- FW3 frame: `A5 5A | len(2) | 2048 byte | crc16`; response: `6 byte readback | flags | retry | ms(2) | crc16`.
- Mọi chế độ in summary cuối dạng `[SUMMARY] mode=... sends=... pass=... retry=... fail=...` để script PC parse.

## 5. Nhóm A — Smoke phần cứng (logic analyzer, 1 ảnh img0000)

| ID | Test | Cách làm | Kỳ vọng / tiêu chí |
|---|---|---|---|
| A1 | Dạng sóng gói pixel | Chụp header + 4 gói đầu | SCK 2.5 MHz, mode 0, header 8 xung, mỗi gói 32 xung, MOSI ổn định cạnh lên; CS setup ≥100 ns (code ~1 µs); CS high giữa gói ≥60 ns |
| A2 | Thời gian gửi ảnh | Đo CS đầu tiên đến CS cuối gói (63,63); đọc log `pixels sent` | 140–160 ms; lý thuyết 52.4 ms; ghi overhead/gói (~23 µs) |
| A3 | Thời gian suy luận | Đo từ CS lên gói cuối đến `spi_busy` lên và `spi_result_ready` lên | busy lên sau vài clk; ready ~13.7 ms (685.304 clk @50 MHz) |
| A4 | Gói đọc | Chụp readback: CS low, đúng 48 xung | MISO = `00 00 0C 80 80 FC` cho img0000; ổn định cạnh lên |
| A5 | Trạng thái busy/ready và guard | Chụp một vòng ảnh, đo CS lên của readback đến CS xuống header kế | busy=0 ở T_IDLE/T_RX, 1 khi tính, về 0 khi có kết quả; ready về 0 sau đọc đủ; khoảng ≥2 µs (code ~6 µs) |

Nếu không có logic analyzer: đánh dấu A1–A5 **BLOCKED**, không suy ra từ log firmware.

## 6. Nhóm B — Soak

| ID | Test | Cách làm | Kỳ vọng |
|---|---|---|---|
| B1 | 1000 ảnh liên tục | FW1, lặp img0000 hoặc 20 ảnh cố định | 1000/1000; ghi retry (mục tiêu 0); thời gian thực ~3 phút |
| B2 | Soak 50.000 ảnh | FW1 chạy qua đêm, thống kê theo giờ | 0 sai; dưới 1 retry/1000 ảnh; dự kiến 2.4–3 h; ghi nhiệt độ nếu có |

Phân loại lỗi khi ghi nhận:

- timeout → mất header hoặc mất gói cuối;
- `frame_err=1` → FPGA phát hiện gói hỏng/mất;
- CRC-8 sai → nhiễu MISO hoặc lỗi đọc;
- D sai + `frame_err=0` + CRC đúng → nghiêm trọng, giữ nguyên trạng thái và chụp sóng ngay.

## 7. Nhóm C — Gây lỗi và phục hồi (FW2)

Mỗi test gây lỗi ở ảnh thứ k, sau đó: ảnh k phải đạt sau gửi lại, và 5 ảnh kế tiếp đạt, không reset FPGA.

| ID | Lỗi gây ra | Kỳ vọng |
|---|---|---|
| C1 | Bỏ header 0xA5 | Timeout; FPGA ở T_IDLE bỏ qua 4096 gói, busy=0; gửi lại đạt lần 2 |
| C2 | Bỏ gói cuối (63,63) | Timeout; FPGA kẹt T_RX; header mới restart frame; đạt lần 2 |
| C3 | Bỏ gói đầu (0,0) | Frame kết thúc, `frame_err=1`; gửi lại đạt |
| C4 | Bỏ gói giữa (2000) | `frame_err=1`; bắt buộc có, nếu không D có thể dùng pixel cũ; gửi lại đạt |
| C5 | Lật 1 bit CRC-4 gói 1000 | Gói bị từ chối, `frame_err=1`; gửi lại đạt |
| C6 | Đổi pixel gói 1000, tính CRC-4 hợp lệ | `frame_err=0`, D khác golden; firmware phải báo `mismatch`, tuyệt đối không PASS |
| C7 | Gói 1000 chỉ 31 xung; lặp lại với 33 xung | Cả hai `frame_err=1`; gửi lại đạt |
| C8 | Flip 1 bit trong buffer RX của ESP32 sau khi đọc | CRC-8 sai; firmware gửi lại cả ảnh (đọc one-shot); đạt |
| C9 | Đọc khi `spi_result_ready=0` | Giao dịch bị bỏ qua; dữ liệu sai CRC; kết quả thật vẫn đến và đọc được sau đó |
| C10 | Gửi vài gói pixel khi FPGA đang tính | Bị bỏ qua; kết quả không đổi; không `frame_err` |
| C11 | Gửi header khi kết quả chưa đọc (T_RES) | Header bị bỏ qua; result còn nguyên; đọc sau vẫn đúng |
| C12 | Readback bị ngắt: CS lên sau 24 xung | `spi_result_ready` vẫn 1; đọc lại đủ 48 bit ra đúng |
| C13 | Đọc lần hai ngay sau lần đọc đủ | ready=0; dữ liệu toàn 0, CRC-8 sai; firmware không nhận |
| C14 | Kéo MISO xuống GND hoặc ngắt dây | Mọi lần đọc CRC sai; 3 lần retry rồi FAIL; không bao giờ PASS |

## 8. Nhóm D — Reset và nguồn

| ID | Sự cố | Cách làm | Kỳ vọng |
|---|---|---|---|
| D1 | Reset ESP32 khi kết quả chưa đọc | Bấm EN ngẫu nhiên 20 lần trong FW1, hoặc `esp_restart()` sau T_DEC | Log `stale spi_result_ready = 1, draining one packet`; ảnh đầu đạt |
| D2 | Reset ESP32 giữa lúc gửi ảnh | FW2 `esp_restart()` tại gói 100, 2048, 4095 | FPGA kẹt T_RX; sau boot header restart; ảnh đầu đạt |
| D3 | Reset ESP32 giữa lúc đọc | FW2 restart sau 20 xung readback | Gói còn nguyên; boot drain; ảnh đầu đạt |
| D4 | Reset FPGA 3 pha | FW2 pulse GPIO27 khi: đang nhận ảnh, đang tính, đang có kết quả chưa đọc | ESP32 thấy timeout/ready=0, gửi lại cả ảnh, đạt; không cần reset ESP32. Không dùng nút SW11 |
| D5 | Thứ tự cấp nguồn | FPGA trước / ESP32 trước / cùng lúc, mỗi thứ tự 10 lần | Cần gắn 10 kΩ CS→3V3 trước khi đo; CS không xuống thấp giả khi ESP32 boot; ảnh đầu đạt |

## 9. Nhóm E — Margin vật lý

Mỗi mức chạy 1000 ảnh; ghi mức cao nhất còn 1000/1000.

| ID | Test | Cách làm | Kỳ vọng |
|---|---|---|---|
| E1 | Quét SCK | FW4: 1, 2.5, 5, 8, 10 MHz | Tìm fmax sạch; 12.5 MHz là giả thuyết giới hạn (2 clk/nửa chu kỳ), không phải cam kết |
| E2 | Giảm CS gap | FW2 `CS_GAP_US` 1 → 0, đo thực bằng analyzer | Xác định ngưỡng; tài liệu yêu cầu ≥100 ns trước SCK, ≥60 ns sau SCK và giữa gói |
| E3 | Giảm guard | FW2 `GUARD_US` 5 → 0 | Header sớm <2 µs sau CS lên bị từ chối; xác nhận guard hoạt động và ghi ngưỡng thật |
| E4 | Dây dài | SCK/MOSI/MISO 10 cm → 30 cm | 1000/1000; so sánh retry với dây ngắn |
| E5 | CS low kéo dài trước SCK | FW2 trễ 10 µs và 1 ms | Vẫn nhận đúng; ghi nếu có timeout ẩn |
| E6 | Nghỉ giữa các gói | FW2 100 µs, 10 ms, 100 ms | Vẫn nhận đúng |
| E7 | Wi-Fi khi đang chạy (tùy chọn) | Chạy B1 song song Wi-Fi scan/connect | Ghi phân bố thời gian gửi và số retry; không đặt tiêu chí cứng |

## 10. Nhóm F — Nhiều ảnh, đối chiếu golden

| ID | Test | Cách làm | Kỳ vọng |
|---|---|---|---|
| F1 | 20 ảnh | FW1 danh sách cố định 10 person + 10 non-person, gồm corner0 (D=-48992, person 0) và img0000 (D=3200, person 1) | D khớp tuyệt đối từng ảnh, kể cả số âm; mỗi ảnh chạy ít nhất 1 lần |
| F2 | 1946 ảnh | FW3 UART bridge 921600, PC đọc `tb/image_list.txt`, so D/person | 1946/1946; dự kiến ~7 phút; ghi retry |
| F3 | Gần ngưỡng | `rnd0795` (2656), `img0353` và `img0411` (2880) | person = 0, 1, 1 đúng; không có golden `D=2688` nên không test được biên bằng |
| F4 | Xen kẽ person/non-person | 100 ảnh liên tiếp, mỗi ảnh khác loại ảnh trước | Kết quả khớp golden riêng từng ảnh; không rò rỉ trạng thái |

## 11. Thứ tự và thời lượng

| Bước | Nội dung | Thời gian thực tế |
|---|---|---|
| 1 | Nhóm A (cần analyzer) | ~45 phút |
| 2 | B1 | ~5 phút |
| 3 | Viết FW1 mở rộng, FW2, FW3, FW4 | ~2 giờ |
| 4 | Nhóm C | ~1.5 giờ |
| 5 | Nhóm D | ~45 phút |
| 6 | Nhóm E | ~1 giờ |
| 7 | Nhóm F | ~1 giờ |
| 8 | B2 qua đêm | 2.4–3 giờ |

Bộ tối thiểu nửa ngày: A1–A5, B1, C2, C3, C5, C6, C12, D1, D2, D4, F1, sau đó B2.

Thứ tự bắt buộc: A trước (xác nhận sóng), B1 trước C (đường nền phải sạch), C6 phải chạy trước khi tin bất kỳ PASS nào, D4 sau khi FW2 có pulse reset.

## 12. Bảng ghi kết quả

| ID | Kết quả | Số đo | Ghi chú |
|---|---|---|---|
| A1 | | | |
| A2 | | | |
| A3 | | | |
| A4 | | | |
| A5 | | | |
| B1 | PASS (2026-12-13) | 1000/1000, 176.0 s | baseline firmware |
| B2 | | | |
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
| C14 | | | |
| D1 | | | |
| D2 | | | |
| D3 | | | |
| D4 | | | |
| D5 | | | |
| E1 | | | |
| E2 | | | |
| E3 | | | |
| E4 | | | |
| E5 | | | |
| E6 | | | |
| E7 | | | |
| F1 | | | |
| F2 | | | |
| F3 | | | |
| F4 | | | |

Kết quả hợp lệ: `PASS`, `FAIL`, `BLOCKED (thiếu <tool>)`, `SKIP (lý do)`.

## 13. Rủi ro và lưu ý

- `rst_n` giờ ở pin 51 (bank 3/4, `VIOB`): cần `VIOB` = 3.3 V. Bitstream phải compile sau khi qsf đổi `PIN_51`, nếu không reset không có tác dụng.
- Số cổng USB thay đổi theo thứ tự cắm; luôn dùng `/dev/serial/by-id/...`, không hardcode `ttyUSBn`.
- C6 là test quan trọng nhất: firmware hiện tại chỉ so D với golden nên đã phát hiện mismatch; phải giữ nguyên điều kiện này khi refactor.
- C9/C11/C12 phụ thuộc hành vi one-shot của `spi_result_sender`; nếu RTL thay đổi, cập nhật lại mong đợi.
- D5 cần trở kéo CS; nếu không, kết quả boot có thể nhiễu và không kết luận được.
- Không có Quartus trên máy dev hiện tại: build/program bitstream làm trên máy có Quartus.
