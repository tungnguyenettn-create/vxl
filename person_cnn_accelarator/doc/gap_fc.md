# gap_fc

## 1. Module Overview

Final classifier: sums the 29 level-4 global-average-pooled activations, applies
two 4-bit-coded fully-connected weight rows, and compares the class difference
against a threshold to produce the `people` decision. Products are registered
before the 32-bit accumulation so the 29-tap dot products close timing at
50 MHz.

## 2. Parameters

None (internal constants: `N = 29`, threshold `T = 2688`).

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `rst_n` | input | 1 | — | Synchronous active-low reset |
| `start` | input | 1 | — | Start a classification |
| `s_c` | output | `[4:0]` | — | Read index for the activation source (`S[c]`) |
| `s_data` | input | `[15:0]` | — | Activation for `s_c` |
| `acc_fc0` | output | signed `[31:0]` | 0 | Accumulated class-0 score |
| `acc_fc1` | output | signed `[31:0]` | 0 | Accumulated class-1 score |
| `D` | output | signed `[31:0]` | — | `acc_fc1 - acc_fc0` |
| `people` | output | 1 | — | `D > 2688` |
| `done` | output | 1 | 0 | Classification finished (level) |
| `running` | output | 1 | 0 | Classification in progress |

## 4. Interface Protocol

- `start` is sampled every clock and dominates: while `start = 1` the block
  re-initializes and stays in the active state. Assert `start` for one cycle.
- During `running`, `s_c` presents the index of the activation the module reads
  on the next clock; the source must return that value on `s_data` in the same
  cycle it is presented (combinational read, as the `S` array in `conv_layer`).
- `done` is a level output: it stays high until the next `start`.
- `acc_fc0`, `acc_fc1`, `D`, `people` are valid when `done = 1` and remain valid
  until the next `start`.

`start` is a simple always-accepted one-cycle strobe; no cycle table needed.

## 5. Reset Behavior

Synchronous, active-low (`rst_n` sampled on the rising `clk` edge). `active`, `finished`, `c`, `a0`, `a1`, `p0_r`,
`p1_r` reset to 0. `done` and `running` are 0 after reset.

## 6. Timing Characteristics

- Start to `done`: 30 clocks after a one-cycle `start` (29 products plus the
  drain of the last registered product).
- Two-stage datapath: product register, then 32-bit accumulation.
- One classification per `start`; new `start` may be issued immediately after
  `done`.
- Single clock domain.

## 7. Functional Description

The FC weights are two 29-entry rows of 4-bit power-of-two codes stored in
`weight_mem/fc_w.mem` (58 entries). For code `{s, e2, e1, e0}`:

```
e == 0 -> product = 0
else   -> product = ±(s_data << (7 - e))
```

Each cycle `c` increments 0..29. The module presents `s_c = c` (clamped to 28
while draining) and accumulates the *previous* cycle's registered products into
`a0`/`a1` (first 29 entries are class 0, entries 29..57 class 1). After the last
product is accumulated, `running` drops and `done` rises.

`D = acc_fc1 - acc_fc0`; `people = (D > 2688)` evaluated as signed comparison.

## 8. Algorithm / FSM

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Running: start
    Running --> Running: c < 29 - accumulate + register next product
    Running --> Finished: c == 29 - last accumulate, done
    Finished --> Idle: (done held; next start restarts)
```

Accumulation order: `start` (cycle 0) resets `c`/accums; cycles 1–29 register
the 29 products one at a time; cycles 2–30 accumulate; cycle 30 sets `finished`.

## 9. Register Map

None.

## 10. Usage Constraints

- `start` must be a single-cycle pulse; holding it high freezes the block in
  its initialized state (it has priority over the active path).
- The activation source must be combinational (or zero-latency) on `s_c`; a
  registered source would shift the accumulation by one.
- `s_c` is clamped to 28 after `c` reaches 29, so a registered source that
  responds late reads entry 28.
- `D` is a 32-bit signed difference; `people` is a strictly-greater comparison
  against +2688.
- Weights load from `weight_mem/fc_w.mem` at elaboration (relative path).
- `done` is level, not a pulse: sample it once and do not expect it to clear
  until the next `start`.

## 11. Instantiation Template

```verilog
gap_fc u_fc (
    .clk      (clk),
    .rst_n    (rst_n),
    .start    (fc_start),  // in
    .s_c      (fc_s_c),    // out [4:0]
    .s_data   (s_data),    // in  [15:0]
    .acc_fc0  (fc_a0),     // out signed [31:0]
    .acc_fc1  (fc_a1),     // out signed [31:0]
    .D        (fc_D),      // out signed [31:0]
    .people   (fc_people), // out
    .done     (fc_done),   // out
    .running  (fc_running) // out
);
```
