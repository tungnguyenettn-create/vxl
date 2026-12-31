# person_cnn_top — IP Document

## 1. IP Overview

`person_cnn_top` is a fused, single-clock image-classification accelerator for a
64×64, 4-bit input image. It accepts the image only through a single shared SPI
slave port, runs the pruned 8p-16p-24-32p-32 convolutional network in three
interleaved row phases, and returns a 32-bit class difference
`D = acc_fc1 - acc_fc0`, a `people` decision (`D > 2688`), and a per-frame error
flag over a 48-bit SPI readback packet on the same chip select.

Key features:

- One active-low `spi_cs` for image upload and result readback.
- SPI image input: 8-bit header `0xA5` plus 32-bit packets, CRC-4.
- SPI result output: one 48-bit packet, CRC-8, one-shot.
- `spi_busy` is high only during compute; its falling edge is the result interrupt.
- No image input for 100 `clk` after the readback is handled.

| Submodule | Description |
|-----------|-------------|
| `spi_collector_oversample` | SPI mode-0 slave: oversamples SCK/MOSI/CS, decodes the 8-bit header and 32-bit pixel packets, checks CRC-4, emits position-framed pixel beats and error status. A repeated header restarts the frame. |
| `rx_buffer` | Packs two 4-bit pixels into 9-bit words through a pipelined read-modify-write cache; raises `frame_ready` at `input_last`. |
| `job_sched` | Fused row scheduler: interleaves L0/L1 then L2/L3/L4 rows, then starts the classifier. |
| `layer_cfg` | Constant per-layer configuration (`cin`, `cout`, `hw`, `groups`, `pool`). |
| `conv_layer` | Row-based fused convolution/requant/pool engine; also accumulates the L4 sum vector for the classifier. |
| `weight_rom` | 2529×32 packed weight ROM, registered read, split into two banks for M9K packing. |
| `bn_rom` | Folded BatchNorm multiplier/bias lookup (logic, not M9K). |
| `pe_array` | Eight parallel power-of-two MAC lanes, 24-bit accumulators. |
| `pe_lane` | One power-of-two MAC lane (used inside `pe_array`). |
| `mem_bank6` | 1024×9 single-write/registered-read M9K bank (three instances). |
| `mem_t1` | 4096×6 T1 activation RAM, registered read. |
| `gap_fc` | Global-average-pool classifier; produces `acc_fc0`, `acc_fc1`, `D`, `people`. |
| `spi_result_sender` | SPI mode-0 readback: one 48-bit CRC-8 packet `{result, person, frame_err, 6'b0, crc8}` on the shared CS; a complete read consumes it. |
| `addr_gen`, `pool_unit`, `requant`, `requant_pool_top` | Standalone combinational helpers used only by unit benches; not instantiated in the production top. |

## 2. Architecture

```mermaid
flowchart LR
    PADS["SPI pads<br/>sck mosi cs miso"] --> RXSPI["spi_collector_oversample"]
    RXSPI -->|"pixel beat + position flags"| RXB["rx_buffer"]
    RXB -->|"accept / frame_ready"| TOPFSM["top FSM<br/>IDLE-RX-RUN-DEC-RES-GAP"]
    TOPFSM --> SCHED["job_sched"]
    SCHED -->|"job_valid layer row"| CFG["layer_cfg"]
    SCHED --> CONV["conv_layer"]
    CFG --> CONV
    WROM["weight_rom"] --> CONV
    BNROM["bn_rom"] --> CONV
    CONV --> BANKS["mem_bank6 x3<br/>mem_t1"]
    BANKS --> CONV
    CONV -->|"L4 sum vector"| FC["gap_fc"]
    FC -->|"fc_done / D / people"| TOPFSM
    TOPFSM -->|"result_valid result person frame_err"| TXSPI["spi_result_sender"]
    TXSPI --> MISO["spi_miso"]
    TOPFSM -->|"spi_busy"| PADS
```

The top FSM is `T_IDLE → T_RX → T_RUN → T_DEC → T_RES → T_GAP → T_IDLE`.
`T_IDLE` waits for the `0xA5` header; `T_RX` accepts the 4096 image packets;
`T_RUN` executes all scheduled conv/FC jobs; `T_DEC` registers `people` and
pulses `result_valid`; `T_RES` serves one 48-bit readback; `T_GAP` holds all
SPI input off for 100 `clk` after the readback completes.

## 3. Top-Level Ports

| Name | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk` | input | 1 | 50 MHz system clock |
| `rst_n` | input | 1 | Synchronous active-low reset |
| `spi_sck` | input | 1 | SPI clock, mode 0, asynchronous |
| `spi_mosi` | input | 1 | SPI input data (header and pixels) |
| `spi_cs` | input | 1 | Shared active-low chip select for upload and readback |
| `spi_miso` | output | 1 | SPI readback data |
| `spi_busy` | output | 1 | Registered `busy`, safe for a pad |
| `spi_result_ready` | output | 1 | Readback packet available; cleared by a complete read |
| `busy` | output | 1 | High only during compute; falling edge = result ready |
| `people` | output | 1 | Classification decision, valid when `spi_busy` falls |

`busy` and `spi_busy` carry the same level. `spi_busy` is the registered copy
and must be used for a pad or interrupt input; `busy` is the combinational
source inside the top.
| `dbg_s_c` | input | `[4:0]` | Debug activation read index |
| `dbg_s_data` | output | `[15:0]` | Debug activation data |
| `dbg_D` | output | signed `[31:0]` | Debug class difference |
| `dbg_acc_fc0` | output | signed `[31:0]` | Debug class-0 accumulator |
| `dbg_acc_fc1` | output | signed `[31:0]` | Debug class-1 accumulator |
| `dbg_acc_v` | output | 1 | Debug accumulator batch valid |
| `dbg_acc_layer` | output | `[2:0]` | Debug accumulator layer |
| `dbg_acc_y` | output | `[5:0]` | Debug accumulator row |
| `dbg_acc_x` | output | `[5:0]` | Debug accumulator column |
| `dbg_acc_cbase` | output | `[5:0]` | Debug channel base |
| `dbg_acc_mask` | output | `[7:0]` | Debug valid lane mask |
| `dbg_acc_d0` | output | `[23:0]` | Debug lane 0 accumulator |
| `dbg_acc_d1` | output | `[23:0]` | Debug lane 1 accumulator |
| `dbg_acc_d2` | output | `[23:0]` | Debug lane 2 accumulator |
| `dbg_acc_d3` | output | `[23:0]` | Debug lane 3 accumulator |
| `dbg_acc_d4` | output | `[23:0]` | Debug lane 4 accumulator |
| `dbg_acc_d5` | output | `[23:0]` | Debug lane 5 accumulator |
| `dbg_acc_d6` | output | `[23:0]` | Debug lane 6 accumulator |
| `dbg_acc_d7` | output | `[23:0]` | Debug lane 7 accumulator |
| `dbg_q_v` | output | 1 | Debug quantized output valid |
| `dbg_q_layer` | output | `[2:0]` | Debug quantized output layer |
| `dbg_q_c` | output | `[4:0]` | Debug quantized output channel |
| `dbg_q_y` | output | `[5:0]` | Debug quantized output row |
| `dbg_q_x` | output | `[5:0]` | Debug quantized output column |
| `dbg_q_data` | output | `[5:0]` | Debug quantized output value |

## 4. Inter-Module Interfaces

### 4.1 SPI input → pixel stream

| Signal | Direction | Width | Description |
|--------|-----------|-------|-------------|
| `sck`, `mosi`, `cs` | pads → collector | 1 each | Mode-0 SPI input; `cs` is the shared net |
| `accept` | top FSM → collector | 1 | `tstate == T_IDLE \|\| T_RX` |
| `hdr_ok` | collector → top | 1 | Valid `0xA5` header accepted |
| `pixel_valid`, `input_first`, `input_last` | collector → rx_buffer | 1 each | Registered beat and position flags |
| `pixel`, `pos_x`, `pos_y` | collector → rx_buffer | 4/6/6 | Decoded pixel and position |
| `err_pulse`, `err_code`, `err_count` | collector → top | 1/2/8 | Error visibility; `err_pulse` feeds the sticky `frame_err` |

`hdr_ok` restarts `rx_buffer` and drives the frame-start pulse; the pixel beat
is connected directly, with no external stream mux.

### 4.2 rx_buffer ↔ top FSM

| Signal | Direction | Width | Description |
|--------|-----------|-------|-------------|
| `accept` | top → rx_buffer | 1 | Stream accepted |
| `frame_ready` | rx_buffer → top | 1 | Full frame written; `T_RX → T_RUN` |
| `input_*`, `pixel_valid`, `pixel`, `pos_*` | collector → rx_buffer | — | Pixel beat |

### 4.3 Classifier → SPI readback

| Signal | Direction | Width | Description |
|--------|-----------|-------|-------------|
| `frame_start` | top → sender | 1 | Accepted header; invalidates the old packet |
| `result_valid` | top → sender | 1 | One cycle after `T_DEC` |
| `result` | `fc_D` → sender | 32 | Class difference |
| `person` | `people` → sender | 1 | Classification flag |
| `frame_err` | top → sender | 1 | Sticky collector error for this frame |
| `cs` | top → sender | 1 | Shared chip select, routed only in `T_RES` |
| `read_done` | sender → top | 1 | Complete 48-bit read; `T_RES → T_GAP` |
| `spi_miso` | sender → pad | 1 | Serial readback |
| `spi_result_ready` | sender → pad | 1 | Packet available |

CRC-8 uses poly `8'h07` and **init `8'hFF`**. This makes an all-zero 48-bit
frame invalid, so a second readback or a MISO stuck low cannot pass as a real
packet. A legitimate `D=0` result still carries `crc8 = 8'h39`. The master must
recompute CRC with the same init.

## 5. Reset Behavior and Submodule Summaries

### Reset Behavior

Synchronous, active-low. `rst_n` is sampled on the rising `clk` edge; there is no
asynchronous reset path. On reset the top FSM returns to `T_IDLE`, `people` and
`spi_busy` clear, the SPI collector/sender state and counters clear, and
`rx_buffer` returns to `IDLE`. Hold `rst_n` low for at least one `clk` edge
(20 ns at 50 MHz). The packed image RAM is not cleared.

### Submodule Summaries

### spi_collector_oversample

SPI-slave front end. Two-flop synchronization of `sck`/`mosi`/`cs`, rising-edge
strobe, 32-bit shift, header/tail/`1010` sync/CRC-4 check. An 8-bit `0xA5`
header in its own CS interval pulses `hdr_ok` and resets the packet counter; a
repeated header restarts the frame. Emits an `accept`-qualified beat;
`input_first` on valid `(0,0)`, `input_last` on valid `(63,63)`. A refused beat
or bad packet pulses `err_*`. Key ports: `sck`, `mosi`, `cs`, `accept`,
`hdr_ok`, `pixel_valid`, `input_first`, `input_last`, `pixel[3:0]`,
`pos_x[5:0]`, `pos_y[5:0]`, `err_pulse`, `err_code[1:0]`, `err_count[7:0]`.
Full detail:
[`spi_collector_oversample.md`](spi_collector_oversample.md).

### rx_buffer

Stream receiver for the 64×64 4-bit image. Packs two pixels into 9-bit words via
a pipelined read-modify-write with a one-word cache; `frame_ready` latches after
the last pixel. Key ports: `accept`, `input_first/last`, `pixel_valid`, `pixel`,
`pos_x/pos_y`, `frame_ready`, `rd_addr/rd_bank/rd_word`, `we0/we1`,
`wr_addr/wr_data`. Full detail: [`rx_buffer.md`](rx_buffer.md).

### job_sched

Fused row scheduler. Interleaves rows across the three phases and drives the
convolution and classifier starts; asserts `all_done`. Key ports: `run`,
`job_done`, `fc_done`, `job_valid`, `job_layer[2:0]`, `job_row[5:0]`,
`all_done`. Full detail: [`job_sched.md`](job_sched.md).

### layer_cfg

Combinational layer constants for 8p-16p-24-32p-32: `cin[5:0]`, `cout[5:0]`,
`hw[6:0]`, `groups[2:0]`, `pool`. Full detail: [`layer_cfg.md`](layer_cfg.md).

### conv_layer

Row job engine: eight power-of-two MAC lanes, shared time-multiplexed
BatchNorm requantization, inline 2×2 max pooling, and the final-layer sum
accumulation. Key ports: `start`, `layer`, `row`, config inputs, `src_*` memory
read, `dst_*` memory write, `done`. Instantiates `weight_rom`, `pe_array`,
`bn_rom`. Full detail: [`conv_layer.md`](conv_layer.md).

### weight_rom

2529×32 packed weight ROM with registered read, split into a 2048-word low bank
and a 512-word high bank (10 M9K). Initialized from
`rom_packed/w_packed_lo.mem` and `w_packed_hi.mem`. Full detail:
[`weight_rom.md`](weight_rom.md).

### bn_rom

Per-layer, per-channel folded BatchNorm `m[15:0]` / `bq[29:0]` lookup, forced to
logic. Initialized from `weight_mem/bn_*.mem`. Full detail:
[`bn_rom.md`](bn_rom.md).

### pe_array / pe_lane

Eight power-of-two MAC lanes with 24-bit wrapping accumulators (`pe_array`), and
the single lane (`pe_lane`) that decodes `{sign, e2, e1, e0}` and adds
`± (x << (7-e))`. Full detail: [`pe_array.md`](pe_array.md),
[`pe_lane.md`](pe_lane.md).

### mem_bank6 / mem_t1

`mem_bank6`: 1024×9 single-write, registered-read bank (three instances).
`mem_t1`: 4096×6 registered-read RAM. Full detail:
[`mem_bank6.md`](mem_bank6.md), [`mem_t1.md`](mem_t1.md).

### gap_fc

Classifier. Reads the 29 level-4 pooled activations, computes two FC scores,
`D = acc_fc1 - acc_fc0`, and `people = D > 2688`. Products are registered for
50 MHz timing. Key ports: `start`, `s_c[4:0]`, `s_data[15:0]`,
`acc_fc0/acc_fc1` (signed 32), `D` (signed 32), `people`, `done`, `running`.
Full detail: [`gap_fc.md`](gap_fc.md).

### spi_result_sender

Readback front end. Latches `{frame_err, person, result}` on `result_valid`,
builds a 48-bit CRC-8 packet while the shared `cs` is high, preloads the MSB
before the first SCK edge, and shifts 48 bits. A complete read consumes the
packet: `read_done` pulses, `result_ready` falls, and a second read returns
zero. `frame_start` also invalidates a stale packet. Key ports:
`sck`, `cs`, `frame_start`, `result_valid`, `result[31:0]`, `person`,
`frame_err`, `miso`, `result_ready`, `read_done`. Full detail:
[`spi_result_sender.md`](spi_result_sender.md).

### Standalone helpers

`addr_gen` (source address/padding), `pool_unit` (2×2 max), `requant`
(acc·M+Bq clamp), and `requant_pool_top` (test wrapper) are combinational
helpers exercised by unit benches; they are not instantiated in the production
top.

## 6. Integration Guide

- Single clock domain: `clk` at 50 MHz (20 ns). No other clock; the SPI pins are
  asynchronous inputs captured through two-flop synchronizers.
- Frame accept: 8-bit header `0xA5`, then 4096 pixel packets, one CS-low
  interval each.
- Inference: `tb_top` reports 685,304 `clk` between the end of the image feed
  and `spi_busy` falling (13.71 ms at 50 MHz). The measurement includes the
  handoff from `T_RX` to `T_RUN`.
- Result handshake: `spi_busy` falls at result registration; `spi_result_ready`
  rises within 2 `clk`. The readback transaction is one 48-bit burst on the
  same `spi_cs`.
- After the readback CS rise the top refuses all SPI input for 100 `clk`
  (`T_GAP`) before accepting the next header.
- No fixed frame-start-to-result latency; it is bounded by the scheduler and the
  inference time above.

### Functional Description

The top FSM sequences `T_IDLE → T_RX → T_RUN → T_DEC → T_RES → T_GAP → T_IDLE`.
In `T_IDLE` it waits for an accepted `0xA5` header. `T_RX` writes the 64×64
image into `rx_buffer`; `frame_ready` on the `(63,63)` pixel moves to `T_RUN`,
where `job_sched` issues the interleaved convolution rows and then the
classifier. `T_DEC` registers `people` and `result_valid`; `T_RES` serves
exactly one 48-bit readback, and `T_GAP` blocks all SPI input for 100 `clk`.
A rejected packet, refused beat or frame-boundary mismatch is counted by the
collector and latched into `frame_err` until the next accepted header.

## 7. Synthesis Results

These numbers are from the pre-merge build and have not been re-measured after
the single-chip-select change. Re-run synthesis before using them for sign-off.

Source: `synth/person_cnn_top/synth_report.md` (Quartus Prime 25.1std Lite, full
compile, top `person_cnn_top_synth`).

### Configuration

| Field | Value |
|-------|-------|
| Target part | Cyclone IV E EP4CE6E22C8 |
| Clock constraint | 20.000 ns (50 MHz) |
| Synthesis mode | Quartus full compile (fit + timing + power) |
| Date | 2026-12-12 |

### Resource Utilization

| Resource | Used | Available | Utilization |
|----------|------|-----------|-------------|
| Logic elements | 4,106 | 6,272 | 65% |
| Combinational functions | 3,836 | 6,272 | 61% |
| Dedicated registers | 1,488 | 6,272 | 24% |
| M9K blocks | 16 | 30 | 53% |
| Memory bits | 129,024 | 276,480 | 47% |
| Embedded 9-bit multipliers | 4 | 30 | 13% |
| PLLs | 0 | 2 | 0% |
| I/O pins | 11 | 92 | 12% |

### Timing Summary

| Metric | Value |
|--------|-------|
| Clock period | 20.000 ns (50 MHz) |
| WNS (setup) | +4.062 ns |
| TNS (setup) | 0.000 ns |
| Hold slack | +0.452 ns |
| **Fmax** | **62.74 MHz** |
| Status | **PASS** |

### Power Estimate

| Domain | Power |
|--------|-------|
| Core dynamic | 30.06 mW |
| Core static | 43.49 mW |
| I/O thermal | 18.86 mW |
| **Total thermal** | **92.41 mW** |

### Synthesis Warnings

184 warnings, 0 errors, 1 critical warning (no exact pin locations; the
portable project leaves pin assignment to the board). No inferred latches, no
multi-driven nets. Pre-existing truncated-assignment and memory-file-size
warnings are in the calculation RTL.

Full synthesis artifacts: `synth/person_cnn_top/`

## 8. Usage Constraints

- `clk`: 50 MHz (20 ns). No other clock domain.
- Reset `rst_n`: synchronous, active-low, sampled on the rising `clk` edge. Hold
  it low for at least one `clk` edge. There is no asynchronous reset path.
- Image input: an 8-bit header `0xA5` in its own CS-low interval, then 4096
  packets in raster order, `(0,0)` first and `(63,63)` last. Each packet is
  32 bits, mode 0, MSB first: byte 0 `{2'b01,pixel,2'b10}`, byte 1
  `{2'b11,pos_x}`, byte 2 `{2'b00,pos_y}`, byte 3 `{4'b1010,crc4}`.
  SCK ≤ `clk/4` (12.5 MHz at 50 MHz; 2.5 MHz in this build). CS timing:
  low ≥ 5 `clk` (100 ns at 50 MHz) before the first SCK edge, low ≥ 3 `clk`
  (60 ns) after the last edge, and high ≥ 3 `clk` between transactions.
- `spi_busy` is high only during compute. Use its falling edge as an
  edge-triggered interrupt, or poll `spi_result_ready`. Do **not** poll
  `spi_busy == 0` right after the last image packet: it is already low during
  `T_RX`, so a level poll can mistake "still receiving" for "result ready".
  `busy` is the combinational source; use `spi_busy` on a pad.
- A new frame starts only with a header. A repeated `0xA5` header also aborts
  and restarts a frame in progress, which is the recovery path after a lost
  packet.
- A header is accepted only in `T_IDLE` and `T_RX`. In `T_RUN`, `T_DEC`,
  `T_RES`, and `T_GAP` the collector's `cs` input is masked high, so the
  transaction is ignored silently: no `err_pulse`, no `frame_err`, and no new
  frame. In `T_RES` the sender may see the transaction as a short aborted read;
  it keeps the pending packet. The master cannot infer these states from
  `spi_busy` alone.
- Safe time to start a new frame: `spi_busy = 0`, `spi_result_ready = 0`, and
  at least 100 `clk` after the previous readback CS rise. At startup, if
  `spi_result_ready = 1`, consume the stale result first; otherwise the header
  is ignored and the top remains in `T_RES`.
- Result: read only while `spi_result_ready = 1`, on the same `spi_cs`, with
  exactly 48 SCK cycles. The packet is
  `{result[31:0], person, frame_err, 6'b0, crc8}`, CRC-8 poly `8'h07`, init
  `8'hFF`. The nonzero init makes an all-zero frame invalid, so a repeated read
  or a stuck-low MISO cannot pass CRC; a real `D=0` packet carries
  `crc8 = 8'h39`. `frame_err = 1` means the frame lost or rejected a pixel;
  retransmit.
- The readback is one-shot: a complete 48-bit read clears `spi_result_ready`,
  and a second read returns zero.
- `T_RES` has no timeout. If the master never reads, the top stays there with
  `spi_busy = 0` and `spi_result_ready = 1`, and ignores all headers. The only
  normal exit is a complete 48-bit read; reset also recovers.
- After the readback CS rise, wait at least 100 `clk` before sending the next
  header. The top refuses all SPI input during that guard (`T_GAP`).

## 9. Instantiation Template

Parameters: none. The network shape is fixed by `layer_cfg`; the SPI submodules
use `RS_LV = 0`.

```verilog
person_cnn_top u_cnn (
    .clk              (clk),
    .rst_n            (rst_n),

    // single shared SPI slave port
    .spi_sck          (spi_sck),
    .spi_mosi         (spi_mosi),
    .spi_cs           (spi_cs),
    .spi_miso         (spi_miso),
    .spi_busy         (spi_busy),
    .spi_result_ready (spi_result_ready),

    .busy             (busy),
    .people           (people),

    // debug: leave open in a production build
    .dbg_s_c           (5'd0),
    .dbg_s_data        (),
    .dbg_D             (),
    .dbg_acc_fc0       (),
    .dbg_acc_fc1       (),
    .dbg_acc_v         (),
    .dbg_acc_layer     (),
    .dbg_acc_y         (),
    .dbg_acc_x         (),
    .dbg_acc_cbase     (),
    .dbg_acc_mask      (),
    .dbg_acc_d0        (), .dbg_acc_d1(), .dbg_acc_d2(), .dbg_acc_d3(),
    .dbg_acc_d4        (), .dbg_acc_d5(), .dbg_acc_d6(), .dbg_acc_d7(),
    .dbg_q_v           (),
    .dbg_q_layer       (),
    .dbg_q_c           (),
    .dbg_q_y           (),
    .dbg_q_x           (),
    .dbg_q_data        ()
);
```

## 10. Master Integration

### 10.1 Wiring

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

### 10.2 Interrupt and readback sequence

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

Master steps:

1. At startup, if `spi_result_ready = 1`, read and discard the stale result
   first; otherwise the top is in `T_RES` and will ignore the header.
2. Send the `0xA5` header, then the 4096 image packets.
3. Use the **falling edge** of `spi_busy` as an edge-triggered interrupt, or
   poll `spi_result_ready`. Do not poll `spi_busy == 0` right after the last
   packet: it is already low during `T_RX`.
4. In the ISR, wait for `spi_result_ready = 1` before pulling `spi_cs` low.
   The packet loads one to two `clk` after `spi_busy` falls.
5. Read exactly 48 bits on the same `spi_cs`, then raise `spi_cs`.
6. Wait at least 100 `clk` after the CS rise before sending the next header.

If the result is pending and the master does not read, the top stays in
`T_RES` indefinitely; a header will not start a frame. Only a complete read or
a reset recovers.

### 10.3 Timing after the last image packet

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

`tb_top` measures 685,304 `clk` between the end of the image feed and
`spi_busy` falling (13.71 ms at 50 MHz). The 100-clk guard is counted from the
readback CS rise, not from `spi_busy` falling.

A standalone copy of this integration guide is in
[`person_cnn_top_spi_master_guide.md`](person_cnn_top_spi_master_guide.md).
