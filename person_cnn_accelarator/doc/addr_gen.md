# addr_gen

## 1. Module Overview

Combinational source-address and padding-flag generator for one 3×3 tap. Given
output coordinates, the tap offset, and the input channel, it computes the
memory address of the corresponding input feature-map value and whether that tap
falls inside the padded feature map. It is a standalone helper: it is **not
instantiated anywhere in the current design** (`conv_layer` computes its
per-layer addresses inline).

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `y` | input | `[5:0]` | — | Output row |
| `x` | input | `[5:0]` | — | Output column |
| `hw` | input | `[6:0]` | — | Square feature-map height/width |
| `ky` | input | `[2:0]` | — | Kernel row offset (0–2) |
| `kx` | input | `[2:0]` | — | Kernel column offset (0–2) |
| `cin` | input | `[5:0]` | — | Input channel |
| `src_img` | input | 1 | — | 1 = read the packed 64×64 input image layout |
| `in_bounds` | output | 1 | — | Tap lies inside `[0, hw-1]²` |
| `addr` | output | `[11:0]` | — | Source address, truncated to 12 bits |

## 4. Interface Protocol

Purely combinational; no handshake.

## 5. Reset Behavior

No state; no reset port.

## 6. Timing Characteristics

Combinational; no clocked latency.

## 7. Functional Description

```
iy = y + ky - 1
ix = x + kx - 1
in_bounds = (0 <= iy < hw) && (0 <= ix < hw)

spatial = iy*hw + ix
gstride = (cin / 8) * hw*hw
addr = src_img ? spatial : gstride + spatial     // truncated to 12 bits
```

Layout assumption (from the source header): one memory word holds 8 channels of
6 bits; the group stride is `H*W`; spatial order is `y*W + x`.

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- `in_bounds = 0` means the tap reads padding (zero); the caller must force the
  activation to zero rather than consuming `addr`.
- `addr` is truncated to 12 bits, so the full address range must fit 4096 words.
- The `src_img` layout (packed two 4-bit pixels per word) differs from the
  feature-map layout; `addr` for `src_img = 1` is a spatial pixel index, not the
  packed word index.
- Not instantiated by the production RTL; integration must come from the caller.

## 11. Instantiation Template

```verilog
addr_gen u_addr (
    .y         (y),         // in  [5:0]
    .x         (x),         // in  [5:0]
    .hw        (hw),        // in  [6:0]
    .ky        (ky),        // in  [2:0]
    .kx        (kx),        // in  [2:0]
    .cin       (cin),       // in  [5:0]
    .src_img   (src_img),   // in
    .in_bounds (in_bounds), // out
    .addr      (addr)       // out [11:0]
);
```
