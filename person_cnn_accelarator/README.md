# PersonCnn Accelerator

FPGA accelerator cho mạng CNN phân loại người (`8p-16p-24-32p-32`, trọng số `W4` pow2,
activation `A6`, ảnh xám `64×64` 4-bit). Thiết kế hướng tới EP4CE6E22C8N (Cyclone IV),
mục tiêu `Fmax ≥ 80 MHz`, `< 800,000 cycles/ảnh`, `< 60%` M9K.

Top-level: `person_cnn_top` với giao diện stream:

| Port | Dir | Width | Mô tả |
| --- | --- | --- | --- |
| `clk` | in | 1 | Clock hệ thống |
| `rst_n` | in | 1 | Reset bất đồng bộ, tích cực thấp |
| `input_first` | in | 1 | Báo pixel đầu tiên của frame |
| `input_last` | in | 1 | Báo pixel cuối cùng của frame |
| `pixel_valid` | in | 1 | Pixel và toạ độ hợp lệ |
| `pixel` | in | 4 | Giá trị pixel xám 4-bit (`uint8 >> 4`) |
| `pos_x` / `pos_y` | in | 6 / 6 | Toạ độ `0..63` |
| `busy` | out | 1 | Đang nhận frame / đang suy luận |
| `people` | out | 1 | Kết quả (`FC score D > 2688`) |

## Dữ liệu golden

Vector golden dùng cho toàn bộ testbench (1,946 ảnh: 918 dataset + 1,024 random +
4 corner) nằm trong file `golden_output_mem.zip`:

**Tải tại: https://drive.google.com/file/d/1Ew3eCpr28Nwsjg5HksSJCbMXDhq17Hu8/view?usp=sharing**

Sau khi tải, giải nén ngay tại thư mục gốc của repo để có `golden_output_mem/`:

```bash
unzip golden_output_mem.zip -d .
ls golden_output_mem/ | head
```

Thư mục `golden_output_mem/` và file zip **không được commit** (đã nằm trong
`.gitignore`). Chỉ giải nén khi cần chạy simulation.

Nội dung mỗi ảnh (hậu tố theo tên ảnh, ví dụ `img0005`):

| File | Kích thước | Định dạng |
| --- | --- | --- |
| `<name>_in.mem` | 4096 dòng | pixel 4-bit, 1 ký tự hex/dòng |
| `<name>_acc_L0..L4.mem` | tap accumulator của từng layer | 24-bit hex |
| `<name>_out_L0..L4.mem` | tap output (sau requant/pool) của từng layer | 6-bit hex |
| `<name>_fc.mem` | 32 dòng | 32-bit hex (`D`, `acc_fc0/1`, ...) |
| `images.json` | — | index: tên ảnh, `D`, `pred`, `kind` |

## Cấu trúc thư mục

```text
.
├── README.md
├── CLAUDE.md                 // hướng dẫn cho Claude Code
├── GOALS.md                  // mục tiêu thiết kế và ràng buộc
├── constraints/
│   └── person_cnn.sdc        // timing constraints 12.5 ns
├── rtl/                      // RTL tổng hợp được (Verilog-2005)
│   ├── person_cnn_top.v      // top-level + debug ports
│   ├── rx_buffer.v           // nhận frame qua stream, ghi ảnh packed
│   ├── job_sched.v           // FSMD điều khiển 2 phase
│   ├── layer_cfg.v           // bảng cấu hình layer
│   ├── conv_layer.v          // engine conv 3x3 theo hàng
│   ├── pe_array.v            // 8 PE lane
│   ├── pe_lane.v             // 1 PE: decode W4 pow2, MAC 24-bit
│   ├── requant.v             // acc*M + Bq, clamp 6-bit
│   ├── requant_pool_top.v    // wrapper requant + pool
│   ├── pool_unit.v           // max pool 2x2 (gộp trong drain)
│   ├── gap_fc.v              // GAP + FC 2 lớp + threshold
│   ├── mem_bank6.v           // RAM 1024x9 registered read
│   ├── mem_t1.v              // RAM 4096x6 cho T1
│   ├── weight_rom.v          // ROM trọng số packed
│   ├── bn_rom.v              // bảng requant BN (M, B)
│   └── addr_gen.v            // sinh địa chỉ conv/pool
├── tb/                       // testbench C++ chạy Verilator
│   ├── tb_common.h           // đọc .mem, so sánh tap, định nghĩa layer
│   ├── tb_runner.h           // driver stream, sample tap, in kết quả
│   ├── tb_pe_lane.cpp        // level 1: pe_lane
│   ├── tb_requant_pool.cpp   // level 2: requant + pool
│   ├── tb_rx_proto.cpp       // level 0: rx_buffer protocol
│   ├── tb_proto_top.cpp      // level 0b: protocol top 2 frame liên tiếp
│   ├── tb_top.cpp            // level 4: full network bit-exact
│   ├── tb_layer.cpp          // level 3: từng layer (acc/out taps)
│   ├── tb_phase1.cpp         // level 3b: phase 1 (L0+L1)
│   ├── tb_phase2.cpp         // level 3b: phase 2 (L2+L3+L4)
│   ├── tb_regress.cpp        // level 5: regression toàn bộ image_list
│   └── image_list.txt        // sinh bởi scripts/gen_tb_lists.py
├── scripts/
│   ├── pack_rom.py           // weight_mem/ -> rom_packed/w_packed.mem
│   ├── gen_tb_lists.py       // golden_output_mem/images.json -> tb/image_list.txt
│   ├── gen_corner_golden.py  // sinh golden 4 ảnh corner (cần numpy)
│   ├── run_sim.sh            // build/run Verilator testbench
│   └── make_synthesis_ready.sh // đóng gói bundle cho Quartus
├── weight_mem/               // trọng số + bảng BN/FC (.mem) và params.json
├── rom_packed/               // ROM đã pack (sinh tự động)
├── synthesis_ready/          // bundle Quartus (sinh tự động)
├── doc/                      // tài liệu từng module (.md, .pdf)
├── docs/IMPLEMENTATION.md    // ghi chú kiến trúc và số liệu đo
└── synth/                    // báo cáo synthesis
```

## Yêu cầu công cụ

- Verilator ≥ 5.x (kiểm tra: `verilator --version`)
- `python3` + `numpy` (cho các script sinh dữ liệu)
- Tuỳ chọn: Quartus Prime cho synthesis

## Chuẩn bị dữ liệu

```bash
# 1) Pack trọng số từ weight_mem/ thành ROM 32-bit
python3 scripts/pack_rom.py            # -> rom_packed/w_packed.mem

# 2) Sinh danh sách ảnh regression (cần golden_output_mem/ đã giải nén)
python3 scripts/gen_tb_lists.py        # -> tb/image_list.txt

# 3) Sinh golden cho 4 ảnh corner (cần numpy)
python3 scripts/gen_corner_golden.py   # -> golden_output_mem/corner0..3_*.mem
```

`scripts/run_sim.sh` tự gọi 3 script trên nếu output tương ứng chưa tồn tại.

## Chạy testbench

### Cách 1: dùng script `run_sim.sh`

```bash
# Build + chạy tất cả level (0, 0b, 1, 2, 3, 3b, 4 + corner)
./scripts/run_sim.sh all

# Build 1 testbench
./scripts/run_sim.sh build top

# Chạy 1 testbench (tự build nếu chưa có)
./scripts/run_sim.sh run top +IMG=img0000
```

Target và top module tương ứng:

| Target | Top module | Testbench | Nội dung |
| --- | --- | --- | --- |
| `pe` | `pe_lane` | `tb_pe_lane.cpp` | decode/shift/sign/wrap 24-bit |
| `requant` | `requant_pool_top` | `tb_requant_pool.cpp` | requant 41-bit + max pool 2x2 |
| `rx` | `rx_buffer` | `tb_rx_proto.cpp` | protocol nhận frame, ghi ngẫu nhiên |
| `proto` | `person_cnn_top` | `tb_proto_top.cpp` | protocol top, 2 frame liên tiếp |
| `top` | `person_cnn_top` | `tb_top.cpp` | full network, so tap bit-exact |
| `layer` | `person_cnn_top` | `tb_layer.cpp` | kiểm tra từng layer |
| `phase1` | `person_cnn_top` | `tb_phase1.cpp` | phase 1 = L0 + L1 |
| `phase2` | `person_cnn_top` | `tb_phase2.cpp` | phase 2 = L2 + L3 + L4 |
| `regress` | `person_cnn_top` | `tb_regress.cpp` | regression toàn bộ `tb/image_list.txt` |

Tham số runtime truyền qua command line dạng `+KEY=VALUE`:

| Tham số | Mặc định | Dùng cho | Ý nghĩa |
| --- | --- | --- | --- |
| `+IMG=` | `img0000` | top, layer, phase1, phase2 | tên ảnh trong `golden_output_mem/` |
| `+LAYER=` | `-1` (tất cả) | layer | chỉ kiểm tra 1 layer `0..4` |
| `+START=` | `0` | regress | ảnh bắt đầu trong `image_list.txt` |
| `+N=` | `0` (tất cả) | regress | giới hạn số ảnh chạy |
| `+KIND=` | `all` | regress | lọc theo loại ảnh (`dataset`/`random`/`corner`) |

Ví dụ regression:

```bash
./scripts/run_sim.sh build regress
./obj_regress/Vtb_regress                 # toàn bộ 1,946 ảnh
./obj_regress/Vtb_regress +N=50           # 50 ảnh đầu
./obj_regress/Vtb_regress +START=900 +KIND=random
```

### Cách 2: gọi Verilator trực tiếp

Script chỉ bọc lệnh Verilator dưới đây. Có thể chạy tay:

```bash
verilator --cc --exe --build \
  -O3 -Wall -Wno-fatal -Wno-lint -Irtl -Itb \
  rtl/*.v tb/tb_top.cpp \
  --Mdir obj_top --top-module person_cnn_top -o Vtb_top

./obj_top/Vtb_top +IMG=img0000
```

Đổi cặp `tb/...` và `--top-module` theo bảng target ở trên, ví dụ:

```bash
# pe_lane
verilator --cc --exe --build -O3 -Wall -Wno-fatal -Wno-lint -Irtl -Itb \
  rtl/*.v tb/tb_pe_lane.cpp --Mdir obj_pe --top-module pe_lane -o Vtb_pe
./obj_pe/Vtb_pe

# requant + pool
verilator --cc --exe --build -O3 -Wall -Wno-fatal -Wno-lint -Irtl -Itb \
  rtl/*.v tb/tb_requant_pool.cpp --Mdir obj_requant \
  --top-module requant_pool_top -o Vtb_requant
./obj_requant/Vtb_requant

# rx_buffer
verilator --cc --exe --build -O3 -Wall -Wno-fatal -Wno-lint -Irtl -Itb \
  rtl/*.v tb/tb_rx_proto.cpp --Mdir obj_rx --top-module rx_buffer -o Vtb_rx
./obj_rx/Vtb_rx
```

Chạy `verilator` từ thư mục gốc repo: RTL dùng `$readmemh("weight_mem/...")` với
đường dẫn tương đối, và testbench đọc `golden_output_mem/...` cùng `tb/image_list.txt`.

### Kết quả

- Mỗi ảnh in một dòng:
  `img0000: D=<int> people=<0|1> cycles=<n> fails=0 coverage_ok=1`
- Testbench trả về exit code `0` khi `fails == 0`, `coverage_ok == 1` và
  `cycles < 800000`; ngược lại exit code `1`.
- `tb_regress` in tổng kết `tb_regress: N images, 0 fails, cycles min/max/avg`.

## Synthesis (tuỳ chọn)

```bash
./scripts/make_synthesis_ready.sh     # -> synthesis_ready/ (bundle cho Quartus)
```

Mở `synthesis_ready/person_cnn.qpf` bằng Quartus, hoặc thêm các file `.v`/`.mem`
vào project riêng. Top synthesis là `person_cnn_top_synth` (chỉ các port stream),
clock 12.5 ns.
