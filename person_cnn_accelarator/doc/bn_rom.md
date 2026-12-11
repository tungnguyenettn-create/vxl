# bn_rom

## 1. Module Overview

Combinational per-channel folded BatchNorm parameter lookup. For the selected
layer it returns the 16-bit multiplier `m` and 30-bit bias `bq` for channel
`c`. Small enough to be forced into logic (`ramstyle = "logic"`) rather than
M9K. Used by `conv_layer` in its requantization stage.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `layer` | input | `[2:0]` | — | Layer index (0–3, other values use L4) |
| `c` | input | `[4:0]` | — | Output-channel index (0–31) |
| `m` | output | signed `[15:0]` | — | Folded multiplier |
| `bq` | output | signed `[29:0]` | — | Folded bias |

## 4. Interface Protocol

Purely combinational; no handshake.

## 5. Reset Behavior

No state. Arrays are initialized at elaboration from the `.mem` files via
`initial $readmemh`.

## 6. Timing Characteristics

Combinational; no clocked latency.

## 7. Functional Description

Ten 32-entry arrays (M0–M4, B0–B4) are initialized from
`weight_mem/bn_M_L0.mem` … `bn_M_L4.mem` and `bn_B_L*.mem`. `layer` selects the
array pair:

| `layer` | Arrays |
|---------|--------|
| 0 | `M0` / `B0` |
| 1 | `M1` / `B1` |
| 2 | `M2` / `B2` |
| 3 | `M3` / `B3` |
| other | `M4` / `B4` |

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- `c` must be 0–31; each channel index addresses every layer's array, so the
  caller must select the layer explicitly.
- Layer values above 3 all map to L4; do not rely on any other encoding.
- Combinational: `layer` and `c` must be stable in the sampling cycle.
- `.mem` paths are relative to the simulation working directory.

## 11. Instantiation Template

```verilog
bn_rom u_bn (
    .layer (layer),  // in  [2:0]
    .c     (c),      // in  [4:0]
    .m     (m),      // out signed [15:0]
    .bq    (bq)      // out signed [29:0]
);
```
