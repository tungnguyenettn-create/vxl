CHỈ CẦN QUAN TÂM FILE golden_model_mem.py VÀ folder golden_output_mem/ VÀ weight_mem/ LÀ ĐỦ
---

# PersonCnn FSMD (v2) — EP4CE6E22C8N

## 1. Mục tiêu & Ràng buộc

Triển khai kiến trúc **PersonCnn FSMD (v2)** chạy mạng `8p-16p-24-32p-32` (`W4 pow2`, `A6`, ảnh đầu vào 4-bit `64×64`), khớp bit-exact với `export_golden.py`, đáp ứng:

* **Chu kỳ / ảnh:** `< 800,000` cycles (ước lượng ~590k–610k cycles, dư ~25% biên an toàn).
* **Tần số hoạt động:** `Fmax ≥ 80 MHz` (tương đương chu kỳ clock `12.5 ns`; thời gian suy luận ở 80 MHz khoảng `~7.5 ms/ảnh`, chưa tính thời gian truyền SPI).
* **Ngân sách M9K:** `< 60%` tổng M9K của EP4CE6E22C8N (`≤ 17 / 30` block), chừa 13 M9K cho phần đệm/nhận dữ liệu SPI.
* **Giao diện stream:** `input_first` / `input_last` / `pixel` / `pos_x` / `pos_y` (cùng `pixel_valid`) → `busy` / `people`.

---

## 2. Giao diện Top-Level & Quy ước Hoạt động

### 2.1 Cổng kết nối

| Cổng | Hướng | Độ rộng | Mô tả |
| --- | --- | --- | --- |
| `clk` | `in` | 1 | Clock hệ thống (`≥ 80 MHz`). |
| `rst_n` | `in` | 1 | Reset bất đồng bộ, tích cực thấp. |
| `input_first` | `in` | 1 | Active high, đi cùng pixel đầu tiên của frame. |
| `input_last` | `in` | 1 | Active high, đi cùng pixel cuối cùng của frame. |
| `pixel_valid` | `in` | 1 | Active high khi `pixel`, `pos_x`, `pos_y` ở cycle hiện tại hợp lệ. |
| `pixel` | `in` | 4 | Giá trị pixel xám 4-bit (đã `uint8 >> 4`). |
| `pos_x` | `in` | 6 | Tọa độ cột `0..63`. |
| `pos_y` | `in` | 6 | Tọa độ hàng `0..63`. |
| `busy` | `out` | 1 | Active high trong suốt giai đoạn nhận frame và suy luận. |
| `people` | `out` | 1 | Kết quả phân loại (`D > 2688`). |

### 2.2 Quy ước giao thức & `pixel_valid`

* **Khởi tạo frame:** Upstream chỉ phát `input_first` khi `busy = 0`. Khi nhận `input_first`, module xóa trạng thái frame cũ và đưa `busy` lên `1` ở cycle kế tiếp.
* **Xử lý `input_first` giữa chừng:** Nếu `input_first` xuất hiện trong lúc đang nhận (RX), coi như bắt đầu lại frame; nếu xuất hiện trong lúc đang suy luận, bỏ qua.
* **Ghi ngẫu nhiên:** Mỗi cycle có `pixel_valid = 1`, `pixel` được ghi vào bộ đệm ảnh tại địa chỉ ghép bit `{pos_y, pos_x}` (không dùng phép nhân). Pixel có thể đến theo thứ tự bất kỳ.
* **Chuyển pha suy luận:** Sau khi ghi pixel mang `input_last`, FSM tự chuyển sang suy luận mà không cần tín hiệu `start` riêng.
* **Chốt kết quả:** Khi hoàn tất, `people` được cập nhật trước rồi `busy` hạ xuống `0`. Giá trị `people` giữ nguyên đến khi lần suy luận tiếp theo kết thúc (về `0` khi reset).
* **Đồng bộ clock:** Mọi tín hiệu đầu vào đồng bộ với `clk`. Nếu SPI chạy ở miền clock khác, đồng bộ hóa ở tầng ngoài trước khi vào module.
* **Về `pixel_valid`:** Khuyến nghị giữ `pixel_valid` để hỗ trợ các nhịp truyền SPI có khoảng trống giữa các byte. Nếu bắt buộc stream liên tục 1 pixel/clock từ `input_first` đến `input_last`, nội bộ `rx_buffer.v` có thể gán `pixel_valid = in_rx_window`.

```text
clk          _|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_ ... _|‾|_|‾|_|‾|_
input_first  ___|‾‾‾|________________________________________
pixel_valid  ___|‾‾‾|_______|‾‾‾|___|‾‾‾| ... |‾‾‾|_________
input_last   ____________________________________|‾‾‾|_____
busy         _______|‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾|___
people       xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx<kq>
                                               ~590k-610k cycles

```

### 2.3 Điều kiện bit-exact ở phía upstream

Phía tạo dữ liệu đầu vào phải thực hiện đúng chuỗi: `Image.convert("L")` → resize `BILINEAR` về `64×64` (nếu cần) → `uint8 >> 4`. Sai lệch tiền xử lý ở upstream sẽ làm `D` lệch dù phần cứng chạy đúng.

---

## 3. Cấu trúc Thư mục

```text
person_cnn_fpga/
├── rtl/
│   ├── person_cnn_top.v      # Top-level: giao diện 2.1, kết nối các khối
│   ├── rx_buffer.v           # Nhận first/last/valid/x/y -> ghi bank X, kích hoạt start nội bộ
│   ├── job_sched.v           # Lập lịch theo hàng (fuse L0+L1, L2+L3), barrier giữa các job
│   ├── ctrl_fsm.v            # FSM nội bộ 1 job: cg, pixel, cin, ky, kx
│   ├── addr_gen.v            # Địa chỉ cộng dồn, ring buffer 4 hàng, cờ padding
│   ├── mem_bank6.v           # RAM 4096x6 (3 block 4096x2 suy ra M9K)
│   ├── line_buf0.v           # RAM 1024x6 (1 block 1024x9 suy ra M9K)
│   ├── weight_rom.v          # ROM 32-bit = 8 lane × 4-bit
│   ├── bn_rom.v              # ROM M (16b) + Bq (30b), ép ramstyle = "logic"
│   ├── pe_lane.v             # Giải mã e -> shift -> +/- -> bộ tích lũy 24-bit
│   ├── pe_array.v            # 8 pe_lane + thanh ghi shadow 8×24-bit
│   ├── requant.v             # acc*M + Bq -> xử lý dấu/tràn/(sum >> SH) & 63
│   ├── pool_unit.v           # Thanh ghi max 8×6-bit cho cửa sổ 2×2
│   └── gap_fc.v              # Cộng dồn S[c] (16b), FC shift-add, so sánh D > T
├── tb/
│   ├── tb_common.h / .cpp    # Đọc .mem, sign-extend, báo lỗi, đếm cycle, bitmap "seen"
│   ├── tb_rx_proto.cpp       # Mức 0: giao diện stream
│   ├── tb_pe_lane.cpp        # Mức 1: đơn vị PE lane
│   ├── tb_requant_pool.cpp   # Mức 2: requant + pooling 2×2
│   ├── tb_layer.cpp          # Mức 3: từng layer cô lập (chế độ chưa fuse)
│   ├── tb_phase1.cpp         # Mức 3b: pha fuse L0+L1
│   ├── tb_phase2.cpp         # Mức 3b: pha fuse L2+L3(+L4)
│   ├── tb_top.cpp            # Mức 4: toàn mạng qua giao diện stream
│   └── tb_regress.cpp        # Mức 5: hồi quy toàn bộ ảnh + vector ngẫu nhiên
├── scripts/
│   ├── export_golden.py      # Xuất dữ liệu golden tham chiếu
│   ├── pack_rom.py           # Đóng gói w_Li.mem -> ROM 32-bit; bn_*.mem -> case ROM
│   ├── gen_tb_lists.py       # Chuyển images.json -> image_list.txt
│   └── run_sim.sh            # Build và chạy testbench Verilator
├── mem/
│   ├── weight_mem/
│   ├── golden_output_mem/
│   └── rom_packed/
├── constraints/
│   └── person_cnn.sdc
└── docs/
    └── PersonCnn_FSMD_Plan.md

```

---

## 4. Thông số Mạng & Kiến trúc Phần cứng

### 4.1 Thông số mạng (8 lane PE)

| Layer | `Cin` | `Cout` | Nhóm 8 lane | Conv `H×W` | Pool | Output | `SH` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `L0` | 1 | 8 | `1` (8) | `64×64` | Có | `8×32×32` | 19 |
| `L1` | 8 | 16 | `2` (8+8) | `32×32` | Có | `16×16×16` | 21 |
| `L2` | 16 | 23 | `3` (8+8+7) | `16×16` | Không | `23×16×16` | 22 |
| `L3` | 23 | 31 | `4` (8+8+8+7) | `16×16` | Có | `31×8×8` | 22 |
| `L4` | 31 | 29 | `4` (8+8+8+5) | `8×8` | Không | — | — |
| `GAP` | 29 | — | — | — | — | — | — |

* **Số từ ROM trọng số:** $\sum (cg \cdot C_{in} \cdot 9) = 9 + 144 + 432 + 828 + 1116 = 2529$ từ × 32-bit (`80,928` bit).
* **Lớp FC:** `2 × 29` code trọng số cố định trực tiếp trong logic.

### 4.2 Luồng dữ liệu (Datapath) & Số chu kỳ

* **Cấu trúc datapath:** `addr_gen` đọc bộ nhớ → thanh ghi `x` (6-bit) quảng bá tới `pe_array` (8 lane, bộ tích lũy 24-bit). Trọng số `weight_rom[(layer, cg, cin, ky, kx)]` rộng 32-bit (8 mã 4-bit). Sau `Cin × 9` cycle tích lũy, dữ liệu chuyển sang thanh ghi shadow `8×24-bit` (double buffer) để `requant` (2 khối nhân `18×18`) và `pool_unit` xử lý 1 lane/cycle song song với lượt tích lũy kế tiếp.
* **Độ rộng bit:** `acc` 24-bit, `M` 16-bit, `Bq` 30-bit, `sum` 41-bit, `q` 6-bit, `S` 16-bit, `acc_fc` 32-bit.
* **Ước lượng cycles:**

| Layer | Cycles cơ bản (`H·W · nhóm · Cin · 9`) |
| --- | --- |
| `L0` | 36,864 |
| `L1` | 147,456 |
| `L2` | 110,592 |
| `L3` | 211,968 |
| `L4` | 71,424 |
| **Tổng cơ bản** | **578,304** |

Cộng thêm overhead (~8,192 nhóm pixel × 2–3 cycle fill/drain, barrier giữa các job, FC 58 cycle) → khoảng **590k–610k cycles/ảnh**.

### 4.3 Ngân sách bộ nhớ M9K (EP4CE6: 30 M9K, 9,216 bit/block)

| Khối | Cấu hình | Số M9K | Ghi chú |
| --- | --- | --- | --- |
| Weight ROM | `2529 × 32b` (mode `256×36`) | 10 | 80,928 bit |
| BN ROM | `107 × 46b` | 0 | Ép vào logic (`(* ramstyle = "logic" *)`), ~0.4–0.6k LE |
| Bank X | `4096 × 6b` (`3 × 4096×2`) | 3 | 24,576 bit |
| Bank Y | `4096 × 6b` (`3 × 4096×2`) | 3 | 24,576 bit |
| Line buffer `L0→L1` | `1024 × 6b` (`1 × 1024×9`) | 1 | 6,144 bit |
| **Tổng** |  | **17 / 30 (56.7%)** | **136,224 bit (~49%), dư 13 M9K** |

Các bảng/thanh ghi nhỏ như `S[c]` (`29×16b`), thanh ghi shadow, trọng số FC và `bn_rom` cần ép vào logic/thanh ghi để không tiêu tốn thêm M9K.

### 4.4 Bản đồ bộ nhớ theo pha & Fuse theo hàng (`job_sched`)

| Pha | Bank X | Bank Y | Line buffer / vùng phụ |
| --- | --- | --- | --- |
| **Nhận ảnh (RX)** | Ảnh `64×64` tại `{y, x}` | — | — |
| **Pha 1 (`L0 + L1`)** | Đọc bởi `L0` | Ghi `T1 = out_L1[c][y][x]` (4096 từ) | Ring buffer 4 hàng `out_L0` (`LB0`) |
| **Pha 2 (`L2 + L3`)** | Đọc `T1` (`L2`), ghi `LB2` (ring 4 hàng × 23 × 16 = 1472 từ `[0, 1472)`) và `T3 = out_L3` (`31×8×8` = 1984 từ `[2048, 4032)`) | Không dùng | `LB2` và `T3` nằm ở hai vùng địa chỉ tách biệt trên Bank X |
| **Cuối (`L4 + GAP + FC`)** | Đọc `T3` | — | Cộng dồn `S[c]` → FC → so sánh ngưỡng |

* **Lập lịch `job_sched`:** Mỗi job tính một hàng của một layer, có barrier chờ drain hoàn tất trước khi chuyển job tiếp theo:
* **Pha 1:** Với `q` trong `0..15` (hàng pooled của `L1`), sinh các hàng pooled của `L0` tới `min(2q+2, 31)`, sau đó tính hàng pooled `q` của `L1` (cần hàng `L0` từ `2q-1` đến `2q+2`; ngoài biên coi là `0`).
* **Pha 2:** Với `pq` trong `0..7` (hàng pooled của `L3`), sinh các hàng của `L2` tới `min(2pq+2, 15)`, sau đó tính hàng pooled `pq` của `L3` (cần hàng `L2` từ `2pq-1` đến `2pq+2`).
* **Ring buffer:** Địa chỉ `((y & 3) * C + c) * W + x` tính bằng phép cộng dồn, ghi đè lên hàng không còn được sử dụng.



### 4.5 FSM Top-Level

```text
IDLE ──(input_first)──► RX ──(input_last)──► P1 (job_sched) ──► P2 (job_sched) ──► L4 ──► FC ──► DECIDE ──► IDLE
                          │ ghi {y,x}                                                                  (chốt people, busy=0)
                          └─────────────── busy = 1 suốt từ RX đến DECIDE ──────────────────────────────┘

```

---

## 5. Kiểm thử với Verilator

Toàn bộ mô phỏng và kiểm thử hồi quy sử dụng **Verilator** (C++ harness). Khi bật `-DDEBUG_TAPS`, các tín hiệu tap (`dbg_acc_v`, `dbg_q_v`, `dbg_S_v`, `dbg_D`) xuất giá trị ngay tại thời điểm phát sinh kèm tọa độ `(layer, c, y, x)` để testbench ánh xạ sang chỉ số tuyến tính `c·H·W + y·W + x` và kiểm tra bit `seen` (mỗi phần tử xuất hiện đúng 1 lần).

### 5.1 Dữ liệu đầu vào & Golden

* `imgNNNN_in.mem`: ảnh `[y][x]`, 4-bit (1 hex digit/dòng).
* `imgNNNN_acc_Li.mem`: giá trị `acc` có dấu 24-bit `[c][y][x]` trước requant/pool.
* `imgNNNN_out_Li.mem`: activation 6-bit `[c][y][x]` sau pool (nếu có).
* `imgNNNN_fc.mem`: `S[0..28]`, `acc_fc0`, `acc_fc1`, `D` (32 dòng, định dạng 32-bit hex).
* `rndNNNN_*`: 1,024 vector ngẫu nhiên giá trị `0..15`.
* `image_list.txt`: sinh từ `images.json` qua `gen_tb_lists.py` (mỗi dòng gồm `name`, `D`, `pred`, `kind`).

### 5.2 Các mức Testbench Verilator

| Mức | Testbench C++ | Khối kiểm thử | Mục tiêu xác nhận |
| --- | --- | --- | --- |
| **0** | `tb_rx_proto.cpp` | `rx_buffer` + FSM vỏ (có thể dùng stub đầu ra) | 7 kịch bản: raster 4096 pixel, khoảng trống `pixel_valid`, hoán vị ngẫu nhiên 4096 vị trí, nhịp `busy`/`people`, `input_first` giữa RX/tính, 2 frame liên tiếp, reset giữa chừng. |
| **1** | `tb_pe_lane.cpp` | `pe_lane` | Giải mã `e`, shift, dấu, `e=0`, wrap 24-bit với vector ngẫu nhiên. |
| **2** | `tb_requant_pool.cpp` | `requant` + `pool_unit` | Chuyển `acc_Li` → `out_Li` bit-exact, max pooling `2×2`. |
| **3** | `tb_layer.cpp` | Từng layer riêng lẻ (chế độ chưa fuse) | Đối chiếu `acc_Li` và `out_Li` từng layer; kiểm tra địa chỉ, biên padding, nhóm 8 lane, lane dư. |
| **3b** | `tb_phase1.cpp`, `tb_phase2.cpp` | Pha fuse `L0+L1` và `L2+L3(+L4)` | Nạp đầu vào pha (ảnh cho pha 1; `out_L1` cho pha 2), đối chiếu tap và bitmap `seen` của ring buffer + barrier. |
| **4** | `tb_top.cpp` | Toàn bộ `person_cnn_top` qua stream | Đối chiếu `people`, `pred`, `D`, `S`, `acc_fc` và toàn bộ tap; dừng và in `MISMATCH layer=... stage=... c=... y=... x=... exp=... got=...` tại lỗi đầu tiên. |
| **5** | `tb_regress.cpp` | Hồi quy toàn bộ ảnh + vector ngẫu nhiên | Chạy hết `image_list.txt` + 1,024 vector ngẫu nhiên; tự chạy lại kèm tap đầy đủ nếu có mẫu fail; báo tổng số lỗi và thống kê `min/max/avg` cycles (`< 800,000`). |

### 5.3 Trường hợp góc & Assertion

* **Trường hợp góc:** Kẹp `requant` về `0` khi âm và `63` khi tràn (bổ sung ảnh toàn `0`, toàn `15`, ảnh có viền sáng); bỏ qua lane dư ở nhóm cuối (`L2`: 7 lane, `L3`: 7 lane, `L4`: 5 lane); ghi đè đúng trên ring buffer 4 hàng; stream có khoảng trống và thứ tự ngẫu nhiên.
* **Assertion trong mô phỏng:**
* Drain của job trước kết thúc trước khi job kế tiếp đọc dữ liệu mới ghi.
* Không ghi đè vùng bộ nhớ đang được đọc bởi job hiện tại.
* Địa chỉ đọc nằm trong vùng hợp lệ của layer (trừ khi có cờ padding).
* `busy = 1` liên tục từ sau `input_first` tới khi chốt kết quả.
* Tổng số cycles suy luận `< 800,000` (tính từ `input_last` tới khi `busy` xuống `0`).



### 5.4 Quy trình chạy mô phỏng

```bash
verilator --cc --exe --build -Wall -O3 -DDEBUG_TAPS \
  -Irtl rtl/*.v tb/tb_top.cpp --Mdir obj_top
./obj_top/Vperson_cnn_top +IMG=img0000 | tee logs/tb_top.log
./scripts/run_sim.sh regress

```

Khi chạy bộ test lớn ở mức 5, có thể giới hạn số vector ngẫu nhiên trong lúc chỉnh sửa và chỉ xuất trace sóng (VCD/FST) cho các trường hợp fail.

---

## 6. Thứ tự Triển khai

| Bước | Hạng mục công việc | Điều kiện hoàn tất |
| --- | --- | --- |
| **1** | Viết `pack_rom.py` và `gen_tb_lists.py` | Đọc lại ROM đóng gói khớp `w_Li.mem`; sinh đủ `image_list.txt`. |
| **2** | Triển khai `rx_buffer.v` + `tb_rx_proto.cpp` (Mức 0) | Đạt cả 7 kịch bản giao thức stream. |
| **3** | Triển khai `pe_lane.v` + `tb_pe_lane.cpp` (Mức 1) | Khớp toàn bộ vector kiểm thử (bao gồm 100k vector ngẫu nhiên). |
| **4** | Triển khai `requant.v`, `pool_unit.v` + `tb_requant_pool.cpp` (Mức 2) | Khớp `out_Li` của ảnh mẫu ở cả 5 layer. |
| **5** | Chế độ chưa fuse (3 bank `4096×6`) + `tb_layer.cpp` (Mức 3) | Từng layer khớp `acc_Li` và `out_Li`. |
| **6** | Triển khai `gap_fc.v` + `tb_top.cpp` (Mức 4) | `D`, `S`, `acc_fc` và `people` khớp golden cho ảnh mẫu. |
| **7** | Chạy `tb_regress.cpp` ở chế độ chưa fuse (Mức 5) | 0 lỗi trên toàn bộ tập kiểm thử. |
| **8** | Chế độ fuse (`job_sched.v`, ring buffer, bản đồ bộ nhớ Mục 4.4) + `tb_phase1.cpp`, `tb_phase2.cpp` (Mức 3b) | Toàn bộ tap khớp golden, bitmap `seen` đủ 100%. |
| **9** | Chạy `tb_regress.cpp` ở chế độ fuse đầy đủ (Mức 5) | 0 lỗi, mọi ảnh đều `< 800,000` cycles. |
