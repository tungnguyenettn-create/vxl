# layer_cfg verification plan

## 1. Block structure

`rtl/layer_cfg.v` is a fully combinational constant table. It has no
submodules, no state, no FSM, no clock, and no reset. A 3-bit `layer` index
selects the constants for the pruned 8p-16p-24-32p-32 network.

The module is instantiated once in `rtl/person_cnn_top.v:69` as `u_lcfg`,
driven by the scheduler's `job_layer`, and its outputs feed `conv_layer`
(`cfg_cin`, `cfg_cout`, `cfg_hw`, `cfg_groups`, `cfg_pool`).

Outputs are assigned in one combinational `always @*` `case (layer)` with five
explicit rows (0..4) and a `default` row used for 5, 6, and 7.

| `layer` | `cin[5:0]` | `cout[5:0]` | `hw[6:0]` | `groups[2:0]` | `pool` |
|---------|-----------|------------|-----------|---------------|--------|
| 0 | 1 | 8 | 64 | 1 | 1 |
| 1 | 8 | 16 | 32 | 2 | 1 |
| 2 | 16 | 23 | 16 | 3 | 0 |
| 3 | 23 | 31 | 16 | 4 | 1 |
| 4 | 31 | 29 | 8 | 4 | 0 |
| 5, 6, 7 (default) | 31 | 29 | 8 | 4 | 0 |

`groups = ceil(cout/8)`; the last output group is partially masked in
`conv_layer`. Layer 3 keeps `hw=16` while pooling; its output ring is the
layer-4 8x8 map.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `layer` | 3 | input | Layer index; 0..4 are defined, 5..7 use the layer-4 row |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `cin` | 6 | output reg | Input channels |
| `cout` | 6 | output reg | Output channels |
| `hw` | 7 | output reg | Square feature-map height/width |
| `groups` | 3 | output reg | Number of 8-channel output groups |
| `pool` | 1 | output reg | 1 = 2x2 max pooling, 0 = no pooling |

## 4. Testbench and helper functions

There is no dedicated unit testbench today. Planned bench:
`tb/sv/tb_layer_cfg.sv`, added to `TESTS` in `tb/sv/Makefile`. It must be
purely combinational (drive `layer`, `#1`, sample outputs) and include
`tb/sv/tb_wave.svh`.

Indirect coverage today comes from the full-top benches, which run real
schedules through `person_cnn_top` and therefore through `u_lcfg`:

| Bench | Path | How `layer_cfg` is exercised |
|-------|------|------------------------------|
| `tb_top` | `tb/sv/tb_top.sv` | Full network, layer mask `5'h1F` (all five layers) |
| `tb_layer` | `tb/sv/tb_layer.sv` | Per-layer golden taps; `+LAYER=<n>` sets the mask |
| `tb_phase1` | `tb/sv/tb_phase1.sv` | Phase-1 layer subset |
| `tb_phase2` | `tb/sv/tb_phase2.sv` | Layers L2+L3+L4 (`6'h1C`) |
| `tb_all_golden` | `tb/sv/tb_all_golden.sv` | Golden sweep over all images |
| `tb_spi_e2e` | `tb/sv/tb_spi_e2e.sv` | End-to-end SPI with compute |

These benches compare taps and outputs, not the `cfg_*` wires, so a wrong
constant can be masked if the same wrong value is used consistently in the
golden model.

Planned helpers:

| Helper | Purpose |
|--------|---------|
| `exp_cfg(layer)` | Reference table returning expected `cin/cout/hw/groups/pool` |
| `chk_layer(layer)` | Drives `layer`, waits 1 ns, compares all five outputs |
| `chk_no_x` | Asserts all outputs are X-free for every input value |
| `chk_groups` | Verifies `groups == ceil(cout/8)` for every row |
| `toggle_layer(a,b)` | Alternates two indices and re-checks after each delta |

## 5. Test cases

All cases are planned; no dedicated bench exists today.

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| L1 | planned | `layer=0` | `cin=1, cout=8, hw=64, groups=1, pool=1` | Input image layer |
| L2 | planned | `layer=1` | `cin=8, cout=16, hw=32, groups=2, pool=1` | First pooled expansion |
| L3 | planned | `layer=2` | `cin=16, cout=23, hw=16, groups=3, pool=0` | Non-multiple-of-8 `cout` |
| L4 | planned | `layer=3` | `cin=23, cout=31, hw=16, groups=4, pool=1` | Pooling with unchanged spatial size |
| L5 | planned | `layer=4` | `cin=31, cout=29, hw=8, groups=4, pool=0` | Final convolution / classifier input |
| L6 | planned | `layer=5`, `6`, `7` | Each returns `31,29,8,4,0` (default row) | Invalid index aliasing |
| L7 | planned | Exhaustive `layer=0..7` | All five outputs match `exp_cfg`; no X | Full truth table |
| L8 | planned | All rows | `groups == ceil(cout/8)`: 1,2,3,4,4 | Group-count derivation |
| L9 | planned | All rows | `pool=1` only for layers 0,1,3; `pool=0` for 2,4,default | Pooling map |
| L10 | planned | Toggle `layer` 0->1->2->3->4->0 with 1 ns between | Outputs settle to each row; no stale value | Combinational re-evaluation |
| L11 | planned | Simultaneously toggle `layer` and sample in the same time step | Output is either the old or new row, never a mixed row; after delta it is the new row | Glitch / delta-cycle behavior |
| L12 | planned | `layer=3'bxxx` (X on all bits) | `case` falls to `default` row `31,29,8,4,0`; no X outputs | X on the selector |
| L13 | planned | Width boundary: `cout=31` (L3), `groups=4` (L3/L4), `hw=64` (L0) | Values fit in `cout[5:0]`, `groups[2:0]`, `hw[6:0]` without truncation | Field-width limits |

## 6. Corner cases

- Invalid indices 5..7 must map to the default row. If the scheduler ever emits
  a stray index, its constants must be defined, not X.
- Layer 2 has `cout=23`, not 24; layer 4 has `cout=29`, not 32. These pruned
  widths drive the group count (3 and 4) and the partial-group mask.
- Layer 3 pools but keeps `hw=16`: its output ring is the layer-4 8x8 map, so a
  wrong `hw` would corrupt the following layer's addressing.
- `groups` must equal `ceil(cout/8)`, not `cout/8`: layer 2 would become 2
  instead of 3 under a truncating divide.
- `cin` of one row must equal `cout` of the previous row (1->8->16->23->31);
  a mismatch breaks the stream handoff even if each row looks plausible.
- The output is combinational: a `layer` change propagates in the same delta.
  Sampling during the transition must not be interpreted as a valid new row.
- All outputs are driven in every branch; there must be no latch inference and
  no X for legal inputs.
- Field widths are exact: `hw=64` needs 7 bits, `cout=31` needs 6 bits,
  `groups=4` needs 3 bits.

## 7. Waveform debug

No dedicated unit bench exists today. The module is instantiated in
`person_cnn_top` as `u_lcfg`, and `tb/sv/tb_dut.svh` instantiates the top as
`dut`, so `dut.u_lcfg` is present in every full-top dump:

```
cd tb/sv && make vlwave-tb_top ARGS="+WAVE=1"
```

`vlwave-%` compiles with `--trace` and adds `+WAVE=1`; the default dump path
from `tb/sv/tb_top.sv:26` is `tb/sv/waves/tb_top.vcd`. Override with:

```
cd tb/sv && make vlwave-tb_top ARGS="+WAVE=1 +WAVEFILE=/tmp/top.vcd"
```

For a per-layer run use `make vlwave-tb_layer ARGS="+WAVE=1 +LAYER=2"`; its
default dump is `tb/sv/waves/tb_layer.vcd`. The planned unit bench
`tb/sv/tb_layer_cfg.sv` will carry its own `TB_WAVE` default
`tb/sv/waves/tb_layer_cfg.vcd`, with the command
`cd tb/sv && make vlwave-tb_layer_cfg ARGS="+WAVE=1"`.
Signals to watch: `dut.u_lcfg.layer`, `cin`, `cout`, `hw`, `groups`, `pool`,
and the scheduler's `job_layer`.

## 8. Coverage status

Covered today only indirectly: `tb_top`, `tb_layer`, `tb_phase1`, `tb_phase2`,
`tb_all_golden`, and `tb_spi_e2e` run real schedules through `person_cnn_top`,
so all five layer rows are exercised functionally. However, no bench compares
the `cfg_*` outputs directly, and the golden model embeds the same constants;
a consistently wrong constant could pass.

Missing: the direct port-level truth table (L1-L7), the `groups=ceil(cout/8)`
check (L8), the pooling map (L9), delta-cycle behavior (L10-L11), X on `layer`
(L12), and field-width checks (L13).

Exit criteria: `tb/sv/tb_layer_cfg.sv` is added and L1-L13 pass with
`[FINISH] PASS`; the full-top golden regression still passes on all images; the
corner-case list above has no open item.
