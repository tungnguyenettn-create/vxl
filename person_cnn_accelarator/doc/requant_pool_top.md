# requant_pool_top

## 1. Module Overview

Purely combinational test wrapper that exposes `requant` and `pool_unit` in one
module for the level-2 testbench (`tb/tb_requant_pool.cpp`). It has no role in
the production top level.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `acc` | input | signed `[23:0]` | — | Requant accumulator input |
| `m` | input | signed `[15:0]` | — | Requant multiplier |
| `bq` | input | signed `[29:0]` | — | Requant bias |
| `sh` | input | `[4:0]` | — | Requant shift |
| `q` | output | `[5:0]` | — | Requant result |
| `pa` | input | `[5:0]` | — | Pool input A |
| `pb` | input | `[5:0]` | — | Pool input B |
| `pc` | input | `[5:0]` | — | Pool input C |
| `pd` | input | `[5:0]` | — | Pool input D |
| `py` | output | `[5:0]` | — | Pool maximum |

## 4. Interface Protocol

Purely combinational; no handshake. `q` and `py` are valid in the same cycle
as their inputs.

## 5. Reset Behavior

No state; no reset port.

## 6. Timing Characteristics

Combinational; no clocked latency.

## 7. Functional Description

`q = requant(acc, m, bq, sh)` and `py = max(pa, pb, pc, pd)`. See
[requant](requant.md) and [pool_unit](pool_unit.md) for the arithmetic.

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- Test-only module; do not use in synthesis of the IP.
- Behavior is the sum of the two submodules; no added logic.

## 11. Instantiation Template

```verilog
requant_pool_top u_dut (
    .acc (acc),  // in  signed [23:0]
    .m   (m),    // in  signed [15:0]
    .bq  (bq),   // in  signed [29:0]
    .sh  (sh),   // in  [4:0]
    .q   (q),    // out [5:0]
    .pa  (pa),   // in  [5:0]
    .pb  (pb),   // in  [5:0]
    .pc  (pc),   // in  [5:0]
    .pd  (pd),   // in  [5:0]
    .py  (py)    // out [5:0]
);
```
