# Thiết kế ESP32-CAM (AI-Thinker) kết nối bộ tính toán FPGA `person_cnn_top` — Demo phát hiện người công suất thấp

- **Ngày:** 2026-12-31
- **Trạng thái:** Đã cập nhật sau builder check (chờ người dùng duyệt)
- **Phạm vi triển khai:** Firmware ESP32-CAM (ESP-IDF v5.3.x) + script Python nhận stream trên PC. Giữ nguyên RTL FPGA `person_cnn_top` hiện tại.

---

## 1. Mục đích và bối cảnh

Hệ thống hiện có bộ tính toán CNN lượng tử hóa lũy thừa của 2 (`person_cnn_top`) chạy trên FPGA Cyclone IV E (`EP4CE6E22C8`, xung nhịp 50 MHz), đã được kiểm chứng với firmware test trên board ESP32-WROOM-32 DevKit (`person_cnn_accelarator/hardware_test/esp32_cnn_spi/`). Trong luồng demo webcam hiện tại, máy tính phải thu hình và đẩy từng khung qua USB/FT232H sang FPGA.

Tài liệu này mô tả thiết kế thay thế khâu webcam/PC đó bằng một node biên **AI-Thinker ESP32-CAM** độc lập nhằm **trình diễn giải pháp phát hiện người công suất thấp**:
- Khi **không có người**: tắt hẳn Wi-Fi, đưa ESP32-CAM vào **light sleep**, chỉ thức dậy lấy mẫu **1–2 Hz** (mặc định **1 Hz**), đẩy ảnh 64×64 4-bit sang FPGA qua SPI, nghỉ chờ ngắt `spi_busy` từ FPGA rồi đọc kết quả.
- Khi **phát hiện có người**: bật Wi-Fi (STA, thông tin cấu hình qua provisioning SoftAP ban đầu), chuyển camera sang **SVGA 800×600 JPEG** và **chủ động đẩy (push) video liên tục về máy tính** theo cơ chế **latch retriggerable 15 giây**.

---

## 2. Mục tiêu, ngoài phạm vi và phản mục tiêu

### Mục tiêu
1. Chạy hoàn chỉnh trên board **AI-Thinker ESP32-CAM** (không dùng thẻ nhớ microSD, giữ nguyên PSRAM và UART0 để nạp/log) chỉ với **5 dây tín hiệu + GND** nối sang FPGA.
2. Duy trì chu kỳ quét **1–2 Hz** (mặc định **1 Hz**) ở chế độ **light sleep** với Wi-Fi tắt hoàn toàn khi vắng người, dùng chân ngắt `spi_busy` khi chờ FPGA tính toán (~13.7–13.8 ms). **Mục tiêu công suất nhánh ESP32-CAM ở chế độ quét (`SCAN`): ≤ 20% công suất trung bình ở chế độ thu & truyền video liên tục (`STREAM_ACTIVE`).** Thứ tự ưu tiên khi đánh đổi trong spike: **(1) đạt dòng nghỉ ≤ 20%**, **(2) giữ light sleep**, **(3) giữ nhịp 1–2 Hz** (được phép giãn chu kỳ nếu cảm biến cần thêm thời gian khởi động lại từ `PWDN`).
3. Cơ chế **latch retriggerable 15 giây**: khi có người thì tự động bật Wi-Fi đẩy luồng JPEG độ phân giải cao (mặc định SVGA 800×600) kèm metadata (`D`, `person`, `frame_err`, thời gian latch còn lại) về máy tính; trong lúc stream vẫn trích 1 khung/giây (cùng góc nhìn 4:3 với chế độ quét) chạy FPGA ở nền để gia hạn bộ đếm 15 s mà không gây giật video.
4. **Wi-Fi provisioning** qua SoftAP + trang web cấu hình ngay trên ESP32-CAM, lưu vào NVS (SSID, mật khẩu, IP/cổng máy tính nhận, các tùy chọn IP tĩnh/thông số chạy), lưu cache BSSID + kênh để nối lại nhanh ở các lần kích hoạt sau.
5. Tự phục hồi sạch sau các lỗi SPI (mất gói, `frame_err=1`, CRC-8 sai, gói toàn 0, kẹt trạng thái `T_RES` do reboot) và sau mất kết nối Wi-Fi giữa phiên stream.

### Ngoài phạm vi (bản demo hiện tại)
- **Không sửa RTL FPGA.** Các hướng tối ưu cho bản PCB lâu dài (đẩy PLL lên ~80 MHz, bỏ chân MISO và bỏ CRC-4/CRC-8 để nâng SCK lên ~20 MHz) được ghi nhận là **hướng mở rộng tương lai**. Lưu ý tham khảo: báo cáo tổng hợp Cyclone IV E hiện tại đạt `Fmax = 62.74 MHz`, nên mục tiêu ~80 MHz sau này sẽ cần tối ưu timing/pipeline trên RTL.
- **Không dùng chế độ deep sleep giữa các lần lấy mẫu** (đã loại ở bước chọn tần số lấy mẫu vì thời gian khởi động lại + init/ổn định phơi sáng camera ~0.5–1.2 s khiến tần số 1–2 Hz không còn lợi ích ngủ sâu).
- **Không dùng khe thẻ nhớ microSD**, không lưu video cục bộ trên ESP32-CAM.
- **Không nạp FPGA vào flash không bay hơi (`.pof`/`.jic`)**: bản demo tiếp tục nạp tạm `.sof` qua JTAG.
- **Không hỗ trợ mDNS (`.local`)** cho `pc_host` *(quyết định kỹ thuật: giữ firmware gọn, tránh thêm phụ thuộc `espressif/mdns` và độ trễ phân giải lúc bật Wi-Fi; dùng IPv4 hoặc DNS thường)*.
- **Không hỗ trợ mã hóa TLS/authentication phức tạp** hay đa người xem đồng thời cho bản demo mạng nội bộ (một PC receiver duy nhất).
- **Không thiết kế cơ chế tắt nguồn / clock-gating FPGA** (FPGA vẫn chạy 50 MHz như hiện tại).

### Phản mục tiêu (trường hợp thất bại dù chạy được)
- **Treo cứng FPGA ở `T_RES`**: nếu ESP32-CAM bỏ sót không đọc gói 48-bit sau khi FPGA xong việc, FPGA sẽ giữ nguyên `T_RES` và bỏ qua mọi header `0xA5` về sau.
- **Lỗi khởi động hoặc bật nhầm đèn flash trắng trên AI-Thinker**: kéo `GPIO12` lên mức cao lúc boot gây lỗi điện áp flash 1.8 V; kéo `GPIO2` lên cao lúc nạp firmware gây lỗi flash; dùng `GPIO4` làm đường tín hiệu hoạt động khiến đèn flash cực sáng chớp liên tục và tiêu tốn dòng lớn.
- **Giật/đứng luồng video hoặc lệch phơi sáng nặng** mỗi giây trong lúc đang stream do đổi chế độ cảm biến `GRAYSCALE ↔ JPEG` liên tục.
- **Bật Wi-Fi khi chưa phát hiện người** (ngoài lúc provisioning), phá vỡ mục tiêu công suất thấp.

---

## 3. Ràng buộc phần cứng và giao thức hiện có

### 3.1 Phía FPGA (`person_cnn_top`)
Các thông số đã đối chiếu từ RTL và tài liệu trong repo (`person_cnn_accelarator/doc/`, `person_cnn_accelarator/rtl/`, `v2/person_cnn_accelarator_v2/`):
- **Clock hệ thống:** 50 MHz (chu kỳ 20 ns), một miền clock duy nhất.
- **Phiên bản model mục tiêu:** `v2` (`T = 12912`, 689,912 cycles ≈ **13.80 ms** ở 50 MHz); bản `v1` (`T = 2688`, 685,304 cycles ≈ **13.71 ms**) dùng **cùng 100% giao thức SPI**.
- **Giao thức SPI dùng chung một `spi_cs` (Mode 0, MSB first):**
  - Header: 1 khoảng `cs` thấp riêng, đúng **8 xung SCK**, MOSI = `0xA5`. Header gửi lặp lại trong `T_IDLE` hoặc `T_RX` sẽ khởi động lại frame và xóa cờ `frame_err_ff`.
  - 4096 gói pixel theo thứ tự raster `(0,0) → (63,63)`, mỗi gói một khoảng `cs` thấp riêng, **32 xung SCK**:
    `byte0 = {2'b01, pixel[3:0], 2'b10}`, `byte1 = {2'b11, x[5:0]}`, `byte2 = {2'b00, y[5:0]}`, `byte3 = {4'b1010, crc4}` (CRC-4 poly `0x3`, init `0xF`).
  - Kết quả readback: một lần duy nhất (**one-shot**), **48 xung SCK** trên cùng `spi_cs`:
    `{result[31:0], person, frame_err, 6'b0, crc8}` (CRC-8 poly `0x07`, init `0xFF`; gói toàn 0 không hợp lệ, gói `D = 0` hợp lệ có `crc8 = 0x39`).
  - Giới hạn tốc độ SCK: ghi ảnh tối đa `clk/4 = 12.5 MHz`, **đọc lại MISO tối đa `clk/8 = 6.25 MHz`**; cấu hình mặc định đã kiểm chứng là **2.5 MHz** (80 MHz APB / 32).
  - Timing `spi_cs`: thấp ≥ 5 `clk` (100 ns) trước cạnh SCK đầu, thấp ≥ 3 `clk` (60 ns) sau cạnh cuối, cao ≥ 3 `clk` (60 ns) giữa các giao dịch.
  - Sau cạnh lên `spi_cs` của readback, FPGA vào `T_GAP` bỏ qua mọi giao dịch SPI trong **100 `clk` (2 µs)**.
  - Từ lúc `spi_busy` hạ xuống đến khi `spi_result_ready` lên cao: tối đa **2 `clk` (40 ns)**.
  - `spi_miso` giữ mức **0** trong reset, `S_IDLE`, `S_DONE` và khi `cs` cao. `spi_busy` giữ mức **0** trong reset, `T_IDLE`, `T_RX`, `T_RES`, `T_GAP` và chỉ bằng **1** trong `T_RUN` và `T_DEC`.
- **Thời gian truyền thực tế đã đo trước đó (trên ESP32-WROOM-32, 2.5 MHz):**
  - Thời gian dây dẫn lý thuyết gửi header + 4096 gói: ~**52.4 ms**.
  - Mô phỏng `esp32_cnn_spi/host_test`: ~**97.5 ms** (giả định 8 µs overhead mỗi giao dịch SPI).
  - Đo thực tế trên board trong bộ test `min_suite_run1.log` (kèm overhead CPU/log): ~**161–163 ms/frame** (gồm gửi ảnh + 13.7 ms tính + đọc kết quả).
- **Ước tính công suất FPGA (từ báo cáo tổng hợp `person_cnn_top`, pre-merge):** tổng thermal ~92.41 mW (core dynamic 30.06 mW, core static 43.49 mW, I/O 18.86 mW).

### 3.2 Phía AI-Thinker ESP32-CAM
- **Cấp nguồn & thứ tự khởi động thực tế:** hai board cấp nguồn **song song từ một nguồn 5 V chung** (không cấp nguồn chéo cho nhau, chung GND). FPGA được **nạp kiểu tạm (`.sof` qua JTAG)** nên khi vừa bật nguồn 5 V chung, **ESP32-CAM có thể boot trước khi FPGA được nạp `.sof`** (khi đó các chân FPGA ở trạng thái Hi-Z hoặc không xác định).
- **Chân bị chiếm cố định:** camera OV2640, `GPIO16` (PSRAM CS — bắt buộc giữ PSRAM để chụp SVGA/UXGA JPEG), `GPIO0` (XCLK camera + strapping nạp firmware), `GPIO1`/`GPIO3` (UART0 nạp/log), `GPIO4` (kích transistor LED flash trắng cực sáng), `GPIO32` (chân **`PWDN` điều khiển nguồn/standby cảm biến OV2640**).
- **Pull-up sẵn có trên mạch microSD của AI-Thinker:** một số phiên bản/bản clone AI-Thinker gắn điện trở pull-up (~47 kΩ) trên bus SD (`GPIO2`, `GPIO15`, và một số board cả `GPIO12`); cần xét kỹ khi FPGA còn Hi-Z lúc chưa nạp `.sof`.
- **Giới hạn light sleep của ESP32:**
  - `gpio_wakeup_enable()` khi ngủ nhẹ chỉ hỗ trợ **kích hoạt theo mức (`LOW_LEVEL` / `HIGH_LEVEL`)**, không hỗ trợ theo cạnh. Ngắt cạnh xuống (`GPIO_INTR_NEGEDGE`) dùng được khi CPU còn thức.
  - Khi vào `esp_light_sleep_start()`, xung APB/LEDC cấp `XCLK` cho OV2640 tạm dừng; đồng thời nếu không đưa cảm biến về standby/`PWDN`, OV2640 vẫn có thể ăn vài chục mA khiến khó đạt target ≤ 20%. Cần kiểm chứng cả SCCB standby và `GPIO32` (`PWDN`) khi spike.
- **Tài nguyên demo:** board AI-Thinker dùng ổn áp tuyến tính AMS1117 có dòng tĩnh vài mA và LED nguồn/flash phụ — điều này ảnh hưởng cách đọc số đo công suất toàn board so với dòng thực của chip ESP32.
- **Độ nhạy ảnh 4-bit và góc lắp đặt (từ `webcam_opt` trong repo):** góc lắp camera trong bản demo **tương tự bối cảnh test `webcam_opt`** (dễ bị nâng nền đen/chói đèn trần khiến `>> 4` đơn thuần tụt độ chính xác xuống `50%`). Cắt vùng trần chói + chuẩn hóa tương phản kéo độ chính xác lên `95–100%` mà không đổi model `v2`.

---

## 4. Các phương án đã cân nhắc

| Phương án | Mô tả | Đánh đổi | Quyết định |
|---|---|---|---|
| **A — 2 chế độ camera + Push TCP về PC** | `SCAN` dùng grayscale nhỏ; `STREAM` chuyển sang SVGA JPEG, trích 1 frame/s giải mã tỉ lệ 1/8 gửi FPGA để retrigger 15 s; chủ động đẩy khung JPEG + metadata về script Python trên PC. | Giữ thời gian thức lúc quét ngắn nhất; PC tự bật/nhận ngay khi có người kèm điểm `D`. Thời gian đổi mode camera được giấu trong lúc Wi-Fi STA kết nối. Đổi lại cần script Python nhận bên PC và nhập IP/cổng PC khi provisioning. | **Đã chọn** |
| **B — 2 chế độ camera + HTTP MJPEG server trên ESP32-CAM** | Giống A ở camera/light sleep, nhưng mở HTTP `/stream` + `/status` trên ESP32 để trình duyệt/OpenCV kéo về. | Không cần script server nhận trên PC. Tuy nhiên vì Wi-Fi tắt lúc ngủ, trình duyệt rớt kết nối và phải refresh hoặc chạy vòng lặp retry liên tục — kém tự nhiên khi demo. | Loại |
| **C — Cố định 1 chế độ JPEG + Push về PC** | Luôn giữ camera ở SVGA JPEG ngay cả khi quét; mỗi chu kỳ 1 Hz chụp JPEG rồi giải mã tỉ lệ 1/8 gửi FPGA. | Driver camera đơn giản, không rủi ro đổi mode OV2640 hay lệch phơi sáng. Nhưng tốn thêm thời gian nén/giải mã JPEG và năng lượng mỗi lần quét. | **Giữ làm phương án dự phòng** nếu spike thực tế thấy đổi mode `GRAYSCALE ↔ JPEG` trên OV2640 không ổn định |

---

## 5. Thiết kế chi tiết (Phương án A)

### 5.1 Máy trạng thái (FSM) tổng thể

```mermaid
stateDiagram-v2
    [*] --> BOOT_SYNC
    BOOT_SYNC --> PROVISION: Chưa có NVS Wi-Fi hoặc yêu cầu reprovision
    BOOT_SYNC --> WAIT_FPGA_READY: spi_busy kẹt 1 hoặc chưa nạp .sof
    BOOT_SYNC --> SCAN_CAPTURE_SEND: Đã có cấu hình NVS và đồng bộ FPGA xong (tắt Wi-Fi)

    WAIT_FPGA_READY --> BOOT_SYNC: Ngủ nhẹ 1 s rồi thử đồng bộ lại

    PROVISION --> BOOT_SYNC: Đã lưu SSID/Pass/PC host vào NVS (reboot)

    SCAN_SLEEP --> SCAN_CAPTURE_SEND: Timer chu kỳ (1-2 Hz) đánh thức
    SCAN_CAPTURE_SEND --> WAIT_FPGA_IRQ: Đã gửi 0xA5 + 4096 gói
    SCAN_CAPTURE_SEND --> FAULT_RECOVERY: Lỗi SPI transmit
    WAIT_FPGA_IRQ --> READ_RESULT: Ngắt spi_busy xuống 0 (hoặc hết chờ)
    READ_RESULT --> SCAN_SLEEP: Đọc OK, person = 0 (hoặc chưa đủ N trigger)
    READ_RESULT --> FAULT_RECOVERY: Timeout / CRC lỗi / gói toàn 0 / frame_err=1
    READ_RESULT --> STREAM_CONNECT: Đủ N khung person = 1 liên tiếp

    FAULT_RECOVERY --> SCAN_SLEEP: Xả T_RES + thử lại thất bại quá giới hạn
    FAULT_RECOVERY --> SCAN_CAPTURE_SEND: Thử lại (tối đa MAX_FRAME_TRIES)

    STREAM_CONNECT --> STREAM_ACTIVE: Kết nối Wi-Fi STA + TCP PC thành công (đặt latch = 15s)
    STREAM_CONNECT --> SCAN_SLEEP: Quá số lần nối Wi-Fi/TCP (tắt Wi-Fi, quay về quét)

    STREAM_ACTIVE --> STREAM_ACTIVE: Task nền 1 Hz thấy person = 1 (gia hạn latch = 15s)
    STREAM_ACTIVE --> SCAN_SLEEP: Hết 15s liên tục không thấy người (đóng TCP, tắt Wi-Fi, đổi về grayscale)
    STREAM_ACTIVE --> SCAN_SLEEP: Mất Wi-Fi/TCP không nối lại được trong giới hạn
```

*Ghi chú về `BOOT_SYNC` / `WAIT_FPGA_READY` khi nạp `.sof`:* vì FPGA nạp tạm nên ESP32-CAM có thể boot trước lúc FPGA chạy. Nếu `spi_busy` giữ mức `1` quá `BUSY_WAIT_MS` (ví dụ do Hi-Z/pull-up khi chưa nạp `.sof`), FSM **không treo** mà chuyển sang `WAIT_FPGA_READY` (ngủ nhẹ 1 s, tắt Wi-Fi, chớp chậm LED đỏ `GPIO33` nếu bật) rồi thử lại `BOOT_SYNC`. Tương tự, nếu `SCAN` gặp lỗi timeout liên tiếp nhiều chu kỳ vì FPGA chưa nạp, giữ nguyên cơ chế bỏ chu kỳ & ngủ nhẹ thay vì lặp nóng.

*Ghi chú về retry trong `SCAN`:* mỗi chu kỳ quét nếu gặp lỗi truyền/CRC/`frame_err`, thực hiện retry tối đa `MAX_FRAME_TRIES = 3` trước khi bỏ qua chu kỳ đó và đi vào `SCAN_SLEEP` để tránh đốt pin lặp vô hạn khi đứt dây SPI hoặc FPGA chưa nạp `.sof`. Nếu Wi-Fi thất bại khi `STREAM_CONNECT`, ghi log lỗi và quay lại `SCAN_SLEEP` (có backoff ngắn, ví dụ không spam kết nối liên tục nếu router rớt); chỉ quay lại `PROVISION` khi chưa có cấu hình hoặc người dùng kích hoạt reprovision (Mục 5.6).

---

### 5.2 Sơ đồ đấu dây 5 dây (AI-Thinker ESP32-CAM ↔ FPGA)

| ESP32-CAM (AI-Thinker) | FPGA (`person_cnn_top`) | Hướng | Lưu ý điện/boot |
|---|---|---|---|
| `GPIO14` (HSPI SCK) | `spi_sck` | Ra | Bus HSPI (`SPI2_HOST`), không dùng microSD |
| `GPIO13` (HSPI MOSI) | `spi_mosi` | Ra | Bus HSPI |
| `GPIO12` (HSPI MISO) | `spi_miso` | Vào | Chân strapping `MTDI` (phải **LOW** lúc boot để chọn flash 3.3 V). **Bắt buộc gắn điện trở kéo xuống ngoài 10 kΩ** vì hai board cấp nguồn song song 5 V và FPGA nạp tạm `.sof` (khi chưa nạp, `spi_miso` ở trạng thái Hi-Z; một số bản clone AI-Thinker còn có pull-up microSD). Khi FPGA đã nạp và rảnh/đang tính, `spi_miso = 0` nên an toàn |
| `GPIO15` (HSPI CS0) | `spi_cs` | Ra | Điều khiển thủ công (GPIO output, idle **HIGH**). Lúc boot có pull-up nội nên giữ `spi_cs` cao, tránh kích hoạt nhầm |
| `GPIO2` (IRQ) | `spi_busy` | Vào | Chân strapping (cần **LOW/thả** khi nạp firmware qua UART). Khi FPGA chưa nạp `.sof` hoặc có pull-up microSD, `GPIO2` có thể trôi cao: lúc **nạp firmware ESP32-CAM** phải tháo jumper `GPIO2` (hoặc đảm bảo FPGA đã nạp và rảnh). Khi chạy bình thường, nếu `GPIO2` kẹt cao do chưa nạp `.sof`, `BOOT_SYNC` sẽ timeout sang `WAIT_FPGA_READY` thay vì treo |
| `GND` | `GND` | — | Chung mass; hai board nối **song song vào nguồn 5 V chung** (không cấp nguồn chéo qua chân 3V3), logic tín hiệu 3.3 V cả hai phía |

**Chân cố ý không nối / giữ nguyên:**
- `GPIO16`: giữ cho PSRAM.
- `GPIO0`: giữ cho XCLK camera / nút nạp firmware.
- `GPIO1`/`GPIO3`: giữ cho UART0 nạp firmware và debug log.
- `GPIO4`: bỏ trống để tránh bật đèn flash trắng cường độ cao.
- `spi_result_ready`: không cần dây riêng (xem Mục 5.3).
- `rst_n` FPGA: dùng power-on reset / nút nhấn cứng trên board FPGA (không nối vào `GPIO4` vì giữ mức cao sẽ bật sáng đèn flash suốt).
- `GPIO33` (LED đỏ tích hợp, active-low, tùy chọn): có thể chớp nhanh khi có kết quả hoặc giữ sáng khi đang `STREAM_ACTIVE` (mặc định có cờ tắt để đo công suất sạch).

---

### 5.3 Giao thức SPI, ngắt `spi_busy` và phục hồi lỗi

1. **Tái sử dụng giao thức:** dùng lại nguyên vẹn `cnn_proto.h` (`CNN_HEADER = 0xA5`, `cnn_crc4`, `cnn_crc8`, `cnn_build_pixel_packet`, `cnn_parse_readback`) từ `person_cnn_accelarator/hardware_test/esp32_cnn_spi/main/cnn_proto.h`.
2. **Cấu hình HSPI:** `SPI2_HOST`, `mode = 0`, MSB first, **2.5 MHz** (`SPI_DMA_DISABLED`, CS thủ công `GPIO15`), `CS_GAP_US = 1` (≥ 3 `clk` setup/hold/high), `GUARD_US = 6` (≥ 100 `clk` = 2 µs sau readback CS lên).
   - *Lưu ý tối ưu tốc độ (tùy chọn đo trong spike):* `person_cnn_top` cho phép SCK ghi ảnh ≤ 12.5 MHz nhưng đọc lại MISO ≤ **6.25 MHz**. Mặc định giữ **2.5 MHz** an toàn cho dây cắm test; nếu muốn rút ngắn thời gian thức lúc quét, có thể kiểm thử tăng lên **5–6.25 MHz** trên cùng một device SPI (giữ nguyên CRC để phát hiện lỗi tín hiệu).
3. **Đồng bộ khởi động 5 dây (`BOOT_SYNC`):** do không nối `spi_result_ready` và FPGA nạp tạm `.sof`:
   - Chờ `GPIO2` (`spi_busy`) == 0 (timeout `BUSY_WAIT_MS = 200`). Nếu hết timeout → chuyển sang `WAIT_FPGA_READY` (ngủ nhẹ 1 s rồi thử lại `BOOT_SYNC`, **không treo cứng**; khi demo nên nạp `.sof` cho FPGA xong rồi bật/reset hoặc để ESP32-CAM tự chờ trong trạng thái này).
   - Thực hiện **1 lần đọc mồi 48-bit (MOSI = `0x00`)** trên `spi_cs`, sau đó chờ `GUARD_US = 6 µs`.
     - Nếu FPGA đang kẹt ở `T_RES` (kết quả cũ chưa đọc sau khi ESP32 reboot): lần đọc mồi sẽ tiêu thụ gói cũ và đưa FPGA qua `T_GAP` về `T_IDLE`.
     - Nếu FPGA vốn đã ở `T_IDLE` hoặc `T_RX`: gói toàn 0 bị bộ thu từ chối và dựng cờ `frame_err_ff`, nhưng cờ này sẽ **tự động được xóa về 0** ngay khi header `0xA5` hợp lệ kế tiếp được chấp nhận.
4. **Chờ FPGA tính toán bằng ngắt `spi_busy`:**
   - Sau khi gửi xong gói pixel thứ 4095 (`(63,63)`), `spi_busy` không lên ngay ở cạnh cuối cùng mà trễ `N` `clk` khi `rx_buffer` chốt `frame_ready`. Do đó **không được kiểm tra `spi_busy == 0` ngay sau gói cuối**.
   - **Bước 1 (chờ cạnh lên, ngắn):** chờ `spi_busy` lên `1` với timeout ngắn (ví dụ `BUSY_RISE_TIMEOUT_MS = 10` ms). Nếu `spi_busy` **không lên** trong 10 ms → coi là mất header hoặc gói cuối (`RUN_TIMEOUT`), chuyển sang gửi lại cả khung từ `0xA5`.
   - **Bước 2 (ngủ/nghỉ chờ cạnh xuống ~13.7–13.8 ms):**
     - **Ở chế độ `SCAN`:** bật `gpio_wakeup_enable(PIN_BUSY, GPIO_INTR_LOW_LEVEL)` + timer an toàn `RESULT_TIMEOUT_MS = 50` ms, gọi `esp_light_sleep_start()`. Khi FPGA tính xong, `spi_busy` hạ xuống `0` và đánh thức ESP32 ngay lập tức. (Nếu CPU không vào light sleep vì đang dùng chung SPI/log ở build debug, fallback dùng ngắt cạnh xuống `GPIO_INTR_NEGEDGE` báo `xSemaphoreGiveFromISR()`.)
     - **Ở chế độ `STREAM_ACTIVE` (Wi-Fi đang bật, không light sleep):** dùng ngắt cạnh xuống `GPIO_INTR_NEGEDGE` trên `GPIO2` gọi `xSemaphoreGiveFromISR()` đánh thức task nền (`xSemaphoreTake(..., pdMS_TO_TICKS(50))`), không busy-poll.
   - **Bước 3 (đọc gói 48-bit):** sau khi tỉnh dậy và xác nhận `spi_busy == 0`, chờ thêm **`5 µs`** (lớn hơn rất nhiều so với giới hạn 2 `clk` = 40 ns để `spi_result_ready` chắc chắn bằng 1), sau đó kéo `spi_cs` đọc đúng 48 bit và chờ `GUARD_US = 6 µs`.
5. **Xử lý lỗi SPI:**

| Tình huống | Nhận diện | Xử lý |
|---|---|---|
| Mất header hoặc gói cuối | `spi_busy` không lên trong 10 ms (sau gói 4095) | Thử gửi lại từ `0xA5` + 4096 gói (tối đa `MAX_FRAME_TRIES = 3`) |
| `spi_busy` không hạ về 0 | Timer dự phòng 50 ms hết hạn (gia hạn tối đa 3 lần nếu vẫn `busy=1`, tổng 200 ms) | Báo `RUN_NOT_IDLE`; chờ tiếp đến 200 ms rồi quay về ngủ/báo lỗi cứng (FPGA cần reset tay nếu kẹt thật) |
| Mất gói giữa chừng / lỗi CRC-4 | Readback có `frame_err == 1` | Hủy kết quả, gửi lại cả khung |
| Lỗi đường MISO / gói toàn 0 | `crc_ok == 0` hoặc `reserved_ok == 0` | Hủy kết quả (không đọc lại vì one-shot), gửi lại cả khung |
| Reboot ESP32 giữa chừng | Gói cũ còn trong `T_RES` | `BOOT_SYNC` xả bằng đọc mồi 48-bit trước khung đầu tiên |

---

### 5.4 Tần số lấy mẫu, chế độ light sleep và ngân sách thời gian/công suất

- **Mục tiêu công suất định lượng (đã chốt):** **`P_avg(SCAN) ≤ 20% × P_avg(STREAM_ACTIVE)`** (đo ở trạng thái chuẩn thu & truyền SVGA JPEG liên tục qua Wi-Fi).
- **Tần số lấy mẫu mục tiêu:** **1–2 Hz**, mặc định **1 Hz** (`SAMPLE_PERIOD_MS = 1000`, cấu hình được về `500` ms cho 2 Hz). Nếu khi spike thấy cần tắt nguồn cảm biến (`PWDN`/`GPIO32`) để đạt mục tiêu ≤ 20% và thời gian init/ổn định phơi sáng dài hơn 500 ms, **ưu tiên giữ mục tiêu ≤ 20%** và tự giãn chu kỳ lấy mẫu (ví dụ về 0.5–1 Hz) thay vì ép nhịp nhanh làm vượt dòng nghỉ.
- **Quản lý nguồn cảm biến OV2640 trong `SCAN_SLEEP` (ưu tiên dòng nghỉ):**
  1. *Thử trước (cân bằng nhất):* **SCCB software standby** (đặt bit standby thanh ghi `COM2` của OV2640 để giữ cấu hình thanh ghi, tránh phải init lại toàn bộ) + dừng `XCLK` trong `esp_light_sleep_start()`. Cần kiểm chứng trên board thật xem SDA có ổn định (không kẹt bus) và dòng cảm biến có giảm đủ sâu không.
  2. *Dự phòng nếu SCCB standby lỗi hoặc dòng chưa đạt ≤ 20%:* kéo chân **`GPIO32` (`PWDN`) lên HIGH** trong lúc ngủ (cắt hẳn dòng cảm biến OV2640), bật lại và init nhanh / xả tối thiểu khung giả khi thức dậy. (Lưu ý giữ mức `PWDN` bằng RTC/GPIO hold trong light sleep và chấp nhận giãn `SAMPLE_PERIOD_MS` nếu AE cần thêm thời gian.)
  3. *Chỉ giữ nguyên cảm biến có nguồn (chỉ dừng `XCLK`)* nếu spike đo thực tế vẫn đạt thoải mái **≤ 20%** của `STREAM_ACTIVE`.
- **Chu kỳ hoạt động ước tính ở chế độ `SCAN` (2.5 MHz SPI, tắt log UART trong bản demo):**

| Giai đoạn | Thời gian ước tính | Trạng thái ESP32 | Trạng thái FPGA |
|---|---|---|---|
| Thức dậy từ light sleep + đánh thức camera (tùy SCCB standby vs `PWDN`) | ~5–50 ms *(SCCB/XCLK)* hoặc dài hơn *(nếu `PWDN` phải re-init, cần đo spike)* | Active, Wi-Fi OFF | `T_IDLE` (50 MHz) |
| Tiền xử lý về 64×64 4-bit | ~2–10 ms *(cần đo spike)* | Active, Wi-Fi OFF | `T_IDLE` |
| Gửi `0xA5` + 4096 gói SPI (2.5 MHz) | ~60–110 ms *(lý thuyết 52.4 ms, đo kèm log ~162 ms)* | Active, Wi-Fi OFF | `T_RX` |
| Chờ FPGA tính toán | ~13.7–13.8 ms *(đo RTL)* | **Light sleep** (đánh thức bằng `spi_busy`) | `T_RUN` / `T_DEC` |
| Đọc 48-bit + `T_GAP` guard | < 0.1 ms | Active, Wi-Fi OFF | `T_RES` → `T_GAP` → `T_IDLE` |
| Nghỉ chờ chu kỳ tiếp theo | **~825–920 ms** (ở 1 Hz) / ~325–420 ms (ở 2 Hz) | **Light sleep** (Wi-Fi OFF, XCLK dừng, OV2640 standby/`PWDN`) | `T_IDLE` |

- **Tỷ lệ thời gian ngủ ước tính:** khoảng **84–93%** ở 1 Hz (tính cả 13.8 ms ngủ chờ FPGA), và khoảng **68–86%** ở 2 Hz (trước khi tính thêm thời gian init nếu dùng `PWDN`).
- **Lưu ý đo công suất khi demo:**
  - Đo cả hai số **`P_avg(STREAM_ACTIVE)`** và **`P_avg(SCAN)`** trên **cùng một điểm đo** của nhánh ESP32-CAM (nên đo ở đường nguồn cấp riêng vào ESP32-CAM từ thanh 5 V chung để tách riêng khỏi dòng FPGA, vì FPGA nạp `.sof` chạy 50 MHz cố định ~92 mW theo ước tính nhiệt trong báo cáo tổng hợp).
  - Do board AI-Thinker có LDO tuyến tính **AMS1117** và LED phụ gây dòng tĩnh vài mA, nếu đo ở nhánh 5 V cần ghi chú rõ dòng tĩnh board trong báo cáo demo (và nếu cần đối chiếu sát công suất chip, đo thêm trên nhánh 3.3 V).
  - Khi tắt Wi-Fi (`esp_wifi_stop()`), nhớ tắt cả Bluetooth để không rò dòng nền.

---

### 5.5 Luồng camera kép và tiền xử lý ảnh 64×64 4-bit

1. **Chế độ `SCAN` (không có người) — đồng bộ FOV 4:3 với `STREAM_ACTIVE`:**
   - Khởi tạo OV2640 ở **`PIXFORMAT_GRAYSCALE`**, **`FRAMESIZE_QQVGA` (160×120, tỉ lệ 4:3)**. *(Quyết định kỹ thuật sau builder check: không dùng `FRAMESIZE_96X96` vì 96×96 bị crop vuông 1:1 ở giữa cảm biến, hẹp hơn theo phương ngang so với SVGA 4:3 — dùng `160×120` đảm bảo lúc phát hiện mở latch và lúc gia hạn latch nhìn cùng một vùng ảnh.)*
   - `fb_count = 1` (hoặc `2` ở chế độ `GRAB_LATEST` nếu cần xả frame cũ sau khi tỉnh từ light sleep — chốt qua spike).
   - Kiểm tra xem sau khi đánh thức từ `esp_light_sleep_start()` (và SCCB standby hoặc `PWDN`), ảnh đầu tiên lấy ra có bị cũ/đen/nhiễu không; nếu có thì bỏ số khung đệm tối thiểu trước khi gửi FPGA.
2. **Chế độ `STREAM_ACTIVE` (có người, retriggerable 15 s):**
   - Ngay khi bắt đầu `STREAM_CONNECT` (song song lúc Wi-Fi STA đang bắt tay router để **giấu độ trễ**), chuyển cảm biến sang **`PIXFORMAT_JPEG`**, mặc định **`FRAMESIZE_SVGA` (800×600, tỉ lệ 4:3)**, `fb_count = 2` (dùng PSRAM), chất lượng JPEG khởi điểm ~`12–15`.
   - **Không đổi lại chế độ `GRAYSCALE` mỗi giây.** Thay vào đó, một task suy luận nền mỗi **1 s** sao chép **1 khung JPEG** sang bộ đệm PSRAM riêng rồi dùng bộ giải mã JPEG tỉ lệ **1/8** (`TJpgDec` / `esp_jpeg_decode`, SVGA 800×600 → **`100×75`, cùng tỉ lệ 4:3 với `160×120`**) ra ảnh xám, sau đó chạy **cùng hàm tiền xử lý** về 64×64 4-bit và gửi sang FPGA.
   - *Dự phòng Phương án C:* nếu spike thực tế cho thấy đổi `GRAYSCALE ↔ JPEG` trên OV2640 làm lệch phơi sáng nặng hoặc mất >500 ms ổn định AE, giữ cố định `PIXFORMAT_JPEG` ở cả `SCAN` và tái sử dụng đúng pipeline giải mã tỉ lệ 1/8 này.
3. **Tiền xử lý ảnh trước khi gửi FPGA (cùng góc đặt demo như `webcam_opt`):**
   - Cung cấp cờ cấu hình `preproc_mode`:
     - `PREPROC_BASELINE`: dùng nguyên khung 4:3 (crop giữa hoặc resize thẳng theo đúng cấu hình) → bilinear resize 64×64 → dịch phải `>> 4`.
     - `PREPROC_LIGHT_NORM`: **cắt phần đỉnh ~30–35% chống chói đèn trần** (cả `160×120` lẫn `100×75` cắt theo đúng cùng tỷ lệ phần trăm!) → chuẩn hóa tương phản số nguyên nhẹ (như percentile/min-max stretch hoặc CLAHE nhẹ) → resize 64×64 → `>> 4`, bám theo kết quả `webcam_opt/`.
   - **Mặc định đặt `PREPROC_LIGHT_NORM`** vì người dùng xác nhận góc lắp đặt demo tương tự bối cảnh `webcam_opt` (vẫn giữ cờ chuyển nhanh về `PREPROC_BASELINE` qua NVS/biên dịch để A/B test khi demo).
   - Lưu ý: nếu ở chế độ `STREAM_ACTIVE`, việc áp dụng crop top-cut **chỉ tác động lên ảnh 64×64 gửi FPGA** — video SVGA JPEG đẩy về PC vẫn giữ **nguyên khung hình gốc**.

---

### 5.6 Wi-Fi Provisioning (SoftAP + Web Portal) và lưu trữ NVS

1. **Khi nào vào chế độ `PROVISION`:**
   - Khởi động mà không có SSID hợp lệ trong NVS.
   - **Kích hoạt thủ công lại (không tốn thêm GPIO vì AI-Thinker không có nút user):** đếm số lần reset/cấp nguồn liên tiếp trong cửa sổ ngắn (ví dụ **3 lần khởi động lại trong 5 giây** lưu qua bộ đếm NVS), khi đủ sẽ xóa cờ cấu hình/mở SoftAP. Hỗ trợ thêm lệnh qua UART0 serial console nếu cắm cáp.
2. **Hoạt động của `PROVISION`:**
   - Phát SoftAP (ví dụ SSID `ESP32CAM-CNN-XXXX`, kèm captive DNS hoặc truy cập trực tiếp `http://192.168.4.1`).
   - Trang web cấu hình gọn nhẹ cho phép nhập:
     - `ssid`, `password` mạng Wi-Fi đích.
     - `pc_host` (**IPv4 hoặc hostname DNS thường** của máy tính nhận stream; **không hỗ trợ mDNS `.local`** để tránh thêm phụ thuộc thư viện và độ trễ lúc bật Wi-Fi) và `pc_port` (mặc định ví dụ `5000`).
     - Tùy chọn IP tĩnh (`use_static_ip`, `ip`, `gateway`, `netmask`, `dns`) để giảm thời gian DHCP khi bật lại Wi-Fi.
     - Tùy chọn tham số demo: `sample_hz` (1 hoặc 2), `latch_sec` (mặc định 15), `trigger_n` (mặc định 1, tối đa 3), `preproc_mode` (`light_norm` / `baseline`).
   - Nút "Lưu & Thử kết nối": lưu vào NVS, tắt SoftAP, thử kết nối STA lần đầu để **lưu cache `bssid` và `channel`** vào NVS (giúp các lần bật lại Wi-Fi khi có người kết nối thẳng kênh cũ trong ~0.5–1.5 s thay vì quét toàn bộ 13 kênh), sau đó reboot vào chế độ hoạt động bình thường.
   - **Hành vi khi lỗi STA lúc chạy thật:** nếu `bssid`/`channel` đã cache không nối được (ví dụ router đổi kênh), fallback quét kênh bình thường 1 lần rồi cập nhật lại cache. Nếu vẫn không nối được router sau timeout (ví dụ 8 s), **không tự nhảy về SoftAP vô hạn** (để tránh hao pin khi router tạm mất điện); quay lại `SCAN_SLEEP` và thử lại ở lần phát hiện kế tiếp.

---

### 5.7 Cơ chế Latch retriggerable 15 s và giao thức Push stream về PC

1. **Điều kiện kích hoạt (`trigger_n`):** mặc định `trigger_n = 1` (1 khung hợp lệ `person == 1`, `crc_ok && reserved_ok && !frame_err` là bật stream ngay cho demo nhạy). Cấu hình được lên `2` nếu thực tế nhiều báo giả.
2. **Luật latch retriggerable 15 s:**
   - Khi chuyển sang `STREAM_ACTIVE` (sau khi kết nối TCP tới PC thành công): đặt `deadline_ms = now_ms + latch_sec * 1000` (mặc định 15,000 ms).
   - Mỗi ~1 s, task suy luận nền gửi 1 khung 64×64 sang FPGA:
     - Nếu nhận kết quả hợp lệ và `person == 1`: **cập nhật lại `deadline_ms = now_ms + latch_sec * 1000`** (gia hạn đủ 15 s kể từ lúc còn thấy người).
     - Nếu `person == 0` hoặc lỗi SPI: giữ nguyên `deadline_ms`.
   - Khi `now_ms >= deadline_ms` (đã trôi qua 15 s liên tục không thấy người): gửi gói `STREAM_END`, đóng socket TCP, gọi `esp_wifi_stop()`, chuyển camera về `GRAYSCALE` nhỏ, đưa ESP32-CAM về `SCAN_SLEEP`.
3. **Giao thức TCP framed (ESP32-CAM → PC):**
   Dùng một kết nối TCP duy nhất (cực gọn cho cả ESP-IDF `lwip` và Python `socket` chuẩn, truyền lẫn video JPEG và metadata FPGA sạch hơn HTTP multipart):
   - Mỗi bản tin có header **8 byte** (big-endian):
     - `magic` (2 B): `0xCA 0xFE`
     - `msg_type` (1 B):
       - `0x01` = `STREAM_START` (payload: JSON thông tin thiết bị, độ phân giải, `sample_hz`, `latch_sec`, `preproc_mode`, `rssi`, `wake_to_stream_ms`)
       - `0x02` = `FRAME_JPEG` (payload: `uint32 ts_ms` + raw JPEG bytes)
       - `0x03` = `RESULT_META` (payload: JSON `{"ts_ms", "D", "person", "frame_err", "latch_rem_ms", "rssi", "infer_ms"}`)
       - `0x04` = `STREAM_END` (payload: JSON `{"reason": "latch_expired" | "error", "duration_ms"}`)
     - `reserved` (1 B): `0x00`
     - `length` (4 B): độ dài payload theo byte.
   - Gửi ngay 1 gói `RESULT_META` đầu tiên ngay sau `STREAM_START` (mang điểm `D` của khung hình kích hoạt) để giao diện PC hiển thị kết quả ngay tức thì.
   - Nếu `send()` thất bại (PC tắt hoặc rớt mạng): cố gắng nối lại TCP trong thời gian ngắn (ví dụ 2 s); thất bại thì thoát `STREAM_ACTIVE` về `SCAN_SLEEP` (không kẹt phát vô ích).
4. **Script nhận phía PC (Python):**
   - Lắng nghe cổng TCP đã cấu hình (`0.0.0.0:<pc_port>`), tự động mở/cập nhật cửa sổ hiển thị video (OpenCV hoặc Tkinter) khi nhận `STREAM_START`, hiển thị overlay `PERSON`, điểm `D`, ngưỡng `T` (mặc định v2 `12912`, cấu hình được), `latch_rem_s`, `FPS`, `RSSI`.
   - Khi nhận `STREAM_END` (hoặc mất socket), quay về màn hình/log chờ phiên tiếp theo mà không thoát chương trình.

---

### 5.8 Chiến lược kiểm thử và spike đo đạc

Trước khi chốt hoàn toàn các tham số mặc định trên phần cứng, cần chạy một lượt **spike đo nhanh** trên AI-Thinker ESP32-CAM + FPGA thật để điền số liệu thật:
1. Thời gian upload 4096 gói ở 2.5 MHz (và thử tùy chọn 5–6.25 MHz) khi tắt log UART.
2. Hành vi OV2640 và **mức dòng nghỉ thực tế** trong `SCAN_SLEEP`: so sánh **(a)** SCCB software standby + dừng `XCLK`, **(b)** kéo `GPIO32` (`PWDN`) HIGH + re-init khi thức, và **(c)** chỉ dừng `XCLK`; kiểm chứng **tỷ lệ `P_avg(SCAN) / P_avg(STREAM_ACTIVE) ≤ 20%`** và có cần bỏ khung đệm cũ khi thức dậy không.
3. Thời gian & độ ổn định phơi sáng khi chuyển `GRAYSCALE (160×120) ↔ JPEG (800×600)` (quyết định giữ Phương án A hay chuyển dự phòng Phương án C).
4. Ngắt đánh thức từ light sleep trên `GPIO2` (`spi_busy` mức thấp) so với ngắt cạnh xuống.
5. Thời gian nối lại Wi-Fi STA với cache `bssid` + `channel` (và IP tĩnh so với DHCP).
6. Hành vi khởi động song song 5 V khi **FPGA chưa nạp `.sof`**: xác nhận `GPIO12` (có pull-down 10 kΩ) luôn LOW lúc boot, `BOOT_SYNC` timeout về `WAIT_FPGA_READY` rồi tự kết nối được ngay sau khi nạp `.sof` qua JTAG.
7. Tốc độ giải mã JPEG tỉ lệ 1/8 (`100×75`) và dòng điện tổng của nhánh ESP32-CAM ở `SCAN_SLEEP`, `SCAN_ACTIVE`, `STREAM_ACTIVE`.

Kiểm thử chức năng:
- **Host test trên PC (không cần board):** kế thừa `esp32_cnn_spi/host_test/`, bổ sung kiểm tra FSM 5 dây (`BOOT_SYNC` xả `T_RES` bằng đọc mồi 48-bit), kiểm tra logic `trigger_n`, gia hạn/hết hạn `latch 15s` và mã hóa/giải mã khung TCP framed với script Python receiver.
- **Test E2E trên board:** (1) khởi động lần đầu → SoftAP provisioning → lưu NVS & reboot; (2) bật nguồn 5 V chung **khi chưa nạp `.sof`** → ESP32-CAM boot sạch vào `WAIT_FPGA_READY`, không lỗi flash 1.8 V, nạp `.sof` xong tự đồng bộ và chạy bình thường; (3) boot lúc FPGA đang có kết quả cũ ở `T_RES` → tự xả sạch không treo; (4) chế độ không người → Wi-Fi tắt, log xác nhận nhịp ngủ nhẹ & **đo dòng đạt `P_avg(SCAN) ≤ 20% × P_avg(STREAM_ACTIVE)`**; (5) đưa người vào khung hình → bật Wi-Fi & PC tự mở video SVGA + overlay `D`; (6) đứng trước camera >20 s → video không đứt quãng tại giây 15 (test cả người đứng sát rìa ngang để xác nhận FOV 4:3 khớp giữa `SCAN` và `STREAM`); (7) rời khỏi khung hình → đếm ngược đủ 15 s rồi gửi `STREAM_END`, tắt Wi-Fi, quay về `SCAN_SLEEP`; (8) test 3 lần reboot nhanh → vào lại SoftAP provisioning; (9) rút tạm dây MISO/CS → retry sạch, không treo.

---

## 6. Các chi tiết giao cho người triển khai (Left to the Builder)

- Kích thước stack và mức ưu tiên cụ thể của các task FreeRTOS (capture/stream task, background inference task, HTTP provisioning server).
- Độ sâu hàng đợi/drop policy nếu Wi-Fi chập chờn khi gửi `FRAME_JPEG` (ưu tiên bỏ khung cũ nhất để giữ độ trễ video thấp).
- Giao diện HTML/CSS tối giản của trang SoftAP provisioning và thư viện hiển thị PC (OpenCV hay Tkinter).
- Công thức chi tiết cho `PREPROC_LIGHT_NORM` (ưu tiên số nguyên nhanh, không phụ thuộc float nặng; bám theo `webcam_opt/`).
- Giá trị mặc định `jpeg_quality` (khởi điểm 12–15 cho SVGA 800×600) và giới hạn timeout nhỏ của HTTP portal.
- Cờ biên dịch `DEMO_LOW_POWER` để tắt bớt `ESP_LOG` và LED đỏ `GPIO33` khi đo công suất sạch.
- Cơ chế cấu trúc thư mục firmware mới (tách riêng project ESP-IDF mới cho ESP32-CAM hoặc tái cấu trúc để không phá `hardware_test/esp32_cnn_spi/` đang là bản test ESP32-WROOM-32).
- Thông số chi tiết của cửa sổ phát hiện double/triple power-cycle vào lại `PROVISION` (ví dụ 3 lần boot trong 5 s bằng một bộ đếm NVS xóa sau 5 s chạy ổn định).
