# gap_fc verification plan

## 1. Block structure

`gap_fc` is the final classifier: a sum over the 29 level-4 global-average-
pooled activations, two 29-tap fully-connected dot products, and a threshold
comparison. It has no submodules and a small internal FSM:

- Idle: `active=0`, `finished=0`.
- Running: entered by `start`; `c` counts 0..29.
- Finished: `active` drops and `finished` rises after the last accumulation.

Storage is one combinational lookup table `fcw [0:57]` (4-bit power-of-two
codes), initialized from `weight_mem/fc_w.mem`. Entries 0-28 are class 0 and
entries 29-57 are class 1. Registers: `active`, `finished`, `c [5:0]`, 32-bit
signed accumulators `a0`/`a1`, and registered product stages `p0_r`/`p1_r`.
The `prod` function decodes a 4-bit code: if `code[2:0] == 0` the product is
zero; otherwise `mag = s_data << (7 - code[2:0])`, and `code[3]` negates it.
`s_c = c` while `c < 29`, clamped to `5'd28` during the drain cycle.

Products are registered one cycle before accumulation, so `start` to `done`
takes 30 clocks: cycle 0 resets, cycles 1-29 register products, cycles 2-30
accumulate, and cycle 30 sets `finished`. `D = a1 - a0` and
`people = ($signed(D) > 32'sd2688)`; the comparison is strict, so `D == 2688`
gives `people = 0`. `done` and the accumulator outputs are level values that
remain valid until the next `start`. Reset is synchronous active-low as coded.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | Single clock; all state updates on the rising edge |
| `rst_n` | 1 | input | Synchronous active-low reset |
| `start` | 1 | input | One-cycle start strobe; re-initializes the classifier |
| `s_data` | `[15:0]` | input | Activation value for the index currently on `s_c` |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `s_c` | `[4:0]` | output | Activation read index, 0-28, clamped to 28 while draining |
| `acc_fc0` | signed `[31:0]` | output | Accumulated class-0 score |
| `acc_fc1` | signed `[31:0]` | output | Accumulated class-1 score |
| `D` | signed `[31:0]` | output | `acc_fc1 - acc_fc0` |
| `people` | 1 | output | `$signed(D) > 2688` |
| `done` | 1 | output | Classification finished; held until the next `start` |
| `running` | 1 | output | Classification in progress (`active`) |

## 4. Testbench and helper functions

No dedicated unit testbench exists. `gap_fc` is instantiated as `u_fc` in
`person_cnn_top`; it is exercised indirectly by every full-network bench:
`tb/sv/tb_top.sv`, `tb/sv/tb_phase1.sv`, `tb/sv/tb_phase2.sv`,
`tb/sv/tb_layer.sv`, `tb/sv/tb_all_golden.sv`, `tb/sv/tb_regress.sv`, and
`tb/sv/tb_proto_top.sv`. `tb/sv/tb_runner.svh:215-230` compares `people`,
`dbg_D`, `dbg_acc_fc0`, and `dbg_acc_fc1` against `img_fc[31]`, `img_fc[29]`,
and `img_fc[30]`. `tb/sv/tb_runner.svh:232-238` sweeps `dbg_s_c=0..28` and
compares the source S vector against `img_fc[0..28]`.

Useful existing helpers: `tb/sv/tb_runner.svh:128` `tick`,
`tb/sv/tb_common.svh:88` `mk_packet`, and
`tb/sv/tb_runner.svh:59` `load_layer_golden` for golden files.

Planned dedicated testbench: `tb/sv/tb_gap_fc.sv`. It should drive `start` for
one cycle, then return the S vector on `s_data` addressed by `s_c`, using
`golden_output_mem/img0000_fc.mem` words 0-28. Tasks: `start_once()`,
`serve_s()` (combinational response to `s_c`), and `check_result()`. To reach
the exact threshold boundary, the unit bench can initialize `fcw` through a
hierarchical reference (simulation only) or scan hand-built S vectors; a
top-level golden image with `D == 2688` does not exist in `tb/image_list.txt`.
Makefile pattern targets `vl-tb_gap_fc` and `run-tb_gap_fc` work directly; add
the bench to `TESTS` at `tb/sv/Makefile:14` only for `make compile`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| GF-01 | planned | Assert `rst_n=0`, then release without `start` | `done=0`, `running=0`, `acc_fc0=0`, `acc_fc1=0`, `people=0` | Reset values |
| GF-02 | planned | Assert `start` for one cycle | `running=1` next cycle; `s_c` walks 0,1,...,28 then clamps to 28 | Start and index sequence |
| GF-03 | planned | Measure `start` to `done` | `done` asserts exactly 30 clocks after `start`; `running` is low then | Pipeline latency |
| GF-04 | planned | Serve `img0000_fc.mem[0..28]` on `s_data` | `acc_fc0=-14976`, `acc_fc1=-11776`, `D=3200`, `people=1` | Golden classifier vector |
| GF-05 | planned | Serve a negative-D vector (for example `img0001`, golden D `-77760`) | `D=-77760`, `people=0`; signed comparison holds | Negative class difference |
| GF-06 | planned | Force `D=2688` exactly | `people=0` | Strict `>` threshold |
| GF-07 | planned | Force `D=2689` | `people=1` | First value above threshold |
| GF-08 | planned | Force `D=-1` and `D=0` | `people=0` for both | Zero and negative boundaries |
| GF-09 | planned | Exercise weight codes `4'h0`, `4'h1`, `4'h7`, `4'h8`, `4'h9`, `4'hF` | `e=0` yields 0 even with the sign bit; `e=7` shifts by 0; sign bit negates | Product decode corners |
| GF-10 | planned | Hold `done=1`, then issue a new `start` | `done` clears, accumulators restart from 0 | Back-to-back classifications |
| GF-11 | planned | Observe `s_c` at `c=29` | `s_c=5'd28` (clamped), no index 29 | Drain-cycle clamp |
| GF-12 | planned | Apply `start` while `running=1` | Restarts cleanly from `c=0` | Start dominates |

## 6. Corner cases

- Threshold equality: `people` uses strict `>`, so `D == 2688` is class 0. No
  image in `tb/image_list.txt` has `D` exactly 2688; the nearest values are
  `rnd0795` (`D=2656`, class 0) and `img0353` (`D=2880`, class 1), so the exact
  boundary needs a dedicated test.
- Signed arithmetic: `a0`, `a1`, `D`, and `T` are signed. An unsigned compare or
  a 31-bit truncation flips decisions for negative `D`.
- First-product discard: because products are registered, cycle 1's accumulator
  update is suppressed (`c != 0` guard). Removing the guard would add a spurious
  term and break every golden result.
- Product code zero: the sign bit is ignored when `code[2:0] == 0`; a signed
  zero must not become negative or nonzero.
- Shift range: `e = code[2:0]` in 1..7 maps to shifts 6..0; there is no shift
  above 6, so `s_data` is never shifted out of the 32-bit product for valid
  16-bit inputs.
- `s_c` clamp: during the drain cycle `c=29` but the source must still drive
  index 28; a consumer that decodes 29 as a hole would return X.
- `start` dominates the running state; asserting it mid-classification restarts
  without waiting for `done`.
- `done` is level, not a pulse; the top's `job_sched` relies on `fc_done` and
  then drops `run`, so a stuck-high `done` must not cause a second FC run.

## 7. Waveform debug

Dedicated unit bench (planned):

```sh
cd tb/sv && make vlwave-tb_gap_fc
# or, with iverilog:
cd tb/sv && make run-tb_gap_fc ARGS="+WAVE +WAVEFILE=tb/sv/waves/tb_gap_fc.vcd"
```

Indirect, as `u_fc` inside the top:

```sh
cd tb/sv && make vlwave-tb_top ARGS="+IMG=img0000"
# default VCD: tb/sv/waves/tb_top.vcd
```

`tb/sv/tb_wave.svh:16` defines `TB_WAVE`: `+WAVE` enables dumping and
`+WAVEFILE=<path>` overrides the default `tb/sv/waves/<tb>.vcd`. Use the unit
bench for the 30-cycle classifier window; the full-design VCD is large.

## 8. Coverage status

Covered today (indirectly): every image run checks `D`, `acc_fc0`, `acc_fc1`,
and `people` against `golden_output_mem/<img>_fc.mem`, and the source S vector
is checked at all 29 indices. Positive and negative `D` values are covered by
the image sweep.

Missing: a direct unit test for reset, exact latency, back-to-back starts,
product-code decode corners, drain clamp, and the exact `D=2688`/`2689`
threshold boundary. No assertion exists on `done` being a stable level.

Exit criteria: `tb_gap_fc` passes GF-01..GF-12 including both threshold
boundaries; `tb_top` still reports `D=3200`, `people=1` for `img0000`; the image
sweep still matches.
