# pe_lane

## 1. Module Overview

One power-of-two weight MAC lane of the fused convolution engine. It decodes a
4-bit weight code, shifts the 6-bit activation by the decoded exponent, applies
the sign, and adds the result to a 24-bit wrapping accumulator. Eight instances
form `pe_array`.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `code` | input | `[3:0]` | — | Weight code `{s, e2, e1, e0}`: `s` sign, `e` 3-bit exponent |
| `x` | input | `[5:0]` | — | Unsigned activation value |
| `acc_in` | input | signed `[23:0]` | — | Current accumulator value |
| `acc_out` | output | signed `[23:0]` | — | Accumulator after adding this product (combinational) |

## 4. Interface Protocol

Purely combinational; no handshake. `acc_out` is a function of `code`, `x`, and
`acc_in` in the same cycle.

## 5. Reset Behavior

No state; no reset port.

## 6. Timing Characteristics

Combinational; no clocked latency.

## 7. Functional Description

Weight encoding: `code[2:0] = e`. If `e == 0` the weight is exactly zero.
Otherwise the magnitude is `2^(0-e)` with 7 fractional bits, so the arithmetic
product is:

- `sh = 7 - e` (range 0–6)
- `mag = x << sh` (up to `63 << 6 = 4032`, held in 12 bits)
- `prod = code[3] ? -mag : +mag`

`acc_out = acc_in + sign_extend(prod)` truncated to 24 bits, i.e. the
accumulator wraps modulo 2^24 on overflow instead of saturating.

## 8. Algorithm / FSM

```
e == 0        -> prod = 0
otherwise     -> prod = ±(x << (7 - e))
acc_out       = (acc_in + prod) mod 2^24
```

## 9. Register Map

None.

## 10. Usage Constraints

- Arithmetic is combinational; `code` and `x` must be stable during the cycle
  the consuming accumulator samples `acc_out`.
- Accumulation wraps (no saturation, no overflow flag). Range management is the
  responsibility of the caller.
- `e == 0` is the only zero-weight encoding; it is not "negative zero".

## 11. Instantiation Template

```verilog
pe_lane u_pe (
    .code    (codes[4*i +: 4]),  // input  [3:0]  weight code
    .x       (x),                // input  [5:0]  activation
    .acc_in  (acc[i]),           // input  signed [23:0]
    .acc_out (next)              // output signed [23:0]
);
```
