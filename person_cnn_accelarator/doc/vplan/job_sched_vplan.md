# job_sched verification plan

## 1. Block structure

`job_sched` is the fused row scheduler. It has no submodules. It is a
single-clock FSM with these states (`reg [3:0] state`):

`S_IDLE=0`, `S_P1CK=1`, `S_ISSUE=2`, `S_WAIT=3`, `S_AFTER=4`, `S_P2CK=5`,
`S_FCST=6`, `S_FCW=7`, `S_DONE=8`.

Per-job kind codes (`reg [3:0] kind`) are `K_L0A=0`, `K_L0B=1`, `K_L1A=2`,
`K_L1B=3`, `K_L2=4`, `K_L3A=5`, `K_L3B=6`, `K_L4M=7`, `K_L4L=8`. Counters are
`q [4:0]` (phase-1 L1 pooled row), `next_l0 [5:0]` (next L0 pooled row), `pq
[3:0]` (phase-2 L3 pooled row), `next_l2 [4:0]` (next L2 row), and the flag
`last_l4`. Thresholds are `tgt0 = min(2*q+2, 31)` and `tgt2 = min(2*pq+2, 15)`.

Phase 1 (`q=0..15`): while `next_l0 <= tgt0`, issue L0 job pairs with
`job_row = {next_l0[4:0], 1'b0}` then `job_row+1`, incrementing `next_l0` after
the even row; otherwise issue L1 rows `2q` and `2q+1`. Phase 2 (`pq=0..7`):
while `next_l2 <= tgt2`, issue one L2 row per job and increment `next_l2`;
otherwise issue L3 rows `2*pq` and `2*pq+1`, then the L4 row `pq-1` for
`pq != 0`. At `pq == 8`, issue L4 row 7 once (`last_l4`), then `S_FCST`. In
total the scheduler issues 32 L0 jobs, 32 L1 jobs, 16 L2 jobs, 16 L3 jobs, and
8 L4 jobs (104 convolution jobs), followed by one `fc_start` pulse.

Reset is synchronous active-low as coded (`always @(posedge clk)` with
`if (!rst_n)`). While `run=0` the FSM is forced to `S_IDLE` and `all_done` is
cleared. `job_valid` and `fc_start` are state decodes, so each is a one-cycle
pulse with no back-to-back jobs (at least `S_AFTER` intervenes).

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | Single clock; all state updates on the rising edge |
| `rst_n` | 1 | input | Synchronous active-low reset |
| `run` | 1 | input | Scheduler enable; low forces `S_IDLE` and clears `all_done` |
| `job_done` | 1 | input | Current convolution job finished; exits `S_WAIT` |
| `fc_done` | 1 | input | FC classification finished; exits `S_FCW` |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `job_valid` | 1 | output | One-cycle job-issue strobe (`state == S_ISSUE`) |
| `job_layer` | `[2:0]` | output reg | Layer of the issued job (0-4) |
| `job_row` | `[5:0]` | output reg | Output row of the issued job |
| `fc_start` | 1 | output | One-cycle FC start strobe (`state == S_FCST`) |
| `all_done` | 1 | output reg | Whole inference complete; held until `run` drops |

## 4. Testbench and helper functions

No dedicated unit testbench exists. `job_sched` is instantiated as `u_sched` in
`person_cnn_top`; it is exercised indirectly by every full-network bench:
`tb/sv/tb_top.sv`, `tb/sv/tb_phase1.sv`, `tb/sv/tb_phase2.sv`,
`tb/sv/tb_layer.sv`, `tb/sv/tb_all_golden.sv`, `tb/sv/tb_regress.sv`, and
`tb/sv/tb_proto_top.sv`. An ordering bug shows up as a tap mismatch or a
never-ending `busy`.

Existing helpers usable by a unit bench:

- `tb/sv/tb_runner.svh:128` `tick` provides the clock step.
- `tb/sv/tb_runner.svh:39` `report_mismatch` prints a uniform mismatch line.

Planned dedicated testbench: `tb/sv/tb_job_sched.sv`. It should instantiate
`job_sched` directly, drive `run`, pulse `job_done`/`fc_done` in response to
`job_valid`, and record every `(job_valid, job_layer, job_row)` tuple in an
ordered queue. Local tasks: `issue_and_ack()` (wait `job_valid`, sample the
tuple, wait one cycle, pulse `job_done`); `run_to_all_done()`; `check_order()`.
The Makefile pattern targets `vl-tb_job_sched` and `run-tb_job_sched` work
directly; add the bench to `TESTS` at `tb/sv/Makefile:14` only for
`make compile`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| JS-01 | planned | Assert `rst_n=0` for several clocks, then release | `state=S_IDLE`, `job_layer=0`, `job_row=0`, `all_done=0`, `job_valid=0`, `fc_start=0` | Reset values |
| JS-02 | planned | Hold `run=0` for 100 clocks | FSM stays `S_IDLE`, `all_done=0`, no `job_valid`/`fc_start` | Disabled scheduler |
| JS-03 | planned | `run=1`, ack every job; record the first 8 issues | L0 rows 0,1,2,3,4,5 then L1 rows 0,1 | Phase-1 ordering (derived from `tgt0=2` at `q=0`) |
| JS-04 | planned | Continuous `run=1` with immediate acks | `job_valid` is high for exactly one clock and never in consecutive cycles | One-cycle strobe, no back-to-back issue |
| JS-05 | planned | Hold `job_done=0` for 50 clocks after a `job_valid` | FSM stays in `S_WAIT`; no new job is issued | Stalled consumer |
| JS-06 | planned | Run the full schedule, counting issues by layer | 32 L0 + 32 L1 + 16 L2 + 16 L3 + 8 L4 = 104 jobs | Full job count |
| JS-07 | planned | After the final L4 row, observe `fc_start`, then pulse `fc_done` | Exactly one `fc_start` pulse; `all_done=1` after `fc_done` | FC handshake |
| JS-08 | planned | Drop `run=0` while `all_done=1` | FSM returns to `S_IDLE`; `all_done` clears | Run deassertion |
| JS-09 | planned | Drop `run=0` mid-phase-1, then raise `run` again | First job after restart is L0 row 0; counters restart | Mid-inference abort/restart |
| JS-10 | planned | Inspect `job_row` at `pq=8` | L4 row 7 is issued exactly once (`last_l4` prevents a repeat) | End-of-phase-2 edge |
| JS-11 | planned | Sample `job_layer`/`job_row` only when `job_valid=1` | Values are stable on the `job_valid` cycle; L0 rows come in even/odd pairs | Output stability |
| JS-12 | planned | Acknowledge with a delayed `job_done` (5-20 cycles) | Schedule order is unchanged; only latency grows | Variable consumer latency |

## 6. Corner cases

- `run` is a level, not a pulse: deasserting it mid-inference abandons the
  partial schedule and resets counters on the next `run`. `conv_layer` may still
  be busy; the top must not re-enable until it is safe.
- `job_done` must arrive only in `S_WAIT`. A spurious `job_done` in another
  state is ignored, but a missing one hangs the schedule forever.
- `all_done` is a level, not a pulse; the top uses it to enter `T_DEC`.
- Phase-1 L0 pairing: the even row comes from `{next_l0,0}` and the odd row is
  `job_row+1`; `next_l0` advances only after the even job, so a lost/duplicated
  job corrupts the pair.
- The last L4 row is special: it is issued from `S_P2CK` when `pq==8`, not from
  `S_AFTER`, so an off-by-one in `last_l4` either skips L4 row 7 or issues it
  twice.
- L4 row `pq-1` is issued after the L3 pair for `pq>0`; at `pq=0` no L4 job is
  issued.
- `all_done` must not assert before `fc_done`; an early assert truncates the
  classifier.
- Unused `kind` encodings (9-15) fall to `default: state <= S_P2CK`; a test can
  force them only by injection, but the safe behavior is documented here.

## 7. Waveform debug

Dedicated unit bench (planned):

```sh
cd tb/sv && make vlwave-tb_job_sched
# or, with iverilog:
cd tb/sv && make run-tb_job_sched ARGS="+WAVE +WAVEFILE=tb/sv/waves/tb_job_sched.vcd"
```

Indirect, as `u_sched` inside the top:

```sh
cd tb/sv && make vlwave-tb_top ARGS="+IMG=img0000"
# default VCD: tb/sv/waves/tb_top.vcd
```

`tb/sv/tb_wave.svh:16` defines `TB_WAVE`: `+WAVE` enables dumping and
`+WAVEFILE=<path>` overrides the default `tb/sv/waves/<tb>.vcd`. The unit bench
produces a small VCD; the top VCD is large, so use `img0000`.

## 8. Coverage status

Covered today (indirectly): the full schedule must complete for any image to
produce a result, so `tb_top` and the sweep benches implicitly check ordering,
job count, FC start, and `all_done`.

Missing: a direct ordered-trace check, the exact 104-job count, one-cycle
`job_valid`/`fc_start` properties, `run` deassert/restart, `job_done` stall,
variable-latency acks, and the `last_l4` edge.

Exit criteria: `tb_job_sched` passes JS-01..JS-12 with the exact phase-1 prefix
and total counts; full-network tap benches still pass.
