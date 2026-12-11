# requant

## 1. Module Overview

Combinational requantization: computes `acc*M + Bq` in a 41-bit signed domain
and converts it to a 6-bit unsigned quantized value with the design's
sign/overflow/clamp rule. Exposed for standalone testing through
`requant_pool_top`; `conv_layer` implements the identical arithmetic inline in
its S1/S2 pipeline stages.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `acc` | input | signed `[23:0]` | — | Accumulator from the MAC lanes |
| `m` | input | signed `[15:0]` | — | Folded BatchNorm multiplier |
| `bq` | input | signed `[29:0]` | — | Folded BatchNorm bias |
| `sh` | input | `[4:0]` | — | Right-shift amount |
| `q` | output | `[5:0]` | — | Quantized result (0–63) |

## 4. Interface Protocol

Purely combinational; no handshake.

## 5. Reset Behavior

No state; no reset port.

## 6. Timing Characteristics

Combinational; no clocked latency. The caller must register the result if a
timing-closed pipeline is needed (as `conv_layer` does).

## 7. Functional Description

The 24-bit accumulator is split into a low 12-bit unsigned part and a high
12-bit signed part:

```
p_lo  = unsigned(acc[11:0]) * m
p_hi  = signed(acc[23:12]) * m
total = (p_hi << 12) + (p_lo + bq)          // 41-bit signed
```

Then:

```
neg = total[40]
ovf = any bit of total at or above sh+6 is set
coarse = (total >>> (8*sh[4:3])) & 0x1FFF   // shift by 0, 8, 16 or 24
q_raw  = (coarse >> sh[2:0]) & 0x3F
q = neg ? 0 : ovf ? 63 : q_raw
```

So negative totals clamp to 0, positive overflow clamps to 63, and in-range
values are truncated by the shift and masked to 6 bits.

## 8. Algorithm / FSM

No FSM. The shift is split as `sh[4:3]` × 8 followed by `sh[2:0]` so the
variable shifter is segmented; `sh` values used by the network are 19–23.

## 9. Register Map

None.

## 10. Usage Constraints

- `acc`, `m`, `bq`, `sh` must be stable in the sampling cycle (combinational).
- `sh` is intended for 0–23; `sh + 6` must stay below 41 for the overflow mask
  to be meaningful. Values from `conv_layer` are 19–23.
- Overflow is saturated, not wrapped; there is no overflow flag output.
- The `coarse` path shifts right only (arithmetic on the signed total), so
  `sh[4:3] != 0` combined with a negative total is already covered by the
  `neg` clamp, not by the shift itself.

## 11. Instantiation Template

```verilog
requant u_requant (
    .acc (acc),  // in  signed [23:0]
    .m   (m),    // in  signed [15:0]
    .bq  (bq),   // in  signed [29:0]
    .sh  (sh),   // in  [4:0]
    .q   (q)     // out [5:0]
);
```
