# spi_result_sender — Design Proposal

> **Superseded (2026-12-12).** The top now uses one shared `spi_cs` instead of
> a dedicated `cs_tx`, a complete 48-bit read consumes the packet (one-shot,
> `read_done`), and CRC-8 init is `8'hFF` so an all-zero frame is invalid.
> Authoritative documents: `doc/spi_result_sender.md`,
> `doc/person_cnn_top.md`, and `doc/person_cnn_top_spi_master_guide.md`. This
> file is kept as the original design rationale.

## Function Description

The module is an SPI-slave readback front end for `person_cnn_top`. It accepts
a 32-bit CNN result, a person flag and a per-frame error flag, builds a 48-bit
readback packet, and shifts it out on `miso` while the master holds `cs_tx` low
and clocks 48 SCK cycles. SCK and `cs_tx` are asynchronous and are oversampled
with the 50 MHz system clock; SCK is never used as a clock.

`result_ready` tells the master a packet is available. It is asserted when the
packet is loaded and is cleared only by the next frame start (`frame_start`),
not by a completed read. A CRC failure therefore leaves the packet available
for a retry; the master can reread it as many times as needed until the next
image frame begins. The result registers are copied into the TX shift register
only while `cs_tx` is high, so the packet cannot change mid-transaction.

## Ports

| Name | Direction | Width | Description |
|------|-----------|-------|-------------|
| `clk` | input | 1 | FPGA system clock, 50 MHz |
| `rst_n` | input | 1 | Synchronous reset, asserted when equal to `RS_LV` |
| `sck` | input | 1 | SPI clock, asynchronous, ≤ `clk/8` (6.25 MHz at 50 MHz); 2.5 MHz recommended |
| `cs_tx` | input | 1 | Active-low readback chip select, asynchronous |
| `frame_start` | input | 1 | One-cycle pulse at the start of a new image frame; clears the old result |
| `result_valid` | input | 1 | One-cycle pulse: a new CNN result is available |
| `result` | input | `[31:0]` | CNN result word |
| `person` | input | 1 | Person-detection flag |
| `frame_err` | input | 1 | Sticky per-frame error flag from the collector's error events |
| `miso` | output | 1 | SPI data, mode 0, MSB first |
| `result_ready` | output | 1 | Packet available / master may read; level |

## Parameters

| Parameter | Default | Legal Range | Description |
|-----------|---------|-------------|-------------|
| `RS_LV` | 0 | 0, 1 | Reset active level; reset is asserted while `rst_n == RS_LV`. Default 0 = active-low. |

No cross-parameter constraints.

## Architecture

### Pattern scan

| Pattern | Applies | Use |
|---------|---------|-----|
| P7 pulse/level conversion | yes | SCK rising-edge strobe from the synchronized level; history flop reset to 0. |
| P3 counter with wrap & strobe | yes | 6-bit readback bit counter, 0–47. |
| P14 LFSR / PRBS | yes | CRC-8 recurrence (poly x^8+x^2+x+1) over the 40 packet bits at build time. |
| CodingStyle §15 synchronizers | yes | Two-flop synchronizers on `sck` and `cs_tx`. |
| P1 stream FIFO | no | One 48-bit readback register; the master reads on demand. |
| P4 / P8 / P9 / P10 | no | No RAM and no pipelined memory read. |
| P5 sticky/W1C | no | `result_ready` is a level cleared by `frame_start`, not a racy one-shot. |

### Packet format

48 bits, MSB first:

| Bits | Content |
|------|---------|
| 47:16 | `result[31:0]` |
| 15 | `person` |
| 14 | `frame_err` |
| 13:8 | 6'b0 reserved |
| 7:0 | `crc8` |

Byte view: bytes 0–3 = `result[31:24]`, `[23:16]`, `[15:8]`, `[7:0]`; byte 4 =
`{person, frame_err, 6'b0}`; byte 5 = `crc8`.

`crc8` = CRC-8, poly x^8+x^2+x+1 (tap word `8'h07`), init `8'h00`, MSB first,
over the 40 bits `{result[31:0], person, frame_err, 6'b0}`. The 32-bit result is
kept intact; the extra flag costs 8 bits because byte alignment and CRC-8 are
cheaper than a ragged 41-bit frame with a weaker CRC.

### Datapath and control

```mermaid
flowchart LR
    sck --> sck_sync["sck 2-FF sync"]
    cs_tx --> cs_sync["cs_tx 2-FF sync"]
    sck_sync --> edge["SCK rising-edge detect (P7)"]
    result_valid --> reslatch["result/person/frame_err latch"]
    result --> reslatch
    person --> reslatch
    frame_err --> reslatch
    reslatch --> crc["CRC-8 over 40 bits (P14)"]
    crc --> txload["48-bit TX register load while cs high"]
    cs_sync --> fsm["FSM: IDLE / SHIFT / DONE"]
    fsm --> txload
    edge --> shifter["48-bit shift + 6-bit bit counter (P3)"]
    fsm --> shifter
    txload --> shifter
    shifter --> miso
    frame_start --> ready["result_ready / tx_loaded clear"]
    fsm --> ready
```

### FSM design

| State | Encoding | Meaning |
|-------|----------|---------|
| `S_IDLE` | `2'd0` | `cs_tx` high; packet may be loaded |
| `S_SHIFT` | `2'd1` | `cs_tx` low; `miso` shifts on SCK rising edges |
| `S_DONE` | `2'd2` | 48 bits sent; `miso` drives 0 until `cs_tx` rises |

- Encoding: binary, three states.
- Reset state: `S_IDLE`.
- Outputs: Moore/registered. `miso` is preloaded with `tx_ff[47]` when entering
  `S_SHIFT`, updated on each SCK rising strobe, and forced to 0 in `S_DONE`.
  `result_ready` is a register outside the FSM.
- Illegal-state recovery: the `default` arm returns to `S_IDLE`.

```mermaid
stateDiagram-v2
    [*] --> S_IDLE
    S_IDLE --> S_SHIFT: cs_sync low & tx_loaded
    S_IDLE --> S_IDLE: cs_sync low & !tx_loaded (miso 0)
    S_SHIFT --> S_SHIFT: sck_rise & bit_cnt != 47
    S_SHIFT --> S_DONE: sck_rise & bit_cnt == 47
    S_SHIFT --> S_IDLE: cs_sync high (abort, packet kept)
    S_DONE --> S_IDLE: cs_sync high (read complete, packet kept)
    S_DONE --> S_DONE: sck_rise (ignored)
```

### Readback shift timing

- `S_IDLE` with `cs_tx` high and a pending result: load
  `tx_ff = {result, person, frame_err, 6'b0, crc8}` and set `tx_loaded_ff`.
- `cs_sync` low with `tx_loaded_ff = 1`: enter `S_SHIFT`, preload
  `miso <= tx_ff[47]`. `cs_tx` low for ≥ 5 `clk` before the first SCK edge gives
  the synchronizers time to reach this state.
- On entering `S_SHIFT`, the stored packet `tx_ff` is copied into the
  per-transaction shift register `tx_sr_ff`; `miso` is preloaded with
  `tx_sr_ff[47]`.
- Each SCK rising strobe: `tx_sr_ff <= {tx_sr_ff[46:0], 1'b0}` and
  `miso <= tx_sr_ff[46]`; increment `bit_cnt_ff`.
- On the 48th strobe (`bit_cnt_ff == 47`): `miso <= 0`, enter `S_DONE`.
- `cs_tx` high in `S_SHIFT` aborts: return `S_IDLE`, keep `tx_loaded_ff` and
  `result_ready`, so the master may retry.
- `cs_tx` high in `S_DONE` completes the read but **keeps** `result_ready` and
  `tx_loaded_ff`. The master may reread the same packet.
- `frame_start` clears `result_ready`, `tx_loaded_ff`, and `res_pend_ff`. It is
  the only event that invalidates a result.

### CRC-8

`crc8` is computed over the 40 bits `{result[31:0], person, frame_err, 6'b0}`,
MSB first, poly x^8+x^2+x+1 (tap `8'h07`, init `8'h00`). The recurrence per bit
is the P14 LFSR form: shift left, XOR the polynomial when the outgoing MSB XOR
the data bit is 1. CRC is evaluated combinationally when a result is loaded.

### Pipeline table

| Stage | Registers | Computation | Valid qualifier | Stall/bubble |
|-------|-----------|-------------|-----------------|--------------|
| Synchronizer | `sck_meta_ff`, `sck_sync_ff`, `cs_meta_ff`, `cs_sync_ff` | Two-flop capture of the asynchronous pins | always | none |
| Edge / sync | `sck_prev_ff` | `sck_rise = sck_sync_ff & ~sck_prev_ff` | `cs_sync_ff` low | none |
| Result latch | `res_ff[33:0]`, `res_pend_ff` | Latch `{frame_err, person, result}` on `result_valid` | `result_valid` | pending result waits for `cs_tx` high |
| TX load | `tx_ff[47:0]`, `tx_loaded_ff` | CRC + packet build while `cs_tx` high | `res_pend_ff` | holds until `frame_start` |
| Shift out | `tx_sr_ff[47:0]`, `bit_cnt_ff[5:0]`, `miso` | Copy `tx_ff` on entry; serial shift on `sck_rise` | `state_ff == S_SHIFT` | none; readback is master-paced |

### Storage inventory

| Register | Width | Reset | Notes |
|----------|-------|-------|-------|
| `sck_meta_ff`, `sck_sync_ff`, `sck_prev_ff` | 1 each | 0 | SCK synchronizer and P7 history flop |
| `cs_meta_ff`, `cs_sync_ff` | 1 each | 0 | `cs_tx` synchronizer |
| `state_ff` | 2 | `S_IDLE` | FSM state |
| `bit_cnt_ff` | 6 | 0 | 0–47; cleared when entering `S_SHIFT` |
| `res_ff` | 34 | 0 | Latched `{frame_err, person, result}` |
| `res_pend_ff` | 1 | 0 | A result is waiting for a `cs_tx`-high load slot |
| `tx_ff` | 48 | 0 | `{result, person, frame_err, 6'b0, crc8}`; kept until `frame_start` |
| `tx_sr_ff` | 48 | 0 | Per-transaction copy of `tx_ff`; shifted during a read |
| `tx_loaded_ff` | 1 | 0 | TX holds a packet; cleared only by `frame_start` |
| `result_ready` (output reg) | 1 | 0 | Packet available; cleared only by `frame_start` |
| `miso` (output reg) | 1 | 0 | Serial data; 0 outside a transaction |

No RAM, so P4 preclear and P8 read-during-write do not apply.

### Decision notes

- **48-bit packet with CRC-8 and `frame_err`.** The 32-bit result is kept
  intact. A 41-bit packet with CRC-7 was rejected: byte alignment and the
  stronger CRC-8 are worth the extra SCK cycles for a rare readback, and
  `frame_err` must travel with the result so the master can retransmit a frame
  that lost a pixel.
- **Keep the packet until the next frame start.** Clearing on a 48-bit read
  (the requirement's original rule) makes a CRC failure unrecoverable without
  re-running inference. `frame_start` is an internal top signal, available
  because this module is instantiated inside `person_cnn_top`.
- **Result latched in `res_ff`, copied to `tx_ff` only while `cs_tx` is high.**
  This satisfies the "content cannot change during a transaction" rule.
- **`result_ready` set at TX load.** `frame_start` is the only clear. This
  allows unlimited rereads and does not expose a half-built TX register.
- **Abort keeps the packet.** `cs_tx` high before bit 48 cancels the
  transaction without clearing `result_ready`.
- **`frame_start` during a readback.** It clears `result_ready` immediately;
  the master must not start a new image frame while a readback is in flight.

### Integration into `person_cnn_top`

This module is a submodule of `person_cnn_top`; `varch` instantiates and wires
it inside that module.

- `sck` and the dedicated readback chip select `cs_tx` come from the SPI pads;
  `miso` drives the MISO pad.
- `frame_start` = accepted `input_first` (the `T_IDLE → T_RX` transition), a
  one-cycle pulse.
- `result_valid` must be asserted **one cycle after** the `T_DEC` update of
  `people`: `people` and `fc_D` are registered at `T_DEC`, so a `result_valid`
  in that same cycle would latch the previous frame's `person`. Generate
  `result_valid` in the first `T_IDLE` cycle after `T_DEC`.
- `result` = `fc_D` (32-bit signed). `gap_fc` documents that `D` is valid when
  `done = 1` and remains valid until the next start, so it is stable at
  `result_valid`.
- `person` = `people` (the registered top output) when `result_valid` is
  delayed one cycle. Alternatively connect `person` directly to `gap_fc.people`
  and pulse `result_valid` at `T_DEC`.
- `frame_err` = sticky top register set on any collector `err_pulse` while
  receiving/processing a frame, cleared on accepted `input_first`.

## Algorithm

1. Synchronize `sck` and `cs_tx` through two flip-flops each; hold
   `sck_prev_ff` and compute the SCK rising-edge strobe.
2. On `result_valid`: latch `{frame_err, person, result}` into `res_ff` and set
   `res_pend_ff`.
3. In `S_IDLE` with `cs_sync_ff` high and `res_pend_ff` set: compute `crc8` over
   `{res_ff[31:0], res_ff[32], res_ff[33], 6'b0}`, load `tx_ff`, set
   `tx_loaded_ff`, clear `res_pend_ff`, and set `result_ready`.
4. On `cs_sync_ff` low with `tx_loaded_ff`: clear `bit_cnt_ff`, preload
   `miso <= tx_ff[47]`, enter `S_SHIFT`.
5. In `S_SHIFT`, on every `sck_rise`: shift `tx_sr_ff` left, drive `miso` with
   the next bit, and increment `bit_cnt_ff`. After the 48th strobe drive `miso = 0`
   and enter `S_DONE`.
6. `cs_sync_ff` high in `S_SHIFT` aborts to `S_IDLE` with the packet and
   `result_ready` intact.
7. `cs_sync_ff` high in `S_DONE` completes the read but keeps `tx_loaded_ff`
   and `result_ready`; the packet remains readable.
8. `frame_start` clears `result_ready`, `tx_loaded_ff`, and `res_pend_ff`.
9. In `S_IDLE` with `cs_sync_ff` low and no loaded packet, hold `miso = 0` and
   do not shift.

## Timing

- Clock domain: single `clk` at 50 MHz. `sck` and `cs_tx` are asynchronous
  inputs, not clock domains.
- SCK: ≤ `clk/8` (6.25 MHz at 50 MHz); 2.5 MHz recommended. Mode 0, MSB first.
- Transaction: 48 SCK cycles. 19.2 µs at 2.5 MHz.
- Readback latency: bit 47 is preloaded after `cs_sync` falls; each later bit is
  registered on the detected SCK rising strobe, 2–3 `clk` after the physical
  edge and at least 5 `clk` before the next edge.
- `result_valid` to `result_ready`: 1 `clk` when `cs_tx` is high; deferred until
  the current readback ends and `cs_tx` returns high otherwise.
- `result_ready` clear: one `clk` after `frame_start`.
- Throughput: one 48-bit readback per transaction, repeatable until the next
  `frame_start`; no back-pressure.

## Implementation Notes (vfill)

<!-- vfill records design updates and debug notes here, updating in place. -->
