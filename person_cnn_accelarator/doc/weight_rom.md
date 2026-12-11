# weight_rom

## 1. Module Overview

2529 × 32-bit packed convolution weight ROM with a registered read. Contents are
initialized from `rom_packed/w_packed_lo.mem` and `rom_packed/w_packed_hi.mem`.
It is split into a 2048-word low bank and a 512-word high bank so Quartus packs
the 2529 words into 10 M9K blocks rather than 16.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `addr` | input | `[11:0]` | — | Word address (valid 0–2528) |
| `dout` | output | `[31:0]` | — | Registered read data |

## 4. Interface Protocol

No handshake. A new address may be presented every clock; `dout` corresponds to
the address presented in the previous cycle.

## 5. Reset Behavior

No reset. The arrays are initialized at elaboration from the `.mem` files
(`initial $readmemh`); in simulation they are X until the file is loaded.

## 6. Timing Characteristics

- Read latency: 1 clock.
- Throughput: one word per clock.
- Single clock domain.

## 7. Functional Description

`addr[11]` selects the bank: addresses 0–2047 read `lo_mem[addr[10:0]]`, and
addresses 2048–2528 read `hi_mem[addr[8:0]]` (of 512 entries, 481 used). The
bank select is registered alongside the data, so a mixed sequence is safe.

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- Maximum valid address is 2528; addresses 2529–4095 read unused/undefined
  locations.
- The high bank is 512 words but only 481 are loaded; do not rely on the rest.
- `$readmemh` paths are relative to the simulation working directory; synthesis
  relies on the Quartus memory-initialization flow.
- One-cycle read latency must be accounted for by the caller (as
  `conv_layer`'s issued-one-cycle-ahead scheme does).

## 11. Instantiation Template

```verilog
weight_rom u_wrom (
    .clk  (clk),
    .addr (addr),  // in  [11:0]
    .dout (dout)   // out [31:0]
);
```
