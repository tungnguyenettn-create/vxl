# requant_pool_top verification plan

## 1. Block structure

`rtl/requant_pool_top.v` is a purely combinational test wrapper with no state,
no clock and no reset. It contains exactly two submodules wired in parallel with
no added logic:

```
requant   u_requant (.acc(acc), .m(m), .bq(bq), .sh(sh), .q(q));
pool_unit u_pool    (.a(pa), .b(pb), .c(pc), .d(pd), .y(py));
```

`q` and `py` are valid in the same simulation cycle as their inputs. The wrapper
has no role in the production top level; it exists so the level-2 bench can
observe `requant` and `pool_unit` together. It has no pipeline stages and no
FSM.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `acc` | signed `[23:0]` | input | Requant accumulator input |
| `m` | signed `[15:0]` | input | Requant multiplier |
| `bq` | signed `[29:0]` | input | Requant bias |
| `sh` | `[4:0]` | input | Requant shift |
| `pa` | `[5:0]` | input | Pool input A |
| `pb` | `[5:0]` | input | Pool input B |
| `pc` | `[5:0]` | input | Pool input C |
| `pd` | `[5:0]` | input | Pool input D |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `q` | `[5:0]` | output | Requant result, 0–63 after sign/overflow clamp |
| `py` | `[5:0]` | output | Maximum of `pa`, `pb`, `pc`, `pd` |

## 4. Testbench and helper functions

Existing testbench: `tb/sv/tb_requant_pool.sv` (C++ source
`tb/tb_requant_pool.cpp`). It is the level-2 unit bench for both halves.

- DUT instance at `tb/sv/tb_requant_pool.sv:19` — `requant_pool_top dut (...)`
  with all ten ports.
- `ref_requant(a, mv, bv, shv)` at `tb/sv/tb_requant_pool.sv:34` — independent
  64-bit reference for the `q` path.
- `load_layer(L)` at `tb/sv/tb_requant_pool.sv:58` — loads accumulator, expected
  output, multiplier and bias memories for layer `L`.
- Requant check loop at `tb/sv/tb_requant_pool.sv:83` — drives `acc`, `m`, `bq`,
  `sh`, compares `q`, and stores `q` into `qbuf`.
- Pooling check loop at `tb/sv/tb_requant_pool.sv:102` — drives `pa..pd` from
  `qbuf` and compares `py` with the golden pooled output.
- Non-pooled comparison at `tb/sv/tb_requant_pool.sv:120`.

Planned helpers for wrapper-level isolation (add to `tb_requant_pool.sv` or a
new `tb/sv/tb_requant_pool_dir.sv`):

- `task drive_q(acc_v, m_v, bq_v, sh_v, pa_v, pb_v, pc_v, pd_v)` — drive all
  inputs in one step, sample `q` and `py`.
- `task q_independence` — sweep `acc/m/bq/sh` with fixed `pa..pd`, confirm `py`
  never changes.
- `task py_independence` — sweep `pa..pd` with fixed `acc/m/bq/sh`, confirm `q`
  never changes.
- `check_unknown` — assert `!$isunknown(q)` and `!$isunknown(py)`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| RPT-01 | implemented | All layers 0–4 of `img0000`; `q` checked per pixel, pooled `py` per window (`tb/sv/tb_requant_pool.sv:75`) | `q == ref_requant`; `py == out_arr` | Both paths active together |
| RPT-02 | implemented | Same sweep with `sh = 19,21,22,22,23` and layer pool flags 1,1,0,1,0 | Match golden | Shift and pool-flag combinations |
| RPT-03 | planned | `acc=0,m=0,bq=0,sh=0`, `pa=pb=pc=pd=0` | `q=0`, `py=0` | All-zero wrapper |
| RPT-04 | planned | `acc=1,m=1,bq=64,sh=0`, `pa=63,pb=0,pc=0,pd=0` | `q=63`, `py=63` | Both outputs saturated/maximum |
| RPT-05 | planned | `acc=-1,m=1,bq=0,sh=0`, `pa=0,pb=0,pc=0,pd=63` | `q=0`, `py=63` | `q` clamps low while `py` is max |
| RPT-06 | planned | `acc=1,m=1,bq=0,sh=0`, `pa=pb=pc=pd=0` | `q=1`, `py=0` | `q` in range while `py` is zero |
| RPT-07 | planned | `q_independence`: sweep `acc/m/bq/sh`, fixed `pa..pd` | `py` constant | No cross-coupling between halves |
| RPT-08 | planned | `py_independence`: sweep `pa..pd`, fixed `acc/m/bq/sh` | `q` constant | No cross-coupling between halves |
| RPT-09 | planned | `acc=24'sh7FFFFF,m=16'sh7FFF,bq=0,sh=23`; `pa=pb=pc=pd=63` | `q=63`, `py=63` | Max signed operands and max pool |
| RPT-10 | planned | `acc=24'sh800000,m=16'sh7FFF,bq=0,sh=23`; `pa=0,pb=63,pc=0,pd=63` | `q=0`, `py=63` | Min signed acc, pool tie |
| RPT-11 | planned | `$isunknown(q)`, `$isunknown(py)` on all vectors | False | X-free by construction |

## 6. Corner cases

- The two halves are independent. Any coupling (for example a shared temporary or
  a mis-indexed connection) would corrupt `q` or `py`; RPT-07/08 isolate it.
- Simultaneous extremes (`q = 63`, `py = 63`) and mixed extremes
  (`q = 0`, `py = 63`) prove both clamp paths and the max tree in one step.
- `q` boundary at 63/64 and negative-to-zero are inherited from `requant`;
  `py` tie handling is inherited from `pool_unit`.
- Fully driven inputs: the wrapper adds no state, so no node should ever be `X`.
- Test-only module: it must remain a transparent sum of the two submodules with
  no extra logic; hierarchy inspection confirms only `u_requant` and `u_pool`.

## 7. Waveform debug

```sh
cd tb/sv && make vlwave-tb_requant_pool ARGS="+WAVE=1"
```

Default dump path: `tb/sv/waves/tb_requant_pool.vcd`. Override with:

```sh
cd tb/sv && make vlwave-tb_requant_pool ARGS="+WAVE=1 +WAVEFILE=/tmp/requant_pool_top.vcd"
```

The iverilog flow also works (`make run-tb_requant_pool ARGS="+WAVE=1 ..."`).
Dump control is in `tb/sv/tb_wave.svh` (`+WAVE`, `+WAVEFILE`). In the waveform,
inspect `dut.acc`, `dut.m`, `dut.bq`, `dut.sh`, `dut.q`, `dut.pa..pd`,
`dut.py`, and the submodule boundaries `dut.u_requant` / `dut.u_pool`. For
directed isolation tests use the planned `tb/sv/tb_requant_pool_dir.sv`, default
`tb/sv/waves/tb_requant_pool_dir.vcd`.

## 8. Coverage status

Covered today: the wrapper is exercised by the full level-2 golden sweep over all
five layers of `img0000`; `q` is checked pixel-by-pixel against `ref_requant`
and `py` window-by-window against the golden pooled output.

Missing: explicit independence checks, simultaneous extremes, and X checks
(RPT-03..RPT-11). These are cheap to add and guard the wrapper wiring itself.

Exit criteria: the golden sweep plus all directed vectors pass, `q` and `py` are
shown independent, and neither output is ever `X`/`Z`.
