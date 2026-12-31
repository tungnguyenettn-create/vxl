# person_cnn_top SPI End-to-End — Test Structure Plan

## Scope

Full-chip verification of the single-chip-select SPI path inside
`person_cnn_top`:

```text
header 0xA5 -> 4096 image packets -> CNN -> one 48-bit readback -> 100-clk guard
```

The calculation core is already verified by the C++ benches under `tb/`.
This bench reuses `golden_output_mem/corner0_in.mem` and `corner0_fc.mem`.
`corner0_fc.mem[31]` is the expected 32-bit `D`; `person = (D > 2688)`.

## Protocol under test

| Item | Value |
|------|-------|
| Chip select | one active-low `spi_cs` shared by input and readback |
| Header | 8-bit `0xA5`, one CS-low interval, before the pixels |
| Image packet | 32 bits, one CS-low interval per packet, raster order |
| Image size | 4096 packets, `(0,0)` first and `(63,63)` last |
| Readback | one 48-bit packet in one CS-low interval |
| Readback payload | `{result[31:0], person, frame_err, 6'b0, crc8}` |
| Readback CRC | CRC-8 poly `8'h07`, init `8'hFF`; an all-zero frame is invalid |
| `busy` | high only during compute; falling edge = result ready |
| One-shot | a complete 48-bit read consumes the packet |
| Guard | next header refused until 100 `clk` after the readback CS rise |

## Bench

| Item | Value |
|------|-------|
| DUT | `person_cnn_top` |
| FPGA clock | 50 MHz, period 20 ns |
| SCK | 2.5 MHz, mode 0, MSB first |
| Verdict | `[FINISH] PASS` / `[FINISH] FAIL`; watchdog prints FAIL |

Bench paths:

- `tb/spi_e2e/tb_spi_e2e.cpp` — Verilator C++ bench.
- `tb/person_cnn_spi/tb_person_cnn_spi.sv` — self-checking SV bench.

## Structural testcases

| # | Name | Category | Stimulus | Expected |
|---|------|----------|----------|----------|
| 1 | spi_in_clean | Basic | Header + 4096-packet frame | `busy` falls; 48-bit CRC-8 valid; `D` and `person` golden; `frame_err = 0` |
| 2 | spi_oneshot | Basic | Read once, then read again | Second read returns zero; `result_ready` stays low |
| 3 | spi_bad_header | Error inject | Header `0x5A`, then a full frame | Top never starts; a later clean header + frame gives golden result |
| 4 | spi_in_loss_begin | Error inject | Header, drop packet `(0,0)` | Frame completes with `frame_err = 1`; clean retransmit gives golden result |
| 5 | spi_in_loss_mid | Error inject | Header, drop packet index 1000 | `frame_err = 1`; clean retransmit gives golden result |
| 6 | spi_in_loss_end | Error inject | Header, drop `(63,63)` | No result; repeated header + full frame resyncs and gives golden result |
| 7 | spi_busy_reject | Error inject | Send 10 packets while `busy = 1` | Packets ignored; result unchanged |
| 8 | spi_guard_100 | Edge | Header + frame immediately after the readback; then retry after 100 `clk` | Early header/frame refused; retry after the guard gives golden result |
| 9 | spi_result_crc | Error check | Recompute CRC-8 over the 40 payload bits | Matches every read |
| 10 | spi_header_required | Protocol | Packets without a header | Packets rejected; top stays idle |
| 11 | spi_read_not_ready | Edge | Read 48 bits before any result, and after a one-shot read | MISO zero; the all-zero frame fails CRC |
| 12 | spi_abort_retry | Edge | Full frame, read 10 bits, raise CS, then full read | `result_ready` stays set; full retry is golden |
| 13 | spi_header_busy | Edge | Send a header during compute and while the result is pending | Ignored; result is not lost |
| 14 | spi_d_zero | Edge | Sender unit bench: `result=0`, `person=0`, `frame_err=0` | Packet CRC is `8'h39`, not all zero; the master accepts it |

## Timing checks

| Check | Expected |
|-------|----------|
| `busy` rising | after the last accepted image packet |
| `busy` falling | at result registration, before readback |
| `spi_result_ready` | high within 2 `clk` after `busy` falls |
| Readback | exactly 48 SCK edges while CS is low |
| Guard | header inside 100 `clk` after the readback CS rise is refused |
| Next frame | accepted only after the 100-`clk` guard |

## Coverage mapping

| Failure mode | Testcase |
|--------------|----------|
| Normal SPI in / out | 1, 9 |
| Repeated readback | 2 |
| Bad or missing header | 3, 10 |
| Lost packet at start / middle | 4, 5 |
| Lost final packet, resync | 6 |
| Busy rejection | 7 |
| 100-cycle guard | 8 |
