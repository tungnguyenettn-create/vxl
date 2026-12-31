# spi_collector_oversample

## 1. Module Overview

SPI-slave front end for the person-CNN input stream. It oversamples asynchronous
SPI signals with the 50 MHz system clock, decodes an 8-bit start header
followed by one 4-byte packet per pixel, checks framing and CRC-4, and emits
registered, `accept`-qualified pixel beats to `rx_buffer`. A repeated header
restarts the frame. Frame boundaries also come from each packet's own position
field. The master-facing busy line is `person_cnn_top`'s `busy` output; this
module reports any rejected packet or refused beat on the error outputs.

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
| `sck` | input | 1 | — | SPI clock, nominal 2.5 MHz, max 12.5 MHz, asynchronous |
| `mosi` | input | 1 | — | SPI MOSI, mode 0, MSB first |
| `cs` | input | 1 | — | Shared active-low chip select; 8 SCK = header, 32 SCK = packet |
| `accept` | input | 1 | — | Top-level stream-accept level (same net as `rx_buffer.accept`); beats are emitted only while high |
| `hdr_ok` | output | 1 | 0 | One-cycle pulse for an accepted `0xA5` header |
| `input_first` | output | 1 | 0 | Frame-start pulse, asserted only with the valid `(0,0)` pixel and `pixel_valid` |
| `input_last` | output | 1 | 0 | Frame-end pulse, asserted only with the valid `(63,63)` pixel and `pixel_valid` |
| `pixel_valid` | output | 1 | 0 | One-cycle pulse marking an accepted valid packet |
| `pixel` | output | `[3:0]` | 0 | Decoded pixel value |
| `pos_x` | output | `[5:0]` | 0 | Decoded pixel column |
| `pos_y` | output | `[5:0]` | 0 | Decoded pixel row |
| `err_pulse` | output | 1 | 0 | One-cycle pulse for any rejected, refused or protocol-error event |
| `err_code` | output | `[1:0]` | 0 | Error class, valid with `err_pulse`: `01` bad packet, `10` beat refused, `11` protocol/boundary error |
| `err_count` | output | `[7:0]` | 0 | Saturating count of error events |

## 4. Interface Protocol

### SPI side

Mode 0 (CPOL = 0, CPHA = 0), MSB first. `sck` idles low, `cs` idles high. A
frame starts with an 8-bit header `0xA5` in its own `cs`-low interval, followed
by 4096 pixel packets. Each pixel packet uses exactly 32 SCK cycles (4 bytes)
in one `cs`-low interval. MOSI is sampled on SCK rising edges. A partial
transaction is discarded when `cs` rises early; exactly 8 edges with byte
`0xA5` is an accepted header, and any other short transaction is a protocol
error. Extra SCK edges after bit 31 and before `cs` rises are ignored and
reported as a protocol error.

A repeated `0xA5` header while a frame is in progress aborts the current frame:
the packet counter resets and `hdr_ok` pulses, so the top restarts reception.
Pixel packets are accepted only after a header (`hdr_seen`); a packet sent
without a header is rejected.

Packet layout (bytes sent in order, MSB first; bit positions are the bit index
within each byte):

| Byte | Bit 7 | Bits 6:3 | Bits 2:0 | Meaning |
|------|-------|----------|----------|---------|
| 0 | `0` | `1`, pixel[3:0] → bits 5:2 | `10` (bits 1:0) | full layout `{2'b01, pixel[3:0], 2'b10}`: header `01`, pixel, tail `10` |
| 1 | `1` | `1`, pos_x[5:4] → bits 5:4 | pos_x[3:0] | full layout `{2'b11, pos_x[5:0]}`: header `11`, column |
| 2 | `0` | `0`, pos_y[5:4] → bits 5:4 | pos_y[3:0] | full layout `{2'b00, pos_y[5:0]}`: header `00`, row |
| 3 | bits 7:4 `1010` | bits 3:0 `crc4` | — | sync nibble `1010` plus CRC-4 |

Equivalently, byte 3 is `{4'b1010, crc4}`: **bits 7:4 = `1010`, bits 3:0 =
`crc4`**.

CRC-4: poly x^4+x+1 (tap word `4'h3`), init `4'hF`, MSB first over the 24
bits `{byte0, byte1, byte2}` (pixel, pos_x, pos_y with their headers and tail).
A packet is **valid** only if byte 0 header and tail, byte 1 header, byte 2
header, the `1010` sync nibble, and the CRC-4 match. ("Valid
packet" is the protocol term; it is unrelated to the `accept` input, which is
the downstream consumption condition.)

### FPGA pixel-beat side

`pixel_valid` is a one-cycle pulse. `pixel`, `pos_x`, `pos_y`, and the matching
frame flag are registered in the same cycle and remain stable until the next
accepted packet. `input_first` and `input_last` are asserted **only** in a
cycle where `pixel_valid` is high; both are 0 in every other cycle. `hdr_ok`
is a separate one-cycle pulse with no pixel beat.

`accept` is sampled in the cycle the 32nd bit is decoded:

- `accept = 1` and a header was seen: the beat is emitted (`pixel_valid = 1`).
- `accept = 1` but no header was seen: `err_pulse`/`err_code = 11` (protocol).
- `accept = 0`: no beat is emitted; `err_pulse`/`err_code = 10` report the
  refused beat.

The module does not generate a busy flag. `person_cnn_top` routes its own
`busy` output, which is high only during compute. Input acceptance is governed
by the top FSM: image states accept, compute and the post-readback guard do
not.

Event sequence for one packet:

| Event | State before | Action | State after |
|-------|--------------|--------|-------------|
| `cs_sync` low | `S_IDLE` | Clear bit counter and shift register | `S_RECV` |
| `sck_rise`, `bit_cnt` 0–30 | `S_RECV` | Shift `mosi_sync` into `sr_ff`, increment `bit_cnt` | `S_RECV` |
| `cs_sync` high before bit 31 | `S_RECV` | Abort, clear counter, `err_code = 11` | `S_IDLE` |
| `sck_rise`, `bit_cnt = 31` | `S_RECV` | Decode `{sr_ff[30:0], mosi_sync}`; apply valid/accept gate | `S_DONE` |
| `cs_sync` high | `S_DONE` | — | `S_IDLE` |
| `sck_rise` | `S_DONE` | Ignore data, `err_code = 11` | `S_DONE` |

Beat-level examples at the decode cycle (cycle N) and the following cycle
(N+1):

| Cycle | `accept` | packet valid | `pixel_valid` | `input_first` / `input_last` | `err_pulse` / `err_code` | Effect |
|-------|----------|--------------|---------------|------------------------------|--------------------------|--------|
| N | 1 | yes, `(0,0)` | 0 | 0 / 0 | 0 / 00 | Decode, register beat |
| N+1 | 1 | — | 1 | 1 / 0 | 0 / 00 | Frame starts |
| N | 1 | yes, `(63,63)` | 0 | 0 / 0 | 0 / 00 | Decode, register beat |
| N+1 | 1 | — | 1 | 0 / 1 | 0 / 00 | Frame ends |
| N | 0 | yes | 0 | 0 / 0 | 0 / 00 | Decode; beat refused |
| N+1 | 0 | — | 0 | 0 / 0 | 1 / 10 | Error visible, no beat |
| N | 1 | no | 0 | 0 / 0 | 0 / 00 | Decode; bad packet |
| N+1 | 1 | — | 0 | 0 / 0 | 1 / 01 | Error visible, no beat |

### Frame flags

`input_first` accompanies the accepted valid pixel at `pos_x = 0, pos_y = 0`.
`input_last` accompanies the accepted valid pixel at `pos_x = 63, pos_y = 63`.
A packet counter runs internally as a debug consistency check (see §10); it
does **not** define the frame.

## 5. Reset Behavior

Synchronous, active at `RS_LV` (`rst_n == RS_LV`). On reset the FSM enters
`S_IDLE`; the synchronizers, SCK history, bit counter, shift register, debug
packet counter, error counter, and all output registers reset to 0.

Every module in the design now uses the same synchronous, active-low reset,
sampled on the rising `clk` edge. Hold `rst_n` low for at least one `clk` edge.
`rst_n` is the fixed project port name regardless of `RS_LV` (`CodingStyle §1`);
with `RS_LV = 1` the name does not indicate polarity — the assertion condition
is `rst_n == RS_LV`.

## 6. Timing Characteristics

- Clock domain: single `clk` at 50 MHz. `sck`, `mosi`, and `cs` are
  asynchronous inputs synchronized through two flip-flops; they are not clock
  domains.
- Supported SCK: nominal 2.5 MHz, max 12.5 MHz (`clk / 4` at 50 MHz).
- Bit acquisition: one MOSI bit per detected SCK rising edge, 32 bits per
  packet.
- Decode timing: on the 32nd rising edge the module decodes
  `{sr_ff[30:0], mosi_sync}` in that same `clk` cycle and registers the result.
- Packet duration: 32 SCK cycles = 640 `clk` cycles = 12.8 µs at 2.5 MHz SCK.
- Full frame (4096 packets): 131072 SCK cycles = 52.43 ms at 2.5 MHz SCK.
- Output latency: `pixel_valid` is registered one `clk` after the synchronized
  32nd SCK rising edge; at most 4 `clk` cycles from the physical pin event,
  including two-flop synchronization and edge detection.
- Output pulse width: one `clk` cycle for `pixel_valid`, both flags, and
  `err_pulse`.
- Throughput: one accepted packet per 32 SCK cycles (≤ 78k packets/s at
  2.5 MHz); no back-pressure.

## 7. Functional Description

The module synchronizes `sck`, `mosi`, and `cs` through two flip-flops, detects
rising edges of the synchronized SCK, and shifts MOSI into a 32-bit register on
each detected edge while `cs` is low. After 32 bits it decodes the four bytes
and validates the fixed header/tail bits, the sync nibble, and the three
CRC-4.

A valid packet is emitted as a pixel beat only when `accept` is high. The beat
carries the decoded pixel and position and a position-derived frame flag:
`input_first` at `(0,0)`, `input_last` at `(63,63)`. Invalid packets, beats
refused because `accept` was low, partial packets aborted by `cs`, extra SCK
edges, and frame-boundary count mismatches all raise `err_pulse` with an
`err_code` and increment the saturating `err_count`. `cs` rising clears the
receive state and aborts a partial packet.

Because frame flags come from positions, a corrupted or lost packet leaves a
hole in its own frame and does not shift later frames. A lost `(0,0)` costs
that frame only; the next `(0,0)` resynchronizes.

## 8. Algorithm / FSM

| State | Encoding | Meaning |
|-------|----------|---------|
| `S_IDLE` | `2'd0` | CS high, no packet in progress |
| `S_RECV` | `2'd1` | CS low, shifting MOSI on SCK rising edges |
| `S_DONE` | `2'd2` | 32 bits received, waiting for CS high |

Binary encoding; reset state `S_IDLE`; next-state logic has a `default` arm that
recovers to `S_IDLE`.

```mermaid
stateDiagram-v2
    [*] --> S_IDLE
    S_IDLE --> S_RECV: cs_sync low
    S_RECV --> S_RECV: sck_rise & bit_cnt != 31
    S_RECV --> S_DONE: sck_rise & bit_cnt == 31
    S_RECV --> S_IDLE: cs_sync high (partial packet: err_code 11)
    S_DONE --> S_IDLE: cs_sync high
    S_DONE --> S_DONE: sck_rise (extra edge: err_code 11)
```

Packet decoding (after the 32nd shift, MSB-first bytes; `sr_next` is the shift
register with the just-sampled MOSI bit in bit 0):

| Field | Source bits | Check |
|-------|-------------|-------|
| byte 0 | `sr_next[31:24]` | `sr_next[31:30] == 2'b01`, `sr_next[25:24] == 2'b10` |
| pixel | `sr_next[29:26]` | — |
| byte 1 | `sr_next[23:16]` | `sr_next[23:22] == 2'b11` |
| pos_x | `sr_next[21:16]` | — |
| byte 2 | `sr_next[15:8]` | `sr_next[15:14] == 2'b00` |
| pos_y | `sr_next[13:8]` | — |
| byte 3 sync | `sr_next[7:4]` | `== 4'b1010` |
| crc4 | `sr_next[3:0]` | `== crc4({byte0, byte1, byte2})` |

## 9. Register Map

None.

## 10. Usage Constraints

- SCK must not exceed `clk / 4` (12.5 MHz at 50 MHz); 2.5 MHz is the operating
  point. A skewed duty cycle or large clock jitter eats the 4× oversampling
  margin.
- The master must keep `cs` low at least 5 `clk` cycles (100 ns at 50 MHz)
  before the first SCK rising edge and at least 3 `clk` cycles (60 ns) after the
  last falling edge, and must keep `cs` high at least 3 `clk` cycles between
  transactions so the synchronizers see the boundary.
- Exactly 8 SCK rising edges per header interval and 32 per packet interval.
- A header is accepted only in `T_IDLE` or `T_RX`. A new frame may start only
  when `spi_busy = 0`, `spi_result_ready = 0`, and the 100-clk guard has
  expired. `spi_busy` alone is not sufficient: it is low during `T_RX`, `T_RES`,
  and `T_GAP`.
- If a frame stalls, send a new `0xA5` header followed by the whole frame. The
  header resets the packet counter and pulses `hdr_ok`, which restarts
  `rx_buffer`; this is the only resynchronization path. A packet retransmitted
  without a header is rejected.
- `(0,0)` must be the first packet of a frame and `(63,63)` the last. Position
  flags assume raster order; a shuffled stream can assert `input_last` early.
  A frame with a missing or duplicated packet raises `err_code = 11` at
  `(63,63)`.
- The top must build a sticky per-frame `frame_err_ff` from `err_pulse` (set on
  any error during reception, cleared on the next accepted header) and pass it
  to `spi_result_sender` as `frame_err`, so the master learns the readback
  result is untrusted and retransmits the frame. Without it, a hole silently
  leaves the previous frame's pixel (or power-up garbage) and the CNN result
  looks valid.
- `busy` is a combinational `tstate` decode; the top registers it as
  `spi_busy` for the pad. Use `spi_busy` on the master side.
- `accept` must stay high for the whole frame. It is high only in `T_IDLE` and
  `T_RX`; during compute, result-pending, and the guard, the top masks the
  collector's `cs` high, so packets and headers are ignored without an error.
- A dropped pixel is not repaired by `rx_buffer`: it merges incoming nibbles
  against existing memory, so a hole leaves the previous frame's pixel in that
  location. The top should treat any `err_pulse` during reception as a reason
  to discard that frame and ask the master to retransmit.
- `pkt_cnt_ff` is a debug consistency check only. On `(0,0)` it must read 0 and
  on `(63,63)` it must read 4095; a mismatch raises `err_code = 11` (the frame
  had a hole or duplicate) but does not change the frame flags.
- `input_first` and `input_last` are single-cycle pulses, asserted only with
  `pixel_valid`; downstream logic must sample them with `clk`.
- `rst_n` is synchronous and active-low; hold it low for at least one `clk`
  edge. All modules in the design share this reset, so no reset synchronizer is
  required. The port name does not indicate polarity when `RS_LV = 1`.
- Integration: this module is a submodule of `person_cnn_top`. The top feeds it
  the shared `spi_cs` only in `T_IDLE`/`T_RX`, drives `accept` from the internal
  `rx_buffer.accept` net, uses `hdr_ok` to restart `rx_buffer` and as the
  frame-start pulse, and routes the beat outputs to the `rx_buffer` stream
  inputs. The master-facing busy pin is `spi_busy`, the registered copy of the
  top's `busy`; it is not a collector output. MISO is driven by
  `spi_result_sender`; this module never drives `miso`.

## 11. Instantiation Template

```verilog
spi_collector_oversample #(
    .RS_LV (0)
) u_spi_collector (
    .clk         (clk),          // in
    .rst_n       (rst_n),        // in
    .sck         (sck),          // in
    .mosi        (mosi),         // in
    .cs          (cs),           // in
    .accept      (accept),       // in
    .input_first (input_first),  // out
    .input_last  (input_last),   // out
    .pixel_valid (pixel_valid),  // out
    .pixel       (pixel),        // out [3:0]
    .pos_x       (pos_x),        // out [5:0]
    .pos_y       (pos_y),        // out [5:0]
    .err_pulse   (err_pulse),    // out
    .err_code    (err_code),     // out [1:0]
    .err_count   (err_count)     // out [7:0]
);
```
