# bn_rom verification plan

## 1. Block structure

`bn_rom` is a purely combinational per-channel lookup for folded BatchNorm
parameters. There are no submodules, no FSM, no clock, and no state. Storage is
ten 32-entry arrays forced into logic (`ramstyle = "logic"`):

- multipliers `M0..M4`, `signed [15:0]`, initialized from
  `weight_mem/bn_M_L0.mem` .. `bn_M_L4.mem`;
- biases `B0..B4`, `signed [29:0]`, initialized from
  `weight_mem/bn_B_L0.mem` .. `bn_B_L4.mem`.

A single `always @*` block selects the array pair by `layer`:
`3'd0 -> M0/B0`, `3'd1 -> M1/B1`, `3'd2 -> M2/B2`, `3'd3 -> M3/B3`, and any
other value (`default`, including 4-7) -> `M4/B4`. Outputs `m` and `bq` follow
`layer` and `c` combinationally in the same simulation cycle, with zero clocks
of latency. There is no reset; the arrays are loaded at elaboration by
`initial $readmemh` and are X if the files are missing. In `person_cnn_top`,
`conv_layer` instantiates it in the requantization stage.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `layer` | `[2:0]` | input | Layer index; 0-3 select L0-L3, any other value selects L4 |
| `c` | `[4:0]` | input | Output-channel index, 0-31 |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `m` | signed `[15:0]` | output | Folded BatchNorm multiplier for (`layer`, `c`) |
| `bq` | signed `[29:0]` | output | Folded BatchNorm bias for (`layer`, `c`) |

## 4. Testbench and helper functions

No dedicated unit testbench exists. `bn_rom` is exercised indirectly through
`conv_layer` by every full-network bench: `tb/sv/tb_top.sv`,
`tb/sv/tb_phase1.sv`, `tb/sv/tb_phase2.sv`, `tb/sv/tb_layer.sv`,
`tb/sv/tb_all_golden.sv`, and `tb/sv/tb_regress.sv`. Because requantization
consumes `m`/`bq` for every output channel, a wrong lookup changes quantized
activations and produces tap mismatches reported by
`tb/sv/tb_runner.svh:39`.

Existing helper that can be reused: `tb/sv/tb_runner.svh:128` `tick` is not
needed for a purely combinational check but is useful for a bench harness.

Planned dedicated testbench: `tb/sv/tb_bn_rom.sv`. It should load reference
arrays `M0..M4`/`B0..B4` independently with `$readmemh`, then apply `layer`/`c`,
wait `#1`, and compare `m` and `bq`. Tasks: `check_lookup(layer, c)` and
`check_layer_all(layer)`. Run from the project root so `weight_mem/` resolves.
The Makefile pattern targets `vl-tb_bn_rom` and `run-tb_bn_rom` work directly;
add the bench to `TESTS` at `tb/sv/Makefile:14` only for `make compile`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| BN-01 | planned | `layer=0`, sweep `c=0..31` | `m=M0[c]`, `bq=B0[c]` from `bn_M_L0.mem`/`bn_B_L0.mem` | L0 full channel sweep |
| BN-02 | planned | `layer=1`, sweep `c=0..31` | `m=M1[c]`, `bq=B1[c]` | L1 full channel sweep |
| BN-03 | planned | `layer=2`, sweep `c=0..31` | `m=M2[c]`, `bq=B2[c]` | L2 full channel sweep |
| BN-04 | planned | `layer=3`, sweep `c=0..31` | `m=M3[c]`, `bq=B3[c]` | L3 full channel sweep |
| BN-05 | planned | `layer=4`, sweep `c=0..31` | `m=M4[c]`, `bq=B4[c]` | L4 full channel sweep |
| BN-06 | planned | `layer=5`, `c=0..31` | Same as `layer=4` | Default encoding maps to L4 |
| BN-07 | planned | `layer=6` and `layer=7`, selected `c` | Same as `layer=4` | All unused encodings alias L4 |
| BN-08 | planned | Pick channels whose `.mem` word has the sign bit set | `m` and `bq` are negative signed values, not unsigned | Signed interpretation |
| BN-09 | planned | Change `c` and `layer` with no clock edge, sample after `#1` | Output updates combinationally in the same cycle | Zero-latency protocol |
| BN-10 | planned | Hold `c=31`, toggle `layer` 0->4 | No channel carry between layers; each layer uses its own array | Channel/layer independence |
| BN-11 | planned | Compare all 5 layers x 32 channels against the ten `.mem` files | 160 multiplier and 160 bias values all match | Full functional coverage |

## 6. Corner cases

- Default branch: `layer` 4, 5, 6, 7 all read the L4 arrays. A test that only
  checks `layer=4` would miss an encoding regression; BN-06/BN-07 cover this.
- Signed data: the arrays are declared `signed`; comparing with an unsigned
  reference (or printing with `%0d` on a narrower signed value) can mask sign
  errors. Use `$signed` in comparisons.
- Combinational path: `layer` and `c` must be stable in the sampling cycle;
  there is no register to hold the last lookup.
- No reset: arrays depend entirely on `$readmemh`; a missing or short file
  leaves X and should fail loudly.
- `c` is exactly 5 bits: values 0-31, so no out-of-range channel exists. The
  caller must still not assume all 32 entries are used by every layer (for
  example L0 only has 8 output channels, but the array is 32 deep).
- `m` is 16-bit and `bq` is 30-bit; a truncation bug in the consumer is outside
  this module but must be considered when debugging requantization mismatches.

## 7. Waveform debug

Dedicated unit bench (planned):

```sh
cd tb/sv && make vlwave-tb_bn_rom
# or, with iverilog:
cd tb/sv && make run-tb_bn_rom ARGS="+WAVE +WAVEFILE=tb/sv/waves/tb_bn_rom.vcd"
```

Indirect, through requantization in the full design:

```sh
cd tb/sv && make vlwave-tb_layer ARGS="+IMG=img0000 +LAYER=2"
# default VCD: tb/sv/waves/tb_layer.vcd
```

`tb/sv/tb_wave.svh:16` defines `TB_WAVE`: `+WAVE` enables dumping and
`+WAVEFILE=<path>` overrides the default `tb/sv/waves/<tb>.vcd`. Top-level VCDs
are large; `img0000` with a single layer is much smaller.

## 8. Coverage status

Covered today (indirectly): every convolution output channel of every layer
reads one `m`/`bq` pair, so the full-image tap benches exercise the L0-L4
arrays used by the network.

Missing: a direct 160-point lookup check, explicit default/layer-alias tests,
signed-value checks, and a zero-latency combinational check.

Exit criteria: `tb_bn_rom` passes BN-01..BN-11 for all layers and channels;
full-network tap benches still pass.
