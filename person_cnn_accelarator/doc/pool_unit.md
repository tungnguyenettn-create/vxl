# pool_unit

## 1. Module Overview

Combinational 2×2 max-pooling helper: returns the maximum of four unsigned
6-bit values. Exposed for standalone testing through `requant_pool_top`; the
production `conv_layer` implements the equivalent pooling max inline.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `a` | input | `[5:0]` | — | Pool element 1 |
| `b` | input | `[5:0]` | — | Pool element 2 |
| `c` | input | `[5:0]` | — | Pool element 3 |
| `d` | input | `[5:0]` | — | Pool element 4 |
| `y` | output | `[5:0]` | — | Maximum of `a`, `b`, `c`, `d` |

## 4. Interface Protocol

Purely combinational; no handshake.

## 5. Reset Behavior

No state; no reset port.

## 6. Timing Characteristics

Combinational; no clocked latency.

## 7. Functional Description

`y = max(max(a,b), max(c,d))` on unsigned values. Ties are irrelevant because
only the maximum value is returned.

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- Inputs are unsigned; do not drive signed/negative encodings.
- No `valid`; the output always reflects the current inputs.

## 11. Instantiation Template

```verilog
pool_unit u_pool (
    .a (pa),  // in [5:0]
    .b (pb),  // in [5:0]
    .c (pc),  // in [5:0]
    .d (pd),  // in [5:0]
    .y (py)   // out [5:0]
);
```
