# mem_t1

## 1. Module Overview

4096 × 6-bit activation RAM holding T1, the pooled output of the first
convolution layer, with one write and one registered read port. Sized to map
onto M9K blocks.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `we` | input | 1 | — | Write enable |
| `addr` | input | `[11:0]` | — | Write address (0–4095) |
| `din` | input | `[5:0]` | — | Write data |
| `rd_addr` | input | `[11:0]` | — | Read address (0–4095) |
| `dout` | output | `[5:0]` | — | Registered read data |

## 4. Interface Protocol

No handshake. Write on `we = 1`; read is issued every cycle and data appears
one clock later. A same-cycle same-address collision returns the pre-write
value.

## 5. Reset Behavior

No reset. Contents are undefined after power-up/reset until written.

## 6. Timing Characteristics

- Read latency: 1 clock.
- Throughput: one read and one write per clock.
- Single clock domain.

## 7. Functional Description

4096-entry RAM with a registered output, `ramstyle = "M9K"`.

## 8. Algorithm / FSM

No FSM.

## 9. Register Map

None.

## 10. Usage Constraints

- Contents undefined until written.
- Same-address read/write collision returns the old value.
- Read port is free-running; there is no read-enable.

## 11. Instantiation Template

```verilog
mem_t1 u_t1 (
    .clk     (clk),
    .we      (we),       // in
    .addr    (addr),     // in  [11:0]
    .din     (din),      // in  [5:0]
    .rd_addr (rd_addr),  // in  [11:0]
    .dout    (dout)      // out [5:0]
);
```
