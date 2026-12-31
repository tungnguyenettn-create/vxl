# spi_collector_oversample — Testcase Plan

## Scope

Unit-level verification of `rtl/spi_collector_oversample.v`. The module has no
CPU bus. The bench drives the four SPI pins directly with an SPI mode-0 master
BFM, drives `accept`, observes the pixel beat and error outputs, and checks them
against a software packet model inside the testbench.

Companion bench: `tb/spi_collector_oversample/tb_spi_collector_oversample.sv`.
Run with `make` in that directory (Verilator `--binary --timing`).

## Bench architecture

| Block | Role |
|-------|------|
| Clock/reset | 50 MHz `clk`, synchronous active-low `rst_n` (`RS_LV = 0`) |
| SPI master BFM | Mode 0, MSB first, 2.5 MHz SCK. Tasks: `spi_header` (8-bit `0xA5`), `spi_word`, `spi_word_partial`, `spi_word_extra` |
| Packet builder | `mk_word(pixel, pos_x, pos_y)` builds the correct 32-bit packet, including CRC-4 |
| Output monitor | Samples `pixel_valid`, `pixel`, `pos_x`, `pos_y`, `input_first`, `input_last`, `err_pulse`, `err_code`, and `hdr_ok` on every `clk` edge; keeps the last beat/error, a beat count, and a header count |
| Checker | `chk_beat`, `chk_err`, `chk_no_beat`, `chk_no_err`, `chk_err_count`, `chk_hdr`; increments `fails` and prints `[ERROR]` |
| Verdict | `[FINISH] PASS` when `fails == 0`, else `[FINISH] FAIL`; watchdog prints `[FINISH] FAIL` on timeout |

Timing used by the BFM: SCK half-period 200 ns (2.5 MHz); CS low ≥ 4 `clk`
before the first edge; CS high ≥ 5 `clk` after the last edge and between
packets.

Error codes: `01` bad packet (header/tail/sync/CRC-4), `10` beat refused
(`accept` low), `11` protocol or frame-boundary error.

## Testcases

| # | Name | Category | Stimulus | Expected result |
|---|------|----------|----------|-----------------|
| 1 | reset_state | Reset | Assert reset, release, hold `accept = 1` | All outputs 0; `err_count = 0` |
| 2 | first_pixel | Basic | Header `0xA5`, then valid `(0,0)` packet | `hdr_ok` pulse; `pixel_valid` pulse with `input_first = 1`, `input_last = 0`; no error |
| 3 | interior_pixel | Basic | Valid `(10,20)` packet in the same frame | Beat with both frame flags 0; no error |
| 4 | last_pixel | Basic | Valid `(63,63)` packet | Beat with `input_last = 1`; `err_code = 11` because the debug frame counter did not reach 4095 (short test frame) |
| 5 | crc_error | Error inject | Valid packet with one CRC-4 bit inverted | No beat; `err_code = 01`; `err_count` +1 |
| 6 | header_error | Error inject | Valid packet with byte-0 header bit flipped | No beat; `err_code = 01`; `err_count` +1 |
| 7 | sync_error | Error inject | Valid packet with `1010` sync bit flipped | No beat; `err_code = 01`; `err_count` +1 |
| 8 | refused_beat | Error inject | `accept = 0` at decode of a valid interior packet | No beat; `err_code = 10`; `err_count` +1 |
| 10 | partial_packet | Error inject | CS raised after 16 bits | No beat; `err_code = 11`; `err_count` +1 |
| 11 | extra_sck_edge | Error inject | Header, then 33 SCK rising edges in one CS-low interval | No extra beat; `err_code = 11`; `err_count` +1 |
| 12 | frame_resync | Edge | Header, valid `(0,0)`, corrupted interior packet, valid `(63,63)`, then a new header and valid `(0,0)` | First beat `input_first`; corrupted packet dropped; last beat `input_last` + `err_code = 11` (counter mismatch); new frame's `(0,0)` beats with `input_first` and no boundary error |
| 13 | full_frame | Stress | Header, then 4096 valid packets in raster order | 4096 beats; first has `input_first`, last has `input_last`; `err_count = 0` |
| 14 | back_to_back | Stress | Header, then 64 valid interior packets with minimum CS-high gap | 64 beats; no error; `err_count = 0` |
| 15 | header_required | Protocol | Valid `(0,0)` packet without a header, then header + same packet | First packet rejected (`err_code = 11`, no beat); after the header the packet beats with `input_first` |

## Coverage mapping

| Requirement / feedback item | Testcase |
|-----------------------------|----------|
| Reset values, idle state | 1 |
| Start header (`0xA5`) accepted | 2, 11–15 |
| Header required before packets | 15 |
| Correct packet decode (pixel/x/y) | 2, 3, 13 |
| Position-based `input_first` | 2, 12, 13 |
| Position-based `input_last` | 4, 12, 13 |
| Resynchronization after loss | 12 |
| Header/tail/sync/CRC-4 rejection | 5, 6, 7 |
| `accept` gating and refused-beat visibility | 8 |
| Partial-packet and extra-edge errors | 10, 11 |
| Frame counter debug check | 4, 12, 13 |
| Saturating error count | 5–8, 10–12 |
| Full-frame boundary conditions | 13 |
| Sustained back-to-back throughput | 14 |

## Notes

- A frame must begin with `0xA5` in its own CS-low interval. A repeated header
  restarts the frame. Packets without a header are rejected with `err_code = 11`.
- Short tests that send `(63,63)` without first sending the 4096 pixels of a
  frame intentionally raise `err_code = 11` (debug counter mismatch). This is
  expected behavior, not a bench error.
- No scoreboard module is used: the expected beat is computed by the testcase's
  packet builder, and all checks are made on the DUT outputs directly.
