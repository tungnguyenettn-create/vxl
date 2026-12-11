# layer_cfg

## 1. Module Overview

Combinational constant table for the pruned 8p-16p-24-32p-32 network. For a
layer index it returns input channels, output channels, feature-map size,
channel groups, and whether the layer applies 2×2 max pooling. Driven by the
scheduler's `job_layer` in `person_cnn_top`.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `layer` | input | `[2:0]` | — | Layer index (0–4; other values use 4) |
| `cin` | output | `[5:0]` | — | Input channels |
| `cout` | output | `[5:0]` | — | Output channels |
| `hw` | output | `[6:0]` | — | Square feature-map height/width |
| `groups` | output | `[2:0]` | — | Number of 8-channel output groups |
| `pool` | output | 1 | — | 1 = max-pool, 0 = no pooling |

## 4. Interface Protocol

Purely combinational; no handshake.

## 5. Reset Behavior

No state; no reset port.

## 6. Timing Characteristics

Combinational; no clocked latency.

## 7. Functional Description

| `layer` | `cin` | `cout` | `hw` | `groups` | `pool` |
|---------|-------|--------|------|----------|--------|
| 0 | 1 | 8 | 64 | 1 | 1 |
| 1 | 8 | 16 | 32 | 2 | 1 |
| 2 | 16 | 23 | 16 | 3 | 0 |
| 3 | 23 | 31 | 16 | 4 | 1 |
| other (L4) | 31 | 29 | 8 | 4 | 0 |

`groups = ceil(cout/8)`; the last group is partially masked by `conv_layer`.
Note L3 keeps `hw = 16` while pooling (its output ring is the L4 8×8 map).

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- `layer` values above 4 all decode to L4; only 0–4 are meaningful.
- Outputs are constants for a given layer; the caller must hold `layer` stable
  while depending on them.
- `groups × 8` may exceed `cout`; the final group is partial by design.

## 11. Instantiation Template

```verilog
layer_cfg u_lcfg (
    .layer  (job_layer),  // in  [2:0]
    .cin    (cfg_cin),    // out [5:0]
    .cout   (cfg_cout),   // out [5:0]
    .hw     (cfg_hw),     // out [6:0]
    .groups (cfg_groups), // out [2:0]
    .pool   (cfg_pool)    // out
);
```
