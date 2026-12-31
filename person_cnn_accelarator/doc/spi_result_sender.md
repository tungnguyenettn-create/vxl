# spi_result_sender

## 1. Module Overview

SPI-slave readback front end for the person-CNN result. It latches a 32-bit
result, a person flag and a sticky per-frame error flag, builds a 48-bit packet
with CRC-8, and shifts it out on `miso` while the master holds the shared
chip select `cs` low. A complete read consumes the packet and pulses
`read_done`; a second read returns zero. The module oversamples the
asynchronous SPI pins with the 50 MHz system clock and is instantiated inside
`person_cnn_top`.

## 2. Parameters

| Parameter | Default | Legal Range | Description |
|-----------|---------|-------------|-------------|
| `RS_LV` | 0 | 0, 1 | Reset active level; reset is asserted while `rst_n == RS_LV`. Default 0 means active-low. |

No cross-parameter constraints.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | FPGA system clock, 50 MHz |
| `rst_n` | input | 1 | — | Synchronous reset, asserted when equal to `RS_LV` |
| `sck` | input | 1 | — | SPI clock, asynchronous, ≤ `clk/8` (6.25 MHz at 50 MHz); 2.5 MHz recommended |
| `cs` | input | 1 | — | Shared active-low chip select, asynchronous |
| `frame_start` | input | 1 | — | One-cycle pulse at the start of a new image frame |
| `result_valid` | input | 1 | — | One-cycle pulse: a new CNN result is available |
| `result` | input | `[31:0]` | — | CNN result word |
| `person` | input | 1 | — | Person-detection flag |
| `frame_err` | input | 1 | — | Sticky per-frame error flag from the collector's error events |
| `miso` | output | 1 | 0 | SPI data, mode 0, MSB first |
| `result_ready` | output | 1 | 0 | Packet available / master may read; level |
| `read_done` | output | 1 | 0 | One-cycle pulse after a complete 48-bit read |

## 4. Interface Protocol

**SPI side.** Mode 0 (CPOL = 0, CPHA = 0), MSB first. `sck` idles low, `cs`
idles high. The master reads only while `result_ready = 1`. A read transaction
is one `cs`-low interval with exactly 48 SCK cycles: `cs` falls at least
5 `clk` cycles before the first SCK rising edge, 48 bits are clocked, and
`cs` stays low at least 3 `clk` cycles after the last rising edge. The master
samples `miso` on SCK rising edges. After the 48th bit, `miso` drives 0 until
`cs` rises.

**Packet format** (48 bits, MSB first):

| Bits | Content |
|------|---------|
| 47:16 | `result[31:0]` |
| 15 | `person` |
| 14 | `frame_err` |
| 13:8 | 6'b0 reserved |
| 7:0 | `crc8` |

Byte view:

| Byte | Content |
|------|---------|
| 0 | `result[31:24]` |
| 1 | `result[23:16]` |
| 2 | `result[15:8]` |
| 3 | `result[7:0]` |
| 4 | `{person, frame_err, 6'b000000}` |
| 5 | `crc8` |

`crc8` = CRC-8, polynomial x^8+x^2+x+1 (tap word `8'h07`), init `8'hFF`, MSB
first, computed over the 40 bits `{result[31:0], person, frame_err, 6'b0}`. The
master recomputes it and discards the packet on mismatch. Because the init is
nonzero, an all-zero 48-bit frame is invalid: a second read or a stuck-low
MISO fails CRC. A real `D=0` packet carries `crc8 = 8'h39`. `frame_err = 1` means
the pixel frame that produced this result had at least one collector error
(rejected/refused packet or a frame-boundary mismatch); the result is
untrustworthy and should trigger a frame retransmit.

**Result handshake.** `result_valid` is a one-cycle input pulse. It is latched
into an internal pending register. The packet is built (`tx_ff`) only while
`cs` is high; `result_ready` is asserted when `tx_ff` holds a complete
packet. A complete 48-bit read clears `result_ready`, clears `tx_loaded`, and
pulses `read_done`. A second read returns zero. An aborted read (CS rising
before bit 48) keeps the packet and `result_ready`, so the master may retry.
`frame_start` (accepted header) clears `result_ready`, `tx_loaded`, and any
pending result.

Event sequence for one readback:

| Event | State before | Action | State after |
|-------|--------------|--------|-------------|
| `result_valid`, `cs_sync` high | `S_IDLE` | CRC + load `tx_ff`, set `result_ready` | `S_IDLE` |
| `cs_sync` low, `tx_loaded` | `S_IDLE` | Clear bit counter, preload `miso` with bit 47 | `S_SHIFT` |
| `sck_rise`, bit 0–46 | `S_SHIFT` | Shift `tx_ff`, drive next bit, increment counter | `S_SHIFT` |
| `sck_rise`, bit 47 | `S_SHIFT` | Drive `miso = 0` | `S_DONE` |
| `cs_sync` high | `S_SHIFT` | Abort; keep packet and `result_ready` | `S_IDLE` |
| `cs_sync` high | `S_DONE` | Complete; clear `result_ready`/`tx_loaded`, pulse `read_done` | `S_IDLE` |
| `frame_start` | any | Clear `result_ready`, `tx_loaded`, pending result | unchanged |

Beat-level example:

| Cycle | `cs_sync` | `sck_rise` | `bit_cnt` | `miso` | `result_ready` | State after |
|-------|-----------|------------|-----------|--------|----------------|-------------|
| N | 0 | 0 | 0 | `tx[47]` | 1 | `S_SHIFT` |
| N+k | 0 | 1 | 0 | `tx[46]` (next bit) | 1 | `S_SHIFT` |
| ... | | | | | | |
| N+m | 0 | 1 | 47 | 0 | 1 | `S_DONE` |
| M | 1 | — | 47 | 0 | 1 | `S_IDLE` |
| F | — | — | — | 0 | 0 | `S_IDLE` (`frame_start`) |

## 5. Reset Behavior

Synchronous, active at `RS_LV` (`rst_n == RS_LV`). On reset the FSM enters
`S_IDLE`; the synchronizers, SCK history, bit counter, result latch, pending
flag, TX register, `tx_loaded`, `miso`, and `result_ready` reset to 0.

## 6. Timing Characteristics

- Clock domain: single `clk` at 50 MHz. `sck` and `cs` are asynchronous
  inputs synchronized through two flip-flops.
- Supported SCK: ≤ `clk/8` (6.25 MHz at 50 MHz); 2.5 MHz recommended.
- Transaction: 48 SCK cycles. 19.2 µs at 2.5 MHz.
- MISO timing: bit 47 is preloaded after `cs_sync` falls; each later bit is
  registered on the detected SCK rising edge, 2–3 `clk` after the physical edge
  and at least 5 `clk` before the next edge.
- `result_valid` to `result_ready`: 1 `clk` when `cs` is high; deferred until
  the current readback ends and `cs` returns high otherwise.
- `result_ready` clear: one `clk` after a complete 48-bit read (`read_done`),
  or on `frame_start`.
- Throughput: one 48-bit readback per result; a second read returns zero.

## 7. Functional Description

The module synchronizes `sck` and `cs` through two flip-flops and detects
rising edges of the synchronized SCK. A one-cycle `result_valid` latches
`{frame_err, person, result}` into an internal pending register. While `cs`
is high, a pending result is expanded into the 48-bit packet
`{result, person, frame_err, 6'b0, crc8}`, loaded into the TX shift register,
and announced on `result_ready`.

When the master lowers `cs`, the FSM copies the stored packet into a
per-transaction shift register, preloads `miso` with the packet MSB, and shifts
the remaining bits out on SCK rising edges. After 48 bits `miso` is held
at 0. A complete read (CS rising in `S_DONE`) consumes the packet: `read_done`
pulses, `result_ready` clears, `tx_loaded` clears, and a second read returns
zero. An early `cs` high aborts the transaction but keeps the packet available,
so the master may retry. `frame_start` also invalidates the result.

## 8. Algorithm / FSM

| State | Encoding | Meaning |
|-------|----------|---------|
| `S_IDLE` | `2'd0` | `cs` high; packet may be loaded |
| `S_SHIFT` | `2'd1` | `cs` low; shifting on SCK rising edges |
| `S_DONE` | `2'd2` | 48 bits sent; `miso` 0 until `cs` rises |

Binary encoding; reset state `S_IDLE`; next-state logic has a `default` arm that
recovers to `S_IDLE`.

```mermaid
stateDiagram-v2
    [*] --> S_IDLE
    S_IDLE --> S_SHIFT: cs_sync low & tx_loaded
    S_IDLE --> S_IDLE: cs_sync low & !tx_loaded (miso 0)
    S_SHIFT --> S_SHIFT: sck_rise & bit_cnt != 47
    S_SHIFT --> S_DONE: sck_rise & bit_cnt == 47
    S_SHIFT --> S_IDLE: cs_sync high (abort, packet kept)
    S_DONE --> S_IDLE: cs_sync high (complete, read_done, clear)
    S_DONE --> S_DONE: sck_rise (ignored)
```

CRC-8 (P14): for each bit of `{result[31:0], person, frame_err, 6'b0}` from MSB
to LSB, shift the 8-bit remainder left and XOR the tap word when the shifted-out
MSB XOR the data bit is 1. Init `8'hFF`, tap `8'h07`.

## 9. Register Map

None.

## 10. Usage Constraints

- SCK must not exceed `clk/8` (6.25 MHz at 50 MHz); 2.5 MHz is recommended.
- The master must read only while `result_ready = 1`.
- `cs` must be low at least 5 `clk` cycles before the first SCK rising edge
  and at least 3 `clk` cycles after the last rising edge. Exactly 48 SCK cycles
  per `cs`-low interval.
- `result_valid` must be a one-cycle pulse; `result`, `person`, and `frame_err`
  must be stable in that cycle. `result_valid` must be generated one cycle
  after the `people`/`D` registers update (see integration below); an untimed
  `result_valid` in the `T_DEC` cycle latches the previous frame's `person`.
- A result arriving during a readback is latched but not loaded until the
  transaction ends and `cs` returns high.
- An aborted transaction (`cs` high before bit 48) leaves `result_ready = 1`
  and the packet intact; the master may retry.
- A completed read clears `result_ready` and pulses `read_done`; the packet is
  consumed and a second read returns zero. A CRC failure must be recovered by
  re-running the frame, not by rereading.
- `frame_start` clears `result_ready` and any pending result. The top asserts
  it on an accepted `0xA5` header.
- `result_ready` is **not** a "not busy" signal for the next image frame; that
  is `spi_busy`. After reset both are 0. If `result_ready` is 1 at startup, the
  top is in `T_RES`; consume that result before sending a header.
- Integration: this module is a submodule of `person_cnn_top`. The top wires
  `frame_start` from the accepted header, `cs` from the shared `spi_cs` (routed
  only in `T_RES`), `result` from `fc_D`, `person` from `people` with
  `result_valid` delayed one cycle, and `frame_err` from a sticky top register
  set by collector `err_pulse`. `read_done` returns to the top FSM.
- `miso` is driven by this module. The collector has no MISO driver.

## 11. Instantiation Template

```verilog
spi_result_sender #(
    .RS_LV (0)
) u_spi_tx (
    .clk          (clk),                // in
    .rst_n        (rst_n),              // in
    .sck          (spi_sck),            // in
    .cs           (spi_cs_gated),       // in, shared CS routed in T_RES
    .frame_start  (core_frame_start),   // in
    .result_valid (core_result_valid),  // in
    .result       (core_result),        // in  [31:0]
    .person       (core_person),        // in
    .frame_err    (core_frame_err),     // in
    .miso         (spi_miso),           // out
    .result_ready (spi_result_ready),   // out
    .read_done    (core_read_done)      // out
);
```
