# ESP32-CAM → person_cnn_top v2 — Camera front end qua một đường SPI dùng chung CS

Firmware **ESP-IDF v5.4** (build bằng **PlatformIO**) đọc ảnh từ camera **OV2640**
trên bo **AI-Thinker ESP32-CAM**, tiền xử lý về đúng định dạng phần cứng cần
(`64×64`, 4-bit xám), rồi đẩy 4096 gói pixel + header qua **một chân CS dùng chung**
sang `person_cnn_top_synth` (EP4CE6E22C8) — đúng giao thức của RTL trong
`../rtl/` (`spi_collector_oversample.v`, `spi_result_sender.v`, `rx_buffer.v`).

Kết quả trả về một gói 48-bit: `D = acc_fc1 − acc_fc0` (signed 32-bit),
`person = D > 12912` (`gap_fc.v`), `frame_err`, `crc8`.

---

## 1. Tổng quan hệ thống

```text
 ┌────────────── ESP32-CAM (AI-Thinker) ──────────────┐        ┌────────── EP4CE6E22C8 ──────────┐
 │ OV2640 ─(DVP 8-bit)─► DMA ─► PSRAM frame buffer    │        │  person_cnn_top_synth            │
 │      │                                             │        │                                  │
 │      ▼                                             │        │  spi_collector_oversample (RX)   │
 │ Pillow-bilinear 64×64 → >>4 (4-bit) → 2048 B       │        │      │ 0xA5 + 4096×32-bit        │
 │      │                                             │ SPI2   │      ▼                           │
 │  header 0xA5 + 4096 gói (CS↓ + 32 SCK)  ───────────┼───────►│  rx_buffer → RAM ảnh (3 bank)    │
 │                                                    │ 2.5MHz │      ▼                           │
 │  chờ spi_result_ready ─────────────────────────────┼◄───────│  job_sched → conv_layer (FSMD)   │
 │  đọc 48 SCK: {D, person, frame_err, 0, crc8} ◄─────┼───────►│  gap_fc → spi_result_sender (TX) │
 └────────────────────────────────────────────────────┘        └──────────────────────────────────┘
```

| Thông số (từ RTL) | Giá trị |
|---|---|
| Header | 8 SCK, MOSI = `0xA5`, một khoảng CS-low riêng |
| Gói pixel | 32 SCK, raster `(0,0)…(63,63)`, byte0 `{01,pix,10}`, byte1 `{11,x}`, byte2 `{00,y}`, byte3 `{1010,crc4}` |
| CRC-4 | poly `0x3`, init `0xF` (LFSR trên 24 bit payload) |
| Readback | đúng 48 SCK: `{D[31:0], person, frame_err, 6'b0, crc8}`; CRC-8 poly `0x07`, init `0xFF`; chờ bằng `spi_result_ready` (GPIO12) |
| One-shot | đọc đủ 48 bit là gói bị "tiêu thụ"; đọc lại → toàn 0 → CRC sai |
| `spi_busy` | chỉ cao khi `T_RUN`/`T_DEC` (đang tính); **không nối trên ESP32-CAM** (chỉ debug) |
| `spi_result_ready` | mức, cao khi gói đã nạp và có thể đọc |
| Guard | sau cạnh lên CS của readback, FPGA bỏ qua SPI 100 clk = **2 µs** |
| SCK tối đa | `clk/4` = 12.5 MHz @ 50 MHz; firmware dùng **2.5 MHz** |
| Tính toán | 689.912 chu kỳ/ảnh ≈ **13.8 ms @ 50 MHz**; `T = 12912` |

Chi tiết giao thức đầy đủ: `../doc/person_cnn_top_spi_master_guide.md`.

### Đường ống tiền xử lý

Model v2 được train trên pipeline (`qnn/data.py`, `golden_model_mem.py`):

```text
PIL convert("L") → Image.resize((64,64), BILINEAR) → numpy uint8 >> 4
```

`src/frame_prep.c` cài lại **đúng** thuật toán resize của Pillow 10
(`precompute_coeffs` + bilinear filter, hệ số 22-bit, hai pass ngang/dọc, làm tròn
`(sum + 2^21) >> 22`, clip 0..255). Kết quả resize 8-bit khớp Pillow từng LSB
trên các vector kiểm thử → **0/4096 nibble khác** sau `>>4` (`test/vectors`).

> Lưu ý domain: v2 train chủ yếu trên ảnh giám sát (CCTV), ảnh webcam phòng có
> đèn trần chói có thể làm giảm độ chính xác. `webcam_opt/` của repo ghi lại các
> preset tiền xử lý tốt hơn; muốn dùng trên ESP32-CAM thì phải train lại với đúng
> pipeline đó (xem `../../CHANGE.md` mục 5).

---

## 2. Đấu dây

### 2.1. Chân camera (cố định trên module)

OV2640 dùng 15 chân (`src/pins.h`): `PWDN=32, XCLK=0, SIOD=26, SIOC=27,
Y9..Y2=35,34,39,36,21,19,18,5, VSYNC=25, HREF=23, PCLK=22`, flash `GPIO6..11`,
SD card `GPIO2/4/12/13/14/15`. Vì vậy **không còn chân nào "trống" ngoài**:

| Chân ESP32 | Dùng cho | Khi nào dùng được chân ngoại vi |
|---|---|---|
| GPIO 0 | camera XCLK + boot strap | luôn bị camera chiếm |
| GPIO 1, 3 | UART0 TX/RX (USB-TTL) | chỉ cần khi nạp firmware; log đọc qua WiFi (mục 4.0) |
| GPIO 2 | SD DATA0 + strap | **chỉ khi không dùng thẻ SD** |
| GPIO 4 | SD DATA1 + LED flash (tích cực cao) | **chỉ khi không dùng thẻ SD**; dùng làm MISO (input) |
| GPIO 12 | SD DATA2 + MTDI strap | **chỉ khi không dùng thẻ SD** (phải LOW lúc boot) |
| GPIO 13, 14, 15 | SD DATA3 / CLK / CMD | **chỉ khi không dùng thẻ SD** |
| GPIO 16 | CS của PSRAM trong module (ESP32-WROVER) | **không** — dùng sẽ hỏng PSRAM |
| GPIO 33 | LED đỏ onboard, **không có trên header 16 chân** | không nối được (chỉ hàn vào chân LED) |
| GPIO 34, 35, 36, 39 | camera Y8, Y9, Y6, Y7 (input-only) | bị camera chiếm |

⇒ Link FPGA dùng **SD-slot (để trống thẻ) + GPIO12** — 5 dây tín hiệu:

| Tín hiệu (RTL) | ESP32 GPIO | Hướng | FPGA pin (`person_cnn.qsf`, header J5) |
|---|---|---|---|
| `spi_sck` | 14 | ESP32 → FPGA | `PIN_38` |
| `spi_mosi` | 15 | ESP32 → FPGA | `PIN_39` |
| `spi_miso` | 4 | FPGA → ESP32 | `PIN_43` |
| `spi_cs` | 13 | ESP32 → FPGA | `PIN_42` (CS dùng chung) |
| `spi_result_ready` | 12 | FPGA → ESP32 | `PIN_50` |
| `spi_busy` | — | — | `PIN_49` **không nối** (IO16 là CS PSRAM, IO33 không có trên header) |
| GND | GND | — | `GND` chung (≥ 2 dây) |

Ghi chú:

* **VSPI (SPI3) native không dùng được** (GPIO18/19/23 là chân camera); firmware
  chạy **SPI2_HOST (HSPI)** qua GPIO matrix, CS điều khiển tay (`spics_io_num=-1`).
* GPIO4 vừa là SD DATA1 vừa lái LED flash trắng onboard qua transistor (tích cực
  **cao**: IO4=1 → LED sáng). Vì `spi_cs` idle HIGH, CS **không** đặt trên IO4
  (LED sẽ sáng liên tục, kể cả lúc camera chụp); IO4 được dùng làm **MISO (input)**:
  FPGA chỉ lái MISO trong 48 bit readback và trả về 0 ngoài lúc shift
  (`spi_result_sender.v`), nên LED tắt, chỉ nháy ~20 µs mỗi frame. CS chuyển sang
  GPIO13. GPIO33 là LED đỏ onboard, không có trên header 16 chân. `spi_busy` không
  nối: firmware chỉ poll `spi_result_ready` (timeout cố định 400 ms).
* GPIO12 là chân strap MTDI: phải LOW lúc boot; `spi_result_ready` của FPGA thấp
  sau reset nên không được thêm pull-up. Không cắm thẻ SD (IO12/13/14/15/4 là khe SD).
* **Không còn chân để nối `rst_n`** (`PIN_51`): reset FPGA bằng phím SW11 trên
  bo. Nếu chấp nhận bỏ SD slot, có thể bật `SPICAM_HAVE_FPGA_RST=1` trong
  `src/pins.h` để drive `rst_n` bằng GPIO2.
* Logic 3.3 V cả hai phía. **Bank J5 (VIOB) phải được cấp 3.3 V**, bank 3/4 không
  có rail trên bo; nếu không, mức ra của FPGA không xác định.
* Dây dài < 20 cm, có thể thêm trở 33 Ω nối tiếp trên SCK/MOSI nếu chạy > 5 MHz.

### 2.2. Nạp firmware (không có USB trên ESP32-CAM)

Cần **USB-TTL 3.3 V**:

```text
USB-TTL TX  → GPIO3 (U0RXD)
USB-TTL RX  ← GPIO1 (U0TXD)
USB-TTL GND → GND
```

Nối **GPIO0 → GND**, cấp nguồn/reset board → board vào ROM download mode → nạp
→ thả GPIO0 → reset. Nguồn: 5 V vào chân 5V hoặc 3.3 V vào chân 3V3 (đủ dòng cho
camera + PSRAM ≈ 300 mA).

---

## 3. Cài đặt và build

### 3.1. Yêu cầu

* PlatformIO Core ≥ 6.1 (đã kiểm tra với 6.2.0)
* `platformio/espressif32@6.10.0` → `framework-espidf 3.50400.0` (**ESP-IDF 5.4**)
* Không cần Internet sau lần build đầu: camera và JPEG decoder đã được **vendor**
  trong `components/`

### 3.2. Lệnh

```bash
cd v2/person_cnn_accelarator_v2/esp32cam_spi_fpga

pio run                    # build -> .pio/build/esp32cam/firmware.bin
pio run -t upload          # nạp (cần USB-TTL + GPIO0 = GND)
pio device monitor         # log 115200 8N1
pio run -t menuconfig      # đổi mode / số frame / SPI Hz
pio run -t clean
```

Nếu không có PlatformIO CLI trong PATH: `~/.platformio/penv/bin/pio`.

Kết quả build tham chiếu (mode benchmark):

```text
RAM:   [===       ]  31.2% (used 102312 bytes from 327680 bytes)
Flash: [===       ]  29.4% (used 308179 bytes from 1048576 bytes)
```

### 3.3. Thành phần đi kèm (vendored)

| Thư mục | Nguồn | Phiên bản | License |
|---|---|---|---|
| `components/esp32_camera` | https://github.com/espressif/esp32-camera | `v2.2.0` | Apache-2.0 |
| `components/esp_jpeg` | https://github.com/espressif/idf-extra-components (`esp_jpeg`) | `1.3.2` | Apache-2.0 |

Lý do vendor thay vì `lib_deps`:

1. Build không cần Internet.
2. `lib_deps` của PlatformIO **không** đưa `Kconfig` của thư viện vào sdkconfig →
   `CONFIG_SCCB_CLK_FREQ`, `CONFIG_OV2640_SUPPORT`… không tồn tại → biên dịch lỗi.
   Đặt trong `components/` thì ESP-IDF tự thu Kconfig.
3. `esp32-camera` v2.2.0 là bản đầu tiên hỗ trợ **IDF 5.4** (`sccb-ng.c` dùng I2C
   driver mới); bản 2.0.x trên PlatformIO registry chỉ hợp IDF ≤ 5.1.

Khôi phục nếu lỡ xoá:

```bash
git clone --depth 1 --branch v2.2.0 https://github.com/espressif/esp32-camera \
    components/esp32_camera
# esp_jpeg: tải từ https://components.espressif.com/components/espressif/esp_jpeg/versions/1.3.2
```

### 3.4. Cấu hình (Kconfig)

`src/Kconfig.projbuild` — mọi tham số chạy được đổi không cần sửa code
(`sdkconfig.defaults` giữ bộ mặc định):

| Symbol | Mặc định | Ý nghĩa |
|---|---|---|
| `SPICAM_MODE_BENCH` | **y** | vòng lặp camera → FPGA, in thống kê |
| `SPICAM_MODE_SELFTEST` | n | gửi ảnh toàn 0, so `D` với `SPICAM_GOLDEN_D` |
| `SPICAM_MODE_UART` | n | nhận ảnh qua UART0 từ PC (`tools/uart_img.py`) |
| `SPICAM_BENCH_FRAMES` | 100 | số frame của bench |
| `SPICAM_GOLDEN_D` | 0 | `D` kỳ vọng của ảnh 0 (0 = không so) |
| `SPICAM_SIZE_QVGA/VGA` | QVGA | camera 320×240 / 640×480 |
| `SPICAM_SPI_HZ` | 2500000 | SCK, ≤ 12.5 MHz |
| `SPICAM_XCLK_HZ` | 20000000 | XCLK OV2640 |
| `SPICAM_WIFI` | **y** | bật web telemetry qua WiFi (SoftAP + HTTP) |
| `SPICAM_WIFI_MODE_AP/STA` | AP | AP: tự phát WiFi; STA: nối vào WiFi có sẵn |
| `SPICAM_WIFI_SSID` | `spicam-bench` | tên AP (hoặc SSID mạng khi STA) |
| `SPICAM_WIFI_PASS` | `spicam1234` | mật khẩu (AP: rỗng/<8 ký tự → open) |
| `SPICAM_WIFI_CHANNEL` | 1 | kênh SoftAP |
| `SPICAM_WIFI_MAX_STA` | 2 | số client tối đa vào SoftAP |
| `SPICAM_WIFI_AUTH_OPEN` | n | ép AP không mật khẩu (debug) |
| `SPICAM_WIFI_TX_POWER` | 20 | công suất phát WiFi (dBm, 8..20) |

`src/pins.h` giữ ánh xạ chân và `SPICAM_HAVE_FPGA_RST`.

Giá trị golden cho self-test (ảnh toàn 0, v2):

```text
$ python3 tools/gen_self_test.py
# zero image D = 4832   threshold T = 12912   person = 0
CONFIG_SPICAM_GOLDEN_D=4832
```

---

## 4. Ba chế độ chạy

### 4.0. Đọc log không cần USB-TTL: WiFi telemetry (mặc định bật)

ESP32-CAM **không có USB**, và khi đã nạp xong firmware thì không cần cắm
USB-TTL nữa — log được phục vụ qua WiFi. Firmware tự tạo **SoftAP**:

```text
SSID: spicam-bench     PASS: spicam1234
```

Dùng điện thoại/laptop nối vào WiFi đó rồi mở:

| URL | Nội dung |
|---|---|
| `http://192.168.4.1/` | trang HTML tự làm mới mỗi 1 s: trạng thái + log cuộn |
| `http://192.168.4.1/log` | toàn bộ log text (giống hệt UART0, 115200) |
| `http://192.168.4.1/status` | JSON: `mode`, `ok`, `fail`, `retries`, `persons`, `last_d`, `heap_free`, `uptime_s` |

Cách hoạt động: `telemetry_log_init()` gắn hook `esp_log_set_vprintf`, mọi dòng
`ESP_LOG*` vừa in ra UART0 vừa được chép vào ring buffer 8 KB trong RAM
(`src/telemetry.c`); HTTP server (`esp_http_server`) trả ring đó. UART0 vẫn hoạt
động song song cho `pio device monitor`/nạp firmware — WiFi chỉ thêm đường đọc
log, không thay thế UART để nạp.

Thứ tự khởi động: `app_main()` bật **telemetry trước** (`telemetry_start()`),
rồi mới tới `fpga_spi_init()` và camera — nếu SPI/camera lỗi thì AP + trang web
vẫn lên và log lỗi vẫn đọc được qua WiFi. Log mong đợi khi boot:

```text
I (telem) AP config ssid="spicam-bench" auth=WPA2 ch=1 max_sta=2
I (telem) tx power 20 dBm
I (telem) wifi mode now 2 (2 = AP)
I (telem) AP started
I (telem) WiFi AP "spicam-bench" (WPA2), log: http://192.168.4.1/
I (telem) client joined xx:xx:xx:xx:xx:xx aid=1
```

Nếu **không thấy SSID** trên điện thoại/laptop:

1. Cắm USB-TTL (3.3 V) vào GPIO1/GPIO3/GND, mở `pio device monitor` 115200,
   nhấn nút RESET trên ESP32-CAM. Nếu **không có cả dòng ROM boot**
   (`ets Jun  8 2016...`) thì lỗi dây/pin (TX/RX ngược, thiếu GND), nguồn, hoặc
   GPIO0 vẫn bị kéo xuống — không phải lỗi firmware.
2. Nếu thấy dòng `telem: AP started` mà điện thoại vẫn không thấy mạng: chọn
   `SPICAM_WIFI_AUTH_OPEN=y` (AP không mật khẩu), đổi `SPICAM_WIFI_CHANNEL`
   sang 6/11, hoặc tăng/kiểm tra anten PCB.
3. Nếu không có dòng `telem:` nào: `pio device monitor` xem panic trước đó;
   nạp lại bằng `pio run -t upload` (nạp cả bootloader + partitions + app; đừng
   chỉ `esptool write_flash firmware.bin` vì bảng phân vùng cũ 1 MB sẽ không
   chứa app 935 KB).

Đổi mạng/khoá: `pio run -t menuconfig` → *PersonCnn front end* →
`SPICAM_WIFI_SSID` / `SPICAM_WIFI_PASS` (hoặc sửa `sdkconfig.defaults`).
Chế độ STA (nối vào router có sẵn): chọn `SPICAM_WIFI_MODE_STA`, IP do DHCP cấp
sẽ in trong log (`WiFi STA connected, log: http://x.x.x.x/`).
Tắt WiFi: bỏ `SPICAM_WIFI` → tiết kiệm ~200 KB flash, chỉ còn log UART.

> Lưu ý bộ nhớ: bật WiFi + camera nên app ~933 KB — đã có `partitions.csv` 2 MB
> (`board_build.partitions` trong `platformio.ini`), phần còn lại 1.8 MB trống.

### 4.1. `SPICAM_MODE_BENCH` — đo throughput/độ ổn định

```text
I (spicam) boot: person_cnn_top v2 SPI protocol (header 0xA5, 32-bit pixel packets, 48-bit readback)
I (spicam) person_cnn_top v2 front end, ESP32-CAM, SPI 2500000 Hz
I (spicam) frame 1/100 D=10432 PERSON
...
I (spicam) [SUMMARY] frames=100 capture_fail=0 ok=100 fail=0 retries=0 person=57
I (spicam) [SUMMARY] fail: timeout=0 frame_err=0 crc=0 not_idle=0 spi=0
I (spicam) [SUMMARY] D min=... avg=... max=... (T=12912)
I (spicam) [SUMMARY] send_us min=... avg=... max=...
I (spicam) [SUMMARY] total_us min=... avg=... max=... (x.x fps)
I (spicam) wall time ... s (... fps incl. capture + retries)
```

Chính sách lỗi: ≤ 3 lần gửi lại cho mỗi frame (header restart được `T_RX`),
chỉ retry khi `TIMEOUT` / `FRAME_ERR` / `BAD_CRC`; `NOT_IDLE` (busy kẹt) dừng
để báo lỗi phần cứng. Gói cũ treo (`spi_result_ready=1` lúc boot) được **đọc
xả** trước frame đầu.

Thời gian lý thuyết @2.5 MHz: 4096 × 32 bit = 52.4 ms + overhead CS
(3×1 µs × 4097 ≈ 12 ms) + overhead gọi hàm `spi_device_polling_transmit` (~6–8 µs × 4097 ≈ 25–33 ms)
≈ **90–100 ms** gửi, + **13.8 ms** tính, + capture QVGA → tổng **~120–150 ms/frame**
(~7–8 fps); số thực đo nằm ở dòng `send_us` / `total_us` trong log.

### 4.2. `SPICAM_MODE_SELFTEST` — kiểm tra "thông" đường truyền

Gửi ảnh toàn 0 (không cần camera, không cần ánh sáng). So `D` với
`SPICAM_GOLDEN_D` (4832 cho v2). Dùng để xác nhận dây SPI/bitstream đúng trước
khi debug camera.

### 4.3. `SPICAM_MODE_UART` — chạy ảnh tuỳ ý từ PC (không cần camera)

Firmware mở UART0 và trả lời dòng `SPICAM ...`:

* PC → board: `SPICAM RUN <nbytes> <crc32hex> <w> <h>\n` + `<nbytes>` byte 8-bit
  grey. `nbytes = w*h`; `64×64` thì bỏ qua resize, khác thì resize Pillow.
* board → PC: `SPICAM D <D> <person> <crc_err> <frame_err> <t_send_us> <t_wait_us>`
* lỗi: `SPICAM ERR {usage|crc|timeout|resize|cmd|fpga N}`

Công cụ:

```bash
python3 tools/uart_img.py --port /dev/ttyUSB0 --zero                    # self-test
python3 tools/uart_img.py --port /dev/ttyUSB0 --size 320x240 photo.png   # resize trên board
python3 tools/uart_img.py --port /dev/ttyUSB0 --size 64x64 photo64.png   # không resize
python3 tools/uart_img.py --port /dev/ttyUSB0 --mem img0000_in.mem       # vector .mem của RTL
python3 tools/uart_img.py --port /dev/ttyUSB0 --raw 320x240 < raw.gray   # grey thô
```

`--size 64x64` + ảnh đã tiền xử lý giống golden là cách **đối chiếu bit-exact với
RTL/golden model**: ảnh `.mem` 4096 pixel 4-bit đưa thẳng vào FPGA, `D` phải
trùng `*_fc.mem` của golden.

`tools/gen_pgm.py in.png out.pgm [WxH]` chuyển ảnh (hoặc `.mem`) sang PGM 64×64.

---

## 5. Kiểm thử trên PC (không cần board)

```bash
./test/run_host_test.sh
```

Kịch bản (`test/host_main.c` + stub ESP-IDF `test/stubs/` + mô hình hành vi FPGA
theo đúng FSM của `person_cnn_top.v`: `IDLE→RX→RUN→DEC→RES→GAP`):

1. **Protocol** — CRC-4/CRC-8 trên 4096 gói, trường pixel/x/y/sync, decode kiểu
   RTL; phát hiện mọi lỗi 1 bit trên payload CRC-8; gói 48-bit toàn 0 phải fail
   CRC (one-shot).
2. **Resize** — so với Pillow trên 320×240, 640×480, 96×96, 64×64
   (`test/vectors/`, sinh bởi `test/gen_vectors.py`): kỳ vọng 0 nibble lệch.
3. **Driver** — frame bình thường (kiểm tra CS setup/hold/gap ≥ 60 ns, 1
   transaction/khoảng CS, SCK ≤ 12.5 MHz); đọc xả gói cũ; one-shot (đọc lần 2
   = 0); `frame_err` khi CRC-4 sai; mất gói cuối → timeout → resend thành công.
4. **Repeatability** — cùng ảnh cho cùng `D`.

Kết quả tham chiếu:

```text
protocol: OK
resize 320x240: 0 / 4096 nibbles differ from Pillow
resize 640x480: 0 / 4096 nibbles differ from Pillow
resize 96x96:   0 / 4096 nibbles differ from Pillow
resize 64x64:   0 / 4096 nibbles differ from Pillow
driver: frame OK, send 64723 us, wait 13820 us, D=...
driver: stale drain OK
driver: one-shot read OK
driver: frame_err path OK
driver: timeout + resend OK
PASS: 0 failure(s)
```

(Thời gian là **thời gian ảo** của mô hình, không phải đo trên board.)

---

## 6. Hiệu năng và giới hạn dự kiến

| Thành phần | Thời gian | Ghi chú |
|---|---|---|
| Capture QVGA (DMA→PSRAM) | ~30 ms @30 fps | `esp_camera_fb_get()` + `GRAB_LATEST` |
| Resize 320×240→64×64 (2 pass) | vài ms @ `-O2` | bản DEBUG (mặc định IDF) đo được ~66 ms; `CONFIG_COMPILER_OPTIMIZATION_PERF=y` đã bật trong `sdkconfig.defaults` |
| Gửi 4096 gói @2.5 MHz | ~64 ms | 52.4 ms SCK + ~12 ms CS gap |
| FPGA tính | 13.8 ms | chồng lấp một phần với capture frame kế |
| **Tổng / frame** | **~95–115 ms** | **~9–10 fps** QVGA |

Tăng tốc: `SPICAM_SPI_HZ=5000000` (SCK 5 MHz, vẫn ≤ 12.5 MHz), giảm
`CS_GAP_US` không nên dưới 1 µs (RTL cần ≥ 3 clk).

---

## 7. Xử lý sự cố

| Triệu chứng | Nguyên nhân thường gặp | Cách xử lý |
|---|---|---|
| `selftest FAIL` / `STATUS=BAD_CRC` | dây MISO/CS, VIOB chưa cấp 3.3 V, bitstream chưa đúng `person_cnn_top_synth` | đo lại dây, cấp 3.3 V cho J5, nạp lại `.sof` |
| `no spi_result_ready` | header mất / gói cuối mất / FPGA đang `T_RES` với gói cũ | retry tự động; nếu lặp lại → kiểm tra CS setup (< 60 ns) và SCK |
| `spi_result_ready still high after the drain read`, đo PIN_50 ~1.1–1.5 V | FPGA chưa cấu hình (`CONF_DONE`=0) hoặc bank 3 chưa có 3.3 V (`VIOB`/`VCCIO3`) → chân float | đo `CONF_DONE` (pin 92), `VCCIO3` (pin 40/47), `VIOB` (J5 chân 1/3); nạp lại `person_cnn.sof`, không tắt nguồn sau khi nạp |
| `frame_err=1` thường xuyên | nhiễu dây MOSI/SCK, SCK quá cao, thiếu GND | giảm `SPICAM_SPI_HZ`, thêm GND, dây ngắn |
| `camera init failed: ESP_ERR_NOT_FOUND` | OV2640 không nhận (SCCB), cáp camera lỏng | kiểm tra module camera |
| boot panic `spiram` | board không có PSRAM hoặc PSRAM hỏng | bật `CONFIG_SPIRAM_IGNORE_NOTFOUND` (không khuyến nghị: cần PSRAM cho frame buffer) |
| nạp lỗi `Failed to connect` | chưa vào download mode | GPIO0→GND rồi reset, thử `upload_speed = 115200` |
| ảnh sáng tối bất thường | domain khác tập train | dùng tiền xử lý `webcam_opt/` và train lại (xem `../../CHANGE.md`) |

---

## 8. Cấu trúc mã

```text
esp32cam_spi_fpga/
├── platformio.ini          # platform espidf 5.4, src_dir=src
├── CMakeLists.txt          # dự án ESP-IDF tối thiểu
├── sdkconfig.defaults      # PSRAM, OV2640, partition, mode mặc định
├── components/
│   ├── esp32_camera/       # espressif/esp32-camera v2.2.0 (vendored)
│   └── esp_jpeg/           # espressif/esp_jpeg 1.3.2 (vendored)
├── src/
│   ├── main.c              # app_main + bench/selftest/uart modes
│   ├── cnn_proto.h/.c      # packet/readback/CRC (C thuần, test được trên PC)
│   ├── fpga_spi.h/.c       # SPI2 master, CS tay, retry, drain, self-test
│   ├── frame_prep.h/.c     # OV2640 + resize giống hệt Pillow + pack 4-bit
│   ├── uart_img.h/.c       # nhận ảnh qua UART0 (mode UART)
│   ├── telemetry.h/.c      # SoftAP + HTTP /log /status (log mirror qua WiFi)
│   ├── pins.h              # ánh xạ chân (bảng ở mục 2.1)
│   └── Kconfig.projbuild   # các tuỳ chọn SPICAM_*
├── test/
│   ├── host_main.c         # test PC + mô hình FPGA
│   ├── gen_vectors.py      # sinh vector Pillow
│   ├── stubs/              # header ESP-IDF giả cho build host
│   └── vectors/            # vector tham chiếu (gray/packed)
└── tools/
    ├── uart_img.py         # PC gửi ảnh qua UART
    ├── gen_pgm.py          # ảnh/.mem → PGM 64×64
    └── gen_self_test.py    # D golden cho ảnh toàn 0
```

## 9. Tài liệu tham chiếu

* `../doc/person_cnn_top_spi_master_guide.md` — hướng dẫn SPI master đầy đủ
* `../rtl/spi_collector_oversample.v`, `spi_result_sender.v`, `rx_buffer.v`
* `../synthesis_ready/README_SYNTHESIS.md`, `person_cnn.qsf` — pin FPGA
* `../../CHANGE.md` — cập nhật RTL khi train domain mới + lưu ý tiền xử lý
* `../../../person_cnn_accelarator/hardware_test/esp32_cnn_spi/` — firmware SPI
  thuần (không camera) của v1, cùng giao thức, dùng để đối chiếu
