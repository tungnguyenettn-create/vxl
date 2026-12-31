# pe_array

## 1. Module Overview

Eight parallel power-of-two MAC lanes with 24-bit wrapping accumulators. It is
the dot-product core of `conv_layer`; one lane accumulates one output channel
of the currently issued group.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `rst_n` | input | 1 | — | Synchronous active-low reset |
| `clear` | input | 1 | — | Synchronously clears all accumulators (takes priority over `en`) |
| `en` | input | 1 | — | Accumulate enable |
| `codes` | input | `[31:0]` | — | Eight 4-bit weight codes, lane `i` at `codes[4*i +: 4]` |
| `x` | input | `[5:0]` | — | Activation value broadcast to all lanes |
| `acc_flat` | output | `[191:0]` | — | Accumulator flattening, lane `i` at `acc_flat[24*i +: 24]` (signed) |

## 4. Interface Protocol

No handshake. `clear` and `en` are level controls sampled every clock:

- `clear = 1`: every accumulator becomes 0 at the next clock edge.
- `clear = 0, en = 1`: every accumulator adds its lane product at the next edge.
- `clear = 0, en = 0`: accumulators hold.

`acc_flat` is the registered accumulator state, always valid.

## 5. Reset Behavior

Synchronous, active-low (`rst_n` sampled on the rising `clk` edge). All eight accumulators reset to
`signed 24'd0`.

## 6. Timing Characteristics

- Reset/clear to accumulator: 1 clock.
- `en` to accumulator update: 1 clock.
- No pipeline stages beyond the accumulator itself; `acc_flat` represents
  state, not a per-cycle result.

## 7. Functional Description

For each lane `i`, `pe_lane` computes `acc[i] + product(codes[4*i +: 4], x)`.
The array exposes all accumulators concatenated so the caller can select one
lane per issue cycle (used by `conv_layer` for time-multiplexed requantization).

## 8. Algorithm / FSM

No FSM. Update priority per lane:

```
if (!rst_n) acc[i] <= 0
else if (clear) acc[i] <= 0
else if (en)    acc[i] <= acc[i] + lane_product
```

## 9. Register Map

None.

## 10. Usage Constraints

- `clear` dominates `en`; the caller must deassert `clear` in the cycle before
  it intends to accumulate (as `conv_layer` does in its `CLR` state).
- Accumulators wrap at 24 bits; no saturation or overflow flag.
- All eight lanes share the same `x`, so one issue computes one tap across eight
  output channels.
- `acc_flat` slices are signed; consumers must apply `$signed`.

## 11. Instantiation Template

```verilog
pe_array u_pes (
    .clk      (clk),
    .rst_n    (rst_n),
    .clear    (clear),     // in
    .en       (en),        // in
    .codes    (codes),     // in  [31:0]
    .x        (x),         // in  [5:0]
    .acc_flat (acc_flat)   // out [191:0]
);
```
