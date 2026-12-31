# pool_unit verification plan

## 1. Block structure

`rtl/pool_unit.v` is a purely combinational 2x2 max-pooling helper. It has no
submodules, no clock, no reset and no storage:

```
ab = (a > b) ? a : b
cd = (c > d) ? c : d
y  = (ab > cd) ? ab : cd
```

All values are unsigned 6-bit. Because only the maximum is returned, which
operand wins a tie has no functional effect. The module is exposed for
standalone testing through `requant_pool_top`; `conv_layer` implements the
equivalent max inline (`hold[]` plus destination read-modify-write).

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `a` | `[5:0]` | input | Pool element 1 (upper-left) |
| `b` | `[5:0]` | input | Pool element 2 (upper-right) |
| `c` | `[5:0]` | input | Pool element 3 (lower-left) |
| `d` | `[5:0]` | input | Pool element 4 (lower-right) |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `y` | `[5:0]` | output | Maximum of `a`, `b`, `c`, `d` |

## 4. Testbench and helper functions

Existing testbench: `tb/sv/tb_requant_pool.sv` instantiates `pool_unit` inside
`requant_pool_top` and exercises it with real pooled feature maps
(C++ source `tb/tb_requant_pool.cpp:55`).

- `load_layer(L)` at `tb/sv/tb_requant_pool.sv:58` — loads the per-layer
  expected output (`golden_output_mem/img0000_out_L<L>.mem`).
- Pooling loop at `tb/sv/tb_requant_pool.sv:102` — when `pool != 0`, walks
  `c`, `y`, `x` in 2x2 steps, loads
  `pa = qbuf[idx]`, `pb = qbuf[idx+1]`, `pc = qbuf[idx+W]`,
  `pd = qbuf[idx+W+1]`, then compares `py` with `out_arr[qidx]`.
- Non-pooled layers (`pool == 0`) bypass `pool_unit` and compare `qbuf` against
  the output directly (`tb/sv/tb_requant_pool.sv:120`).
- Layer pool flags come from `L_POOL` (`tb/sv/tb_common.svh:29`): layers 0, 1
  and 3 pool; 2 and 4 do not.

Planned dedicated helpers (new `tb/sv/tb_pool_unit.sv`, or directed block in
`tb_requant_pool.sv`):

- `task pool1(a_v,b_v,c_v,d_v,exp_v)` — apply one vector to `pool_unit`,
  compare, report `POOL DIR MISMATCH`.
- `task max_position(pos)` — drive 63 at one input and 0 elsewhere to prove each
  operand reaches the max tree.
- `check_unknown` — assert `!$isunknown(y)` on every vector.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| PO-01 | implemented | Pooled layers 0, 1, 3 of `img0000`, all 2x2 windows | `py == out_arr[qidx]` | Real feature-map maxima |
| PO-02 | implemented | Full pooled-output sweep per layer (`tb/sv/tb_requant_pool.sv:102`) | Zero mismatches | All window positions |
| PO-03 | planned | `a=63,b=0,c=0,d=0` | `63` | Max at `a` |
| PO-04 | planned | `a=0,b=63,c=0,d=0` | `63` | Max at `b` |
| PO-05 | planned | `a=0,b=0,c=63,d=0` | `63` | Max at `c` |
| PO-06 | planned | `a=0,b=0,c=0,d=63` | `63` | Max at `d` |
| PO-07 | planned | `a=10,b=10,c=10,d=10` | `10` | Full four-way tie |
| PO-08 | planned | `a=63,b=63,c=0,d=0` | `63` | Tie inside first branch |
| PO-09 | planned | `a=0,b=0,c=63,d=63` | `63` | Tie inside second branch |
| PO-10 | planned | `a=5,b=5,c=6,d=4` | `6` | Branch tie loses to other branch |
| PO-11 | planned | `a=1,b=2,c=3,d=4` | `4` | Strictly increasing |
| PO-12 | planned | `a=4,b=3,c=2,d=1` | `4` | Strictly decreasing |
| PO-13 | planned | `a=0,b=0,c=0,d=0` | `0` | All-zero window |
| PO-14 | planned | `a=63,b=63,c=63,d=63` | `63` | Maximum value everywhere |
| PO-15 | planned | `a=32,b=31,c=31,d=31` | `32` | Single-LSB winner |
| PO-16 | planned | `$isunknown(y)` on all vectors | False | X-free by construction |

## 6. Corner cases

- Ties at every level: `>` vs `>=` does not change the maximum, but a corrupted
  mux could select a non-maximum when the tie is across the two branches.
- Each operand position must be able to win, proving no input is swapped or
  dropped in the max tree.
- Value 0 and value 63 are the unsigned extremes; the comparison must be
  unsigned (a signed compare would still work for 0..63 but is not the intent).
- 2x2 windows: the golden sweep covers realistic spatial adjacency, while the
  directed vectors isolate the combinational function.
- Fully driven 6-bit inputs: no floating node, so no `X`.

## 7. Waveform debug

```sh
cd tb/sv && make vlwave-tb_requant_pool ARGS="+WAVE=1"
```

Default dump path: `tb/sv/waves/tb_requant_pool.vcd`. Override with:

```sh
cd tb/sv && make vlwave-tb_requant_pool ARGS="+WAVE=1 +WAVEFILE=/tmp/pool.vcd"
```

The iverilog flow also works (`make run-tb_requant_pool ARGS="+WAVE=1 ..."`).
Dump control is in `tb/sv/tb_wave.svh` (`+WAVE`, `+WAVEFILE`). For directed
tests use the planned `tb/sv/tb_pool_unit.sv`, default
`tb/sv/waves/tb_pool_unit.vcd`.

## 8. Coverage status

Covered today: all pooled 2x2 windows of layers 0, 1 and 3 of `img0000` through
`requant_pool_top`, bit-exact against the golden output. This is a realistic but
small value set.

Missing: directed ties, per-position maxima, and the 0/63 extremes
(PO-03..PO-16). The golden data may never produce a four-way tie or a winner at
the 63 maximum.

Exit criteria: the golden sweep plus every directed vector pass, each operand
position is shown able to win, and `y` is never `X`/`Z`.
