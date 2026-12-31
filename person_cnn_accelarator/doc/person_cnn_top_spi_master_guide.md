# person_cnn_top — SPI Master Integration Guide

Single shared SPI slave port. One `spi_cs`. Image packets in, one 48-bit
result packet out.

## Wiring

```mermaid
graph LR
    subgraph MCU["SPI Master (MCU / CPU)"]
        M_SCK["SCK"]
        M_MOSI["MOSI"]
        M_MISO["MISO"]
        M_CS["CS (GPIO, active low)"]
        M_IRQ["IRQ input (GPIO)"]
        M_RDY["result_ready (GPIO, optional)"]
        M_PPL["people (GPIO, optional)"]
    end

    subgraph FPGA["person_cnn_top (SPI slave)"]
        F_SCK["spi_sck"]
        F_MOSI["spi_mosi"]
        F_MISO["spi_miso"]
        F_CS["spi_cs"]
        F_BUSY["spi_busy"]
        F_RDY["spi_result_ready"]
        F_PPL["people"]
    end

    M_SCK  --> F_SCK
    M_MOSI --> F_MOSI
    F_MISO --> M_MISO
    M_CS   --> F_CS
    F_BUSY --> M_IRQ
    F_RDY  --> M_RDY
    F_PPL  --> M_PPL
```

| FPGA port | Direction | Meaning |
|-----------|-----------|---------|
| `spi_sck` | in | Mode 0, MSB first |
| `spi_mosi` | in | Header / pixel packets |
| `spi_miso` | out | Result packet, zero otherwise |
| `spi_cs` | in | Active low, shared by both directions |
| `spi_busy` | out | Registered; high while the core computes, falling edge means result ready |
| `busy` | out | Combinational source of `spi_busy`; use `spi_busy` on a pad |
| `spi_result_ready` | out | Level: 48-bit packet is loaded and may be read |
| `people` | out | Person-detection result, held after compute |

Image transaction timing: CS low ≥ 5 `clk` (100 ns at 50 MHz) before the first
SCK edge, low ≥ 3 `clk` (60 ns) after the last edge, high ≥ 3 `clk` (60 ns)
between transactions. SCK ≤ `clk/4` (12.5 MHz).

## Protocol and interrupt flow

```mermaid
sequenceDiagram
    autonumber
    participant M as SPI Master
    participant F as person_cnn_top

    Note over M,F: Image upload, spi_busy = 0
    M->>F: CS low, 8 SCK, MOSI = 0xA5
    Note right of F: header accepted, rx_buffer restarts
    loop 4096 packets, raster order (0,0) ... (63,63)
        M->>F: CS low, 32 SCK, pixel packet
    end
    Note over F: last packet accepted, frame_ready
    F-->>M: spi_busy rises (IRQ line high)
    Note over F: CNN compute, spi_busy = 1
    F-->>M: spi_busy falls (IRQ edge = output done)
    Note over M: ISR waits for spi_result_ready = 1
    Note over F: T_RES, result_ready = 1 within 2 clk
    M->>F: CS low, exactly 48 SCK
    F-->>M: MISO {result[31:0], person, frame_err, 6'b0, CRC-8}
    Note over F: CS rises after bit 48, read_done
    Note over M,F: next header refused for 100 clk
    Note over M: after 100 clk, start the next image
```

Rules:

1. At startup, if `spi_result_ready = 1`, read and discard the stale result.
   The top is in `T_RES`; a header would be ignored.
2. Use the **falling edge of `spi_busy`** as an edge-triggered interrupt, or
   poll `spi_result_ready`. Do not poll `spi_busy == 0` right after the last
   packet: it is already low during `T_RX`.
3. In the ISR, wait for `spi_result_ready = 1` before pulling `spi_cs` low.
   The packet is loaded one to two `clk` after `spi_busy` falls.
4. Pull the **same `spi_cs`** low and clock exactly 48 bits. Do not start an
   image header in this transaction.
5. After the 48th rising edge, raise `spi_cs`. The top then enters a
   100-clk guard (`T_GAP`).
6. A second readback before the next image returns zeros; the packet is
   one-shot.
7. Do not send the next image header until 100 `clk` after the readback CS
   rise. Earlier headers are silently ignored.
8. A header is accepted only in `T_IDLE` and `T_RX`. In `T_RUN`, `T_DEC`,
   `T_RES`, and `T_GAP` the collector's CS is masked high: no error is raised
   and no frame starts. In `T_RES` the sender may treat the transaction as a
   short aborted read and keeps the pending packet. The only normal exit from
   `T_RES` is a complete read; reset also recovers.
9. Readback CRC-8 uses poly `8'h07`, init `8'hFF`. An all-zero frame is
   invalid, so a second read or a stuck-low MISO fails CRC. A real `D=0`
   packet carries `crc8 = 8'h39`.

## Timing after the last image packet

```mermaid
timeline
    title Readback timing, clk = 50 MHz
    0 clk : last pixel packet, CS rises
    +N clk : frame_ready, compute starts, spi_busy = 1
    +N + compute : spi_busy falls, T_RES, result_ready = 1 within 2 clk
    +2 clk : master may pull spi_cs low
    +48 SCK : readback complete, CS rises, read_done
    +100 clk : T_GAP ends, next header accepted
```

| Interval | Bound |
|----------|-------|
| Compute (`spi_busy` high) | 685,304 `clk` measured by `tb_top` for corner0; bench limit 800,000 |
| `spi_busy` fall to `result_ready` high | 2 `clk` |
| Readback length | exactly 48 SCK edges |
| Readback CS rise to next header accepted | at least 100 `clk` (2 us at 50 MHz) |

`N` is the time from the last packet's CS rise to the start of compute
(`frame_ready`). The 100-clk guard is measured from the readback CS rise,
not from `spi_busy` falling: that is the point where the result is safely
handled.

## Chip-select sequences

Image upload:

```text
CS:    __/‾‾\__/‾‾\__/‾‾\__ ... __/‾‾\__
SCK:    8     32    32         32
MOSI:  A5    pkt0  pkt1  ...  pkt4095
```

Result readback (one transaction, same CS):

```text
CS:    __/‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾\__
SCK:     48 rising edges
MISO:    {result[31:0], person, frame_err, 6'b0, CRC-8}
```
