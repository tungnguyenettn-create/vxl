# Hardware-Efficient Power-of-2 Quantized CNN for Human Presence Detection

Triển khai phần cứng (FPGA/RTL) tiết kiệm năng lượng cho mạng nơ-ron tích chập lượng tử hóa lũy thừa của 2 (**Power-of-2 Weights**) kết hợp đầu vào 4-bit (**Low Bit-Precision Input**) cho bài toán phát hiện người (Human Detection).

Dự án gồm quy trình khép kín từ tải/làm sạch dữ liệu, huấn luyện PyTorch (QAT + Iterative Channel Pruning), mô hình tham chiếu nguyên bit-exact (Golden Model `.mem`/`.hex`), thiết kế RTL mục tiêu **Cyclone IV E (`EP4CE6E22C8N`)**, kiểm chứng **Verilator** (SPI + full-tap), bundle **Quartus `synthesis_ready/`**, và công cụ test thực tế qua webcam/ESP32/FT232H.

---

## 📁 Cấu trúc thư mục

```text
.
├── main.py                       # Entry-point train, prune và đánh giá QNN
├── qnn/                          # Package QNN PyTorch (W4 pow2 / A6 / in4)
├── dataset/                      # Script tải, làm sạch và gộp dataset (xem dataset/README.md)
├── golden_model*.{ipynb,py}      # Golden model & công cụ export/verify v1
├── golden_out/                   # Vector tham chiếu .hex cho v1
├── person_cnn_accelarator/       # Thiết kế RTL, TB Verilator, docs & synthesis_ready (v1)
├── v2/                           # Mô hình v2 mới, notebook verify, RTL tối thiểu & synthesis_ready
│   ├── CHANGE.md                 # Checklist chi tiết khi train lại mô hình trên domain mới
│   ├── golden_output.ipynb       # Export model.pt -> .mem & kiểm tra biên thanh ghi + ROM
│   ├── golden_output_mem.ipynb   # Golden model thuần Python từ .mem + so sánh model.pt vs RTL
│   ├── person_cnn_rtl_export_new_run/  # Checkpoint model.pt, weight_mem, rom_packed, eval.json
│   ├── out_weight_mem/           # Kết quả export lại từ golden_output.ipynb
│   ├── out_rom_packed/           # Kết quả đóng gói ROM 32-bit (2493 words)
│   └── person_cnn_accelarator_v2/# Bản RTL tối thiểu cho v2 (chỉ sửa 3 file RTL + 2 header TB)
│       ├── synthesis_ready/      # Bundle phẳng sẵn sàng mở bằng Quartus (person_cnn.qpf)
│       └── esp32cam_spi_fpga/    # Firmware ESP-IDF/PlatformIO: OV2640 (ESP32-CAM) -> FPGA qua 1 CS SPI
├── webcam_spi.py                 # Tool test FPGA qua SPI bằng webcam
├── webcam_v2_demo.py             # Demo webcam bit-exact v2 (baseline)
├── webcam_opt/                   # Script tối ưu preprocessing cho webcam thực tế (model đóng băng)
├── report/                       # Mã nguồn LaTeX & báo cáo PDF (main.pdf)
├── bambu_test/ generated/ output_rtl/ test.scala sim_main.cpp  # Tham chiếu Chisel / Bambu HLS
```

---

## 🚀 Tóm tắt nhanh bản `v2`

| Thông số | Giá trị |
|---|---|
| Kiến trúc | `8p-16p-24-32p-32`, `kept = [8, 16, 24, 29, 29]` |
| Shift / Ngưỡng | `SH = [19, 21, 22, 23, 22]`, `T = 12912` (`T_at_thr0 = 11234`) |
| Weight ROM | `2493` words 32-bit (`2048 + 445`, split M9K) |
| Accuracy (`val`, 40,688 ảnh) | `76.27%` (`thr=0`), `76.11%` (`thr=+0.0562`), `AUC = 0.8434` |
| Verilator (`v2/person_cnn_accelarator_v2`) | **60/60** regress PASS + **5/5** full-tap PASS (`689,912 cycles`) |

Chi tiết các bước thay đổi khi train domain mới: xem [v2/CHANGE.md](v2/CHANGE.md).
