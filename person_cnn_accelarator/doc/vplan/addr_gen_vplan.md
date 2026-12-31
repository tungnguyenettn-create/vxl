# addr_gen verification plan

## 1. Block structure

`rtl/addr_gen.v` is a fully combinational helper that computes the source
address and padding flag for one 3x3 convolution tap. It has no submodules, no
state, no FSM, no clock, and no reset.

Internal signals:

- `iy = $signed({2'b00, y}) + $signed({5'b0, ky}) - 8'sd1` (signed 8-bit).
- `ix = $signed({2'b00, x}) + $signed({5'b0, kx}) - 8'sd1` (signed 8-bit).
- `in_y = (iy >= 0) && (iy <= hw-1)`; `in_x` the same for `ix`.
- `hw2 = hw * hw` (15-bit); `spatial = iy[5:0] * hw + ix[5:0]` (13-bit).
- `gstride = cin[5:3] * hw2` (15-bit).
- `a = src_img ? spatial : gstride + spatial`; `addr = a[11:0]`.

Feature-map layout: one word holds 8 channels of 6 bits; group stride is
`H*W`; spatial index is `y*W + x`. When `src_img=1`, the address is the packed
image spatial index and the channel-group stride is not added.

Note: `doc/addr_gen.md` states that this module is **not instantiated anywhere
in the current RTL** (`conv_layer` computes addresses inline). Consequently the
full-top benches do not reach it; there is no indirect coverage.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `y` | 6 | input | Output row |
| `x` | 6 | input | Output column |
| `hw` | 7 | input | Square feature-map height/width |
| `ky` | 3 | input | Kernel row offset (0..2) |
| `kx` | 3 | input | Kernel column offset (0..2) |
| `cin` | 6 | input | Input channel, used as group `cin[5:3]` |
| `src_img` | 1 | input | 1 = packed 64x64 input-image layout |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `in_bounds` | 1 | output wire | Tap lies inside `[0, hw-1]` in both axes |
| `addr` | 12 | output wire | Source address, truncated to 12 bits |

## 4. Testbench and helper functions

There is no dedicated testbench today. Planned bench:
`tb/sv/tb_addr_gen.sv`, added to `TESTS` in `tb/sv/Makefile`. It must be purely
combinational (drive inputs, `#1`, sample outputs) and include
`tb/sv/tb_wave.svh`.

Planned helpers:

| Helper | Purpose |
|--------|---------|
| `ref_addr(y,x,hw,ky,kx,cin,src_img)` | Software reference model for `iy/ix`, `in_bounds`, `spatial`, `gstride`, `addr[11:0]` |
| `drive_case(...)` | Applies one input vector, waits 1 ns, compares `in_bounds` and `addr` |
| `sweep_xy(hw)` | Exhaustive `y,x` sweep for a fixed `hw` |
| `sweep_kernel` | Exhaustive `ky,kx` 0..2 for a fixed `(y,x)` |
| `chk_xfree` | Asserts `in_bounds` and `addr` contain no X for legal inputs |

The reference model must mirror the RTL exactly, including signed `iy/ix`
comparison and `a[11:0]` truncation.

## 5. Test cases

All cases are planned; no bench exists today.

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| A1 | planned | `y=5,x=7,hw=16,ky=1,kx=1,cin=0,src_img=0` | `iy=5,ix=7`; `in_bounds=1`; `addr=5*16+7=87` | Interior tap |
| A2 | planned | `y=0,x=0,hw=16,ky=0,kx=0` | `iy=-1,ix=-1`; `in_bounds=0` | Top-left padding |
| A3 | planned | `y=0,x=0,hw=16,ky=1,kx=1` | `in_bounds=1`; `addr=0` | First valid tap |
| A4 | planned | `y=15,x=15,hw=16,ky=1,kx=1` | `in_bounds=1`; `addr=255` | Last valid tap |
| A5 | planned | `y=15,x=15,hw=16,ky=2,kx=2` | `in_bounds=0` | Bottom-right padding |
| A6 | planned | `y=0,x=7,hw=16,ky=0,kx=1` | `in_bounds=0` (only `iy` negative) | One-axis padding |
| A7 | planned | `y=0,x=7,hw=16,ky=1,kx=0` | `in_bounds=0` (only `ix` negative) | Other-axis padding |
| A8 | planned | `hw=16`, `cin=0,8,16,23` with `src_img=0` | `gstride = 0,256,512,512`; `addr = gstride + spatial` | Channel-group stride |
| A9 | planned | `hw=16`, `cin=24,31` with `src_img=0` | `gstride = 768` | Last channel group |
| A10 | planned | `src_img=1`, `cin` varied | `addr = spatial` for all `cin` | Image layout ignores groups |
| A11 | planned | `hw=8,16,32,64`; exhaustive `y,x,ky,kx` | Every vector equals the reference model | Full valid-space sweep |
| A12 | planned | `hw=64, y=63,x=63, ky=2,kx=2, cin=24, src_img=0` | `in_bounds=0`; `addr` is the truncated wrapped value from `a[11:0]` | 12-bit truncation |
| A13 | planned | `hw=127`, interior `y=63,x=63,ky=2,kx=2` | `in_bounds=1` but `addr` truncates; flag the out-of-range address | Address range overflow |
| A14 | planned | `hw=0` with `y=0,x=0,ky=1,kx=1` | `in_bounds=0` for every tap | Degenerate map size |
| A15 | planned | Random legal vectors, 10000 iterations | No mismatch; outputs X-free | Random regression |

## 6. Corner cases

- Top/left padding: `iy` or `ix` becomes `-1`; the signed comparison must
  reject it, not wrap to a large positive index.
- Bottom/right padding: `iy` or `ix` becomes `hw`; the comparison uses
  `hw-1`, so equality with `hw` is out of bounds.
- Only one axis out of bounds must still clear `in_bounds` (logical AND of
  `in_y` and `in_x`).
- `spatial` is formed from `iy[5:0]`/`ix[5:0]`; when out of bounds the address
  is meaningless but must not contain X.
- Channel group is `cin[5:3]`, so `cin=23` and `cin=16` share group 2; a
  divide-by-8 mistake would show at `cin=8` and `cin=16`.
- `src_img=1` must not add `gstride`; mixing the two layouts silently corrupts
  the input image read.
- `addr` is truncated to 12 bits; full addresses that do not fit 4096 words
  wrap. This must be treated as a usage constraint, not a pass.
- `hw` up to 127 is representable but `hw=64` already produces `hw2=4096`;
  `cin` group 3 then exceeds 12 bits.
- All combinational paths must be X-free for legal inputs; X on `ky/kx` must
  propagate predictably to `in_bounds=0`/X rather than be silently masked.

## 7. Waveform debug

No testbench exists today, and the module is not instantiated in
`person_cnn_top`, so no full-top dump contains it. The planned unit bench
`tb/sv/tb_addr_gen.sv` will carry the dump:

```
cd tb/sv && make vlwave-tb_addr_gen ARGS="+WAVE=1"
```

Its `TB_WAVE` default path will be `tb/sv/waves/tb_addr_gen.vcd`; override with
`ARGS="+WAVE=1 +WAVEFILE=/tmp/addr_gen.vcd"`. Because the block is
combinational, the useful view is a vector table of `y`, `x`, `hw`, `ky`, `kx`,
`cin`, `src_img`, `iy`, `ix`, `in_bounds`, `spatial`, `gstride`, `addr`.
Until the bench exists, there is no waveform for this module.

## 8. Coverage status

Covered today: nothing. The module is not instantiated in the production RTL,
and the full-top benches (`tb_top`, `tb_layer`, `tb_phase1`, `tb_phase2`,
`tb_all_golden`, `tb_spi_e2e`) exercise `person_cnn_top`, which does not contain
`addr_gen`. Their golden-tap checks cover the inline address arithmetic in
`conv_layer`, not this module.

Missing: every case A1-A15; there is no port-level check of the padding flag,
group stride, `src_img` mux, or 12-bit truncation.

Exit criteria: `tb/sv/tb_addr_gen.sv` is added, A1-A15 pass with
`[FINISH] PASS`, and the reference-model sweep A11 reports zero mismatches. If
the module remains unused, record an explicit waiver that it is verification-
only IP; otherwise add it to `conv_layer` and re-run the full-top regression.
