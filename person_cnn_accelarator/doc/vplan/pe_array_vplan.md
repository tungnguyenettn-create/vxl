# pe_array verification plan

## 1. Block structure

`rtl/pe_array.v` contains eight instances of `pe_lane` plus eight 24-bit signed
accumulators. It has no submodule hierarchy beyond the generated lane instances
(`lanes[0]`..`lanes[7]`). The exact scheme:

```
for i in 0..7:
    next       = pe_lane(codes[4*i +: 4], x, acc[i])
    if (!rst_n)  acc[i] <= 0
    else if (clear) acc[i] <= 0
    else if (en)    acc[i] <= next
    acc_flat[24*i +: 24] = acc[i]
```

There is no FSM. Storage is exactly eight signed 24-bit registers; `acc_flat`
is the registered accumulator state, always readable. Update priority is
`rst_n` > `clear` > `en`. Reset and clear are synchronous to the rising `clk`
edge (the RTL has no asynchronous reset path). There is no pipeline stage beyond
the accumulator, so `en` to `acc_flat` update is one clock.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | Clock |
| `rst_n` | 1 | input | Synchronous active-low reset; clears all accumulators |
| `clear` | 1 | input | Synchronously clears all accumulators; dominates `en` |
| `en` | 1 | input | Accumulate enable |
| `codes` | `[31:0]` | input | Eight 4-bit weight codes; lane `i` at `codes[4*i +: 4]` |
| `x` | `[5:0]` | input | Activation broadcast to all eight lanes |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `acc_flat` | `[191:0]` | output | Lane `i` accumulator at `acc_flat[24*i +: 24]` (signed slice) |

## 4. Testbench and helper functions

Existing coverage: there is no dedicated `pe_array` testbench. The array is
instantiated as `u_pes` inside `conv_layer` (`rtl/conv_layer.v:127`) and is
exercised indirectly by the full-network benches:

- `tb/sv/tb_top.sv` — `run_top(img, 5'h1F, 1)`, bit-exact accumulator taps
  through `sample_taps_mask` (`tb/sv/tb_runner.svh:73`), which reads
  `dbg_acc_d0..d7` (the `acc_flat` slices) and compares against
  `golden_output_mem/<img>_acc_L*.mem`.
- `tb/sv/tb_phase1.sv`, `tb/sv/tb_phase2.sv`, `tb/sv/tb_layer.sv`,
  `tb/sv/tb_regress.sv`, `tb/sv/tb_all_golden.sv` — same `run_top` runner with
  different layer masks.

Planned dedicated testbench: `tb/sv/tb_pe_array.sv` (to be added to
`tb/sv/Makefile` `TESTS` and as a `pe_array` target). Planned helpers:

- `ref_array(codes_v, x_v, acc_v[0:7])` — SV function applying the `pe_lane`
  reference eight times and truncating each sum to 24 bits.
- `task step(en_v, clear_v)` — drive one clock through `tick`-style clocking.
- `task expect_all(exp)` / `task expect_lane(i, exp)` — compare `$signed`
  slices of `acc_flat`.
- `task hold_check(cycles)` — with `en=0, clear=0`, confirm `acc_flat` is
  unchanged.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| PA-01 | implemented | Full-network `tb_top` over `img0000`; taps sampled per issue | `dbg_acc_d0..d7` match golden `acc_L*` | All eight lanes active (indirect) |
| PA-02 | implemented | `tb_layer`/`tb_phase1`/`tb_phase2` on multiple images | Tap coverage per layer, zero missing | Per-layer `cfg_cin`, group count (indirect) |
| PA-03 | planned | `rst_n=0` for 2 clocks, `codes=32'hFFFFFFFF`, `en=1` | `acc_flat == 192'd0` | Synchronous reset covers all lanes |
| PA-04 | planned | Load lane 0 with `+4032`, then `clear=1, en=1` one clock | All lanes `0` | `clear` dominates `en` |
| PA-05 | planned | `codes=32'h11111111`, `x=63`, `en=1` for 1 clock | Every lane `+4032` (`0x000FC0`) | Same code broadcast, lane isolation |
| PA-06 | planned | `codes=32'h9876_5432`, `x=63`, `en=1` for 1 clock | Lanes 0..7 = `2016,1008,504,252,126,63,0,-4032` | Distinct per-lane codes |
| PA-07 | planned | `codes=32'h11111111`, `x=63`, `en=1` for 4161 clocks | Every lane `24'shFFFFFFC0` (`-64`) | Positive 24-bit wrap (`4161*4032 = 16777152`) |
| PA-08 | planned | `codes=32'h99999999`, `x=63`, `en=1` for 4161 clocks | Every lane `24'sd64` | Negative 24-bit wrap |
| PA-09 | planned | Accumulate, then `en=0, clear=0` for 5 clocks | `acc_flat` held | Enable gating |
| PA-10 | planned | `x=0`, arbitrary `codes`, `en=1` | No change | Zero activation |
| PA-11 | planned | `codes=32'h00000000`, `en=1` for 10 clocks | No change | All zero codes |
| PA-12 | planned | `$isunknown(acc_flat)` after reset and after updates | Always false | X-free by construction |

## 6. Corner cases

- `clear` and `en` asserted together: `clear` must win, otherwise a caller that
  overlaps them silently corrupts the next row.
- Synchronous reset vs. the project-wide asynchronous-reset convention: the RTL
  resets on the clock edge, so the TB must not expect an immediate reset.
- 24-bit wrap in both directions: the array never saturates, and `conv_layer`
  relies on the `requant` clamp to recover range.
- Per-lane slice isolation: a wrong generate index would replicate or swap
  lanes; distinct codes per lane expose it.
- Zero-weight codes and `x = 0`: the accumulators must not drift.
- Fully driven inputs from reset: no undriven lane should latch `X`.

## 7. Waveform debug

Planned dedicated bench:

```sh
cd tb/sv && make vlwave-tb_pe_array ARGS="+WAVE=1"
```

Default dump path: `tb/sv/waves/tb_pe_array.vcd`; override with
`ARGS="+WAVE=1 +WAVEFILE=/tmp/pe_array.vcd"`. Until the target exists, debug the
array through the top bench:

```sh
cd tb/sv && make vlwave-tb_top ARGS="+WAVE=1 +IMG=img0000"
```

Default path `tb/sv/waves/tb_top.vcd`; inspect `tb_top.dut.u_conv.u_pes.acc`
and the `dbg_acc_d*` signals. Dump control is in `tb/sv/tb_wave.svh` (`+WAVE`,
`+WAVEFILE`).

## 8. Coverage status

Covered today: indirect, bit-exact accumulator coverage across five layers and
the regression image set through `conv_layer`/`person_cnn_top`. The array is
therefore shown to be numerically correct inside the network.

Missing: a standalone bench that isolates reset, `clear` vs. `en` priority,
per-lane code independence, and directed 24-bit wraps (PA-03..PA-12).

Exit criteria: dedicated bench passes all directed vectors, including both wrap
directions and clear/en priority, with lane-by-lane reference agreement and no
unknown bits.
