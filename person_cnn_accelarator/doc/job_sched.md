# job_sched

## 1. Module Overview

Fused row scheduler for the three-phase inference pipeline. It issues one job
per convolution output row, interleaving the layer rows so each layer's input
ring is produced before the row that consumes it: phase 1 produces L0 pooled
rows and L1 rows, phase 2 produces L2 and L3 rows and the L4 rows they enable,
then it starts the fully-connected classifier. It is driven by `run` and reports
completion throPugh `all_done`.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `rst_n` | input | 1 | — | Synchronous active-low reset |
| `run` | input | 1 | — | Scheduler is enabled (top: RUN state) |
| `job_done` | input | 1 | — | Current convolution job finished |
| `fc_done` | input | 1 | — | FC classification finished |
| `job_valid` | output | 1 | — | One-cycle job-issue strobe |
| `job_layer` | output reg | `[2:0]` | 0 | Layer of the issued job |
| `job_row` | output reg | `[5:0]` | 0 | Output row of the issued job |
| `fc_start` | output | 1 | — | One-cycle FC start strobe |
| `all_done` | output reg | 1 | 0 | Whole inference complete |

## 4. Interface Protocol

- `run` gates the scheduler: while `run = 0` the FSM is forced to IDLE and
  `all_done` is cleared. Assert `run` for the whole inference.
- `job_valid = 1` for exactly one cycle per job, together with stable
  `job_layer`/`job_row`. The consumer (`conv_layer`) must sample it.
- `job_done` must pulse (or be high) for the cycle the current convolution row
  completes; the scheduler leaves WAIT on it.
- `fc_start` is a one-cycle strobe to `gap_fc`.
- `fc_done` ends the FC wait.
- `all_done` is a level that stays high until `run` drops or a new run leaves
  IDLE; the top uses it to enter the decision state.

## 5. Reset Behavior

Synchronous, active-low (`rst_n` sampled on the rising `clk` edge). `state = S_IDLE`, `kind = 0`, `q = 0`, `next_l0 = 0`,
`pq = 0`, `next_l2 = 0`, `last_l4 = 0`, `all_done = 0`, `job_layer = 0`,
`job_row = 0`. `job_valid` and `fc_start` are state decodes and are 0 in IDLE.

## 6. Timing Characteristics

- Job issue: `job_valid` one cycle in `S_ISSUE`, one cycle after the decision
  state; `job_done` is awaited in `S_WAIT`.
- Between two jobs there is at least one `S_AFTER` cycle (and possibly a check
  cycle), so `job_valid` is never back-to-back.
- The full inference issues 32 L0 + 32 L1 rows, 16 L2 + 16 L3 rows, and 8 L4
  rows, then one FC start; total run time is dominated by the per-row
  `conv_layer` processing.
- Single clock domain.

## 7. Functional Description

**Phase 1** (`q = 0..15`): maintain `next_l0`, the next L0 pooled row that must
exist. While `next_l0 <= min(2q+2, 31)`, issue L0 jobs in even/odd pairs
(`job_row = 2*next_l0`, then `+1`), incrementing `next_l0` after each even row.
When the L0 ring is far enough ahead, issue the two L1 convolution rows
`2q` and `2q+1`; L1 pooling writes T1. Then increment `q`.

Note that `job_row` for L0 is `{next_l0[4:0], 1'b0}` and the second half of the
pair is `+1`, so an L0 job set covers rows `2*next_l0` and `2*next_l0+1` — one
pooled input row's worth of convolution rows.

**Phase 2** (`pq = 0..7`): maintain `next_l2 = next L2 row`, bounded by
`min(2*pq+2, 15)`. Produce L2 row jobs one at a time while behind, otherwise
issue L3 rows `2*pq` and `2*pq+1`. After the L3 pair, issue the L4 row
`pq-1` that is now ready (for `pq > 0`), then increment `pq`. At `pq == 8`, issue
the final L4 row 7 once, then start FC.

**Finish.** `S_FCST` pulses `fc_start`; `S_FCW` waits for `fc_done`; `S_DONE`
holds `all_done = 1`.

## 8. Algorithm / FSM

```mermaid
stateDiagram-v2
    [*] --> S_IDLE
    S_IDLE --> S_P1CK: run
    S_P1CK --> S_ISSUE: next_l0 <= tgt0 / L0A, or L1A
    S_ISSUE --> S_WAIT
    S_WAIT --> S_AFTER: job_done
    S_AFTER --> S_ISSUE: second row of pair
    S_AFTER --> S_P1CK: pair done (q+1)
    S_AFTER --> S_P2CK: L2/K_L4M row done
    S_P1CK --> S_P2CK: q == 16
    S_P2CK --> S_ISSUE: L2 or L3 row
    S_P2CK --> S_ISSUE: pq == 8 & !last_l4 (L4 row 7, K_L4L)
    S_P2CK --> S_FCST: pq == 8 & last_l4
    S_FCST --> S_FCW
    S_FCW --> S_DONE: fc_done
    S_DONE --> S_DONE: all_done held
    S_DONE --> S_IDLE: !run
```

Job kinds: `K_L0A`/`K_L0B` (L0 row pair), `K_L1A`/`K_L1B` (L1 row pair),
`K_L2` (single L2 row), `K_L3A`/`K_L3B` (L3 row pair), `K_L4M` (L4 row enabled
by an L3 pair), `K_L4L` (final L4 row 7).

## 9. Register Map

None.

## 10. Usage Constraints

- `run` must be high only while the memory ring state is valid and the top is
  in its RUN state; dropping `run` resets the scheduler to IDLE and clears
  `all_done`.
- `job_done` must be seen by the scheduler; a one-cycle pulse is sufficient but
  it must not be missed while in `S_WAIT`.
- `job_layer`/`job_row` are stable while `job_valid = 1` and change while
  `job_valid = 0`; sample them with the strobe.
- `fc_done` must be level or a pulse after `fc_start`; a missed pulse leaves
  the scheduler in `S_FCW`.
- Do not start a new run (drop and re-assert `run`) while a job is outstanding;
  the scheduler returns to IDLE without draining.
- Phase schedule assumes the layer constants in `layer_cfg` (L0 64→32, L1
  32→16, L2 16, L3 16→8, L4 8).

## 11. Instantiation Template

```verilog
job_sched u_sched (
    .clk       (clk),
    .rst_n     (rst_n),
    .run       (run),       // in
    .job_done  (job_done),  // in
    .fc_done   (fc_done),   // in
    .job_valid (job_valid), // out
    .job_layer (job_layer), // out [2:0]
    .job_row   (job_row),   // out [5:0]
    .fc_start  (fc_start),  // out
    .all_done  (all_done)   // out
);
```
