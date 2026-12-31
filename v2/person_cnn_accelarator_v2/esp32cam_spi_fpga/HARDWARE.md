# Tài liệu triển khai phần cứng — ESP32-CAM + person_cnn_top v2

Tài liệu này mô tả **hệ thống tổng thể** và **các bước triển khai phần cứng** để
đưa firmware `esp32cam_spi_fpga` lên bo thật:

```text
OV2640 ─► ESP32 (AI-Thinker ESP32-CAM) ──SPI 1 CS──► EP4CE6E22C8 (person_cnn_top v2)
```

Phần mềm (build, Kconfig, test PC, UART tool) nằm trong `README.md`. Tài liệu
này tập trung vào phần cứng: nguồn, dây, chân, mức logic, quy trình nạp
bitstream, thứ tự bring-up và phép đo kiểm chứng.

---

## 1. Tổng quan hệ thống

### 1.1. Sơ đồ khối

```
                    ┌──────────────────────────────┐
                    │        Nguồn 5 V / 1 A       │
                    └───────┬──────────────┬───────┘
                            │              │ (qua LDO trên board FPGA)
                    ┌───────▼───────┐   ┌──▼──────────────────────┐
                    │  ESP32-CAM    │   │  EP4CE6E22C8 core board │
                    │  (AI-Thinker) │   │  VCCINT 1.2 V, VCCIO 3.3V│
                    │               │   │  VIOB (J5) = 3.3 V bắt buộc│
  OV2640 ──DVP 8-bit─►  ESP32        │   │                         │
  (gắn sẵn ribbon)    │  240 MHz      │   │  person_cnn_top_synth   │
                    │  PSRAM 4 MB   │   │  50 MHz (X2), 4.1k LE   │
                    │               │   │  16/30 M9K, 4 DSP9      │
                    │ SPI2 HSPI ────┼───┼──► spi_* (J5)           │
                    │  GPIO14 SCK   │   │                         │
                    │  GPIO15 MOSI  │   │                         │
                    │  GPIO4  MISO ◄┼───┼── spi_miso              │
                    │  GPIO13 CS    │   │  spi_cs (shared)        │
                    │  GPIO12 ◄─────┼───┼── spi_result_ready      │
                    │  GND ─────────┼───┼── GND (dây chung)       │
                    └───────────────┘   └─────────────────────────┘
```

### 1.2. Phân chia chức năng

| Khối | Vai trò | Tham chiếu |
|---|---|---|
| OV2640 (2 MP, DVP 8-bit) | thu ảnh xám thô, `PIXFORMAT_GRAYSCALE` | `src/pins.h` §camera |
| ESP32 (dual-core LX6 240 MHz, 4 MB PSRAM) | capture DMA → PSRAM, resize Pillow 64×64, lượng tử 4-bit, đóng gói CRC-4, SPI master, kiểm tra CRC-8 | `src/frame_prep.c`, `src/fpga_spi.c` |
| EP4CE6E22C8 | `person_cnn_top_synth`: nhận ảnh qua SPI, chạy CNN `8p-16p-24-32p-32`, trả `D`/`person` | `../synthesis_ready/` |
| Nguồn | 5 V cho ESP32-CAM và bo FPGA; 3.3 V cho bank J5 | mục 2.1 |

### 1.3. Thông số vận hành (từ RTL và báo cáo tổng hợp)

| Thông số | Giá trị | Nguồn |
|---|---|---|
| Đồng hồ FPGA | 50 MHz (PIN_24, X2) | `person_cnn.qsf` |
| Setup slack (Slow 85 °C) | +3.844 ns | `person_cnn.sta.summary` |
| Năng lượng/ảnh | ≈ 1.27 mJ @50 MHz | `report/ch11_fpga_synth.tex` |
| Chu kỳ/ảnh | 689.912 ≈ 13.8 ms | Verilator regress |
| SPI SCK | 2.5 MHz (max 12.5 MHz) | `spi_collector_oversample.v` |
| Mức logic | 3.3 V LVTTL hai phía | `person_cnn.qsf` |
| Camera | 320×240 hoặc 640×480 grey | `Kconfig` |

---

## 2. Phần cứng cần có (BOM)

| # | Linh kiện | Thông số tối thiểu | Ghi chú |
|---|---|---|---|
| 1 | AI-Thinker ESP32-CAM | ESP32 + 4 MB PSRAM + OV2640 | board có khe SD, **để trống** |
| 2 | Bo FPGA EP4CE6E22C8 | core board + USB-Blaster (hoặc JTAG tương thích) | đã nạp `person_cnn.sof` |
| 3 | USB-TTL 3.3 V | CP2102/CH340/FT232, hỗ trợ 460800 | **chỉ cần khi nạp firmware**; sau khi nạp, log đọc qua WiFi (mục 3.4) |
| 4 | Nguồn 5 V / ≥ 1 A | USB hoặc adapter | camera + PSRAM + FPGA ≈ 0.6 A đỉnh |
| 5 | Dây jumper | 5 sợi tín hiệu + 2 GND, dài ≤ 20 cm | dây rời hoặc cáp ribbon có GND xen kẽ |
| 6 | (tuỳ chọn) trở 33 Ω ×3 | nối tiếp SCK/MOSI/CS | nếu dây > 10 cm hoặc SCK > 5 MHz |
| 7 | (tuỳ chọn) tụ 100 nF + 10 µF | gần chân 3V3 của ESP32-CAM | chống sụt áp khi camera bật |
| 8 | (tuỳ chọn) 2 test point | GND + SCK | cho oscilloscope/logic analyzer |

Nguồn 3.3 V cho VIOB (**bắt buộc**): chân 1/3 của header J5 phải có 3.3 V —
bank 3/4 của bo không có rail sẵn; nếu thiếu, các chân `spi_*`/`busy`/`people`
sẽ ở mức không xác định dù FPGA đã cấu hình.

---

## 3. Đấu dây chi tiết

### 3.1. Vì sao dùng các chân này

ESP32-CAM AI-Thinker đã dùng gần hết GPIO:

| Nhóm chân | Chức năng trên board | Còn dùng được? |
|---|---|---|
| GPIO 0, 5, 18, 19, 21, 22, 23, 25, 26, 27, 32, 34, 35, 36, 39 | camera (XCLK, Y2..Y9, VSYNC, HREF, PCLK, SIOD, SIOC, PWDN) | không |
| GPIO 1, 3 | UART0 (nạp firmware + log) | chỉ UART |
| GPIO 2, 4, 12, 13, 14, 15 | khe thẻ SD (D0, D1, D2, D3, CLK, CMD) | **có, nếu không dùng thẻ SD** |
| GPIO 6..11 | flash SPI | không |
| GPIO 12 | SD DATA2 + strap MTDI (phải LOW lúc boot) | **có, nếu không dùng thẻ SD** |
| GPIO 16 | là chân CS của PSRAM trong module (ESP32-WROVER) | **không** (dùng sẽ hỏng PSRAM) |
| GPIO 33 | LED đỏ onboard, **không có trên header 16 chân** | chỉ hàn vào chân LED, không khuyến nghị |

Vì vậy link FPGA dùng **4 chân SD (IO14, IO15, IO13, IO4) + IO12** (xem `src/pins.h`).
IO4 là LED flash trắng onboard (tích cực cao, qua transistor): đặt **MISO** trên IO4
(vì CS idle HIGH sẽ bật LED liên tục), còn CS chuyển sang IO13.
`spi_busy` (`PIN_49`) **không nối** — trên header AI-Thinker không còn GPIO nào
trống; firmware chỉ poll `spi_result_ready`. Reset FPGA bằng phím SW11 nếu cần.

> **Điều kiện:** không cắm thẻ SD. Nếu cần SD, phải chuyển link sang bo ESP32
> khác có nhiều GPIO (ESP32-WROOM-32 DevKit có đủ chân, nhưng không có camera
> onboard — khi đó dùng camera rời hoặc quay lại firmware chỉ-SPI của v1).

### 3.2. Bảng nối dây

| Tín hiệu RTL | FPGA pin (J5) | ESP32-CAM | Ghi chú |
|---|---|---|---|
| `spi_sck` | `PIN_38` | **GPIO14** | SD CLK, nối tiếp 33 Ω nếu dây dài |
| `spi_mosi` | `PIN_39` | **GPIO15** | SD CMD; GPIO15 in boot log ở reset (vô hại) |
| `spi_miso` | `PIN_43` | **GPIO4** | SD DATA1/LED flash; input — FPGA chỉ lái khi readback, rảnh = 0 → LED tắt |
| `spi_cs` | `PIN_42` | **GPIO13** | SD DATA3; CS dùng chung (idle HIGH) |
| `spi_result_ready` | `PIN_50` | **GPIO12** | FPGA → ESP32, pull-down trong firmware; strap MTDI phải LOW lúc boot |
| `spi_busy` | `PIN_49` | — | **không nối** (IO16 là CS PSRAM, IO33 không có trên header) |
| `busy`, `people` | `PIN_44`, `PIN_46` | — | không cần nối (chỉ debug) |
| GND | J5 GND | GND | **tối thiểu 2 sợi GND**, nên xen giữa các tín hiệu |
| VIOB 3.3 V | J5 chân 1/3 | (nguồn 3.3 V) | bắt buộc |

Mức logic: ESP32 và Cyclone IV E đều 3.3-V LVTTL, **không cần level shifter**.
Tuyệt đối không nối nhầm 5 V vào J5.

### 3.3. Nguồn

```text
5 V ──┬── ESP32-CAM 5V pin (onboard LDO 3.3 V cấp camera + PSRAM)
      └── bo FPGA VCC 5 V  (onboard LDO tạo 3.3 V/1.2 V)
3.3 V (từ bo FPGA hoặc nguồn rời) ── J5 VIOB
GND chung cả hai bo (bắt buộc nếu dùng 2 nguồn rời)
```

* Đỉnh dòng ESP32-CAM ~300 mA (Wi-Fi tắt) đến ~500 mA khi Wi-Fi phát SoftAP
  cho telemetry — nguồn 5 V ≥ 1 A là an toàn.
* Tụ 100 nF + 10 µF sát chân 3V3 của ESP32-CAM nếu bắt nguồn riêng.
* Bật nguồn FPGA **trước** ESP32-CAM hoặc đồng thời; nếu ESP32 khởi động trước
  khi FPGA cấu hình xong, `spi_result_ready` có thể trôi nổi → nạp lại bitstream
  hoặc reset lại FPGA/ESP32 bằng tay.

### 3.4. Đọc log khi không còn USB: WiFi telemetry

ESP32-CAM không có cổng USB; sau khi nạp firmware qua USB-TTL (mục 3.5) thì
rút USB-TTL ra là chạy độc lập. Firmware bật **SoftAP** để trả log qua HTTP
(`src/telemetry.c`):

```text
WiFi : SSID spicam-bench   PASS spicam1234  (đổi trong menuconfig)
Log  : http://192.168.4.1/           trang HTML tự cuộn, cập nhật 1 s/lần
       http://192.168.4.1/log        text thuần (giống UART0 115200)
       http://192.168.4.1/status     JSON: ok/fail/retries/persons/last_d/heap
```

* Nối điện thoại/laptop vào WiFi `spicam-bench` → mở `192.168.4.1`; tắt dữ
  liệu di động nếu máy tự chuyển mạng.
* Log là bản sao ring buffer 8 KB trong RAM của mọi dòng `ESP_LOG*`; UART0 vẫn
  in song song nên USB-TTL không bị mất chức năng.
* AP được bật **trước** khi init SPI/camera (log: `AP config ssid=... auth=WPA2
  ch=1`, `AP started`, `WiFi AP "spicam-bench"`); lỗi SPI/camera sau đó vẫn đọc
  được qua `/log`. Nếu điện thoại không thấy SSID: xem log UART trước (không có
  ROM boot = lỗi dây/pin/GPIO0), rồi thử `SPICAM_WIFI_AUTH_OPEN=y` hoặc đổi
  `SPICAM_WIFI_CHANNEL`.
* Muốn vào WiFi có sẵn: menuconfig → `SPICAM_WIFI_MODE_STA`, nhập SSID/mật
  khẩu router; IP DHCP sẽ in ở dòng `WiFi STA connected, log: http://…/`.
* Tắt hẳn: bỏ `SPICAM_WIFI` (flash giảm ~200 KB, app ~930 KB → ~720 KB).
* Anten: dùng anten PCB có sẵn trên module; khoảng cách bench 1–2 m đủ tốt.
  WiFi chỉ dùng cho telemetry (HTTP), **không** đi qua đường SPI tới FPGA.

> Bảng phân vùng: WiFi + camera làm app vượt 1 MB, nên `partitions.csv` cấp
> 2 MB cho `factory` (app ~933 KB, dùng 44 %). `platformio.ini` đặt
> `board_build.partitions = partitions.csv` để PlatformIO nạp đúng bảng này.

### 3.5. Nạp firmware (USB-TTL)

ESP32-CAM không có USB:


| USB-TTL | ESP32-CAM |
|---|---|
| TX | GPIO3 (U0RXD) |
| RX | GPIO1 (U0TXD) |
| GND | GND |
| 5 V (tuỳ chọn, nếu không cấp nguồn khác) | 5V |

Trình tự nạp: nối GPIO0 → GND → nhấn RESET → `pio run -t upload` → tháo GPIO0
→ nhấn RESET. Nếu không vào được bootloader: giảm `upload_speed` về 115200.

---

## 4. Triển khai phía FPGA

### 4.1. Bitstream

Dùng bundle có sẵn (không cần tổng hợp lại nếu chỉ nạp):

```text
v2/person_cnn_accelarator_v2/synthesis_ready/person_cnn.sof
```

Tổng hợp lại (khi sửa RTL hoặc pin):

```bash
cd ../../synthesis_ready
quartus_sh --flow compile person_cnn.qpf     # hoặc mở .qpf bằng GUI, Ctrl+Shift+G
# kết quả: person_cnn.sof
```

Điều kiện tổng hợp với v2 (đã kiểm chứng):

| Chỉ số | Giá trị | Giới hạn EP4CE6E22C8 |
|---|---|---|
| Logic Elements | 4,116 (66 %) | 6,272 |
| Registers | 1,498 (24 %) | 6,272 |
| M9K | 16 (53 %) | 30 |
| DSP9 | 4 (13 %) | 30 |
| Pins | 10 | 92 |
| Fmax | ~61.9 MHz | cần ≥ 50 MHz |
| Setup slack (20 ns) | +3.844 ns | > 0 |

### 4.2. Nạp bitstream

*Chế độ JTAG tạm thời (mất khi mất điện):* `quartus_pgm -c USB-Blaster -m jtag
-o "p;person_cnn.sof"`.

*Chế độ cấu hình từ EPCS (giữ sau khi mất điện):* trên bo cần flash cấu hình
EPCS4/EPCS16 và jumper `MSEL` đúng (thường `MSEL0=0, MSEL1=0` cho active-serial).
Sau khi nạp `.sof` chạy được, chuyển sang `.pof` (Convert Programming Files →
`.jic`) và nạp vào EPCS.

Sau khi nạp, **kiểm tra trạng thái tĩnh** bằng đồng hồ đo hoặc LED nếu có:

| Chân | Kỳ vọng |
|---|---|
| `spi_miso` | ~0 V (khi không có transaction) |
| `spi_busy` (PIN_49) | 0 V khi rảnh, ~3.3 V trong 13.8 ms khi tính |
| `spi_result_ready` (PIN_50) | 0 V khi rảnh, 3.3 V khi có gói chưa đọc |

### 4.3. Ràng buộc đã có trong project

`person_cnn.qsf` (pin + IO standard 3.3-V LVTTL), `person_cnn.sdc`
(clock 20 ns, input/output delay cho pad SPI). Nếu đổi chân FPGA, sửa
`set_location_assignment` tương ứng và giữ đúng `IO_STANDARD 3.3-V LVTTL`.

---

## 5. Giao thức trên dây (tóm tắt để đo)

```text
Header      : CS↓  ≥60 ns  → 8 SCK, MOSI=A5  → ≥60 ns → CS↑ → ≥60 ns
Pixel i     : CS↓  ≥60 ns  → 32 SCK, 4 byte  → ≥60 ns → CS↑ → ≥60 ns    × 4096
Readback    : CS↓  ≥60 ns  → 48 SCK (MISO)   → ≥60 ns → CS↑ → 100 clk (2 µs) guard
```

* Mode 0 (CPOL=0, CPHA=0), MSB first. Dữ liệu MOSI đổi ở cạnh xuống, FPGA lấy
  mẫu ở cạnh lên (oversample bằng 50 MHz).
* 4096 gói theo thứ tự raster `(0,0)→(63,63)`; gói cuối kích hoạt tính toán.
* Readback một lần: đọc đủ 48 bit là gói bị tiêu thụ.
* Sau readback, FPGA bỏ qua mọi giao dịch trong 100 clk (firmware chờ 6 µs).

Phân tích đầy đủ (ô nhớ, FSM, timing): `../doc/person_cnn_top_spi_master_guide.md`
và `report/chapters/ch07_spi_subsystem.tex`.

---

## 6. Quy trình bring-up (theo thứ tự)

Mỗi bước phải PASS trước khi sang bước sau. Mục tiêu: tách lỗi phần cứng khỏi
lỗi phần mềm.

| Bước | Việc làm | Cách kiểm | Kỳ vọng |
|---|---|---|---|
| H1 | Cấp nguồn, chưa nối SPI | đo 5 V, 3.3 V (ESP32), 3.3 V VIOB, 1.2 V nội | đúng sai số ±5 %, ESP32 LED đỏ mờ |
| H2 | Nạp bitstream | `quartus_pgm`, đo J5 | `spi_busy`=0, `spi_result_ready`=0 |
| H3 | Nạp firmware, cấp nguồn | log UART 115200: ROM boot + `telem: AP started` + `WiFi AP "spicam-bench"`; hoặc WiFi `http://192.168.4.1/` | AP lên trước khi init SPI/camera, không panic PSRAM |
| H4 | Nối đủ 5 dây tín hiệu + 2 GND (không nối `spi_busy`) | — | — |
| H5 | **Self-test ảnh 0** (`SPICAM_MODE_SELFTEST`, golden D=4832) | log UART hoặc `/log` trên WiFi: `selftest PASS …` | PASS → đường SPI + bitstream đúng |
| H6 | Camera (bench 10 frame, không resize lỗi) | log `frame k/10 D=…` | D ổn định, không `frame_err` |
| H7 | So golden qua UART `--mem img0000_in.mem` | `D` trùng `img0000_fc.mem` | bit-exact |
| H8 | Bench 1000 frame | `[SUMMARY]` | 0 fail, retry thấp |
| H9 | (tuỳ chọn) quét SCK 2.5→5→8→10 MHz | sửa `SPICAM_SPI_HZ` | ghi nhận mức cao nhất còn 0 fail |
| H10 | (tuỳ chọn) đo bằng logic analyzer | SCK/MOSI/CS/MISO | setup/hold ≥ 20 ns, không glitch CS |

### 6.1. Checklist trước khi bật nguồn

- [ ] Kiểm tra thông mạch từng dây bằng VOM (không có chập 5 V–GND).
- [ ] J5 VIOB đã có 3.3 V (đo trên bo FPGA).
- [ ] Không cắm thẻ SD vào ESP32-CAM.
- [ ] GPIO0 không bị kéo xuống (nếu không muốn vào nạp).
- [ ] Dây SCK/MOSI/MISO/CS/READY ngắn, GND chung 2 sợi; IO12 không bị kéo lên.
- [ ] MISO nối IO4 (không phải CS); CS nối IO13; LED flash trắng tắt khi rảnh.
- [ ] Không nối IO16 (PSRAM CS) và không dùng IO33 (LED đỏ, không có trên header).
- [ ] Bo FPGA đã được nạp `person_cnn.sof`.

### 6.2. Điểm đo và giá trị kỳ vọng

| Điểm đo | Dụng cụ | Giá trị |
|---|---|---|
| J5 VIOB | VOM | 3.30 V ± 0.1 V |
| 3V3 ESP32-CAM | VOM | 3.3 V, không tụt dưới 3.0 V khi camera bật |
| SCK (GPIO14) | scope ≥ 50 MS/s | 2.5 MHz ± 2 %, mức 0/3.3 V, slew < 50 ns |
| CS (GPIO13) | scope | xung thấp ~14 µs (8 bit header) / ~14 µs (32 bit) ở 2.5 MHz; cao ≥ 1 µs |
| MISO (GPIO4) | scope / LA | chỉ có dữ liệu trong 48 xung readback; rảnh = 0 V (LED flash tắt) |
| `spi_result_ready` (GPIO12) | VOM/LA | thấp khi rảnh, cao ~13.8 ms sau gói cuối cho tới khi đọc 48 bit |
| `spi_busy` (PIN_49, không nối) | VOM/LA | (chỉ đo trên bo) cao 13.8 ms ± 0.1 ms mỗi frame |

> Lưu ý: CS thực tế = thời gian transaction (bit / 2.5 MHz) + 2 µs (gap trước +
> sau), do firmware chèn 1 µs mỗi bên. 32 bit @2.5 MHz = 12.8 µs → CS thấp
> ~15 µs.

---

## 7. Kiểm chứng và kết quả kỳ vọng

### 7.1. Kết quả đã kiểm trên PC (không cần board)

`./test/run_host_test.sh`:

```text
protocol: OK
resize 320x240/640x480/96x96/64x64: 0/4096 nibbles differ from Pillow
driver: frame OK (CS setup/hold/gap, 1 transaction/CS, SCK ≤ 12.5 MHz)
driver: stale drain OK / one-shot read OK / frame_err path OK / timeout+resend OK
PASS: 0 failure(s)
```

### 7.2. Kết quả kỳ vọng trên board

| Ca | Điều kiện | Kỳ vọng |
|---|---|---|
| S1 | selftest, ảnh 0 | `D = 4832`, `person=0`, `frame_err=0`, CRC ok |
| S2 | UART `--mem img0000_in.mem` | `D` trùng golden `3200` (v1 golden), với v2 lấy từ `*_fc.mem` |
| S3 | bench 1000 frame | 0 fail, 0 retry (hoặc < 1/1000) |
| S4 | bench VGA | 0 fail, FPS thấp hơn QVGA |
| S5 | rút dây MISO | mọi frame `BAD_CRC`, retry 3 lần rồi fail (không bao giờ PASS) |
| S6 | rst FPGA giữa frame | frame đó timeout, frame sau PASS |
| S7 | SCK 5 MHz | 0 fail (nếu dây ngắn); ghi nhận mức tối đa |

### 7.3. Ngân sách thời gian (dự kiến)

| Giai đoạn | @2.5 MHz | @5 MHz |
|---|---|---|
| Gửi header + 4096 gói | ~64 ms | ~34 ms |
| FPGA tính | 13.8 ms (chồng lấp một phần) | 13.8 ms |
| Capture + resize QVGA | ~30 ms | ~30 ms |
| **Tổng/frame** | **~100 ms (10 fps)** | **~70 ms (14 fps)** |

---

## 8. Sự cố phần cứng thường gặp

| Hiện tượng | Kiểm tra | Khắc phục |
|---|---|---|
| Self-test fail, CRC sai mọi frame | VIOB 3.3 V? MISO nối đúng? bitstream đúng top? | cấp 3.3 V J5, đảo/kiểm dây MISO, nạp lại `.sof` |
| `spi_busy` luôn 1 (đo trên bo) | FPGA chưa cấu hình hoặc `rst_n` kẹt thấp (PIN_51) | nhấn SW11, kiểm tra pin 51 |
| `no spi_result_ready` | dây GPIO12–PIN_50 hở/sai, chưa nạp bitstream, IO12 bị kéo HIGH lúc boot | kiểm tra dây, tháo pull-up IO12, nạp lại `.sof` |
| Đo PIN_50 ~1.1–1.5 V (không phải 0/3.3 V), log `spi_result_ready still high after the drain read` | FPGA chưa cấu hình (`CONF_DONE`=0) hoặc bank 3 chưa có 3.3 V (`VIOB`/`VCCIO3`); chân output đang float, ESP32 đọc thành HIGH | đo `CONF_DONE` (pin 92) = 3.3 V, `VCCIO3` (pin 40/47) = 3.3 V, `VIOB` (J5 chân 1/3) = 3.3 V; nạp lại `person_cnn.sof` và **không tắt nguồn** sau khi nạp (`.sof` mất khi mất điện) |
| `spi_result_ready` luôn 1 | gói cũ chưa đọc (ESP32 reset giữa readback) | firmware tự drain khi boot; nếu không, reset FPGA |
| D nhảy lung tung, `frame_err` | nhiễu SCK/MOSI, thiếu GND, dây dài | giảm SCK, thêm GND, dây < 20 cm, thêm 33 Ω |
| Camera init fail | ribbon camera, nguồn yếu | cắm lại ribbon, tụ 10 µF tại 3V3, nguồn 1 A |
| Boot panic PSRAM | board không có PSRAM / PSRAM hỏng | dùng board có PSRAM (bắt buộc cho 2 frame buffer) |
| Nạp firmware lỗi | GPIO0, tốc độ, USB-TTL 5 V | GPIO0→GND khi reset, `upload_speed=115200`, dùng USB-TTL 3.3 V |
| Ảnh đúng nhưng nhận diện kém | domain (webcam vs CCTV), ánh sáng | xem `../../CHANGE.md` §5, dùng pipeline `webcam_opt/` và train lại |

---

## 9. An toàn và ESD

* ESP32-CAM và bo FPGA đều nhạy ESD: chạm GND trước khi cắm dây.
* Không cắm/rút dây tín hiệu khi đang có xung SCK (rút CS trước, tắt nguồn là an toàn nhất).
* Không cấp 5 V vào J5; chỉ 3.3 V.
* Nếu dùng hai nguồn rời: nối GND chung **trước** khi nối tín hiệu.

---

## 10. Tài liệu liên quan

| Tài liệu | Nội dung |
|---|---|
| `README.md` | build, Kconfig, chế độ chạy, tool UART, test PC |
| `src/pins.h` | ánh xạ chân camera + FPGA (nguồn duy nhất) |
| `../doc/person_cnn_top_spi_master_guide.md` | giao thức SPI master đầy đủ |
| `../synthesis_ready/person_cnn.qsf` | pin FPGA, IO standard |
| `../synthesis_ready/person_cnn.sta.summary` | timing đa góc |
| `../synthesis_ready/README_SYNTHESIS.md` | bundle tổng hợp, M9K |
| `../../../report/chapters/ch11_fpga_synth.tex` | PPA, công suất, M9K |
| `../../../report/chapters/ch12_esp32_testing.tex` | kiểm thử ESP32 (v1, cùng giao thức) |
| `../../../person_cnn_accelarator/hardware_test/esp32_cnn_spi/` | firmware SPI thuần v1 để đối chiếu |
