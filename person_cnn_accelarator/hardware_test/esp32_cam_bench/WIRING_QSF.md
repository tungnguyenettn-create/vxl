# Sơ đồ nối dây AI-Thinker ESP32-CAM ↔ FPGA `EP4CE6E22C8` (khớp `.qsf`)

Đối chiếu trực tiếp từ [person_cnn.qsf](file:///media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/sw/commit_folder/v2/person_cnn_accelarator_v2/synthesis_ready/person_cnn.qsf) (`Cyclone IV E EP4CE6E22C8`, `IO_STANDARD = 3.3-V LVTTL`, header **J5 / VIOB**).

> **CẢNH BÁO QUAN TRỌNG TỪ `.qsf`:**
> `VIOB` (**J5 chân 1/3**) **phải nối vào `3.3 V`** trên board FPGA (bank 3/4 không có nguồn 3.3 V cấp sẵn trên mạch). Nếu quên nối `VIOB`, các chân `PIN_38..PIN_50` sẽ không có mức logic chuẩn!

## Sơ đồ 5 dây (+ nguồn 5 V & GND chung)

```text
  AI-Thinker ESP32-CAM                       FPGA Cyclone IV E (EP4CE6E22C8)
  (header bên trái khi                       (header J5, VIOB = 3.3 V)
   nhìn từ mặt camera)                       person_cnn.qsf (v1 & v2 giống nhau)
  +------------------------+                 +-----------------------------------+
  |  GPIO14 (HSPI SCK)  ---|---------------->| PIN_38  spi_sck          (in)     |
  |  GPIO13 (HSPI MOSI) ---|---------------->| PIN_39  spi_mosi         (in)     |
  |  GPIO15 (CS thủ công)--|---------------->| PIN_42  spi_cs           (in)     |
  |  GPIO12 (HSPI MISO) <--|-----------------| PIN_43  spi_miso         (out)    |
  |           :            |                 |                                   |
  |    [10k tùy chọn]      |                 |                                   |
  |           v            |                 |                                   |
  |          GND           |                 |                                   |
  |  GPIO2  (Input)     <--|-----------------| PIN_50  spi_result_ready (out)    |
  |                        |                 |                                   |
  |  5V  ------------------+--- nguồn 5 V ---+-> 5V (cấp song song, KHÔNG chéo   |
  |  GND ------------------+--- mass chung --+-> GND  3.3 V giữa 2 board)        |
  +------------------------+                 +-----------------------------------+

  Chân FPGA nội bộ / KHÔNG nối trong test bench này:
    - PIN_24 : clk              (CLK50M onboard X2)
    - PIN_51 : rst_n            (phím SW11 reset onboard)
    - PIN_44 : busy             (tổ hợp — không nối)
    - PIN_46 : people           (ngõ ra cờ người — có thể cắm LED/que đo để xem)
    - PIN_49 : spi_busy         (dành cho bản demo low-power cuối — bench này không nối)

  Chân ESP32-CAM giữ nguyên / KHÔNG chạm:
    - GPIO16 : PSRAM CS (bắt buộc giữ trống)
    - GPIO4  : LED flash trắng (không nối để tránh chói / sụt áp)
    - GPIO0  : XCLK camera (chỉ kéo LOW đúng 1 lần khi nạp UART đầu qua ESP32-CAM-MB)
    - GPIO1/3: UART0 (nạp lần đầu + log serial dự phòng)
    - GPIO32 : OV2640 PWDN (nội bộ)
    - GPIO33 : LED đỏ onboard (tùy chọn)
```

## Bảng đối chiếu chi tiết

| STT | ESP32-CAM GPIO | FPGA Pin (`.qsf`) | Tín hiệu RTL | Hướng | Lưu ý khi cắm |
|---:|---|---|---|---|---|
| 1 | `GPIO14` | **`PIN_38`** | `spi_sck` | ESP32 → FPGA | HSPI (`SPI2_HOST`), 2.5 MHz, Mode 0 |
| 2 | `GPIO13` | **`PIN_39`** | `spi_mosi` | ESP32 → FPGA | MSB first |
| 3 | `GPIO15` | **`PIN_42`** | `spi_cs` | ESP32 → FPGA | CS thủ công, idle HIGH |
| 4 | `GPIO12` | **`PIN_43`** | `spi_miso` | FPGA → ESP32 | Chân strapping `MTDI`: nạp `.sof` FPGA trước khi reset ESP32 (hoặc thêm trở 10 kΩ `GPIO12 → GND` nếu bị boot-loop do pull-up khe SD) |
| 5 | `GPIO2` | **`PIN_50`** | `spi_result_ready` | FPGA → ESP32 | Tháo tạm đúng **1 lần đầu** khi nạp UART qua ESP32-CAM-MB; khi dùng OTA thì cắm cố định |
| — | `GND` | `GND` | Mass chung | — | Bắt buộc nối chung |
| — | `5V` | `5V` | Nguồn 5 V | — | Cấp song song từ nguồn 5 V chung; không nối `3V3` chéo giữa 2 board |
| — | *(riêng FPGA)* | `J5 chân 1/3` | `VIOB` | `3.3 V` | **Bắt buộc cấp 3.3 V** cho bank 3/4 theo chú thích `.qsf` |
