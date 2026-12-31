# `CHANGE.md` — Hướng dẫn cập nhật RTL & Verify khi train lại mô hình trên domain mới

Tài liệu này liệt kê **chính xác những gì BẮT BUỘC phải sửa** (và những gì **được giữ nguyên**) mỗi khi bạn train / prune / quantize lại một checkpoint `model.pt` mới cho kiến trúc `PersonCnn` (`8p-16p-24-32p-32`, W4 pow2 / A6 / in4) trên một domain dữ liệu mới.

> **Ví dụ thực tế đã verify:** Quá trình chuyển từ bản gốc `person_cnn_accelarator/` (v1) sang `v2/person_cnn_accelarator_v2/` (v2) chỉ sửa đúng **3 file RTL** (10 dòng) + **2 header TB** (3 dòng) và pass **60/60** Verilator regression + **5/5** full-tap layer-by-layer (`0 fails`, `coverage_ok=1`).

---

## 1. Bảng tóm tắt: Cái gì PHẢI sửa vs Cái gì GIỮ NGUYÊN

### A. Dữ liệu nạp vào (thay mới 100%)
| Thư mục / file | Nguồn lấy sau khi train mới |
|---|---|
| `weight_mem/w_L0..4.mem` | Export từ `model.pt` bằng `v2/golden_output.ipynb` |
| `weight_mem/bn_M_L0..4.mem` | Export từ `model.pt` (signed 16-bit hex) |
| `weight_mem/bn_B_L0..4.mem` | Export từ `model.pt` (signed 30-bit hex) |
| `weight_mem/fc_w.mem` | Export từ `model.pt` (`2 × Cout[4]`, 4-bit hex) |
| `weight_mem/w_all_merged.mem` | Nối phẳng `w_L0..4` |
| `weight_mem/params.json` | Ghi lại `kept`, `SH`, `T`, `T_at_thr0`, `c_clip` |
| `rom_packed/w_packed*.mem`, `rom_map.json` | Chạy `pack_rom` từ `weight_mem/` mới |
| `golden_output_mem/*`, `tb/image_list.txt` | Sinh lại từ golden model mới cho đúng bộ ảnh kiểm chứng mới |

### B. RTL — CHỈ 3 file bắt buộc sửa (khi không đổi kiến trúc & vẫn vừa bộ nhớ)

| File RTL | Vị trí / tín hiệu | Công thức tính từ `params.json` / `rom_map.json` | Ví dụ v1 → v2 |
|---|---|---|---|
| `rtl/layer_cfg.v` | `cin`, `cout`, `groups` của L2, L3, L4 (và L0, L1 nếu đổi) | `cout = kept[i]`, `cin[i] = kept[i-1]`, `groups = ceil(kept[i] / 8)` | L2 `23→24`, L3 `31→29`, L4 cin `31→29` |
| `rtl/conv_layer.v` | `l3_log`, `e2` (stride L2 ring) | Nhân với **`kept[2]`** | `13'd23 → 13'd24` |
| `rtl/conv_layer.v` | `l4_addr`, `e3` (stride L3 ring) | Nhân với **`kept[3]`** | `12'd31 → 12'd29` |
| `rtl/conv_layer.v` | `layer_base` (L0..L4) | Lấy đúng **`rom_map.json["bases"]`** | L4 `16'd1413 → 16'd1449` |
| `rtl/conv_layer.v` | `sh` mux (L0..L4) | Lấy đúng **`params.json["SH"]`** | L3/L4 `(22,23) → (23,22)` |
| `rtl/conv_layer.v` | `reg [15:0] S [0:28]` & vòng `for (i = 0; i < 29; ...)` | **Chỉ sửa nếu `kept[4] != 29`** | Giữ nguyên (`29`) |
| `rtl/gap_fc.v` | `localparam signed [31:0] T` | Lấy **`params.json["T"]`** (hoặc `T_at_thr0`) | `32'sd2688 → 32'sd12912` |
| `rtl/gap_fc.v` | `localparam N`, `fcw[0:2*N-1]`, `fcw[N + c]`, clamp `s_c` | **Chỉ sửa nếu `kept[4] != 29`** | Giữ nguyên (`N=29`) |

### C. Testbench — CHỈ 2 header bắt buộc sửa

| File TB | Vị trí | Giá trị mới | Ví dụ v1 → v2 |
|---|---|---|---|
| `tb/tb_common.h` | Mảng `LD[5]` (cột `C`) | `{kept[0], kept[1], kept[2], kept[3], kept[4]}` | `{8,16,23,31,29} → {8,16,24,29,29}` |
| `tb/tb_runner.h` | Dòng `expD > ...` (và vòng `for (c < N)` nếu `kept[4] != 29`) | `expD > T` | `2688 → 12912` |

### D. 15 module RTL giữ nguyên 100% (miễn đạt giới hạn mục 2)
`person_cnn_top.v`, `weight_rom.v`, `bn_rom.v`, `mem_bank6.v`, `mem_t1.v`, `job_sched.v`, `pe_array.v`, `pe_lane.v`, `requant.v`, `pool_unit.v`, `requant_pool_top.v`, `addr_gen.v`, `rx_buffer.v`, `spi_collector_oversample.v`, `spi_result_sender.v`.

---

## 2. Giới hạn bộ nhớ & thanh ghi (phải kiểm tra trước khi giữ nguyên RTL)

Nếu mô hình mới **vượt** bất kỳ ngưỡng nào dưới đây, bạn **không** thể chỉ thay hằng số mà phải mở rộng thêm BRAM / bit-width:

| Khối / thanh ghi | Giới hạn hiện tại của RTL | Điều kiện an toàn cho mô hình mới | Cách xử lý nếu vượt |
|---|---|---|---|
| `weight_rom.v` (`lo_mem + hi_mem`) | `2048 + 512 = 2560` words (32-bit) | `rom_map["words"] <= 2560` (v2 = `2493`) | Mở rộng `hi_mem` (và độ rộng `addr` nếu > 4096) |
| `mem_bank6.v` — L0 ring | `1024` words (1 bank) | `4 × kept[0] × 32 <= 1024` → **`kept[0] <= 8`** | Thêm bank hoặc giảm kênh L0 |
| `mem_t1.v` — T1 (L1 pooled) | `4096` words | `kept[1] × 16 × 16 <= 4096` → **`kept[1] <= 16`** | Mở rộng `mem_t1` |
| `mem_bank6.v` — L2 ring (2 bank) | `2048` words (2 bank) | `4 × kept[2] × 16 <= 2048` → **`kept[2] <= 32`** (v2 = `1536`) | Thêm bank hoặc sửa bank select |
| `mem_bank6.v` — L3 ring (1 bank) | `1024` words (1 bank) | `4 × kept[3] × 8 <= 1024` → **`kept[3] <= 32`** (v2 = `928`) | Thêm bank hoặc giảm kênh L3 |
| `bn_rom.v` — hệ số `M` | signed 16-bit (`±32,767`) | `|M|max < 32,768` | Giảm `SH[i]` đi 1 |
| `bn_rom.v` — bias `Bq` | signed 30-bit (`±536,870,911`) | `|Bq|max < 536,870,912` | **Mẹo đã dùng ở v2:** hạ `SH[i]` xuống 1 bit (xem mục 4) thay vì mở rộng lên 31-bit |
| `pe_array.v` — `acc` | signed 24-bit (`±8,388,607`) | `acc_wraps == 0` trên toàn bộ corner (`all_max_15`, random) | Tăng `ACC_BITS` |
| `requant.v` — `total` | signed 41-bit | `sum_wraps == 0` | Tăng `SUM_BITS` |
| `gap_fc.v` — `S[c]` | unsigned 16-bit (`65,535`) | `max(S) < 65,536` (v2 thực tế `1511`, lý thuyết max `64×63 = 4032`) | Luôn an toàn khi `L4=8×8`, `A6` |
| `gap_fc.v` — `acc_fc`, `D` | signed 32-bit | Không wrap 32-bit | Luôn an toàn với `N<=32` |

> [!TIP]
> **Kiểm tra nhanh `l3_log`/`e2` khi `kept[2] > 16`:** `4 × kept[2] × 16` vượt `1024` nên tự động trải sang bank 0 (`0..1023`) và bank 1 (`1024..2047`) bằng bit `l3_log[10]` / `a3[10]`. Miễn `kept[2] <= 32` thì không cần sửa bit select.

---

## 3. Quy trình 7 bước mỗi lần train domain mới

1. **Train / Quantize / Prune** trên dữ liệu domain mới → thu được `model.pt` mới.
   - Đảm bảo **preprocessing khi train trùng khớp** với preprocessing khi suy luận (webcam/camera thật) — xem mục 5.
2. **Export `.mem` & đóng gói ROM** bằng [golden_output.ipynb](file:///media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/sw/commit_folder/v2/golden_output.ipynb):
   - Kiểm tra `|M|max < 2^15`, `|Bq|max < 2^29` (nếu `Bq` tràn ở layer `i`, đặt `SH_OVERRIDE = {i: sh_cu - 1}`).
   - Chạy kiểm chứng `acc_wrap == 0`, `sum_wrap == 0`, `gap_ovf == 0`.
   - Đối chiếu `rom_map["words"] <= 2560`.
3. **Đối chiếu `model.pt` vs `.mem`** bằng Section 8 của [golden_output_mem.ipynb](file:///media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/sw/commit_folder/v2/golden_output_mem.ipynb):
   - Xác nhận activation khớp `> 99%` (`max |Δq| <= 1`, `Lệch >= 2 = 0%`).
   - Xác nhận `pred match = 100%` (hoặc rất sát nếu có mẫu ngay trên ranh ngưỡng `T`).
4. **Cập nhật đúng 3 file RTL + 2 header TB** theo bảng ở Mục 1 (copy `weight_mem/` và `rom_packed/` mới đè vào project RTL).
   - **Nếu đổi `kept[4]`:** nhớ sửa thêm `S[0:N-1]` + vòng reset trong `conv_layer.v`, `N` + `fcw[0:2*N-1]` + `fcw[N + ...]` + `s_c` trong `gap_fc.v`, và vòng `c < N` + `fc[N]`, `fc[N+1]`, `fc[N+2]` trong `tb_runner.h` và `gen_tb_lists.py`.
5. **Sinh bộ golden test vectors mới** (khuyến nghị đủ **60 mẫu** như `v2`):
   - 20 ảnh thật từ domain mới (`10 no_person` + `10 person`)
   - 20 ảnh uniform random 4-bit (`0..15`)
   - 20 ảnh edge / full-scale (corner, stripes, border, sparse hot pixels, binary `0/15`, ramp)
   - Chạy `scripts/gen_v2_regress_golden.py` (chỉnh `DATASET_VAL` sang folder domain mới) + `scripts/gen_tb_lists.py`.
6. **Build & chạy Verilator:**
   ```bash
   cd v2/person_cnn_accelarator_v2
   verilator --cc --exe --build -O3 -Wall -Wno-fatal -Wno-lint -Irtl -Itb rtl/*.v tb/tb_regress.cpp --Mdir obj_regress --top-module person_cnn_top -o Vtb_regress
   verilator --cc --exe --build -O3 -Wall -Wno-fatal -Wno-lint -Irtl -Itb rtl/*.v tb/tb_top.cpp --Mdir obj_top --top-module person_cnn_top -o Vtb_top
   ./obj_regress/Vtb_regress +N=60
   # Chọn tối thiểu 3-5 mẫu (1 real_pos, 1 real_neg, 1 random, 1-2 mẫu sát ngưỡng T):
   ./obj_top/Vtb_top +IMG=<ten_mau>
   ```
   Tiêu chuẩn đạt: **`0 fails`**, **`coverage_ok=1`**, **`cycles < 800000`**.
7. **Tổng hợp lại Quartus (nếu nạp FPGA)** với `weight_mem/` và `rom_packed/` mới; kiểm tra timing 50 MHz và số M9K không tăng.

---

## 4. Mẹo xử lý nhanh & lỗi thường gặp

| Triệu chứng khi đổi model | Nguyên nhân | Cách khắc phục |
|---|---|---|
| `Bq overflow` khi export BN (giống Layer 2 ở v2) | `|Bq|max >= 2^29 (536,870,912)` | Hạ `SH[i]` đi 1 (`SH_OVERRIDE = {i: sh - 1}`), kiểm tra lại `pred match` (~100%) — giữ nguyên `bn_rom.v` 30-bit! |
| `tb_top` lệch ngay từ `L2` hoặc `L3` | Quên cập nhật stride `l3_log`/`e2` (`kept[2]`) hoặc `l4_addr`/`e3` (`kept[3]`) | Đối chiếu 4 dòng `13'd..`, `12'd..` trong `conv_layer.v` |
| `tb_top` lệch từ `L4` (L0..L3 đúng 100%) | Quên đổi `layer_base` của L4 theo `rom_map["bases"][4]` | Cập nhật `layer_base` đúng với `rom_map.json` |
| `acc` đúng hết nhưng `out_L<i>` lệch đồng loạt | Quên đổi `sh` mux trong `conv_layer.v` | Đối chiếu từng phần tử `params.json["SH"]` |
| `D`, `acc_fc0`, `acc_fc1` đúng hết nhưng fail `people` | Quên đổi `T` trong `gap_fc.v` hoặc `expD > T` trong `tb_runner.h` | Đổi đồng bộ cả 2 nơi theo `params.json["T"]` |
| `bad acc size` / `bad out size` trong TB | Quên cập nhật `LD[5]` trong `tb_common.h` | Đặt `LD[L].C = kept[L]` |
| Simulation PASS nhưng camera thật nhận diện kém | Lệch domain (ví dụ train CCTV toàn thân ở xa, test webcam cận mặt / lóa đèn) | Thu thêm dữ liệu đúng góc camera thật **hoặc** đồng bộ preprocessing |

---

## 5. Ghi chú quan trọng về preprocessing khi thu domain mới (bài học từ test webcam)

Trong thử nghiệm trên webcam phòng có đèn trần chói lóa với model `v2` (train trên CCTV):
- Ảnh webcam gốc bị nâng nền đen (`p1 = 56, p99 = 255` so với tập val `p5 = 16, p95 = 225`), khiến 4-bit quantization (`>> 4`) bị mất hết tương phản → baseline `acc = 50%`, `AUC = 0.000`.
- Chỉ cần cắt bỏ 35% phía trên (loại đèn trần) + chuẩn hóa chiếu sáng cục bộ (`local_norm` hoặc `CLAHE`), **giữ nguyên model v2 và `T = 12912`** đã kéo kết quả lên **`99.33%` (`298/300` frame, `AUC = 1.000`)** và vẫn giữ/tăng `val` (`78.7%–80.0%`).

Vì vậy, **khi train domain mới**:
1. Thu dữ liệu bằng **chính camera / góc đặt / điều kiện sáng** sẽ triển khai thật (đủ cả cận cảnh, trung cảnh, ngược sáng, bóng tối, khung trống có vật thể gây nhiễu).
2. Cân nhắc đưa `brightness/contrast/glare` augmentation mạnh hơn khi train cho ảnh **4-bit**.
3. Nếu triển khai preprocessing trên phần cứng (FPGA), chỉ chọn thuật toán số nguyên nhẹ (crop + stretch/LUT hoặc `box-blur` dịch bit), và **dùng đúng preprocessing đó** khi tạo `cache_*.npz` để train và calibrate ngưỡng `T`.

---

## 6. Diff tham chiếu thực tế (`v1 → v2`)

```diff
# rtl/layer_cfg.v
- 3'd2: begin cin = 6'd16; cout = 6'd23; hw = 7'd16; groups = 3'd3; pool = 1'b0; end
- 3'd3: begin cin = 6'd23; cout = 6'd31; hw = 7'd16; groups = 3'd4; pool = 1'b1; end
- default: begin cin = 6'd31; cout = 6'd29; hw = 7'd8; groups = 3'd4; pool = 1'b0; end
+ 3'd2: begin cin = 6'd16; cout = 6'd24; hw = 7'd16; groups = 3'd3; pool = 1'b0; end
+ 3'd3: begin cin = 6'd24; cout = 6'd29; hw = 7'd16; groups = 3'd4; pool = 1'b1; end
+ default: begin cin = 6'd29; cout = 6'd29; hw = 7'd8; groups = 3'd4; pool = 1'b0; end

# rtl/conv_layer.v
- wire [12:0] l3_log  = ((({10'b0, iy[1:0]} * 13'd23 + {7'b0, a_ci}) * 13'd16) + {7'b0, ix});
- wire [11:0] l4_addr = ((({10'b0, iy[1:0]} * 12'd31 + {6'b0, a_ci}) * 12'd8) + {6'b0, ix});
+ wire [12:0] l3_log  = ((({10'b0, iy[1:0]} * 13'd24 + {7'b0, a_ci}) * 13'd16) + {7'b0, ix});
+ wire [11:0] l4_addr = ((({10'b0, iy[1:0]} * 12'd29 + {6'b0, a_ci}) * 12'd8) + {6'b0, ix});
- (layer == 3'd3) ? 16'd585 : 16'd1413;
+ (layer == 3'd3) ? 16'd585 : 16'd1449;
- (layer == 3'd3) ? 5'd22 : 5'd23;
+ (layer == 3'd3) ? 5'd23 : 5'd22;
- wire [12:0] e2 = ((({10'b0, row[1:0]} * 13'd23 + {7'b0, c_iss}) * 13'd16) + {7'b0, x});
- wire [11:0] e3 = (((slotL3 * 12'd31 + {6'b0, c_iss}) * 12'd8) + {7'b0, x[5:1]});
+ wire [12:0] e2 = ((({10'b0, row[1:0]} * 13'd24 + {7'b0, c_iss}) * 13'd16) + {7'b0, x});
+ wire [11:0] e3 = (((slotL3 * 12'd29 + {6'b0, c_iss}) * 12'd8) + {7'b0, x[5:1]});

# rtl/gap_fc.v
- localparam signed [31:0] T = 32'sd2688;
+ localparam signed [31:0] T = 32'sd12912;

# tb/tb_common.h
- {23, 16, 16, 16, 16, false},
- {31, 16, 16,  8,  8, true },
+ {24, 16, 16, 16, 16, false},
+ {29, 16, 16,  8,  8, true },

# tb/tb_runner.h
- if (R.people != (expD > 2688)) report_mismatch("people", 0, 0, 0, 0, expD > 2688, R.people, cyc);
+ if (R.people != (expD > 12912)) report_mismatch("people", 0, 0, 0, 0, expD > 12912, R.people, cyc);
```
