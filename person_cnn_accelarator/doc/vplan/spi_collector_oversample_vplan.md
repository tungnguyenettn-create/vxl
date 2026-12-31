# spi_collector_oversample verification plan

## 1. Block structure

`rtl/spi_collector_oversample.v` is a single-module SPI mode-0 slave front end
for `rx_buffer`; it has no submodules. It oversamples `sck`, `mosi`, and `cs`
with the 50 MHz system clock, decodes an 8-bit start header (`HDR_VAL = 8'hA5`)
in its own CS-low interval, then one 32-bit packet per pixel in subsequent
CS-low intervals.

Storage and control:

- `state_ff[1:0]`: `S_IDLE=0`, `S_RECV=1`, `S_DONE=2`.
- `bit_cnt_ff[5:0]` counts SCK rising edges (0..31); `sr_ff[31:0]` is the
  receive shift register.
- `hdr_seen_ff`: a start header was accepted for the current frame.
- `pkt_cnt_ff[11:0]`: debug frame-position counter; expected 4095 at the last
  pixel.
- Two-stage synchronizers: `sck_meta_ff/sck_sync_ff/sck_prev_ff`,
  `mosi_meta_ff/mosi_sync_ff`, `cs_meta_ff/cs_sync_ff`.
- `err_count[7:0]` saturates at `ERR_MAX = 8'd255`.

Packet layout as decoded:

- `sr_next[31:30] = 2'b01`, `sr_next[25:24] = 2'b10`,
  `sr_next[23:22] = 2'b11`, `sr_next[15:14] = 2'b00`.
- `sr_next[7:4] = 4'b1010` (sync nibble); `sr_next[3:0]` = CRC-4 over the
  upper 24 bits (poly `4'h3`, init `4'hF`).
- Fields: pixel `sr_next[29:26]`, `pos_x sr_next[21:16]`,
  `pos_y sr_next[13:8]`.

FSM: `S_IDLE` waits for CS low; `S_RECV` shifts on every SCK rising edge;
on edge 31 it transitions to `S_DONE`; `S_DONE` returns to `S_IDLE` on CS high.
A CS rise during `S_RECV` aborts the transaction. Any SCK edge in `S_DONE` is a
protocol error.

Clock/reset: rising-edge `clk`; **synchronous active-low** reset controlled by
parameter `RS_LV = 0`. The SPI pins are asynchronous and pass through two
flops; no reset is applied to the external SPI source.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | FPGA system clock, 50 MHz |
| `rst_n` | 1 | input | Synchronous reset, active when `== RS_LV` (0) |
| `sck` | 1 | input | SPI clock, nominal 2.5 MHz, stated max 12.5 MHz |
| `mosi` | 1 | input | SPI data, mode 0, MSB first |
| `cs` | 1 | input | Active-low chip select, frames one packet |
| `accept` | 1 | input | Top stream-accept level, same net as `rx_buffer.accept` |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `hdr_ok` | 1 | output reg | One-cycle pulse for an accepted start header |
| `input_first` | 1 | output reg | Frame-start pulse, only with valid `(0,0)` |
| `input_last` | 1 | output reg | Frame-end pulse, only with valid `(63,63)` |
| `pixel_valid` | 1 | output reg | One-cycle pulse for an accepted valid pixel packet |
| `pixel` | 4 | output reg | Decoded pixel value |
| `pos_x` | 6 | output reg | Decoded pixel column |
| `pos_y` | 6 | output reg | Decoded pixel row |
| `err_pulse` | 1 | output reg | One-cycle pulse for an error |
| `err_code` | 2 | output reg | `01` bad packet, `10` refused, `11` protocol |
| `err_count` | 8 | output reg | Saturating error-event counter |

## 4. Testbench and helper functions

Existing bench: `tb/spi_collector_oversample/tb_spi_collector_oversample.sv`
(570 lines), run with `make` in that directory (Verilator `--binary --timing`).
It has no scoreboard module; it drives a mode-0 master BFM at 2.5 MHz
(`SCK_HALF = 200000` ps, `CLK_HALF = 10000` ps) and checks DUT outputs.

| Helper | Location | Purpose |
|--------|----------|---------|
| Output monitor | `tb/spi_collector_oversample/tb_spi_collector_oversample.sv:77` | Captures last beat, error code, `beat_count`, `hdr_count` |
| `spi_begin` / `spi_end` | `...:111` / `...:139` | CS setup and hold/gap (>= 4-5 `clk`) |
| `spi_bit` | `...:118` | One mode-0 bit: MOSI setup, rising edge, falling edge |
| `spi_extra_edge` | `...:129` | 33rd rising edge after a 32-bit word |
| `spi_word` | `...:147` | 32-bit word in one CS-low interval |
| `spi_header` | `...:159` | 8-bit `0xA5` header in one CS-low interval |
| `spi_word_partial` | `...:169` | Send only the first `nbits` of a word |
| `spi_word_extra` | `...:181` | 32 bits plus one extra SCK edge |
| `crc4` | `...:194` | CRC-4 reference, poly `4'h3`, init `4'hF` |
| `mk_word(p,x,y)` | `...:212` | Builds a correct packet, including sync nibble and CRC-4 |
| `send_pkt` | `...:225` | `spi_word(mk_word(...))` |
| `do_reset` / `clear_caps` | `...:237` / `...:250` | Reset DUT; clear monitor captures |
| `chk_hdr` | `...:261` | Expects exactly one `hdr_ok` pulse |
| `chk_beat` | `...:277` | Waits for `pixel_valid`, checks pixel/x/y/first/last |
| `chk_err` | `...:308` | Waits for `err_pulse`, checks `err_code` |
| `chk_no_beat` / `chk_no_err` | `...:332` / `...:347` | Assert absence of a beat/error |
| `chk_err_count` | `...:362` | Checks the saturating error count |
| Watchdog | `...:562` | 100 ms timeout prints `[FINISH] FAIL` |

Planned additions: an `err_count` saturation driver, an SCK generator with a
20 ns half-period (12.5 MHz), a header-injection helper for repeated-header
tests, and `chk_pkt_cnt` to observe the internal counter through a hierarchical
reference (or infer it from boundary errors).

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| C1 | implemented | Reset, release, `accept=1` (`...:390`) | All outputs 0; `err_count=0` | Reset state |
| C2 | implemented | Header `0xA5`, then valid `(0,0)` pixel `4'h5` (`...:399`) | One `hdr_ok`; beat with `input_first=1`; no error | Frame start |
| C3 | implemented | Valid interior `(10,20)` packet (`...:408`) | Beat with both frame flags 0; no error | Interior packet |
| C4 | implemented | Valid `(63,63)` packet (`...:415`) | Beat with `input_last=1`; `err_code=11` because `pkt_cnt != 4095` | Short frame boundary |
| C5 | implemented | Valid packet with CRC-4 bit inverted (`...:423`) | No beat; `err_code=01`; `err_count` +1 | CRC-4 failure |
| C6 | implemented | Valid packet with byte-0 header bit flipped (`...:432`) | No beat; `err_code=01`; `err_count` +1 | Header field failure |
| C7 | implemented | Valid packet with sync nibble bit flipped (`...:441`) | No beat; `err_code=01`; `err_count` +1 | Sync nibble failure |
| C8 | implemented | `accept=0` during a valid interior packet (`...:450`) | No beat; `err_code=10`; `err_count` +1 | Refused beat |
| C10 | implemented | CS raised after 16 bits (`...:461`) | No beat; `err_code=11`; `err_count` +1 | Aborted short packet |
| C11 | implemented | Header, then 32 bits plus one extra SCK edge (`...:469`) | Beat once; `err_code=11`; count +1 | Extra SCK edge |
| C12 | implemented | Header, `(0,0)`, corrupted interior, `(63,63)`, new header + `(0,0)` (`...:479`) | Corrupt packet dropped; last beat with `err_code=11`; new frame beats with `input_first` | Resynchronization |
| C13 | implemented | Header, then 4096 valid packets raster order (`...:502`) | 4096 beats; first/last flags; `err_count=0` | Full frame |
| C14 | implemented | Header, 64 valid packets at `y=7` (`...:518`) | 64 beats; no error | Back-to-back throughput |
| C15 | implemented | Valid `(0,0)` without header, then header + same packet (`...:536`) | First rejected `err_code=11`; second beats with `input_first` | Header required |
| C16 | planned | Header, then 300 CRC-corrupt packets | `err_count` stops at `8'd255`; later errors do not wrap | Saturating counter |
| C17 | planned | One full frame at `SCK_HALF = 40000` ps (12.5 MHz) | Same beats and no errors as C13 | Maximum stated SCK |
| C18 | planned | Header, 10 packets, repeated header, then `(0,0)` | `hdr_ok` again; `pkt_cnt` restarts; `(0,0)` emits `input_first` with no boundary error | Repeated header mid-frame |
| C19 | planned | Header `0xA5` sent while `accept=0` | No `hdr_ok`; `err_code=10`; `err_count` +1 | Refused header |
| C20 | planned | Header `0x5A` (wrong value) in one CS-low interval | No `hdr_ok`; `err_code=11`; count +1 | Invalid header value |
| C21 | planned | Header, then an interior packet `(1,1)` before `(0,0)` | Interior beat has no `input_first`; later `(0,0)` raises `err_code=11` | First packet not at `(0,0)` |
| C22 | planned | CS abort after 0, 8, 16, and 31 SCK edges | Each abort emits `err_code=11` with no beat | Abort at several bit counts |

## 6. Corner cases

- A transaction shorter than 32 bits: CS rise in `S_RECV` aborts the packet.
  Exactly 8 bits with value `0xA5` is a header; any other short transaction is
  a protocol error.
- A 32-bit packet with a correct CRC but no preceding header is rejected with
  `err_code=11`; a repeated header while a frame is open restarts the frame and
  is accepted only when `accept=1`.
- `accept=0` at the 32nd edge: the packet is dropped and reported as refused
  (`10`), not silently lost.
- `(0,0)` when `pkt_cnt != 0` and `(63,63)` when `pkt_cnt != 4095` each raise a
  boundary error; the pixel beat is still emitted. A 33rd SCK edge in one
  CS-low interval gets `err_code=11` without duplicating the decoded beat.
- `err_count` saturation at 255: the increment is gated by `err_count != ERR_MAX`.
- Two-stage synchronizers: SCK high/low phases must each span at least one
  `clk`; the stated 12.5 MHz maximum is only 4 `clk` per SCK period.
- Frame start/end flags come from packet position, not an internal pixel
  counter, so a dropped interior packet shows up only as a boundary mismatch.

## 7. Waveform debug

The standalone bench now carries `TB_WAVE` and the Makefile has a `wave`
target that rebuilds with `--trace`:

```
make -C tb/spi_collector_oversample wave
```

Default dump: `tb/sv/waves/tb_spi_collector_oversample.vcd` (written from the
project root). Override with:

```
make -C tb/spi_collector_oversample wave ARGS="+WAVEFILE=/tmp/collector.vcd"
```

The module also runs inside `person_cnn_top`, so the integrated bench is
available with `cd tb/sv && make vlwave-tb_spi_e2e ARGS="+WAVE=1"`.
Signals to watch: `state_ff`, `bit_cnt_ff`, `sr_ff`, `hdr_seen_ff`,
`pkt_cnt_ff`, `decode_now`, `pkt_ok`, `beat_ok`, `err_pulse`, `err_code`.

## 8. Coverage status

Covered today by `tb/spi_collector_oversample/tb_spi_collector_oversample.sv`:
C1-C8, C10-C15, that is reset, header acceptance, full frame, resync, CRC/header/
sync rejection, refused beat, partial packet, extra SCK edge, header-required,
and back-to-back throughput.

Missing: error-count saturation (C16), maximum stated SCK (C17), repeated
header mid-frame (C18), refused header (C19), invalid header value (C20),
first-packet-not-`(0,0)` (C21), and CS aborts at several bit positions (C22).
The standalone bench never runs above 2.5 MHz.

Exit criteria: C1-C15 pass in the standalone bench; C16-C22 are added and pass;
the corner-case list above has no open item.
