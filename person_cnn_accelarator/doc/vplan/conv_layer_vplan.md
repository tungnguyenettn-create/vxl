# conv_layer verification plan

## 1. Block structure

`rtl/conv_layer.v` is the fused row-convolution engine. Submodules:
`weight_rom u_wrom` (registered 2529x32 packed ROM, one cycle behind
`waddr16[11:0]`, eight 4-bit codes), `pe_array u_pes` (eight lanes cleared in
`CLR`, enabled in `ACC` when `tap_v_p`), and `bn_rom u_bn` (combinational
`m`/`bq`).

FSM states (`localparam`): `IDLE=0`, `CLR=1`, `ACC=2`, `DRAIN=3`, `DONE=4`.
One job is one output row. Per job the engine sweeps `g = 0..cfg_groups-1` and
`x = 0..cfg_hw-1`; each `(g,x)` does `CLR` → `ntap = 9*cfg_cin` `ACC` cycles →
11 `DRAIN` cycles. `DRAIN` issues 8 lanes over 8 cycles, then 3 flush cycles.
The requant path is S0 select → S1 product register (`p1_lo`,`p1_hi`,`bq1`,`c1`,
`a1`,`v1`) → S2 clamp register (`q2`,`c2`,`a2`,`v2`) → S3 pool/write decision
(`q3`,`c3`,`a3`,`v3`) → registered destination write port.

Storage: eight 24-bit lane accumulators; `S [0:28]` 16-bit L4 sums (combinational
read via `s_rd_c`); `hold [0:31]` 6-bit pool cache (not reset, overwritten before
use); counters `x`,`g`,`a_ci`,`a_k`,`ac_cnt`,`issue_cnt`,`iss`,`flush`;
`wgt_base`; `codes_p`,`pix_p`,`valid_p`; `tap_v`/`tap_v_q`/`tap_v_p`.
`busy = (state != IDLE)`; `done` is one cycle in `DONE`. Reset is **synchronous
active-low** (`if (!rst_n)` inside `always @(posedge clk)`); it clears the FSM,
pipeline and `S[]`, but not `hold`.

Per-layer constants as `(cin/cout/hw/groups/pool, sh, weight_base)`: L0
`(1/8/64/1/1, 19, 0)`, L1 `(8/16/32/2/1, 21, 9)`, L2 `(16/23/16/3/0, 22, 153)`,
L3 `(23/31/16/4/1, 22, 585)`, L4 `(31/29/8/4/0, 23, 1413)`.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | Clock |
| `rst_n` | 1 | input | Synchronous active-low reset |
| `start` | 1 | input | Start one row job; sampled only in `IDLE` |
| `layer` | `[2:0]` | input | Job layer 0–4 |
| `row` | `[5:0]` | input | Job output row |
| `cfg_cin` | `[5:0]` | input | Input channels; `ntap = 9*cfg_cin` |
| `cfg_cout` | `[5:0]` | input | Output channels; masks partial final group |
| `cfg_hw` | `[6:0]` | input | Square input feature-map size |
| `cfg_groups` | `[2:0]` | input | Number of 8-channel output groups |
| `cfg_pool` | 1 | input | 1 = apply 2x2 max pooling |
| `src_word` | `[8:0]` | input | Source read data, one cycle after `src_addr` |
| `dst_rd_data` | `[5:0]` | input | Destination read data, one cycle after `dst_rd_en` |
| `s_rd_c` | `[4:0]` | input | L4 sum-array read index |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `src_addr` | `[11:0]` | output | Combinational source address |
| `src_bank` | `[1:0]` | output | Combinational source bank select |
| `src_nib` | 1 | output | Layer-0 packed-image nibble select |
| `src_bank_d` | `[1:0]` | output | Registered bank aligned with `src_word` |
| `dst_rd_en` | 1 | output | Pooling prefetch read enable |
| `dst_rd_addr` | `[11:0]` | output | Pooling prefetch address (`= a2`) |
| `dst_rd_bank` | `[1:0]` | output | Pooling prefetch bank (`3` for L1, else `2`) |
| `dst_we` | 1 | output | Registered destination write enable |
| `dst_addr` | `[11:0]` | output | Registered destination write address |
| `dst_bank` | `[1:0]` | output | Registered destination write bank |
| `dst_data` | `[5:0]` | output | Registered destination write data |
| `busy` | 1 | output | Job in progress (`state != IDLE`) |
| `done` | 1 | output | One-cycle job-complete pulse in `DONE` |
| `s_rd_data` | `[15:0]` | output | L4 sum-array read data (combinational) |
| `dbg_acc_v` | 1 | output | Debug: accumulator batch ready |
| `dbg_acc_layer` / `dbg_acc_y` | `[2:0]` / `[5:0]` | output | Debug: job layer / row |
| `dbg_acc_x` / `dbg_acc_cbase` | `[5:0]` / `[5:0]` | output | Debug: job column / group channel base |
| `dbg_acc_mask` | `[7:0]` | output | Debug: valid lane mask for the group |
| `dbg_acc_d0..dbg_acc_d7` | `[23:0]` each | output | Debug: eight lane accumulators (signed) |
| `dbg_q_v` | 1 | output | Debug: quantized output valid |
| `dbg_q_layer` / `dbg_q_c` | `[2:0]` / `[4:0]` | output | Debug: quantized layer / channel |
| `dbg_q_y` / `dbg_q_x` | `[5:0]` / `[5:0]` | output | Debug: quantized row / column |
| `dbg_q_data` | `[5:0]` | output | Debug: quantized output value |

## 4. Testbench and helper functions

There is no dedicated `conv_layer` unit testbench; it is verified indirectly
through `person_cnn_top` (instantiated at `rtl/person_cnn_top.v:168`).

- `tb/sv/tb_top.sv:13` — `run_top(img, 5'h1F, 1)` over all five layers, bit-exact
  accumulator and quantized taps.
- `tb/sv/tb_runner.svh:158` — `run_top` drives SPI frames, waits for `busy`, and
  compares `D`, `people`, `acc_fc0/1` and the `S[]` array.
- `tb/sv/tb_runner.svh:73` — `sample_taps_mask` samples `dbg_acc_v`/`dbg_q_v`,
  decodes `dbg_acc_*`/`dbg_q_*`, and compares against
  `golden_output_mem/<img>_{acc,out}_L*.mem`; duplicate or missing taps fail.
- `tb/sv/tb_layer.sv` (`+LAYER=0..4`), `tb_phase1.sv` (mask `0x03`),
  `tb_phase2.sv` (mask `0x1C`), `tb_regress.sv`, `tb_all_golden.sv` — same
  runner with restricted layer masks and image sweeps.
- Dims/pool flags: `L_C`, `L_H`, `L_POOL` in `tb/sv/tb_common.svh:8-31`.

Planned dedicated testbench `tb/sv/tb_conv_layer.sv` (add to `TESTS`):

- `src_mem`/`dst_mem` behavioral arrays with one clock of read latency and
  `src_bank_d`/`dst_rd_bank` selection, matching the top-level memory.
- `ref_conv_row(layer,row)` — reads the same `rom_packed/w_packed_*.mem` and
  `weight_mem/bn_*_L*.mem` files and returns the expected write stream.
- `drive_start`, `wait_done`, `collect_writes` — job control and write capture.
- `force_acc(lane,val)` / `force_hold(c,val)` — hierarchical forces of
  `dut.u_pes.lanes[lane].acc` / `dut.hold[c]` for clamp and pooling-tie tests.
- `expect_no_write(c_range)` — masked channels never assert `dst_we`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| CV-01 | implemented | `tb_top` on `img0000`, `run_top(img,5'h1F,1)` | Zero tap mismatches, no missing taps | Full network, all layers (indirect) |
| CV-02 | implemented | `tb_layer +LAYER=0..4` | Per-layer `acc`/`out` matches golden | Each layer's addressing/`sh` (indirect) |
| CV-03 | implemented | `tb_phase1` (L0+L1) and `tb_phase2` (L2–L4) | Zero mismatches, full coverage | Phase split (indirect) |
| CV-04 | implemented | `tb_regress`, `tb_all_golden` over image list | Zero failures for compared images | Dataset breadth (indirect) |
| CV-05 | planned | `rst_n=0` for 2 clocks while `start=0` | `busy=0`, `done=0`, `dst_we=0` | Reset |
| CV-06 | planned | Assert `start` during `ACC` of a running job | Job unaffected; no restart | `start` ignored while busy |
| CV-07 | planned | L0, `row=0`, `cfg_cin=1`: one `start` pulse | `busy` rises; `done` at accept + 22 clocks | Job latency `13+9*cfg_cin` |
| CV-08 | planned | L4 `row=0` job, then L4 `row=1` job | `S[0:28]` cleared on row 0, accumulated on row 1 | L4 sum clear/accumulate |
| CV-09 | planned | Force lane 0 `acc=24'sh7FFFFF`, `row` with a real `m`/`bq` | `dbg_q_data=63` for that channel | Positive requant overflow clamp |
| CV-10 | planned | Force lane 0 `acc=24'sh800000` | `dbg_q_data=0` for that channel | Negative-to-zero clamp |
| CV-11 | planned | Force lane 0 `acc` such that `total` is exactly 63 at `sh=0` and 64 | `q=63` for both (63 in-range, 64 clamped) | Clamp boundary 63/64 |
| CV-12 | planned | Force `hold[c]=40`; odd-row `q3=40` (tie) then `q3=41` | Pooled write `40` on tie, `41` when larger | 2x2 tie across rows |
| CV-13 | planned | L2 (`cfg_cout=23`, `groups=3`) full row | No `dst_we` for channels 23–31 | Partial-group lane masking (`dbg_acc_mask`) |
| CV-14 | planned | `row=0`, `x=0` border taps for L0/L1 | Out-of-bounds taps add zero; matches reference | Padding at top/left border |
| CV-15 | planned | L1 ring rows (`row[5:1]&3 = 0/3`); L2 even/odd `x` | Addresses match reference; L2 `dst_bank` follows `a3[10]` | 4-row ring wrap and L2 bank |
| CV-16 | planned | Pooled odd row/odd column; check `dst_rd_en` | Asserted one cycle before data use; write = max | Pooling prefetch timing |
| CV-17 | planned | L4 job (`cfg_pool=0`) | `dst_we=0`; `S[c3]` increments by `q3` | L4 never writes memory |
| CV-18 | planned | Monitor `dst_we`; check `$isunknown(dst_data/addr)` | No unknown when writing | X-free by construction |

## 6. Corner cases

- Reset is synchronous and `hold[]` is not reset: clock reset in the TB and
  treat even-row pooled values as live state.
- `start` is honored only in `IDLE`; a pulse while busy must be ignored.
- Partial final group: `cfg_cout < 8*cfg_groups` (L2/L4); channels at or above
  `cfg_cout` must not write.
- Requant boundaries via forced acc: `total=63` is legal at `sh=0`, `>=64`
  clamps to 63, negative clamps to 0; ROM data may miss these.
- 24-bit wrap happens in `pe_array`; `requant` clamps, so a wrap shows as a
  large positive/negative result.
- Pooling ties need the odd-row read-modify-write to select the true maximum,
  including equality.
- Border taps (`row=0`, `x=0`) contribute zero; L2 bank is `a3[10]`
  (constant-bank bugs alias rows); L4 clears `S` only on `row=0`; no unknown
  write bits.

## 7. Waveform debug

Debug through the top-level bench today:

```sh
cd tb/sv && make vlwave-tb_top ARGS="+WAVE=1 +IMG=img0000"
```

Default dump path: `tb/sv/waves/tb_top.vcd`; override with
`ARGS="+WAVE=1 +WAVEFILE=/tmp/conv.vcd"`. For a shorter per-layer dump use
`make vlwave-tb_layer ARGS="+WAVE=1 +IMG=img0000 +LAYER=0"`
(default `tb/sv/waves/tb_layer.vcd`). Inspect `tb_top.dut.u_conv.state`,
`dbg_acc_v`, `dbg_acc_*`, `dbg_q_*`, `dst_we`, `dst_addr`, `dst_data`, and
`s_rd_data`; dump control is in `tb/sv/tb_wave.svh` (`+WAVE`, `+WAVEFILE`).

Planned dedicated bench:

```sh
cd tb/sv && make vlwave-tb_conv_layer ARGS="+WAVE=1"
```

Default `tb/sv/waves/tb_conv_layer.vcd`; override with `+WAVEFILE=<path>`.

## 8. Coverage status

Covered today: bit-exact indirect verification across all five layers and the
regression image set. `tb_top` samples every accumulator (`dbg_acc_*`) and
quantized output (`dbg_q_*`), fails on duplicates/missing taps, and checks
`D`/`people`/`S[]`, exercising all addressing, shift constants, pooling rows,
partial groups and L4 accumulation.

Missing: the directed unit tests CV-05..CV-18 (reset, `start`-while-busy, job
latency, forced requant clamps, pooling ties, per-layer bank/address, X checks);
real data may not hit clamp boundaries or exact ties.

Exit criteria: indirect golden tests clean and the dedicated bench passes every
directed case with reference-matched writes, correct `busy`/`done` timing, and
no unknown write data.
