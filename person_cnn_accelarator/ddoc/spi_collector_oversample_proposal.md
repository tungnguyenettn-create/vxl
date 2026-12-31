# spi_collector_oversample — Design Proposal

> **Superseded (2026-12-12).** Every frame now starts with an 8-bit `0xA5`
> header in its own CS-low interval; `hdr_ok` restarts `rx_buffer`, packets
> without a header are rejected, and `cs` is shared with the readback path.
> Authoritative documents: `doc/spi_collector_oversample.md`,
> `doc/person_cnn_top.md`, and `doc/person_cnn_top_spi_master_guide.md`. This
> file is kept as the original design rationale.

## Function Description

The module is an SPI-slave front end for `rx_buffer`. It samples an SPI stream
(SCK ≤ 20 MHz) with the 50 MHz system clock, synchronizes the asynchronous SPI
inputs through two flip-flops, detects SCK rising edges, shifts in 4-byte
packets, and validates their framing and CRC-4. For each **valid packet**
(the protocol term; not to be confused with `rx_buffer`'s `accept` input) it
emits one registered pixel beat (`pixel_valid`, `pixel`, `pos_x`, `pos_y`).

Frame boundaries are derived from the packet's own `pos_x`/`pos_y`, not from a
blind packet counter: `input_first` accompanies the valid pixel at `(0,0)` and
`input_last` the valid pixel at `(63,63)`. A lost, corrupted or duplicated
packet therefore leaves a hole in one frame instead of shifting every later
frame until reset. Both flags are asserted only in the same cycle as
`pixel_valid` and are 0 otherwise.

The module exposes `rx_buffer`'s acceptance condition as an `accept` input and
gates beats on it. The master-facing busy indication is `person_cnn_top`'s
existing `busy` output (`tstate != T_IDLE`), routed to the SPI master by the top;
this module does not generate a busy flag and does not drive `miso`. Invalid
packets, refused beats and protocol errors produce a one-cycle `err_pulse` with
a 2-bit `err_code` and a saturating 8-bit `err_count`.

## Ports

| Name | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk` | input | 1 | FPGA system clock, 50 MHz |
| `rst_n` | input | 1 | Synchronous reset, asserted when equal to `RS_LV` |
| `sck` | input | 1 | SPI clock, ≤ 20 MHz, asynchronous |
| `mosi` | input | 1 | SPI MOSI, mode 0, MSB first |
| `cs` | input | 1 | Active-low chip select, frames one 4-byte packet |
| `accept` | input | 1 | Top-level stream-accept level (same net as `rx_buffer.accept`); beats are emitted only while high |
| `input_first` | output | 1 | Frame-start flag, asserted with the valid `(0,0)` pixel and `pixel_valid` |
| `input_last` | output | 1 | Frame-end flag, asserted with the valid `(63,63)` pixel and `pixel_valid` |
| `pixel_valid` | output | 1 | One-cycle pulse marking an accepted valid packet |
| `pixel` | output | `[3:0]` | Decoded pixel value |
| `pos_x` | output | `[5:0]` | Decoded pixel column |
| `pos_y` | output | `[5:0]` | Decoded pixel row |
| `err_pulse` | output | 1 | One-cycle pulse for any rejected, refused or protocol-error event |
| `err_code` | output | `[1:0]` | Error class, valid with `err_pulse`: `01` bad packet, `10` beat refused, `11` protocol/boundary error |
| `err_count` | output | `[7:0]` | Saturating count of `err_pulse` events |

## Parameters

| Parameter | Default | Legal Range | Description |
|-----------|---------|-------------|-------------|
| `RS_LV` | 0 | 0, 1 | Reset active level; reset is asserted while `rst_n == RS_LV`. Default 0 = active-low. |

No cross-parameter constraints.

## Architecture

### Pattern scan

| Pattern | Applies | Use |
|---------|---------|-----|
| P7 pulse/level conversion | yes | Rising-edge strobe from the synchronized SCK level; the history flop resets to 0 so no phantom edge is produced out of reset. |
| P3 counter with wrap & strobe | yes | 6-bit bit counter (0–31), 12-bit debug packet counter (saturating), 8-bit saturating error counter. |
| P14 LFSR / PRBS | yes | CRC-4 over the 24 payload bits, poly x^4+x+1, init 4'hF. |
| CodingStyle §15 synchronizers | yes | Two-flop synchronizers `*_meta_ff` / `*_sync_ff` on `sck`, `mosi`, `cs`. SCK is oversampled as a signal (P7), not routed as a clock; the design stays single-clock. |
| P1 stream FIFO | no | Upstream cannot outrun `rx_buffer` (one packet per 32 SCK cycles versus one pixel/clk). Beats are gated by `accept`; a FIFO would add latency without adding a retry path. |
| P5 sticky/W1C | no | Errors are counted and pulsed, never latched as a clear-on-read status. |
| P4 / P8 / P9 / P10 | no | No RAM, no pipelined memory read, no latency-bearing datapath to align. |

### Frame boundary rule (replaces packet counting)

A frame is the set of pixels with `pos_x`,`pos_y` ∈ 0–63. The flags come from
the position carried in each valid packet:

- `input_first` = accepted valid packet with `pos_x == 0 && pos_y == 0`.
- `input_last` = accepted valid packet with `pos_x == 63 && pos_y == 63`.

Both are registered together with the pixel beat and are 0 in every other
cycle. This makes framing self-synchronizing: after any packet loss,
corruption or duplication, the next `(0,0)` packet starts the next frame
correctly. A missing `(0,0)` packet costs that one frame (no `input_first`, so
`rx_buffer` does not start reception); a missing interior pixel leaves one
hole. A missing interior pixel therefore damages only its own frame. A missing
`(63,63)` packet is different: `input_last` never arrives, the top stays in
`T_RX` with `busy = 1`, and only the master's timeout-retransmit rule (`###
Integration constraints`) recovers it.

`pkt_cnt_ff` (12 bit) remains as a **debug check only**; it never drives a
frame flag. It counts accepted valid packets since the last `(0,0)` and
saturates at 4095:

- accepted `(0,0)`: if the counter is not 0, pulse `err_code = 11` (previous
  frame incomplete or duplicate start); reload to 1.
- accepted `(63,63)`: if the counter is not 4095, pulse `err_code = 11`
  (frame had a hole or duplicate); reload to 0.
- any other accepted pixel: increment, saturating at 4095.

### Accept, external busy and beat gating

`accept` is a level copied from the top's `rx_buffer.accept` (`tstate ==
T_IDLE || tstate == T_RX`) and is used only to gate beats. The master-facing
busy indication is `person_cnn_top`'s `busy` output (`tstate != T_IDLE`), routed
to the SPI master by the top. The master starts a frame only while `busy` is 0
(`T_IDLE`). `busy` is high during `T_RX` as well, but the master is already
sending that frame and does not re-check the line until it has finished. This
module therefore has no `miso` output and no internal busy register.

A valid packet completed while `accept` is low is **not** emitted: no
`pixel_valid`, no flags, `err_code = 10`, and `err_count` increments. This
turns `rx_buffer`'s formerly silent drop into a visible error.

The master's rule is **not** "send only while `busy = 0`". It is:

1. Start a frame only while `busy = 0` (`T_IDLE`).
2. Finish the frame without re-checking `busy`; `busy` goes high in `T_RX` as
   soon as the first pixel is accepted.
3. If no completed result appears within `T_frame_max + T_infer_max + margin`,
   retransmit the **whole frame regardless of `busy`**. A retransmitted `(0,0)`
   reaches `rx_buffer` while the top is stuck in `T_RX`; `rx_buffer` accepts
   `input_first` in the active states, discards the stale cache, and starts a
   fresh frame. The retransmission's `(63,63)` produces `frame_ready`, which
   moves the top `T_RX → T_RUN`. This is the only recovery path for a lost
   `(63,63)` packet.

### Datapath and control

```mermaid
flowchart LR
    sck --> sck_sync["sck 2-FF sync"]
    mosi --> mosi_sync["mosi 2-FF sync"]
    cs --> cs_sync["cs 2-FF sync"]
    sck_sync --> edge["SCK rising-edge detect (P7)"]
    edge --> shifter["32-bit shift register + 6-bit bit counter (P3)"]
    mosi_sync --> shifter
    cs_sync --> fsm["FSM: IDLE / RECV / DONE"]
    fsm --> shifter
    shifter --> decode["packet decode, header/tail/sync/CRC-4 check (P14)"]
    decode --> gate["valid & accept gate"]
    accept --> gate
    gate --> frame["position flags + debug packet counter"]
    gate --> err["error pulse / code / saturating count"]
    gate --> outreg["output registers"]
    frame --> outreg
```

`sck_sync`, `mosi_sync`, `cs_sync`, the edge detector, shifter, decode, gate,
and output registers are datapath; the FSM and the error registers are control.
The FSM sequences packet reception only; it owns no pixel data. The busy
indication is outside this module: `person_cnn_top` routes its own `busy`
output to the SPI master.

### FSM design

| State | Encoding | Meaning |
|-------|----------|---------|
| `S_IDLE` | `2'd0` | CS high, no packet in progress; bit counter cleared |
| `S_RECV` | `2'd1` | CS low, shifting MOSI on SCK rising edges |
| `S_DONE` | `2'd2` | 32 bits received; waiting for CS high |

- Encoding: binary (`localparam [1:0]`). Three states with no speed-critical
  output decode; one-hot adds no benefit.
- Reset state: `S_IDLE`.
- Outputs: Moore-style, registered. On the 32nd SCK rising edge of a valid,
  accepted packet, `pixel`, `pos_x`, `pos_y`, `input_first`, `input_last`, and
  `pixel_valid` are loaded; `pixel_valid` and both flags are one-cycle pulses
  and default to 0 every other cycle. Error outputs behave the same way.
- Illegal-state recovery: the `default` arm of the next-state logic returns to
  `S_IDLE`.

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

The next-state logic is a single combinational `state_ns` block with
`default: S_IDLE` (`CodingStyle §16`). `cs_sync_ff` high asynchronously to the
SCK strobe aborts a partial packet and clears the bit counter; the abort pulses
`err_code = 11` only when the FSM was in `S_RECV`. Extra SCK edges in `S_DONE`
are ignored for data and pulse `err_code = 11`.

### Decode timing

On the 32nd rising-edge strobe, decode `sr_next = {sr_ff[30:0],
mosi_sync_ff}` — the current shift register with the just-sampled MOSI bit
already in bit 0. The decode is combinational in that same cycle and its
results are registered at the end of it. There is no separate decode cycle, so
`pixel_valid` is one `clk` after the synchronized 32nd edge.

### Pipeline table

| Stage | Registers | Computation | Valid qualifier | Stall/bubble |
|-------|-----------|-------------|-----------------|--------------|
| Synchronizer | `sck_meta_ff`, `sck_sync_ff`, `mosi_meta_ff`, `mosi_sync_ff`, `cs_meta_ff`, `cs_sync_ff` | Two-flop metastability capture of the asynchronous pins | always | none |
| Edge detect | `sck_prev_ff` | `sck_rise = sck_sync_ff & ~sck_prev_ff` | `cs_sync_ff` low | none |
| Shift / decode / latch | `sr_ff[31:0]`, `bit_cnt_ff[5:0]`, `pkt_cnt_ff[11:0]`, `err_count_ff[7:0]`, output ports | Shift MOSI on `sck_rise`; decode `sr_next`; apply the valid/accept gate; latch beat, flags and error on bit 31 | `sck_rise` | none |

These stages sum to the input-to-output latency in `## Timing`.

### Storage inventory

| Register | Width | Reset | Notes |
|----------|-------|-------|-------|
| `sck_meta_ff`, `sck_sync_ff`, `sck_prev_ff` | 1 each | 0 | SCK synchronizer and history flop for P7 |
| `mosi_meta_ff`, `mosi_sync_ff` | 1 each | 0 | MOSI synchronizer aligned with the SCK synchronizer |
| `cs_meta_ff`, `cs_sync_ff` | 1 each | 0 | CS synchronizer |
| `state_ff` | 2 | `S_IDLE` | FSM state |
| `bit_cnt_ff` | 6 | 0 | 0–31, saturates at 31; cleared on CS high and in `S_IDLE` |
| `sr_ff` | 32 | 0 | MSB-first packet shift register |
| `pkt_cnt_ff` | 12 | 0 | Debug-only accepted-packet count since `(0,0)`; saturates at 4095 |
| `err_count_ff` | 8 | 0 | Saturating count of error events |
| `pixel_valid` (output reg) | 1 | 0 | One-cycle pulse, default 0 each cycle |
| `pixel`, `pos_x`, `pos_y` (output regs) | 4 / 6 / 6 | 0 | Hold last accepted packet |
| `input_first`, `input_last` (output regs) | 1 each | 0 | One-cycle pulses, qualified by `pixel_valid` |
| `err_pulse`, `err_code` (output regs) | 1 / 2 | 0 | Error event pulse and class |
| `err_count` (output reg) | 8 | 0 | Copy of the saturating counter |

No RAM, so P4 preclear and P8 read-during-write do not apply.

### Decision notes

- **Position-based flags over packet counting.** Counting was rejected: one
  lost or duplicated packet shifted every later frame permanently. Positions
  are already in the packet and resynchronize every `(0,0)`. The counter is
  kept only as a diagnostic consistency check.
- **Flag qualification.** `input_first` and `input_last` are asserted only in
  the same cycle as `pixel_valid` and are cleared every other cycle. A
  registered, held flag would restart or end a frame on a later cycle.
- **Beats gated by `accept`.** `rx_buffer` silently ignores a beat while
  `accept` is low. Gating here means `pixel_valid` is only ever asserted when
  the beat is consumed, and a refusal is reported through `err_pulse` instead
  of vanishing.
- **Busy owned by `person_cnn_top`.** The master-facing busy line is the top's
  existing `busy` output (`tstate != T_IDLE`), not a collector-generated flag on
  `miso`. `busy` is low only in `T_IDLE`, which is the correct "safe to start a
  frame" condition; during `T_RX` the master is mid-frame and does not need to
  sample it again. This keeps one busy definition in the system. The master
  still needs a timeout and whole-frame retry because neither signal reports a
  mid-frame drop.
- **SCK synchronizer delay vs 4× oversampling.** At 50 MHz `clk` and 20 MHz
  SCK, the SCK period is 4 `clk` cycles. SCK and MOSI use the same two-flop
  delay, so the MOSI value captured with a detected rising edge is the value
  sampled at that edge within the 200 ns half-period. 2.5 MHz is the operating
  point at 50 MHz clk; the module also works up to clk/4 with a near-50% duty
  cycle and low clock jitter.
- **CRC-4 replaces the three parity bits.** The pixel path carries 4096 packets
  per frame, so it gets the stronger check. Byte 3 becomes `{4'b1010, crc4}`:
  the sync nibble shrinks to 4 bits and CRC-4 covers the 24 payload bits. This
  is a wire-format change to the master contract; it is cheaper to make now,
  before master firmware is fixed.
- **No output buffer.** `pixel_valid` is a one-cycle pulse and the packet rate
  is at most 78k/s, far below `rx_buffer`'s one-pixel-per-`clk` capability.

### Integration into `person_cnn_top`

This module is a submodule of `person_cnn_top`; `varch` instantiates and wires
it inside that module. `accept` connects directly to the top's internal
`rx_buffer.accept` net, the pixel-beat outputs connect to the `rx_buffer` stream
inputs, and the master-facing busy pin is the top's existing `busy` output. No
wrapper module is used.

### Integration constraints

- **Master ordering.** `(0,0)` must be the first packet of a frame and
  `(63,63)` the last. Position flags assume raster order; a shuffled stream can
  assert `input_last` early and end the frame on the wrong pixel.
- **CS-high gap.** The collector leaves `S_DONE` only after it sees `cs` high.
  The master must keep `cs` high at least 3 `clk` cycles between packets.
- **Timeout and retransmit.** See `### Accept, external busy and beat gating`:
  retransmit the whole frame after `T_frame_max + T_infer_max + margin`,
  regardless of `busy`. The top's doc line "`input_first` accepted in IDLE
  only" is stale: `rx_buffer` accepts `input_first` in its active states, which
  is what makes the retransmit rescue work.
- **Frame error to the master.** The top must aggregate the collector's
  `err_pulse` into a sticky per-frame `frame_err_ff`: set on any `err_pulse`
  while a frame is being received or processed; cleared on the next accepted
  `input_first`. `frame_err_ff` is passed as the `frame_err` input of
  `spi_result_sender` so the readback packet tells the master the result is
  untrustworthy and the frame must be retransmitted. A hole otherwise leaves
  the previous frame's pixel (or power-up garbage) in `rx_buffer` memory.
- **Registered busy pin.** `busy` is a combinational decode of `tstate`.
  `varch` must register it before the pad to avoid glitches on the pin.
- **Reset discipline.** Every RTL module uses one synchronous, active-low
  reset sampled on the rising `clk` edge. There is no asynchronous reset path
  and no reset synchronizer; hold `rst_n` low for at least one `clk` edge.

## Algorithm

1. Synchronize `sck`, `mosi`, and `cs` with two flip-flops each.
2. Hold `sck_prev_ff`; on each `clk`, compute the SCK rising-edge strobe.
3. In `S_IDLE`, wait for `cs_sync_ff` low; clear the bit counter and shift
   register, then enter `S_RECV`.
4. In `S_RECV`, on every `sck_rise` shift `mosi_sync_ff` into `sr_ff`
   (MSB-first) and advance `bit_cnt_ff`. If `cs_sync_ff` goes high first, abort
   to `S_IDLE`, clear the counter, and pulse `err_code = 11`.
5. On the 32nd strobe (`bit_cnt_ff == 31`), form
   `sr_next = {sr_ff[30:0], mosi_sync_ff}` and decode:
   - byte 0 (`sr_next[31:24]`): header `sr_next[31:30] == 2'b01`,
     `pixel = sr_next[29:26]`, tail `sr_next[25:24] == 2'b10`;
   - byte 1 (`sr_next[23:16]`): header `sr_next[23:22] == 2'b11`,
     `pos_x = sr_next[21:16]`;
   - byte 2 (`sr_next[15:8]`): header `sr_next[15:14] == 2'b00`,
     `pos_y = sr_next[13:8]`;
   - byte 3 (`sr_next[7:0]`): sync nibble `sr_next[7:4] == 4'b1010`,
     `crc4 = sr_next[3:0]`, equal to the CRC-4 of
     `{sr_next[31:24], sr_next[23:16], sr_next[15:8]}` (poly x^4+x+1, init
     `4'hF`, MSB first).
6. If any check fails, enter `S_DONE`, pulse `err_code = 01`, and leave the
   packet counter and all beat outputs unchanged.
7. If the packet is valid but `accept` is low, enter `S_DONE`, pulse
   `err_code = 10`, and emit no beat.
8. If the packet is valid and `accept` is high, register the beat and set
   `pixel_valid`; set `input_first` when `pos_x == 0 && pos_y == 0` and
   `input_last` when `pos_x == 63 && pos_y == 63`; run the debug-counter check
   of the frame-boundary rule and pulse `err_code = 11` on a mismatch.
9. In `S_DONE`, ignore SCK data edges (pulse `err_code = 11` on an extra edge)
   and return to `S_IDLE` when CS rises.

`pixel_valid`, `input_first`, `input_last`, `err_pulse`, and `err_code` are
registered pulses; each defaults to 0 on every other cycle.

## Timing

- Clock domain: single `clk` at 50 MHz. SPI pins are asynchronous inputs, not a
  clock domain.
- SCK: nominal 2.5 MHz, max 12.5 MHz (`clk / 4` at 50 MHz), mode 0, MSB first.
- Bit rate: one MOSI bit per detected SCK rising edge; a packet is 32 bits.
- Packet rate: 32 SCK cycles = 640 `clk` cycles = 12.8 µs at 2.5 MHz; ≤ 78k packets/s.
- Full frame: 4096 packets = 131072 SCK cycles = 52.43 ms at 2.5 MHz SCK.
- Latency: `pixel_valid` is registered one `clk` after the synchronized 32nd
  SCK rising edge. Including two-flop synchronization and edge detection,
  physical pin-to-`pixel_valid` latency is at most 4 `clk` cycles.
- Throughput: one accepted packet per 32 SCK cycles; the output is a one-cycle
  pulse gated by `accept`, with no back-pressure.

## Implementation Notes (vfill)

<!-- vfill records design updates and debug notes here, updating in place. -->
