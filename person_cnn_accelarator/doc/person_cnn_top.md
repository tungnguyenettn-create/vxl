# person_cnn_top

## 1. IP Overview

PersonCNN accelerator: a fused FSMD that receives a 64×64 4-bit camera frame as
a pixel stream, executes the pruned 8p-16p-24-32p-32 convolutional network row
by row, and outputs a one-bit person/no-person decision (`people`). The IP
contains the stream receiver, the fused convolution engine, the row scheduler,
the feature-map memories, the packed weight/BatchNorm ROMs, and the GAP+FC
classifier. It has no CPU bus; the host drives the pixel stream and observes
`busy`/`people`. Design target: 80 MHz, 17 M9K blocks.

Submodules:

| Module | One-line description |
|--------|----------------------|
| `rx_buffer` | Packs the 4-bit pixel stream into 9-bit memory words for banks 0/1 and signals `frame_ready`. |
| `layer_cfg` | Combinational constant table for the five layer configurations. |
| `job_sched` | Issues one convolution row job at a time in dependency order; starts the FC at the end. |
| `conv_layer` | Fused row convolution: 3×3 MAC, requantization, optional 2×2 max pooling, memory write / L4 sum accumulation. |
| `pe_array` | Eight parallel power-of-two MAC lanes inside `conv_layer`. |
| `pe_lane` | One power-of-two weight MAC lane. |
| `weight_rom` | 2529×32 packed convolution weight ROM (registered read). |
| `bn_rom` | Combinational per-channel folded BatchNorm multiplier/bias lookup. |
| `mem_bank6` | 1024×9 single-port-write, registered-read memory bank (three instances). |
| `mem_t1` | 4096×6 feature-map RAM holding the T1 (first-layer pooled) map. |
| `gap_fc` | 29-input two-class fully-connected classifier producing the person decision. |

`addr_gen`, `requant`, `pool_unit`, and `requant_pool_top` exist in `rtl/` but
are not instantiated in this IP; the requant and pool logic used here is
implemented inside `conv_layer`.

## 2. Architecture

```mermaid
flowchart LR
    PIX["pixel stream<br/>input_first/last, pixel_valid,<br/>pixel, pos_x, pos_y"] --> RX["rx_buffer"]
    RX -->|we0/we1, wr_addr, wr_data| MEM

    subgraph MEM["Feature-map memory"]
        B0["mem_bank6 u_b0<br/>1024×9"]
        B1["mem_bank6 u_b1<br/>1024×9"]
        B2["mem_bank6 u_b2<br/>1024×9"]
        T1["mem_t1 u_t1<br/>4096×6"]
    end

    MEM -->|"src_word / dst_rd_data"| CONV
    CONV -->|"dst_we, dst_addr,<br/>dst_bank, dst_data"| MEM

    subgraph CONV["conv_layer"]
        PEA["pe_array<br/>8 MAC lanes"] --> PEL["pe_lane ×8"]
        WROM["weight_rom<br/>2529×32"]
        BNROM["bn_rom"]
    end

    JOBS["job_sched"] -->|"job_valid,<br/>job_layer, job_row"| CONV
    LCFG["layer_cfg"] -->|"cfg_cin, cfg_cout, cfg_hw,<br/>cfg_groups, cfg_pool"| CONV
    JOBS -->|"fc_start"| FC["gap_fc"]
    CONV -->|"s_rd_c / s_rd_data"| FC
    FC -->|"fc_people, fc_done"| TOP["top FSM"]
    JOBS -->|"all_done"| TOP
    RX -->|"frame_ready"| TOP
    TOP -->|"run"| JOBS
    TOP -->|"accept"| RX
    TOP --> PEOPLE["people"]
```

The top-level FSM sequences `T_IDLE → T_RX → T_RUN → T_DEC → T_IDLE`.
Memory read arbitration is phase-based: in IDLE/RX the banks serve `rx_buffer`
and bank 0/1 read data returns as `rx_rdword`; in RUN they serve `conv_layer`,
with the destination read (pooling prefetch) having priority over the source
read. The `conv_layer` sum-array read port is driven by `dbg_s_c` unless
`gap_fc` is running, in which case the FC index is used.

## 3. Top-Level Port Description

| Name | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk` | input | 1 | Single clock domain. |
| `rst_n` | input | 1 | Asynchronous active-low reset. |
| `input_first` | input | 1 | First pixel of a new frame; accepted in IDLE only. |
| `input_last` | input | 1 | Last pixel of the frame. |
| `pixel_valid` | input | 1 | Pixel beat valid. |
| `pixel` | input | `[3:0]` | Pixel value. |
| `pos_x` | input | `[5:0]` | Pixel column, 0–63. |
| `pos_y` | input | `[5:0]` | Pixel row, 0–63. |
| `busy` | output | 1 | High whenever the top is not IDLE. |
| `people` | output | 1 | Classification result; valid when `busy` falls after a run. |
| `dbg_s_c` | input | `[4:0]` | Debug: conv sum-array read index when FC is idle. |
| `dbg_s_data` | output | `[15:0]` | Debug: sum-array read data. |
| `dbg_D` | output | signed `[31:0]` | Debug: FC class difference. |
| `dbg_acc_fc0` | output | signed `[31:0]` | Debug: FC class-0 accumulator. |
| `dbg_acc_fc1` | output | signed `[31:0]` | Debug: FC class-1 accumulator. |
| `dbg_acc_v` | output | 1 | Debug: conv accumulator batch valid. |
| `dbg_acc_layer` | output | `[2:0]` | Debug: conv job layer. |
| `dbg_acc_y` | output | `[5:0]` | Debug: conv job row. |
| `dbg_acc_x` | output | `[5:0]` | Debug: conv job column. |
| `dbg_acc_cbase` | output | `[5:0]` | Debug: conv channel base. |
| `dbg_acc_mask` | output | `[7:0]` | Debug: conv valid lane mask. |
| `dbg_acc_d0` | output | `[23:0]` | Debug: conv lane 0 accumulator. |
| `dbg_acc_d1` | output | `[23:0]` | Debug: conv lane 1 accumulator. |
| `dbg_acc_d2` | output | `[23:0]` | Debug: conv lane 2 accumulator. |
| `dbg_acc_d3` | output | `[23:0]` | Debug: conv lane 3 accumulator. |
| `dbg_acc_d4` | output | `[23:0]` | Debug: conv lane 4 accumulator. |
| `dbg_acc_d5` | output | `[23:0]` | Debug: conv lane 5 accumulator. |
| `dbg_acc_d6` | output | `[23:0]` | Debug: conv lane 6 accumulator. |
| `dbg_acc_d7` | output | `[23:0]` | Debug: conv lane 7 accumulator. |
| `dbg_q_v` | output | 1 | Debug: requantized output valid. |
| `dbg_q_layer` | output | `[2:0]` | Debug: requantized output layer. |
| `dbg_q_c` | output | `[4:0]` | Debug: requantized output channel. |
| `dbg_q_y` | output | `[5:0]` | Debug: requantized output row. |
| `dbg_q_x` | output | `[5:0]` | Debug: requantized output column. |
| `dbg_q_data` | output | `[5:0]` | Debug: requantized output value. |

`busy` is a combinational state decode. All `dbg_*` outputs are
observation-only and not part of the functional interface.

## 4. Inter-Module Interface Tables

### 4.1 `job_sched` → `conv_layer`

| Signal | Direction (from `job_sched`) | Width | Description |
|--------|-------------------------------|-------|-------------|
| `job_valid` | output | 1 | One-cycle job issue strobe. |
| `job_layer` | output | `[2:0]` | Layer of the issued job. |
| `job_row` | output | `[5:0]` | Output row of the issued job. |
| `job_done` | input | 1 | `conv_layer` job-complete indication. |

### 4.2 `layer_cfg` → `conv_layer`

| Signal | Direction (from `layer_cfg`) | Width | Description |
|--------|------------------------------|-------|-------------|
| `cfg_cin` | output | `[5:0]` | Input channels. |
| `cfg_cout` | output | `[5:0]` | Output channels. |
| `cfg_hw` | output | `[6:0]` | Square feature-map size. |
| `cfg_groups` | output | `[2:0]` | Number of 8-channel output groups. |
| `cfg_pool` | output | 1 | Apply 2×2 max pooling. |

### 4.3 `rx_buffer` ↔ `mem_bank6` (banks 0/1)

| Signal | Direction (from `rx_buffer`) | Width | Description |
|--------|------------------------------|-------|-------------|
| `we0` | output | 1 | Write enable, bank 0. |
| `we1` | output | 1 | Write enable, bank 1. |
| `wr_addr` | output | `[9:0]` | Write address within the bank. |
| `wr_data` | output | `[8:0]` | Two packed 4-bit pixels. |
| `rd_addr` | output | `[9:0]` | Read address for the word being merged. |
| `rd_bank` | output | 1 | Read bank select. |
| `rd_word` | input | `[8:0]` | Read data, one cycle after `rd_addr`. |

### 4.4 `conv_layer` ↔ feature-map memory

| Signal | Direction (from `conv_layer`) | Width | Description |
|--------|-------------------------------|-------|-------------|
| `src_addr` | output | `[11:0]` | Source read address. |
| `src_bank` | output | `[1:0]` | Source bank select (0/1/2 = banks, 3 = T1). |
| `src_nib` | output | 1 | Source nibble select for the packed L0 image. |
| `src_word` | input | `[8:0]` | Source read data, one cycle later. |
| `src_bank_d` | output | `[1:0]` | Registered bank select aligned with `src_word`. |
| `dst_rd_en` | output | 1 | Destination read request (pooling prefetch). |
| `dst_rd_addr` | output | `[11:0]` | Destination read address. |
| `dst_rd_bank` | output | `[1:0]` | Destination read bank. |
| `dst_rd_data` | input | `[5:0]` | Destination read data, one cycle later. |
| `dst_we` | output | 1 | Destination write enable. |
| `dst_addr` | output | `[11:0]` | Destination write address. |
| `dst_bank` | output | `[1:0]` | Destination bank. |
| `dst_data` | output | `[5:0]` | Destination write data. |

### 4.5 `conv_layer` → `gap_fc`

| Signal | Direction (from `conv_layer`) | Width | Description |
|--------|-------------------------------|-------|-------------|
| `s_rd_c` | input | `[4:0]` | Read index into the 29-entry L4 sum array. |
| `s_rd_data` | output | `[15:0]` | Sum-array read data, combinational. |

### 4.6 `job_sched` ↔ `gap_fc`

| Signal | Direction (from `job_sched`) | Width | Description |
|--------|------------------------------|-------|-------------|
| `fc_start` | output | 1 | One-cycle classification start strobe. |
| `fc_done` | input | 1 | Classification finished (level). |

### 4.7 Top-level control

| Signal | Source → Destination | Width | Description |
|--------|----------------------|-------|-------------|
| `run` | top FSM → `job_sched` | 1 | Scheduler enabled during `T_RUN`. |
| `fc_start` | `job_sched` → `gap_fc` | 1 | FC start strobe. |
| `all_done` | `job_sched` → top FSM | 1 | Whole inference complete. |
| `frame_ready` | `rx_buffer` → top FSM | 1 | Frame fully written; enter `T_RUN`. |
| `job_valid` | `job_sched` → `conv_layer` | 1 | Row job issue. |
| `conv_done` | `conv_layer` → `job_sched` | 1 | Current row job done. |
| `fc_done` | `gap_fc` → `job_sched` | 1 | FC done. |
| `people` | `gap_fc` → top register | 1 | Registered into `people` in `T_DEC`. |
| `accept` | top FSM → `rx_buffer` | 1 | High in IDLE/RX. |

## 5. Submodule Descriptions

### 5.1 `rx_buffer`

Stream receiver for the 64×64 4-bit image. Packs two horizontally adjacent
pixels into one 9-bit word through a pipelined read-modify-write with a
one-word write cache, sustaining one pixel per clock. On the last pixel it
flushes the cache and asserts `frame_ready` 2–3 cycles later. No back-pressure;
`input_first` must coincide with the first valid pixel. Full detail:
[rx_buffer.md](rx_buffer.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk`, `rst_n` | input | 1 | Clock; async active-low reset. |
| `accept` | input | 1 | Pixel stream accepted. |
| `input_first` | input | 1 | First pixel of a frame. |
| `input_last` | input | 1 | Last pixel of the frame. |
| `pixel_valid` | input | 1 | Pixel beat valid. |
| `pixel` | input | `[3:0]` | Pixel value. |
| `pos_x`, `pos_y` | input | `[5:0]` | Pixel coordinates. |
| `frame_ready` | output | 1 | Frame complete and written. |
| `rd_word` | input | `[8:0]` | Memory read data, 1-cycle latency. |
| `rd_addr` | output | `[9:0]` | Memory read address. |
| `rd_bank` | output | 1 | Memory read bank. |
| `we0`, `we1` | output | 1 | Bank 0/1 write enables. |
| `wr_addr` | output | `[9:0]` | Write address. |
| `wr_data` | output | `[8:0]` | Packed write data. |

### 5.2 `layer_cfg`

Combinational layer constant table. Held stable for the duration of a job.
Detail: [layer_cfg.md](layer_cfg.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `layer` | input | `[2:0]` | Layer index; values >4 decode as L4. |
| `cin`, `cout` | output | `[5:0]` | Input/output channels. |
| `hw` | output | `[6:0]` | Feature-map size. |
| `groups` | output | `[2:0]` | Output groups. |
| `pool` | output | 1 | Pooling enable. |

Layer constants: L0 `1→8, hw 64, 1 group, pool`; L1 `8→16, hw 32, 2 groups,
pool`; L2 `16→23, hw 16, 3 groups, no pool`; L3 `23→31, hw 16, 4 groups, pool`;
L4 `31→29, hw 8, 4 groups, no pool`.

### 5.3 `conv_layer`

Row-based fused convolution engine and the compute core of the IP. For one job
(one output row of one layer) it accumulates all `cfg_cin × 3×3` taps in eight
power-of-two MAC lanes, requantizes eight output channels through one shared
multiplier pair time-multiplexed over eight issue cycles, applies 2×2 max
pooling when configured, and writes the resulting row. For L4 it instead adds
each quantized value into a 29-entry sum array read by `gap_fc`. Submodules:
`pe_array` (with eight `pe_lane`), `weight_rom`, `bn_rom`. Detail:
[conv_layer.md](conv_layer.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk`, `rst_n` | input | 1 | Clock; async active-low reset. |
| `start` | input | 1 | Job start, sampled in IDLE. |
| `layer` | input | `[2:0]` | Job layer. |
| `row` | input | `[5:0]` | Job output row. |
| `cfg_cin`, `cfg_cout` | input | `[5:0]` | Layer channel counts. |
| `cfg_hw` | input | `[6:0]` | Layer feature-map size. |
| `cfg_groups` | input | `[2:0]` | Output group count. |
| `cfg_pool` | input | 1 | Pooling enable. |
| `src_addr` | output | `[11:0]` | Source read address. |
| `src_bank` | output | `[1:0]` | Source bank. |
| `src_nib` | output | 1 | Source nibble select. |
| `src_word` | input | `[8:0]` | Source read data. |
| `src_bank_d` | output | `[1:0]` | Registered source bank. |
| `dst_rd_en` | output | 1 | Destination read request. |
| `dst_rd_addr` | output | `[11:0]` | Destination read address. |
| `dst_rd_bank` | output | `[1:0]` | Destination read bank. |
| `dst_rd_data` | input | `[5:0]` | Destination read data. |
| `dst_we` | output | 1 | Destination write enable. |
| `dst_addr` | output | `[11:0]` | Destination write address. |
| `dst_bank` | output | `[1:0]` | Destination write bank. |
| `dst_data` | output | `[5:0]` | Destination write data. |
| `busy` | output | 1 | Job in progress. |
| `done` | output | 1 | Job complete pulse. |
| `s_rd_c` | input | `[4:0]` | L4 sum-array read index. |
| `s_rd_data` | output | `[15:0]` | L4 sum-array read data. |
| `dbg_*` | output | various | Observation-only debug ports (same set as top level). |

Per-job timing: `13 + 9·cfg_cin` clocks from accept to `done`. Layer source and
destination mapping:

| `layer` | Source | Dest | Dest bank | `sh` | Weight base |
|---------|--------|------|-----------|------|-------------|
| 0 | packed image | L0 ring | 2 | 19 | 0 |
| 1 | L0 ring | T1 | 3 | 21 | 9 |
| 2 | T1 | L2 ring | 0/1 | 22 | 153 |
| 3 | L2 ring | L3 ring | 2 | 22 | 585 |
| 4 | L3 ring | `S[]` sums | — | 23 | 1413 |

### 5.4 `weight_rom`

2529×32-bit packed convolution weight ROM with a registered read, split into a
2048-word low bank and a 512-word high bank (481 used) so Quartus packs it into
10 M9K blocks. `addr[11]` selects the bank; valid addresses 0–2528. Contents
are loaded at elaboration from `rom_packed/w_packed_lo.mem` and
`rom_packed/w_packed_hi.mem`. Detail: [weight_rom.md](weight_rom.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk` | input | 1 | Clock. |
| `addr` | input | `[11:0]` | Word address (0–2528). |
| `dout` | output | `[31:0]` | Eight 4-bit weight codes, 1-cycle latency. |

### 5.5 `bn_rom`

Combinational folded BatchNorm parameter lookup: 16-bit multiplier `m` and
30-bit bias `bq` for the selected layer and channel. Force to logic
(`ramstyle = "logic"`). Loads ten 32-entry arrays from
`weight_mem/bn_M_L*.mem` and `weight_mem/bn_B_L*.mem`. Detail:
[bn_rom.md](bn_rom.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `layer` | input | `[2:0]` | Layer index; values >3 map to L4. |
| `c` | input | `[4:0]` | Output channel (0–31). |
| `m` | output | signed `[15:0]` | Folded multiplier. |
| `bq` | output | signed `[29:0]` | Folded bias. |

### 5.6 `pe_array`

Eight parallel power-of-two MAC lanes with 24-bit wrapping accumulators and a
flattened accumulator output for per-lane requantization. `clear` dominates
`en`. Detail: [pe_array.md](pe_array.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk`, `rst_n` | input | 1 | Clock; async active-low reset. |
| `clear` | input | 1 | Clear all accumulators. |
| `en` | input | 1 | Accumulate enable. |
| `codes` | input | `[31:0]` | Eight 4-bit codes, lane `i` at `[4*i +: 4]`. |
| `x` | input | `[5:0]` | Activation broadcast. |
| `acc_flat` | output | `[191:0]` | Lane `i` signed accumulator at `[24*i +: 24]`. |

### 5.7 `pe_lane`

One power-of-two MAC lane. Decodes `code = {s, e}`; `e == 0` is a zero weight,
otherwise `prod = ±(x << (7-e))`. Accumulates modulo 2^24 (wrapping, no
saturation). Detail: [pe_lane.md](pe_lane.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `code` | input | `[3:0]` | Weight code `{sign, exponent}`. |
| `x` | input | `[5:0]` | Unsigned activation. |
| `acc_in` | input | signed `[23:0]` | Current accumulator. |
| `acc_out` | output | signed `[23:0]` | `acc_in + product`, combinational. |

### 5.8 `mem_bank6`

1024×9 single-clock memory bank with one write port and one registered read
port, sized to one M9K. Three instances hold the phase-1 image/L0 ring (banks
0/1) and the phase-2 L2/L3 rings. Read is free-running (no read-enable); read
latency is one clock; same-address read/write in one cycle returns the old
value. No reset; contents undefined until written. Detail:
[mem_bank6.md](mem_bank6.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk` | input | 1 | Clock. |
| `we` | input | 1 | Write enable. |
| `addr` | input | `[9:0]` | Write address. |
| `din` | input | `[8:0]` | Write data. |
| `rd_addr` | input | `[9:0]` | Read address. |
| `dout` | output | `[8:0]` | Registered read data. |

### 5.9 `mem_t1`

4096×6 activation RAM holding T1, the pooled output of the first convolution
layer. One write port and one registered read port; read latency one clock; no
reset. Detail: [mem_t1.md](mem_t1.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk` | input | 1 | Clock. |
| `we` | input | 1 | Write enable. |
| `addr` | input | `[11:0]` | Write address. |
| `din` | input | `[5:0]` | Write data. |
| `rd_addr` | input | `[11:0]` | Read address. |
| `dout` | output | `[5:0]` | Registered read data. |

### 5.10 `job_sched`

Row scheduler for the fused pipeline. Phase 1 produces L0 pooled rows and L1
rows (32 + 32 row jobs); phase 2 produces L2 and L3 rows and the L4 rows they
enable (16 + 16 + 8 row jobs), then strobes `fc_start`. It issues one job at a
time and waits for `job_done`, preserving the row dependencies required by the
ring buffers and pooled read-modify-write. `all_done` is a level held until
`run` drops. Detail: [job_sched.md](job_sched.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk`, `rst_n` | input | 1 | Clock; async active-low reset. |
| `run` | input | 1 | Scheduler enabled. |
| `job_done` | input | 1 | Current conv job finished. |
| `fc_done` | input | 1 | FC finished. |
| `job_valid` | output | 1 | One-cycle job issue strobe. |
| `job_layer` | output | `[2:0]` | Issued job layer. |
| `job_row` | output | `[5:0]` | Issued job row. |
| `fc_start` | output | 1 | One-cycle FC start strobe. |
| `all_done` | output | 1 | Whole inference complete. |

### 5.11 `gap_fc`

Final classifier. Reads the 29 L4 sums one per cycle, applies two 29-entry
4-bit-coded FC weight rows (from `weight_mem/fc_w.mem`), accumulates two 32-bit
scores with registered products, computes `D = acc_fc1 - acc_fc0`, and asserts
`people = (D > 2688)`. Latency: 30 clocks from `start` to `done`. Detail:
[gap_fc.md](gap_fc.md).

| Port | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk`, `rst_n` | input | 1 | Clock; async active-low reset. |
| `start` | input | 1 | One-cycle classification start. |
| `s_c` | output | `[4:0]` | Activation read index. |
| `s_data` | input | `[15:0]` | Activation data (combinational). |
| `acc_fc0`, `acc_fc1` | output | signed `[31:0]` | Class-0/class-1 scores. |
| `D` | output | signed `[31:0]` | `acc_fc1 - acc_fc0`. |
| `people` | output | 1 | `D > 2688`. |
| `done` | output | 1 | Classification finished (level). |
| `running` | output | 1 | Classification in progress. |

## 6. Integration Guide

### 6.1 Instantiation

```verilog
person_cnn_top u_person_cnn (
    .clk          (clk),
    .rst_n        (rst_n),
    .input_first  (input_first),   // in
    .input_last   (input_last),    // in
    .pixel_valid  (pixel_valid),   // in
    .pixel        (pixel),         // in  [3:0]
    .pos_x        (pos_x),         // in  [5:0]
    .pos_y        (pos_y),         // in  [5:0]
    .busy         (busy),          // out
    .people       (people),        // out
    .dbg_s_c      (dbg_s_c),       // in  [4:0]
    .dbg_s_data   (dbg_s_data),    // out [15:0]
    .dbg_D        (dbg_D),         // out signed [31:0]
    .dbg_acc_fc0  (dbg_acc_fc0),   // out signed [31:0]
    .dbg_acc_fc1  (dbg_acc_fc1),   // out signed [31:0]
    .dbg_acc_v    (dbg_acc_v),     // out
    .dbg_acc_layer(dbg_acc_layer), // out [2:0]
    .dbg_acc_y    (dbg_acc_y),     // out [5:0]
    .dbg_acc_x    (dbg_acc_x),     // out [5:0]
    .dbg_acc_cbase(dbg_acc_cbase), // out [5:0]
    .dbg_acc_mask (dbg_acc_mask),  // out [7:0]
    .dbg_acc_d0   (dbg_acc_d0),    // out [23:0]
    .dbg_acc_d1   (dbg_acc_d1),
    .dbg_acc_d2   (dbg_acc_d2),
    .dbg_acc_d3   (dbg_acc_d3),
    .dbg_acc_d4   (dbg_acc_d4),
    .dbg_acc_d5   (dbg_acc_d5),
    .dbg_acc_d6   (dbg_acc_d6),
    .dbg_acc_d7   (dbg_acc_d7),
    .dbg_q_v      (dbg_q_v),       // out
    .dbg_q_layer  (dbg_q_layer),   // out [2:0]
    .dbg_q_c      (dbg_q_c),       // out [4:0]
    .dbg_q_y      (dbg_q_y),       // out [5:0]
    .dbg_q_x      (dbg_q_x),       // out [5:0]
    .dbg_q_data   (dbg_q_data)     // out [5:0]
);
```

### 6.2 Parameters

None.

### 6.3 Operation

1. Hold `input_first = 1` with the first valid pixel (`pixel_valid = 1`) while
   `busy = 0`. `input_first` outside IDLE is ignored.
2. Stream all 4096 pixels, one per clock allowed (`pixel_valid` may gap), with
   `pos_x`/`pos_y` in 0–63. Mark the final pixel with `input_last = 1`.
3. There is no ready/back-pressure. Do not run ahead and do not start another
   frame while `busy = 1`.
4. After the last pixel, `rx_buffer` flushes (2–3 cycles), then the scheduler
   runs all convolution row jobs followed by the FC (~12k clocks per image,
   about 150 µs at 80 MHz).
5. `people` is registered when `busy` falls back to 0 and holds until the next
   completed frame.

### 6.4 Constraints

- **Reset**: asynchronous active-low (`rst_n`). The project convention asks for
  synchronous reset, but this RTL uses asynchronous reset; integrate with an
  async-assert/sync-deassert reset if required.
- **Memory contents**: the image banks and T1 are not cleared on reset. Every
  pixel of the 64×64 frame must be supplied each run; a partial frame leaves
  stale data.
- **Coordinate range**: `pos_x`/`pos_y` must stay in 0–63; coordinates above 63
  alias in the 6-bit fields and corrupt the image.
- **Clock**: single domain; design target 80 MHz.
- **Memory files**: simulation requires `rom_packed/*.mem`,
  `weight_mem/bn_*.mem`, and `weight_mem/fc_w.mem` at elaboration.
- **Debug**: `dbg_s_c` drives the conv sum-array read only while the FC is not
  running; all debug outputs are observation-only.
- **No CPU bus**: there is no register map or host control interface beyond the
  pixel stream and the `people` decision.

Full submodule detail: [rx_buffer.md](rx_buffer.md),
[layer_cfg.md](layer_cfg.md), [job_sched.md](job_sched.md),
[conv_layer.md](conv_layer.md), [pe_array.md](pe_array.md),
[pe_lane.md](pe_lane.md), [weight_rom.md](weight_rom.md),
[bn_rom.md](bn_rom.md), [mem_bank6.md](mem_bank6.md),
[mem_t1.md](mem_t1.md), [gap_fc.md](gap_fc.md).
