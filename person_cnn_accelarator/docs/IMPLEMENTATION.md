# PersonCnn FSMD — ghi chú triển khai

## Kiến trúc đã dựng

- **Engine conv theo hàng** (`rtl/conv_layer.v`): một job = một hàng conv của
  một layer; mỗi pixel-group tốn `1 (clear) + Cin*9 (tích lũy) + 8 (drain)`
  cycle (ghi tuần tự 8 kênh xuống RAM 6-bit).
- **Fuse theo hàng** (`rtl/job_sched.v`): phase 1 chạy L0+L1 với ring 4 hàng L0;
  phase 2 chạy L2+L3+L4 với ring L2/L3. L1 ghi T1 (4096×6). Không lưu toàn bộ
  feature map trung gian.
- 8 PE lane (`pe_lane.v` + `pe_array.v`), accumulator 24-bit tự wrap; trọng số
  pow2 giải mã trực tiếp từ mã 4-bit `[s e2 e1 e0]`.
- `requant.v`: `acc*M + Bq` trong thanh ghi 41-bit, xử lý âm/tràn/`& 63` đúng
  công thức golden.
- Pool 2×2 gộp ngay trong drain: hàng chẵn ghi max từng cặp, hàng lẻ đọc lại và
  max với cặp hiện tại (chỉ 1 cycle cho mỗi pixel-group).
- Toàn bộ RAM/ROM dùng **registered read** (1 cổng đọc + 1 cổng ghi) để
  Quartus suy ra M9K. RX đọc-sửa-ghi ảnh packed 2 pixel/word qua pipeline
  1 chu kỳ, có cache 1 word để không nghẽn stream.
- Bộ nhớ hoạt động (tái sử dụng giữa 2 phase):
  - bank0/bank1 (1024×9): phase 1 chứa ảnh packed 2 pixel/word; phase 2 chứa
    ring L2.
  - bank2 (1024×9): phase 1 ring L0 (4 hàng); phase 2 ring L3.
  - T1 (4096×6): output pooled của L1, là input của L2.
  - L4 tính trực tiếp vào `S[c]` (GAP), không lưu feature map.
- `rx_buffer.v`: ghi ngẫu nhiên theo `{pos_y,pos_x}`, `input_first` restart frame,
  `input_last` + `pixel_valid` báo frame sẵn sàng.
- `gap_fc.v`: cộng dồn GAP, FC shift-add 2 lớp 29 đầu vào trong 29 cycle, so
  ngưỡng `D > 2688`.
- `job_sched.v`: bảng cấu hình layer (Cin/Cout/H/W/groups/pool/base ROM).

## Số liệu đo được (Verilator)

- **685,304 cycles/ảnh** đo bằng `tb_top` với ảnh nạp qua SPI (từ lúc gửi xong
  ảnh tới khi `spi_busy` xuống 0), thấp hơn giới hạn 800,000 và +18.5% so với
  ước lượng cơ bản 578,304 (trong biên ±20%). Số cũ 685,319 là phép đo trước
  khi gộp SPI.
- Toàn bộ tap `acc`/`out` của 5 layer, `S[0..28]`, `acc_fc0/1`, `D`, `people`
  khớp bit-exact golden.
- **Hồi quy 1,946 ảnh** (918 dataset + 1,024 random + 4 corner): 0 lỗi trong
  lần chạy trước khi gộp SPI. Cần chạy lại toàn bộ sau thay đổi single-CS;
  lần này mới chạy mẫu 3 ảnh + các corner qua đường SPI.

## Sai lệch so với GOALS.md

- **M9K (ước lượng Quartus):** weight ROM tách 2048+481 = 10 block; T1 4096×6 =
  3 block; 3 bank 1024×9 = 3 block. Tổng **16/30**, đạt mục tiêu ≤17 và <60%.
  Requant dùng chung 1 bộ nhân (2 DSP 18×18) thay cho 8 bộ song song.
- Chưa chạy Quartus để xác nhận Fmax; SDC đặt mục tiêu 12.5 ns.

## Chạy kiểm thử

```bash
python3 scripts/pack_rom.py
python3 scripts/gen_tb_lists.py
python3 scripts/gen_corner_golden.py
./scripts/run_sim.sh all                 # level 0,0b,1,2,3,3b,4
./scripts/run_sim.sh build regress
./obj_regress/Vtb_regress                # 1946 ảnh (dataset + random + corner)
./obj_regress/Vtb_regress +N=50          # chạy nhanh 50 ảnh đầu
```
