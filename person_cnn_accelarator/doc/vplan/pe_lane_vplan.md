# pe_lane verification plan

## 1. Block structure

`rtl/pe_lane.v` is a single, purely combinational power-of-two MAC lane. It has
no submodules, no clock, no reset and no storage. The datapath is:

```
e     = code[2:0]
s     = code[3]
sh    = (e == 0) ? 0 : (7 - e)          // 0..6
mag   = {6'b0, x} << sh                 // 12 bit, <= 4032
prod  = (e == 0) ? 0 : s ? -mag : +mag  // 13-bit signed
acc_out = acc_in + sign_extend(prod)    // truncated to 24 bits
```

Arithmetic is combinational, so `acc_out` reflects `code`, `x`, and `acc_in` in
the same simulation cycle. Eight instances form `pe_array`. Accumulation wraps
modulo 2^24 (no saturation, no overflow flag). `e == 0` is the only zero-weight
encoding; `code = 4'h8` (`s = 1`, `e = 0`) is still an exact zero.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `code` | `[3:0]` | input | Weight code `{s, e2, e1, e0}`; `s` sign, `e` exponent |
| `x` | `[5:0]` | input | Unsigned activation value |
| `acc_in` | signed `[23:0]` | input | Current accumulator value |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `acc_out` | signed `[23:0]` | output | `acc_in` plus signed product, wrapped to 24 bits |

## 4. Testbench and helper functions

Existing testbench: `tb/sv/tb_pe_lane.sv` (SystemVerilog port of
`tb/tb_pe_lane.cpp`).

- `ref_lane(c, xv, a)` at `tb/sv/tb_pe_lane.sv:23` — reference model: decodes
  `e`/`s`, computes `mag = {6'b0,xv} << (7-e)`, applies sign, adds to `a`, and
  relies on 24-bit truncation for wrap.
- `next_rnd` at `tb/sv/tb_pe_lane.sv:45` — LCG (`rnd*1103515245 + 12345`) that
  produces the randomized `code`, `x`, `acc_in` stream.
- Main loop at `tb/sv/tb_pe_lane.sv:54` — 100000 vectors; first 50000 use
  `x = rnd[3:0]`, the rest `x = rnd[5:0]`; compares `acc_out[23:0]` to
  `ref_lane` and prints `[FINISH] PASS`/`[FINISH] FAIL`.
- C++ source: `tb/tb_pe_lane.cpp:8` (`ref_lane`), `:24` (100000-vector loop).

Planned helpers for directed corners (to add to `tb_pe_lane.sv` or a new
`tb/sv/tb_pe_lane_dir.sv`):

- `task directed(code_v, x_v, acc_v, exp_v)` — apply one vector, compare, and
  report `PE DIR MISMATCH`.
- `task wrap_pair(code_v, x_v)` — accumulate the same positive product twice
  from `acc_in = 0` and check the second result equals `(2*prod) mod 2^24`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| PE-01 | implemented | 100000 randomized vectors (`tb/sv/tb_pe_lane.sv:54`) | `acc_out == ref_lane` for all | Random decode/sign/wrap coverage |
| PE-02 | implemented | Random vectors include `x[5:4] != 0` for indices 50000..99999 | Match reference | 6-bit activation reach |
| PE-03 | planned | `code=4'h0`, `x=6'd63`, `acc_in=24'sd5` | `acc_out=5` | Zero weight, `e==0` |
| PE-04 | planned | `code=4'h8`, `x=6'd63`, `acc_in=24'sd5` | `acc_out=5` | Negative zero encoding |
| PE-05 | planned | `code=4'h1`, `x=6'd63`, `acc_in=0` | `4032` (`0x000FC0`) | Max positive product, `e=1`, `sh=6` |
| PE-06 | planned | `code=4'h9`, `x=6'd63`, `acc_in=0` | `-4032` (`0xFFF040`) | Max negative product |
| PE-07 | planned | `code=4'h7`, `x=6'd63`, `acc_in=0` | `63` | `e=7`, `sh=0` |
| PE-08 | planned | `code=4'h1`, `x=6'd63`, `acc_in=24'sh7FFFFF` | `0x800FBF` (`-8384577`) | Positive 24-bit wrap |
| PE-09 | planned | `code=4'h9`, `x=6'd63`, `acc_in=24'sh800000` | `0x7FF040` (`+8384576`) | Negative 24-bit wrap |
| PE-10 | planned | `code=4'h1`, `x=6'd0`, `acc_in=24'sh7FFFFF` | `0x7FFFFF` | `x=0` adds zero |
| PE-11 | planned | `code=4'h2..4'h6`, `x=6'd63`, `acc_in=0` | `2016,1008,504,252,126` | Each `sh=5..1` |
| PE-12 | planned | `code=4'hF`, `x=6'd63`, `acc_in=0` | `-126` | Sign with `sh=1` |
| PE-13 | planned | Any vector, sample `acc_out` with `$isunknown` | No `X`/`Z` bits | X-free by construction |

## 6. Corner cases

- `e == 0` (zero weight) and `s == 1`, `e == 0` (negative-zero code): both must
  produce exactly zero; a decode that treats `s` independently would fail.
- `sh = 0` (`e = 7`) and `sh = 6` (`e = 1`): the two shift extremes.
- `x = 63` at `sh = 6`: largest magnitude `4032`, exercising the 12-bit `mag`.
- Positive wrap at `24'sh7FFFFF` and negative wrap at `24'sh800000`: the
  accumulator must wrap, never saturate.
- `code[3] = 1` with nonzero `e`: sign-extension of `prod` into 24 bits.
- Fully driven combinational inputs: no floating internal node, so no `X`.

## 7. Waveform debug

```sh
cd tb/sv && make vlwave-tb_pe_lane ARGS="+WAVE=1"
```

Default dump path: `tb/sv/waves/tb_pe_lane.vcd`. Override with:

```sh
cd tb/sv && make vlwave-tb_pe_lane ARGS="+WAVE=1 +WAVEFILE=/tmp/pe_lane.vcd"
```

The iverilog flow also supports dumping:
`cd tb/sv && make run-tb_pe_lane ARGS="+WAVE=1 +WAVEFILE=/tmp/pe_lane.vcd"`.
Dump control comes from `tb/sv/tb_wave.svh` (`+WAVE`, `+WAVEFILE`). For directed
tests, use the planned `tb/sv/tb_pe_lane_dir.sv` with default
`tb/sv/waves/tb_pe_lane_dir.vcd`.

## 8. Coverage status

Covered today: 100000 randomized vectors through the real DUT, including both
4-bit and 6-bit `x`, random signs, all exponents, and statistically many 24-bit
wraps; the arithmetic is fully combinational so every vector is checked in the
same timestep.

Missing: directed boundary vectors (PE-03..PE-13) and an explicit X-check. The
random sweep may not hit `e = 1, x = 63` at exact wrap boundaries.

Exit criteria: random sweep plus all directed vectors pass with zero mismatches,
and no `X`/`Z` appears on `acc_out`; then `pe_lane` is considered functionally
closed and its arithmetic reference can be reused by the `pe_array` TB.
