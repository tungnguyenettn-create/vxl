# ESP32-WROOM-32 SPI master cho person_cnn_top (single-CS, chạy 1 ảnh)

Bản này theo RTL đã merge: một `spi_cs` dùng chung cho header, ảnh và readback.

## Giao thức tóm tắt

1. Header: CS low, 8 SCK, byte `0xA5` (một mình trong một khoảng CS low).
2. 4096 gói pixel, mỗi gói một khoảng CS low, 32 SCK, thứ tự raster (0,0) đến (63,63).
3. Chờ `spi_result_ready = 1` (timeout 50 ms tính từ gói cuối).
4. Đọc: CS low, đúng 48 SCK, MISO = `{result[31:0], person, frame_err, 6'b0, crc8}`.
5. Đọc là một lần: đọc xong gói bị tiêu thụ, `result_ready` xuống 0. Sau khi CS lên, FPGA bỏ qua SPI 100 clk (2 us), code chờ 6 us.

Xử lý lỗi (không có đọc lại):

| Tình huống | Cách xử lý |
|---|---|
| Không có `result_ready` sau 50 ms (mất header hoặc gói cuối) | gửi lại header và cả ảnh |
| `frame_err = 1` | gửi lại header và cả ảnh |
| CRC-8 sai (gồm cả gói toàn 0) | gửi lại header và cả ảnh |
| Lúc khởi động `result_ready` đã bằng 1 (kết quả cũ chưa đọc) | đọc bỏ 1 gói trước khi gửi, vì FPGA ở T_RES từ chối header |

CRC-8: poly `0x07`, init `0xFF`. Init khác 0 nên gói toàn 0 (lần đọc thứ hai, MISO kẹt thấp) không qua được CRC, còn gói D=0 thật có `crc8 = 0x39` và được chấp nhận.

## Đấu dây

| Tín hiệu | ESP32 GPIO | Hướng | FPGA pin |
|---|---|---|---|
| SCK | 18 (VSPI) | ra | `spi_sck` |
| MOSI | 23 (VSPI) | ra | `spi_mosi` |
| MISO | 19 (VSPI) | vào | `spi_miso` |
| CS | 17 | ra | `spi_cs` |
| busy | 21 | vào | `spi_busy` (đã register, dùng cái này, không dùng `busy`) |
| result ready | 22 | vào | `spi_result_ready` |
| GND | GND | | GND chung |

Chân CS_TX (GPIO16) của bản cũ không còn dùng. Không dùng chân strapping nào. Logic 3.3 V cả hai phía. Nếu board là WROVER thì GPIO16/17 bị PSRAM chiếm, đổi `PIN_CS` sang 25.

## Build

```sh
idf.py set-target esp32
idf.py build flash monitor
```

## Đổi ảnh

```sh
python3 tools/gen_image.py data/img0000_in.mem 3200   # đối số 2 = D kỳ vọng
```

## Test trên PC (không cần board)

```sh
gcc -std=c11 -Wall -o /tmp/test_proto host_test/test_proto.c && /tmp/test_proto   # CRC, 4096 gói, readback
./host_test/run_sim.sh                                                            # main.c với mô hình FPGA, 7 kịch bản
```

Mô hình có FSM IDLE, RX, RUN, RES, GAP, đồng hồ ảo, và kiểm tra CS setup, hold, gap giữa các gói, guard 100 clk, một giao dịch cho mỗi khoảng CS. Thời gian gửi ảnh trong mô phỏng (97.5 ms) dùng giả định overhead 8 us mỗi lần gọi SPI, giá trị thật cần đo trên board.

## Log kỳ vọng trên board

```
header + 4096 packets sent: ~60-120 ms (lý thuyết 52.4 ms)
result_ready after ~13.7 ms
readback 00 00 0C 80 80 FC  crc_ok=1
result=3200 person=1 frame_err=0
PASS
```
