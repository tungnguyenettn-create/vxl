# spi_result_sender — Requirement

## GOALS

Return the CNN result of `person_cnn_top` to the SPI master over MISO.
The FPGA is the SPI slave; the master owns SCK and CS. SCK is oversampled
at 50 MHz (never used as a clock), same as `spi_collector_oversample`.
The module is a submodule of `person_cnn_top`; top-level wiring is owned
by `varch`.

## Resolved Interface Decisions

SPI mode 0 (CPOL = 0, CPHA = 0), MSB first. The master samples MISO on the
rising edge of SCK. The module shifts out the next bit on the synchronized
SCK rising strobe, so MISO is stable well before the following rising edge.
The MSB is already on `miso` before the first SCK edge (preloaded).

A read transaction is one CS-low interval with exactly 48 SCK cycles on the
same `cs` net used for image upload. The top routes `cs` to this module only
while it expects a readback.
`result_ready` is a level output: set when the result is loaded, cleared when
a complete 48-bit read finishes (CS rises) or on the next frame start.
`read_done` pulses for one cycle at that completion point; the packet is
one-shot, so a second read returns zero.
The result registers are copied into the TX shift register only while CS is
high, so the content cannot change during a transaction.

## Packet Format

| Byte | Content |
|------|---------|
| 0-3  | `result[31:0]`, byte 0 = `result[31:24]` |
| 4    | `{person, frame_err, 6'b0}` |
| 5    | `crc8` |

`crc8` = CRC-8 (poly x^8+x^2+x+1, init 8'hFF, MSB first) over the 40 bits
`{result[31:0], person, frame_err, 6'b0}`. The master recomputes it and
discards the packet on mismatch. The nonzero init makes an all-zero 48-bit
frame invalid, so a repeated read or a stuck-low MISO cannot pass as a packet;
a real `D=0` packet carries `crc8 = 8'h39`.

After the 48th bit, `miso` drives 0 until CS rises.

## Interface

```verilog
module spi_result_sender #(parameter RS_LV = 0) (
    input  wire        clk,          // 50 MHz
    input  wire        rst_n,
    input  wire        sck,          // async, <= clk/8 during readback
    input  wire        cs,           // shared async active-low chip select
    input  wire        frame_start,  // one-cycle pulse at a new image header
    input  wire        result_valid, // 1-cycle pulse from the CNN
    input  wire [31:0] result,
    input  wire        person,
    input  wire        frame_err,
    output reg         miso,
    output reg         result_ready, // level, to master GPIO
    output reg         read_done     // 1-cycle pulse after a complete read
);
```

## Integration Constraints

SCK must not exceed clk/8 (6.25 MHz at 50 MHz) during readback; recommended 2.5 MHz.
CS must be low >= 5 clk before the first SCK rising edge and stay low >= 3
clk after the last one. The master must read only while `result_ready = 1`,
which the top advertises after `busy` falls.
A transaction aborted by CS rising before bit 48 is discarded; `result_ready`
stays 1 and the master may read again. After a complete read the top holds
all SPI input off for 100 clk.