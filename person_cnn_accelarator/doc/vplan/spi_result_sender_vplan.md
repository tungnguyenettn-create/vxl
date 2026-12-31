# spi_result_sender verification plan

## 1. Block structure

`rtl/spi_result_sender.v` is a single-module SPI mode-0 slave readback front
end; it has no submodules. It latches a CNN result, builds a 48-bit packet
`{result[31:0], person, frame_err, 6'b0, crc8}`, and shifts it out on `miso`
while the master holds `cs` low. One complete 48-bit transaction consumes the
packet; `result_ready` then falls and a second read drives zeros.

Storage and control:

- `state_ff[1:0]`: `S_IDLE=0`, `S_SHIFT=1`, `S_DONE=2`.
- `res_ff[33:0] = {frame_err, person, result}`; `res_pend_ff`;
  `tx_ff[47:0]` stored packet; `tx_sr_ff[47:0]` shift copy.
- `bit_cnt_ff[5:0]`, `BIT_LAST = 6'd47`, `tx_loaded_ff`.
- Two-stage synchronizers `sck_meta/sck_sync/sck_prev`, `cs_meta/cs_sync`;
  `sck_rise = sck_sync_ff & ~sck_prev_ff`.
- CRC-8: `CRC_POLY = 8'h07`, `CRC_INIT = 8'hFF`, MSB first over the 40-bit
  `{result[31:0], person, frame_err, 6'b0}`.

FSM and packet flow:

- `S_IDLE`: CS low with `tx_loaded_ff=1` enters `S_SHIFT` and loads
  `tx_sr_ff <= tx_ff`, `miso <= tx_ff[47]`.
- `S_SHIFT`: each `sck_rise` shifts left; the 48th rising edge moves to
  `S_DONE` and forces `miso=0`. `S_DONE` waits for CS high.
- `load_now = (state_ff == S_IDLE) && cs_sync_ff && res_pend_ff` builds
  `tx_ff` from the latched result while CS is high.
- `read_complete = (state_ff == S_DONE) && cs_sync_ff` clears
  `tx_loaded_ff`, `result_ready`, `res_pend_ff`, and pulses `read_done`.
- `frame_start` clears `res_pend_ff`, `tx_loaded_ff`, `result_ready`.
- A CS rise during `S_SHIFT` aborts; `tx_loaded_ff` and `result_ready` stay
  set, so a retry returns the same packet.

Clock/reset: rising-edge `clk`; **synchronous reset**, active when
`rst_n == RS_LV` (parameter `RS_LV = 0`). `sck` and `cs` are asynchronous and
are synchronized; `miso` is registered.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | FPGA system clock, 50 MHz |
| `rst_n` | 1 | input | Synchronous reset, active when `== RS_LV` (0) |
| `sck` | 1 | input | SPI clock, asynchronous, <= `clk/8` |
| `cs` | 1 | input | Active-low shared chip select, asynchronous |
| `frame_start` | 1 | input | One-cycle pulse at the start of a new image frame |
| `result_valid` | 1 | input | One-cycle pulse: new CNN result available |
| `result` | 32 | input | CNN result word |
| `person` | 1 | input | Person-detection flag |
| `frame_err` | 1 | input | Sticky per-frame error flag from the collector |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `miso` | 1 | output reg | SPI data, mode 0, MSB first |
| `result_ready` | 1 | output reg | Packet available / master may read, level |
| `read_done` | 1 | output reg | One-cycle pulse: 48-bit readback completed |

## 4. Testbench and helper functions

Existing benches:

| Bench | Path | Run |
|-------|------|-----|
| SystemVerilog | `tb/spi_result_sender/tb_spi_result_sender.sv` | `make sv` |
| Verilator C++ | `tb/spi_result_sender/tb_spi_result_sender.cpp` | `make cpp` |

The SV bench is 374 lines; the C++ bench is 246 lines. Both use a mode-0
master BFM. SV helpers:

| Helper | Location | Purpose |
|--------|----------|---------|
| `crc8(r,p,fe)` | `tb/spi_result_sender/tb_spi_result_sender.sv:54` | CRC-8 reference over 40 bits |
| `mk_packet(r,p,fe)` | `...:75` | Expected 48-bit packet including CRC |
| `give_result(r,p,fe)` | `...:89` | Drives result/person/frame_err, pulses `result_valid`, waits for `result_ready` |
| `pulse_frame_start` | `...:111` | One-cycle `frame_start` |
| `spi_read_raw(got,nbits,half)` | `...:125` | Reads `nbits` on SCK rising edges; 8-`clk` CS setup and hold |
| `spi_read(exp,id,half)` | `...:149` | 48-bit read, packet compare, `result_ready` cleared check |
| `spi_read_inject(exp,nr,np,nfe,id)` | `...:171` | **Defined but never called**: injects a new result after 10 bits while CS is low |
| Watchdog | `...:366` | 20 ms timeout prints `[FINISH] FAIL` |

C++ helpers: `tick`, `run`, `crc8`, `packet`, `report`, `give_result`,
`pulse_frame_start`, `spi_read_raw(..., inject)`, `spi_read` in
`tb/spi_result_sender/tb_spi_result_sender.cpp`. The `inject` path is also
never used.

Planned additions for new tests: `chk_read_done` (sample `read_done` for exactly
one cycle after CS rise), an abort-at-bit-count driver (`nbits` 0, 1, 24, 47),
an extra-SCK-edge driver after bit 47, and a coincident-drive helper for
`result_valid` on the `read_complete` cycle.

## 5. Test cases

SV case numbers match the C++ bench; test 13 differs in SCK rate.

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| S1 | implemented | Reset, release | `result_ready=0`, `miso=0` | Reset state |
| S2 | implemented | `give_result(0xA5A5A5A5,1,0)` with CS high | `result_ready=1`; `miso` stays 0 | Ready while CS idle |
| S3 | implemented | 48-bit read of that packet | Packet equals `mk_packet`, CRC-8 correct; `result_ready` clears | Basic readback |
| S4 | implemented | Second 48-bit read after S3 | Returns `48'h0`; ready stays 0 | One-shot packet |
| S5 | implemented | `pulse_frame_start`, then read | Ready clears; read returns zeros | Frame invalidation |
| S6 | implemented | `result=0, person=0, frame_err=0` | Packet matches; CRC is not zero | All-zero payload |
| S7 | implemented | `0xFFFFFFFF, person=1, frame_err=1` | Packet matches; `frame_err` bit is 1 | All-ones payload |
| S8 | implemented | Walking values `0x1`, `0x2`, `0x80000000`, `0x7FFFFFFF` | Every packet matches | Boundary values |
| S9 | implemented | Read 10 bits, raise CS, then full read | Abort leaves `result_ready=1`; retry returns the same packet | Abort / retry |
| S10 | implemented | 48-bit read while `result_ready=0` | `miso=0` every bit; ready stays 0; all-zero frame fails CRC | Read not ready |
| S11 | implemented | Complete a read, then two new results | Each new packet matches | New result after read |
| S12 | implemented | 8 `frame_start` -> result -> read cycles | Every packet matches; ready sets/clears each cycle | Back-to-back |
| S13 | implemented | One read at 2.5 MHz (SV, `half=200000` ps); at `clk/8` (C++, `half=4`) | Packet matches at both rates | Specified and maximum SCK |
| S14 | implemented | 32 `frame_start` -> result -> read cycles | Every packet matches; no stuck ready | Stress |
| S15 | planned | Call `spi_read_inject`: inject a new result after 10 bits | In-flight 48 bits unchanged; after completion ready clears. Current RTL clears `res_pend_ff` in `read_complete`, so the injected result is not re-armed; the test documents this | Result during a read |
| S16 | planned | Complete one read; sample `read_done` for 4 cycles | Exactly one pulse, on the CS-rise cycle that ends the 48-bit read; no pulse on abort or `frame_start` | Completion pulse |
| S17 | planned | `pulse_frame_start` while `cs=0` and `S_SHIFT` is active | In-flight 48 bits still shift out; after the transaction `result_ready=0` and no packet is armed | Frame start during read |
| S18 | planned | 48 bits plus one extra SCK rising edge with CS still low | `miso` stays 0 after bit 47; no second `read_done` | Extra SCK edge |
| S19 | planned | Abort after 0, 1, 24, and 47 bits, then retry each | Each retry returns the same packet; ready stays 1 across aborts | Abort at several bit counts |
| S20 | planned | `result_valid` asserted on the same `clk` that completes a read | `read_complete` has priority: the new result is not latched and is lost; ready clears | Simultaneous result and completion |
| S21 | planned | Two `result_valid` pulses before any read | Only the latest result is packetized | Result overwrite while pending |

## 6. Corner cases

- A second read must return zeros because `tx_loaded_ff` is cleared; otherwise
  a stale packet could be read twice. `result_ready` is a level, not a global
  busy signal, and can be high while the master holds CS high.
- CS rising during `S_SHIFT` must abort without consuming the packet; retry
  semantics depend on `tx_loaded_ff` not being cleared. Exactly 48 rising edges
  consume the packet; a 49th edge must not shift a second packet or re-pulse
  `read_done`.
- All-zero payload with `CRC_INIT=8'hFF` must produce a nonzero, valid CRC so an
  empty readback is distinguishable.
- `frame_start` must clear a pending result so a result from the previous image
  cannot be read in the new frame.
- A result arriving during an active read is latched in `res_ff` but
  `read_complete` clears `res_pend_ff`; this must be resolved against the
  integration contract.
- `sck` and `cs` are asynchronous: the 2-flop synchronizers add latency and the
  SCK high/low phases must each span at least one `clk` (max `clk/8` SCK). CS
  low before `tx_loaded_ff` is set leaves `miso=0`; the master must wait for
  `result_ready`.

## 7. Waveform debug

The standalone benches now carry `TB_WAVE` and the Makefile has a `wave`
target that rebuilds with `--trace`:

```
make -C tb/spi_result_sender wave
```

Default dump: `tb/sv/waves/tb_spi_result_sender.vcd` (written from the project
root). Override with:

```
make -C tb/spi_result_sender wave ARGS="+WAVEFILE=/tmp/sender.vcd"
```

The module also runs inside `person_cnn_top`, so the integrated bench is
available with `cd tb/sv && make vlwave-tb_spi_e2e ARGS="+WAVE=1"`.
Signals to watch: `state_ff`, `bit_cnt_ff`, `tx_loaded_ff`, `res_pend_ff`,
`sck_rise`, `cs_sync_ff`, `tx_ff`, `tx_sr_ff`, `miso`, `read_done`.

## 8. Coverage status

Covered today by both benches: S1-S14, that is reset, ready assertion, 48-bit
format and CRC-8, one-shot semantics, frame invalidation, boundary payloads,
abort/retry after 10 bits, read while not ready, new result after read, 2.5 MHz
(SV) and `clk/8` (C++), and 8/32-cycle stress.

Missing: `read_done` (never checked in either bench), in-flight result
injection (`spi_read_inject` and the C++ `inject` path are dead code), abort at
bit counts other than 10, extra SCK edges beyond 48, `frame_start` during a
read, and a result arriving on the completion cycle. SV does not run at
`clk/8`; C++ does not run at 2.5 MHz with the same sequence.

Exit criteria: S1-S14 pass in both benches; S15-S21 are implemented and pass
with the current drop semantics documented for S15/S20; the corner-case list
above has no open item.
