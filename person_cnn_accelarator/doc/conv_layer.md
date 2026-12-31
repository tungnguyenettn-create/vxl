# conv_layer

## 1. Module Overview

Row-based fused convolution engine. For one job (one output row of one layer) it
accumulates 3×3 taps across input channels in eight power-of-two MAC lanes,
requantizes the eight output channels with a single shared multiplier pair that
is time-multiplexed over eight issue cycles, performs 2×2 max pooling when the
layer requires it, and writes the row to the feature-map memory. For the final
layer (L4) it instead accumulates into a 29-entry sum array read by the
classifier. It is the compute engine of `person_cnn_top`.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `rst_n` | input | 1 | — | Synchronous active-low reset |
| `start` | input | 1 | — | Start one row job (sampled in IDLE) |
| `layer` | input | `[2:0]` | — | Job layer (0–4) |
| `row` | input | `[5:0]` | — | Job output row |
| `cfg_cin` | input | `[5:0]` | — | Input channels |
| `cfg_cout` | input | `[5:0]` | — | Output channels |
| `cfg_hw` | input | `[6:0]` | — | Square input feature-map size |
| `cfg_groups` | input | `[2:0]` | — | Number of 8-channel output groups |
| `cfg_pool` | input | 1 | — | 1 = apply 2×2 max pooling |
| `src_addr` | output reg | `[11:0]` | — | Source read address (combinational from `layer`/`x`/tap) |
| `src_bank` | output reg | `[1:0]` | — | Source bank select (combinational) |
| `src_nib` | output reg | 1 | — | Source nibble select (layer 0 packed image) |
| `src_word` | input | `[8:0]` | — | Source read data, one cycle after `src_addr` |
| `src_bank_d` | output reg | `[1:0]` | 0 | Registered copy of `src_bank` matching `src_word` |
| `dst_rd_en` | output | 1 | — | Destination read request (pooling prefetch) |
| `dst_rd_addr` | output reg | `[11:0]` | — | Destination read address (`= a2`, combinational) |
| `dst_rd_bank` | output | `[1:0]` | — | Destination read bank |
| `dst_rd_data` | input | `[5:0]` | — | Destination read data, one cycle after the request |
| `dst_we` | output reg | 1 | 0 | Destination write enable (registered) |
| `dst_addr` | output reg | `[11:0]` | 0 | Destination write address |
| `dst_bank` | output reg | `[1:0]` | 0 | Destination write bank |
| `dst_data` | output reg | `[5:0]` | 0 | Destination write data |
| `busy` | output | 1 | 0 (IDLE) | Job in progress (`state != IDLE`) |
| `done` | output | 1 | 0 (IDLE) | Job complete, one cycle in DONE |
| `s_rd_c` | input | `[4:0]` | — | L4 sum-array read index |
| `s_rd_data` | output | `[15:0]` | — | L4 sum-array read data (combinational) |
| `dbg_acc_v` | output | 1 | — | Debug: accumulator batch ready |
| `dbg_acc_layer` | output | `[2:0]` | — | Debug: job layer |
| `dbg_acc_y` | output | `[5:0]` | — | Debug: job row |
| `dbg_acc_x` | output | `[5:0]` | — | Debug: job column |
| `dbg_acc_cbase` | output | `[5:0]` | — | Debug: channel base of current group |
| `dbg_acc_mask` | output | `[7:0]` | — | Debug: valid lane mask for the group |
| `dbg_acc_d0` | output | `[23:0]` | — | Debug: lane 0 accumulator (signed) |
| `dbg_acc_d1` | output | `[23:0]` | — | Debug: lane 1 accumulator (signed) |
| `dbg_acc_d2` | output | `[23:0]` | — | Debug: lane 2 accumulator (signed) |
| `dbg_acc_d3` | output | `[23:0]` | — | Debug: lane 3 accumulator (signed) |
| `dbg_acc_d4` | output | `[23:0]` | — | Debug: lane 4 accumulator (signed) |
| `dbg_acc_d5` | output | `[23:0]` | — | Debug: lane 5 accumulator (signed) |
| `dbg_acc_d6` | output | `[23:0]` | — | Debug: lane 6 accumulator (signed) |
| `dbg_acc_d7` | output | `[23:0]` | — | Debug: lane 7 accumulator (signed) |
| `dbg_q_v` | output | 1 | — | Debug: quantized output valid |
| `dbg_q_layer` | output | `[2:0]` | — | Debug: quantized output layer |
| `dbg_q_c` | output | `[4:0]` | — | Debug: quantized output channel |
| `dbg_q_y` | output | `[5:0]` | — | Debug: quantized output row |
| `dbg_q_x` | output | `[5:0]` | — | Debug: quantized output column |
| `dbg_q_data` | output | `[5:0]` | — | Debug: quantized output value |

`src_addr`, `src_bank`, `src_nib`, `dst_rd_addr`, `dst_rd_bank`, `s_rd_data`
and all debug outputs are combinational even though some are declared `reg`.

## 4. Interface Protocol

**Job start.** `start` is sampled only in IDLE. Assert it for one cycle with
`layer`, `row`, and the `cfg_*` values stable; it is ignored in any other state.
`busy` rises on the following cycle and `done` pulses for one cycle when the row
is finished. Do not change any input while `busy = 1`.

**Source read.** `src_addr`/`src_bank`/`src_nib` are combinational for the tap
being issued; the memory must return that word on `src_word` one cycle later.
`src_bank_d` is the registered bank select aligned with `src_word`, for the
top-level read mux.

**Destination read (pooling).** When `cfg_pool = 1` and the engine processes an
odd row, an odd column, it asserts `dst_rd_en` with `dst_rd_addr`/`dst_rd_bank`;
`dst_rd_data` must arrive one cycle later and is max-combined with the new
value before the write.

**Destination write.** `dst_we`, `dst_addr`, `dst_bank`, `dst_data` are
registered and write on the following cycle. L4 jobs never write
(`dst_we = 0`).

**L4 sums.** For `layer = 4`, no write occurs; the value is added to `S[c3]`.
An external reader addresses the array through `s_rd_c` and gets `s_rd_data`
combinationally in the same cycle.

**One job, one row.** `start` is whole-row granular; there is no per-pixel or
per-tap handshake.

Example transaction (one job):

| Cycle | `start` | `state` | `busy` | `done` | Effect |
|-------|---------|---------|--------|--------|--------|
| 1 | 1 | IDLE | 0 | 0 | Job accepted; config captured; L4 row 0 clears `S` |
| 2 | 0 | CLR | 1 | 0 | Accumulators cleared; first tap issued |
| 3 … ntap+2 | 0 | ACC | 1 | 0 | 9·`cfg_cin` taps accumulate; `start` here is ignored |
| ntap+3 … ntap+13 | 0 | DRAIN | 1 | 0 | 8 lanes requantized/written; pool prefetch and write |
| ntap+14 | 0 | DONE | 1 | 1 | Job complete |
| ntap+15 | 0 | IDLE | 0 | 0 | Ready for the next `start` |

## 5. Reset Behavior

Synchronous, active-low (`rst_n` sampled on the rising `clk` edge). `state` resets to IDLE and `busy`/`done` are 0.
All control registers reset to 0: `x`, `g`, `a_ci`, `a_k`, counters, `iss`,
`flush`, `valid_d`, `nib_d`, `src_bank_d`, `v1`/`v2`/`v3`, `pix_p`, `codes_p`,
`valid_p`, `tap_v`/`tap_v_q`/`tap_v_p`, `wgt_base`, `dst_we`, `dst_addr`,
`dst_bank`, `dst_data`, and the 29-entry `S` array. The `hold` pooling cache is
**not** reset (it is overwritten before use within every pooled row pair).

## 6. Timing Characteristics

- Per job (row): 1 cycle start accept + 1 cycle CLR + `ntap` ACC cycles + 11
  DRAIN cycles, where `ntap = 9 × cfg_cin`; `done` is one cycle in DONE.
  So `done` occurs `13 + 9·cfg_cin` clocks after the accept cycle.
- Requantization pipeline: S0 select → S1 product register → S2 clamp register
  → S3 pool/write-decision register. A lane's memory write lands 4 clocks after
  its issue (three pipeline registers plus the registered write port).
- DRAIN issues 8 lanes in 8 consecutive cycles, then 3 flush cycles.
- Source read latency expected by the engine: 1 clock.
- Single clock domain.

## 7. Functional Description

For each output column `x = 0 … cfg_hw-1` and each output group
`g = 0 … cfg_groups-1`, the engine accumulates all `cfg_cin × 3 × 3` taps into
the eight lane accumulators (lane `i` = output channel `8g+i`). Taps outside
the padded feature map contribute zero. Weight codes come one cycle ahead from
`weight_rom`, 32 bits = eight 4-bit codes. On each issue cycle one lane's
24-bit accumulator and its per-channel BatchNorm multiplier/bias (from
`bn_rom`) feed the shared requant arithmetic of [requant](requant.md):
`signed total = acc·m + bq`, shift by the layer constant, clamp negative to 0
and overflow to 63.

Lanes beyond `cfg_cout` in the final partial group are masked from writing.

Per-layer constants implemented in this module:

| `layer` | Source | Source bank | Destination | Dest bank | `sh` | Weight base |
|---------|--------|-------------|-------------|-----------|------|-------------|
| 0 | packed 64×64 image | `img_word[10]` | L0 ring | 2 | 19 | 0 |
| 1 | L0 ring | 2 | T1 | 3 | 21 | 9 |
| 2 | T1 | 3 | L2 ring | `a3[10]` | 22 | 153 |
| 3 | L2 ring | `l3[10]` | L3 ring | 2 | 22 | 585 |
| 4 | L3 ring | 2 | `S[]` sums | — | 23 | 1413 |

L0, L1 and L3 rows are stored with a 4-row ring index (`iy[1:0]`,
`row[5:1] & 3`) because the scheduler keeps only a few rows live.

**Pooling.** For pooled layers the engine writes one value per output pixel:
the max over the 2×2 window. Even-row values are combined in the `hold[]` cache
(even/odd column), and odd-row values are max-combined with the previously
written even-row word read through the destination read port. Therefore the
engine assumes rows are issued in increasing order and that `x` sweeps
0…`hw-1`; the scheduler guarantees this.

**L4 accumulation.** Layer 4 does not write memory; it adds each quantized
value into `S[c3]`, a 16-bit wrapping sum. Only the first job of an L4 image
(`row == 0`) clears the array.

## 8. Algorithm / FSM

States: `IDLE`, `CLR`, `ACC`, `DRAIN`, `DONE`.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> CLR: start
    CLR --> ACC
    ACC --> ACC: issue_cnt < ntap
    ACC --> DRAIN: ac_cnt == ntap-1
    DRAIN --> DRAIN: iss 0..7, then flush 1..3
    DRAIN --> CLR: next group (same x)
    DRAIN --> CLR: next x (increment x)
    DRAIN --> DONE: last group & last x
    DONE --> IDLE
```

Per-column flow: clear accumulators, accumulate `ntap` taps, then drain eight
lanes through requantization and the write/pool decision. After the flush the
engine either starts the next output group (`g+1`, weight base advanced by
`9·cfg_cin`), the next column (`x+1`), or finishes the row.

## 9. Register Map

None.

## 10. Usage Constraints

- `layer`, `row`, and all `cfg_*` must be stable from the `start` cycle until
  `done`; the engine reads them throughout.
- `start` must be a one-cycle pulse in IDLE; pulses while busy are ignored.
- The source memory must be registered-read with exactly one cycle of latency
  and must use `src_bank_d` to select the returning word.
- The destination memory read must also be one cycle; `dst_rd_data` is sampled
  the cycle after `dst_rd_en`.
- `cfg_cout` may be less than `8·cfg_groups`; the partial final group is masked.
  `cfg_groups` must equal `ceil(cfg_cout/8)` for full coverage.
- For `layer = 4`, the first job of the image must be `row = 0` to clear `S`;
  jobs must then be issued in increasing row order because `S` accumulates.
- Pooled layers require increasing row order and internally swept columns;
  do not issue pooled jobs out of order.
- Weight addresses must stay within 0–2528 for `weight_rom`.
- Debug outputs are observation-only; they are not part of the functional
  contract, and `s_rd_data`/`s_rd_c` are the only sum-array interface.

## 11. Instantiation Template

```verilog
conv_layer u_conv (
    .clk          (clk),
    .rst_n        (rst_n),
    .start        (job_valid),     // in
    .layer        (job_layer),     // in  [2:0]
    .row          (job_row),       // in  [5:0]
    .cfg_cin      (cfg_cin),       // in  [5:0]
    .cfg_cout     (cfg_cout),      // in  [5:0]
    .cfg_hw       (cfg_hw),        // in  [6:0]
    .cfg_groups   (cfg_groups),    // in  [2:0]
    .cfg_pool     (cfg_pool),      // in
    .src_addr     (src_addr),      // out [11:0]
    .src_bank     (src_bank),      // out [1:0]
    .src_nib      (src_nib),       // out
    .src_word     (src_word),      // in  [8:0]
    .src_bank_d   (src_bank_d),    // out [1:0]
    .dst_rd_en    (dst_rd_en),     // out
    .dst_rd_addr  (dst_rd_addr),   // out [11:0]
    .dst_rd_bank  (dst_rd_bank),   // out [1:0]
    .dst_rd_data  (dst_rd_data),   // in  [5:0]
    .dst_we       (dst_we),        // out
    .dst_addr     (dst_addr),      // out [11:0]
    .dst_bank     (dst_bank),      // out [1:0]
    .dst_data     (dst_data),      // out [5:0]
    .busy         (busy),          // out
    .done         (done),          // out
    .s_rd_c       (s_rd_c),        // in  [4:0]
    .s_rd_data    (s_rd_data),     // out [15:0]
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
