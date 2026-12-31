# requant verification plan

## 1. Block structure

`rtl/requant.v` is a purely combinational requantization datapath. It has no
submodules, no clock, no reset and no storage. The 24-bit accumulator is split
into an unsigned low half and a signed high half, multiplied by the folded
BatchNorm multiplier, biased, then shifted and clamped:

```
acc_lo = acc[11:0]                       // unsigned
acc_hi = acc[23:12]                      // signed
p_lo   = unsigned(acc_lo) * m            // 29-bit
p_hi   = acc_hi * m                       // 28-bit
total  = (sign_extend(p_hi) << 12) + (p_lo + bq)   // 41-bit signed
mask   = (1 << (sh + 6)) - 1
neg    = total[40]
ovf    = |(total & ~mask)
coarse = (total >>> (8*sh[4:3])) & 13'h1FFF
q_raw  = (coarse >> sh[2:0]) & 6'h3F
q      = neg ? 0 : ovf ? 63 : q_raw
```

The shift is segmented into `sh[4:3]` (0, 8, 16, 24) followed by `sh[2:0]`.
Design values of `sh` are 19–23 (`conv_layer`); `sh + 6` must stay below 41.
`conv_layer` implements the same arithmetic inline; this module is tested through
`requant_pool_top`.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `acc` | signed `[23:0]` | input | Accumulator from the MAC lanes |
| `m` | signed `[15:0]` | input | Folded BatchNorm multiplier |
| `bq` | signed `[29:0]` | input | Folded BatchNorm bias |
| `sh` | `[4:0]` | input | Right-shift amount (design range 19–23) |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `q` | `[5:0]` | output | Quantized result, 0–63 after sign/overflow clamp |

## 4. Testbench and helper functions

Existing testbench: `tb/sv/tb_requant_pool.sv`, which drives `requant` through
`requant_pool_top` (C++ source `tb/tb_requant_pool.cpp`).

- `ref_requant(a, mv, bv, shv)` at `tb/sv/tb_requant_pool.sv:34` — 64-bit
  reference: `total = a*mv + bv`, wrap to 41 bits, re-sign, then
  `neg -> 0`, overflow (`total & ~((1<<(sh+6))-1)`) `-> 63`, else
  `total[sh +: 6]`.
- `load_layer(L)` at `tb/sv/tb_requant_pool.sv:58` — loads
  `golden_output_mem/img0000_acc_L<L>.mem`, the expected output, and
  `weight_mem/bn_M_L<L>.mem` / `bn_B_L<L>.mem`.
- Main loop at `tb/sv/tb_requant_pool.sv:75` — for each layer sets
  `sh = 19, 21, 22, 22, 23` (`:77-81`) and checks every accumulator pixel
  against `ref_requant`, then feeds `q` into the pooling/flatten check.
- C++ source: `tb/tb_requant_pool.cpp:10` (`ref_requant`), `:45` (pixel loop).

Planned helpers for directed corners (add to `tb_requant_pool.sv` or a new
`tb/sv/tb_requant_dir.sv`):

- `task req1(acc_v, m_v, bq_v, sh_v, exp_v)` — one directed vector, compare,
  report `REQ DIR MISMATCH ...`.
- `task sweep_sh(acc_v, m_v, bq_v)` — loop `sh = 0..23` to prove the segmented
  shifter matches a single `>>> sh` reference.
- `check_unknown` — assert `!$isunknown(q)` after every directed vector.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| REQ-01 | implemented | All pixels of layers 0–4 of `img0000` (`tb/sv/tb_requant_pool.sv:83`) | `q == ref_requant` for every pixel | Real-valued golden sweep |
| REQ-02 | implemented | Same loop with `sh = 19, 21, 22, 22, 23` | Match reference | Segment boundary `sh[4:3]=2`, `sh[2:0]=3..7` |
| REQ-03 | planned | `acc=0, m=0, bq=0, sh=0` | `q=0` | All-zero operands |
| REQ-04 | planned | `acc=1, m=1, bq=62, sh=0` | `q=63` | In-range maximum, no overflow |
| REQ-05 | planned | `acc=1, m=1, bq=63, sh=0` | `q=63` | Exactly 63, boundary |
| REQ-06 | planned | `acc=1, m=1, bq=64, sh=0` | `q=63` | Positive overflow clamp |
| REQ-07 | planned | `acc=0, m=0, bq=-1, sh=0` | `q=0` | Negative total -> 0 |
| REQ-08 | planned | `acc=-1, m=1, bq=1, sh=0` | `q=0` | Sum exactly zero, sign bit clear |
| REQ-09 | planned | `acc=-1, m=1, bq=0, sh=0` | `q=0` | Sign bit (total[40]) set -> 0 |
| REQ-10 | planned | `acc=24'sh7FFFFF, m=16'sh7FFF, bq=0, sh=23` | `q=63` | Max signed acc × max +m, overflow |
| REQ-11 | planned | `acc=24'sh800000, m=16'sh7FFF, bq=0, sh=23` | `q=0` | Min signed acc, negative total |
| REQ-12 | planned | `acc=24'sh7FFFFF, m=16'sh8000, bq=0, sh=23` | `q=0` | Max acc × min -m, negative total |
| REQ-13 | planned | `acc=24'sh000FFF, m=1, bq=0, sh=12` | `q=0` | 12-bit split boundary, `4095 -> 0` |
| REQ-14 | planned | `acc=24'sh001000, m=1, bq=0, sh=12` | `q=1` | 12-bit split boundary, `4096 -> 1` |
| REQ-15 | planned | `acc=0, m=0, bq=30'sh1FFFFFFF, sh=0` | `q=63` | Max positive 30-bit bias, overflow |
| REQ-16 | planned | `acc=0, m=0, bq=30'sh20000000, sh=23` | `q=0` | Min negative bias, sign clamp |
| REQ-17 | planned | `acc=0, m=0, bq=528482304 (63<<23), sh=23` | `q=63` | Maximum in-range at max shift |
| REQ-18 | planned | `acc=1, m=1, bq=0, sh=0` vs `sh=23` | `q=1` vs `q=0` | `sh=0` and max legal `sh` |
| REQ-19 | planned | `sweep_sh` over `sh=0..23`, in-range operands | Matches `>>> sh` reference | Variable shifter segmentation |
| REQ-20 | planned | `$isunknown(q)` on every directed vector | False | X-free by construction |

## 6. Corner cases

- Negative totals must clamp to 0 before any shift; a signed shift that is
  applied first could produce a nonzero result for `-1 >>> 23`.
- Overflow is defined as any bit at or above `sh + 6`; this makes `total == 63`
  legal at `sh = 0` while `total == 64` clamps.
- The accumulator split at bit 11/12 must reproduce a full signed product;
  REQ-13/REQ-14 cross the split exactly.
- `m` and `bq` are signed: min `m = -32768` and min `bq = -536870912` invert the
  sign of the expected result.
- Maximum shift `sh = 23` exercises `sh[4:3] = 2` and `sh[2:0] = 7`; design
  constants never exceed 23, so larger values are out of contract.
- All inputs are combinational and fully driven; any `X` on `total` would be a
  real bug, not an uninitialized-state artifact.

## 7. Waveform debug

```sh
cd tb/sv && make vlwave-tb_requant_pool ARGS="+WAVE=1"
```

Default dump path: `tb/sv/waves/tb_requant_pool.vcd`. Override with:

```sh
cd tb/sv && make vlwave-tb_requant_pool ARGS="+WAVE=1 +WAVEFILE=/tmp/requant.vcd"
```

The iverilog flow also works (`make run-tb_requant_pool ARGS="+WAVE=1 ..."`).
Dump control is in `tb/sv/tb_wave.svh` (`+WAVE`, `+WAVEFILE`). For directed
tests use the planned `tb/sv/tb_requant_dir.sv`, default
`tb/sv/waves/tb_requant_dir.vcd`.

## 8. Coverage status

Covered today: every pixel of all five layers of `img0000` through
`requant_pool_top`, including the real `m`/`bq` values and all design shift
constants, with an independent 64-bit reference.

Missing: directed clamp boundaries (63/64, negative), the 12-bit split boundary,
extreme `m`/`bq` signs, and an `sh = 0..23` sweep (REQ-03..REQ-20).

Exit criteria: golden sweep plus all directed vectors pass; the segmented
shifter equals a single arithmetic shift for `sh = 0..23`; and `q` is never
`X`/`Z`.
