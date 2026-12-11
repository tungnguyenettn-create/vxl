# mem_bank6

## 1. Module Overview

1024 × 9-bit single-clock memory bank with one write port and one registered
read port, sized to map onto one Altera M9K block. Three instances in
`person_cnn_top` hold the packed 4-bit input image / L0 ring (phase 1) and the
L2/L3 rings (phase 2). The ninth bit carries a 6-bit activation plus 3 pad bits,
or two packed image pixels depending on the phase.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `we` | input | 1 | — | Write enable |
| `addr` | input | `[9:0]` | — | Write address (0–1023) |
| `din` | input | `[8:0]` | — | Write data |
| `rd_addr` | input | `[9:0]` | — | Read address (0–1023) |
| `dout` | output | `[8:0]` | — | Registered read data |

## 4. Interface Protocol

No handshake. Writes occur on `clk` when `we = 1`. Reads are synchronous
(address registered, data available one clock later); there is no read-enable,
so a read is issued every cycle. When `rd_addr` equals `addr` in a write cycle,
`dout` returns the pre-write contents (read-before-write).

## 5. Reset Behavior

No reset. Memory contents are X/undefined until written; `dout` likewise.

## 6. Timing Characteristics

- Read latency: 1 clock.
- Throughput: one read per clock, one write per clock (independent ports).
- Single clock domain.

## 7. Functional Description

A 1024-entry, 9-bit RAM with a registered output register, written so Quartus
infers an M9K block (`ramstyle = "M9K"`).

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- Contents after reset are undefined; every location must be initialized by the
  system before it is read meaningfully.
- One read and one write may occur in the same cycle, but a same-address
  collision returns the old value.
- `dout` always reflects the read issued in the previous cycle; there is no
  way to suppress a read.

## 11. Instantiation Template

```verilog
mem_bank6 u_bank (
    .clk     (clk),
    .we      (we),       // in
    .addr    (addr),     // in  [9:0]
    .din     (din),      // in  [8:0]
    .rd_addr (rd_addr),  // in  [9:0]
    .dout    (dout)      // out [8:0]
);
```
