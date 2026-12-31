# spi_result_sender — Testcase Plan

## Scope

Unit-level verification of `rtl/spi_result_sender.v`. The module has no CPU bus.
The bench is an SPI mode-0 master that drives `sck`, `cs`, `frame_start`,
`result_valid`, `result`, `person`, and `frame_err`, samples `miso` on SCK
rising edges, and checks the 48-bit packet, CRC-8 (init `8'hFF`) and
`result_ready` against a reference model.

Two parallel benches:

| Bench | Path | Run |
|-------|------|-----|
| SystemVerilog | `tb/spi_result_sender/tb_spi_result_sender.sv` | `make sv` |
| Verilator C++ | `tb/spi_result_sender/tb_spi_result_sender.cpp` | `make cpp` |

## Bench architecture

| Block | Role |
|-------|-------|
| Clock/reset | 50 MHz `clk`, synchronous active-low `rst_n` (`RS_LV = 0`) |
| SPI master BFM | Mode 0, MSB first. `cs` low ≥ 8 `clk` before the first SCK edge; SCK half-period 10 `clk` (2.5 MHz at 50 MHz `clk`); `cs` high ≥ 8 `clk` after the last edge |
| Result driver | `give_result(result, person, frame_err)`: drives the inputs, pulses `result_valid` one `clk`, waits for `result_ready` |
| Frame driver | `pulse_frame_start`: one-cycle `frame_start` pulse |
| Packet model | `crc8(result, person, frame_err)` over `{result, person, frame_err, 6'b0}`, poly `8'h07`, init `8'hFF`, MSB first; packet `{result, person, frame_err, 6'b0, crc8}` |
| Checker | Compares all 48 sampled bits; checks ready set/clear and `miso = 0` outside a transaction |
| Verdict | `[FINISH] PASS` when no failure, else `[FINISH] FAIL`; timeout prints `[FINISH] FAIL` |

## Testcases

| # | Name | Category | Stimulus | Expected result |
|---|------|----------|----------|-----------------|
| 1 | reset_state | Reset | Assert reset, release | `result_ready = 0`, `miso = 0` |
| 2 | ready_set | Basic | `result_valid` pulse with `cs` high | `result_ready = 1`; `miso` stays 0 while CS high |
| 3 | read_pattern | Basic | `result = 0xA5A5A5A5`, `person = 1`, `frame_err = 0`, 48-bit read | Packet matches model incl. CRC-8; `result_ready` clears after the read |
| 4 | one_shot | Basic | Read the same packet a second time | Read returns zero; `result_ready` stays 0 |
| 5 | frame_start_clears | Basic | Pulse `frame_start`, then read | `result_ready = 0`; read returns all zeros |
| 6 | read_zero | Edge | New result `0`, `person = 0`, `frame_err = 0` | Packet matches model, CRC `8'h39` (not all zero); ready clears |
| 7 | read_ones_err | Edge | `0xFFFFFFFF`, `person = 1`, `frame_err = 1` | Packet matches model; `frame_err` bit is 1 |
| 8 | read_walking | Edge | `0x00000001`, `0x00000002`, `0x80000000`, `0x7FFFFFFF` | Each packet matches model |
| 9 | abort_retry | Error inject | Start a read, clock 10 bits, raise `cs` early; then full read | Abort leaves `result_ready = 1`; retry returns the same packet |
| 10 | read_not_ready | Error inject | Lower `cs` and clock 48 bits while `result_ready = 0` | `miso` is 0 for all bits; ready stays 0; the all-zero frame fails CRC |
| 11 | new_result_after_read | Edge | Complete a read, then assert a new result | New packet is produced and read normally |
| 12 | back_to_back | Stress | 8 frame_start → result → read cycles | Every packet matches; ready sets and clears each cycle |
| 13 | sck_2p5mhz | Back-pressure (timing) | One read at 2.5 MHz | Packet matches at the specified SCK rate |
| 14 | stress_32 | Stress | 32 frame_start → result → read cycles | Every packet matches; no ready stuck; no CRC mismatch |

## Coverage mapping

| Behavior | Testcase |
|----------|----------|
| Reset values, idle `miso` | 1 |
| `result_ready` set on result | 2 |
| 48-bit packet format | 3, 6, 7 |
| CRC-8 polynomial, init, bit order | 3, 6, 7, 8, 10 |
| `frame_err` bit in the packet | 7 |
| One-shot read; second read returns zero | 3, 4 |
| All-zero frame fails CRC | 10 |
| `frame_start` invalidates the result | 5, 12, 14 |
| Boundary result values | 7, 8 |
| Abort/retry semantics | 9 |
| Read while not ready | 10 |
| New result after a completed read | 11 |
| Specified SCK rate (2.5 MHz) | 13 |
| Sustained back-to-back reads | 12, 14 |

## Notes

- `result_ready` is not a global "not busy" signal. The bench drives
  `frame_start` to model a new image header; in the full top the master must
  wait for `spi_busy` to fall and `spi_result_ready` to rise before reading.
- No CPU bus is involved; the benches drive the module pins directly.
