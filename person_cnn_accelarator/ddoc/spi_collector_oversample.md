# spi_collector_oversample — Requirement

## GOALS

- Adapt an SPI slave stream into the pixel stream consumed by `rx_buffer`.
- SPI master SCK runs at 2.5 MHz nominal (max `clk/4` = 12.5 MHz); the FPGA
  clock runs at 50 MHz.
- Oversample SCK and MOSI; use two flip-flops per asynchronous input for
  metastability protection.
- The module is a submodule of `person_cnn_top`; top-level wiring is owned by
  `varch`.

## Resolved Interface Decisions

- `sck` is a module input; `cs` (active-low) frames every transaction and
  resets the bit counter. `miso` is unused.
- An image frame starts with an 8-bit header `0xA5` in its own CS-low
  interval. A valid header asserts `hdr_ok` for one cycle and arms packet
  acceptance. Pixel packets sent before a header are rejected.
- A repeated `0xA5` header during a frame restarts the frame: it resets the
  packet counter, re-arms `hdr_seen`, and pulses `hdr_ok` for `rx_buffer`.
- `hdr_ok` is gated by `accept`; a header received while `accept` is low is
  refused and reported as an error.
- SPI mode 0 (CPOL = 0, CPHA = 0), MSB first. MOSI is sampled on the rising
  edge of SCK; SCK idles low, CS idles high.
- The parity byte carries even parity per field: each parity bit is the XOR of
  its raw field bits.
- Frame flags are packet-count based: the first accepted packet of a frame
  asserts `input_first`; the 4096th accepted packet asserts `input_last`.
- The module does not output `accept`; `accept` is an input of `rx_buffer`
  driven by `person_cnn_top`.

## Clocking

| Signal | Rate | Notes |
|--------|------|-------|
| `clk` | 50 MHz | FPGA system clock |
| `sck` | 2.5 MHz nominal, ≤ 12.5 MHz | Asynchronous SPI clock; 4× oversampled |

The SPI inputs are asynchronous to `clk` and pass through two-flop
synchronizers (`CodingStyle §15`). SCK is consumed as an oversampled signal
with a rising-edge strobe (`DesignPatterns P7`); it is not used as a clock.

## Packet Format

SCK sends 4 bytes per pixel, MSB first, while CS is low. One CS-low interval
carries exactly one packet.

| Byte | Layout | Meaning |
|------|--------|---------|
| 0 | `{2'b01, pixel[3:0], 2'b10}` | header `01`, pixel, tail `10` |
| 1 | `{2'b11, pos_x[5:0]}` | header `11`, column |
| 2 | `{2'b00, pos_y[5:0]}` | header `00`, row |
| 3 | `{5'b10101, par_pixel, par_pos_x, par_pos_y}` | sync nibble, three parity bits |

Byte 0 header is `{2'b01}` and tail is `{2'b10}`: `{2'b01, pixel[3:0], 2'b10}`.
Byte 1 header is `{2'b11}`: `{2'b11, pos_x[5:0]}`. Byte 2 header is `{2'b00}`:
`{2'b00, pos_y[5:0]}`. Byte 3 is `{5'b10101, par_pixel, par_pos_x, par_pos_y}`
where `par_pixel = ^pixel`, `par_pos_x = ^pos_x`, `par_pos_y = ^pos_y`.

A packet is accepted only when both headers, the tail, the `10101` sync nibble,
and all three even-parity bits match. An invalid packet produces no pixel and
does not advance the frame counter.

## Interface

```verilog
module spi_collector_oversample #(
    parameter RS_LV = 0
) (
    input  wire       clk,          // FPGA clock, 50 MHz
    input  wire       rst_n,        // synchronous reset, asserted when == RS_LV
    input  wire       sck,          // SPI clock, 2.5 MHz nominal, asynchronous
    input  wire       mosi,         // SPI data, mode 0, MSB first
    input  wire       cs,           // active-low chip select, frames one transaction
    input  wire       accept,       // top accepts input (T_IDLE or T_RX)

    output reg        hdr_ok,       // one-cycle pulse for an accepted 0xA5 header
    output reg        input_first,  // frame-start flag, with first accepted pixel
    output reg        input_last,   // frame-end flag, with 4096th accepted pixel
    output reg        pixel_valid,  // one-cycle pulse for a valid packet
    output reg  [3:0] pixel,        // decoded pixel
    output reg  [5:0] pos_x,        // decoded column
    output reg  [5:0] pos_y         // decoded row
);
```

## Functional Description

Synchronize `sck`, `mosi`, and `cs` through two flip-flops each. Detect rising
edges of the synchronized SCK as a one-cycle strobe. While CS is low, shift
MOSI into a 32-bit register on each strobe and count bits 0–31.

On the 32nd strobe, decode the four bytes, check the header/tail bits, the
`10101` sync nibble, and the three even-parity bits. If the packet is valid,
register `pixel`, `pos_x`, `pos_y`, assert `pixel_valid` for one `clk` cycle,
and register the frame flags from a 12-bit packet counter: `input_first` when
the counter is 0, `input_last` when it is 4095. The counter increments per
accepted packet and wraps at 4096.

Header decoding: when CS rises while a transaction is in progress with
exactly 8 SCK edges and the captured byte is `0xA5`, `hdr_ok` pulses, the
packet counter resets to 0, and `hdr_seen` is set. Any other short
transaction is a protocol error. `hdr_seen` is cleared on an accepted
`input_last`, so the next frame must send a new header. A valid packet is
accepted only while both `accept` and `hdr_seen` are high.

CS high resets the bit counter to 0 and aborts any partial packet. The FSM
enters a done state after 32 bits and returns to idle when CS rises.

## Integration Constraints

- `person_cnn_top` must instantiate this module and drive `rx_buffer`'s stream
  inputs from its registered outputs. Top wiring is a `varch` responsibility.
- The SPI master must keep CS low for at least 3 `clk` cycles before the first
  SCK rising edge and after the last falling edge, so the two-flop synchronizers
  and CS framing are settled.
- SCK must not exceed `clk / 4` (12.5 MHz at 50 MHz).
- There is no back-pressure. The master must send a frame only while
  `person_cnn_top` is not busy; packets sent while `accept` is low are dropped
  by `rx_buffer`.
- A dropped or corrupted packet stalls the 4096-packet frame counter, so every
  packet of a frame must be delivered intact.
