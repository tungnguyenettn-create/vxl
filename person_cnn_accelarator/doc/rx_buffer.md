# rx_buffer

## 1. Module Overview

Stream receiver for the 64×64, 4-bit input image. It packs two horizontally
adjacent pixels into one 9-bit memory word via a pipelined read-modify-write,
using a one-word write cache so back-to-back pixels never stall the stream. On
the last pixel of a frame it flushes the cache, latches completion, and asserts
`frame_ready` until the next frame starts.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `rst_n` | input | 1 | — | Synchronous active-low reset |
| `accept` | input | 1 | — | Stream is being accepted (top: IDLE or RX state) |
| `input_first` | input | 1 | — | This pixel is the first of a new frame |
| `input_last` | input | 1 | — | This pixel is the last of the frame |
| `pixel_valid` | input | 1 | — | Pixel is valid |
| `pixel` | input | `[3:0]` | — | Pixel value |
| `pos_x` | input | `[5:0]` | — | Pixel column (0–63) |
| `pos_y` | input | `[5:0]` | — | Pixel row (0–63) |
| `frame_ready` | output | 1 | 0 | Frame complete and fully written to memory |
| `rd_word` | input | `[8:0]` | — | Memory read data for the word being merged (1-cycle read) |
| `rd_addr` | output reg | `[9:0]` | 0 | Read address issued to memory (combinational) |
| `rd_bank` | output reg | 1 | 0 | Read bank select (combinational) |
| `we0` | output reg | 1 | 0 | Write enable, bank 0 (combinational) |
| `we1` | output reg | 1 | 0 | Write enable, bank 1 (combinational) |
| `wr_addr` | output reg | `[9:0]` | 0 | Write address (combinational) |
| `wr_data` | output reg | `[8:0]` | 0 | Write data (combinational) |

## 4. Interface Protocol

**Pixel stream.** There is no ready/back-pressure signal. When `accept = 1` and
`pixel_valid = 1`, the pixel is consumed that cycle. Pixels may be supplied
every cycle; the module sustains one pixel per cycle. `input_first` (with
`accept`) starts a frame and, when accompanied by `pixel_valid`, is consumed as
the first pixel. `input_first` without `pixel_valid` restarts reception without
consuming a pixel. `input_last` marks the final pixel and must be accompanied by
`pixel_valid`; an `input_last` without `pixel_valid` is ignored.

**Memory side.** The module issues a read (`rd_addr`, `rd_bank`) for a word and
expects `rd_word` in the following cycle (one cycle of registered read latency).
It writes a word back (`we0`/`we1`, `wr_addr`, `wr_data`) when the stream moves
to a different word, or at frame end.

**Framing.** `frame_ready` is a level, asserted 3–4 cycles after the last pixel
is accepted, and stays high until the next accepted `input_first`.

Word address: `pix_addr = {pos_y, pos_x}`; the packed word is
`pix_addr[11:1]` (`win`) and `pix_addr[0]` (`nib`) selects the low (0) or high
(1) nibble. Bit 10 of `win` selects the bank (`we0`/`we1`, `rd_bank`); bits 9:0
are the address.

Example transaction (raster order, including a stream gap):

| Cycle | `input_first` | `pixel_valid` | `input_last` | `pixel` / `pos` | State after | Memory action | Effect |
|-------|---------------|---------------|--------------|------------------|-------------|---------------|--------|
| 1 | 1 | 1 | 0 | p0 / (0,0) | `RD` | read word 0 | Frame starts; word 0 read, pixel pending |
| 2 | 0 | 1 | 0 | p1 / (1,0) | `CACHE` | — | Same word: p1 merges with read data |
| 3 | 0 | 1 | 0 | p2 / (2,0) | `RD` | write word 0, read word 1 | Word 0 flushed; p2 pending |
| 4 | 0 | 0 | 0 | — | `CACHE` | — | Stream gap; word 1 read data merges |
| 5 | 0 | 1 | 0 | p3 / (3,0) | `CACHE` | — | Same word: p3 merges with p2 |
| 6 | 0 | 1 | 0 | p4 / (4,0) | `RD` | write word 1, read word 2 | Word 1 flushed; p4 pending |
| ... | | | | | | | one pixel per cycle |
| N-1 | 0 | 1 | 0 | p4094 / (62,63) | `RD` | write word 2046, read word 2047 | First pixel of final word pending |
| N | 0 | 1 | 1 | p4095 / (63,63) | `CACHE_L` | — | Last pixel merges with pending read |
| N+1 | 0 | 0 | 0 | — | `READY` | write word 2047 | Final word flushed |
| N+2 | 0 | 0 | 0 | — | `READY` | — | Completion latched into `ready` |
| N+3 | 0 | 0 | 0 | — | `READY` | — | `frame_ready` high |

There is no back-pressure path; a stalled upstream appears as cycles with
`pixel_valid = 0`. During such gaps the module resolves a pending read into the
cache (as in cycle 4) and writes back a dirty cached word once the read is
resolved.

## 5. Reset Behavior

Synchronous, active-low (`rst_n` sampled on the rising `clk` edge). On reset
the FSM enters `IDLE`, and `ready`, `cw_addr`, `cw_data`, `pend_pix`, `pend_nib`
reset to 0. The combinational memory outputs (`rd_addr`, `rd_bank`, `we0`,
`we1`, `wr_addr`, `wr_data`) default to 0 when the cache is empty and no pixel
is taken; they are not registered state.

Reset discards any partially received frame and any pending read/write; the
packed image memory is not cleared by this module.

## 6. Timing Characteristics

- Pixel throughput: one pixel per clock while `accept = 1`; back-to-back pixels
  share the one-word cache, so no wait states are inserted.
- Read-merge pipeline: one cycle from read issue (`rd_addr`/`rd_bank`) to
  `rd_word`.
- A word's pixels complete one cycle after its first pixel when a read was
  required; the same-word merge uses the register result.
- Frame-ready latency: 3 clocks after the last pixel if it hits the cached word
  (`RD`/`CACHE` → `CACHE_L` path), 4 clocks if it starts a new word
  (`RD_L` needs one extra cycle to resolve its read).
- Single clock domain.

## 7. Functional Description

A frame occupies 4096 pixels packed into 2048 nine-bit words, addressed
`{pos_y, pos_x} >> 1` across two 1024-word banks. For each incoming pixel the
module determines its word and nibble:

- If the word is already in the one-entry cache, the pixel merges in place with
  no memory access.
- Otherwise the module needs the word's current contents: it issues a read,
  and in the same cycle writes out the previous cached word (merged with the
  pending read result if that result has not arrived yet).

When the stream has no pixel (`pixel_valid = 0` or `accept = 0`), a pending
read is merged into the cache, and once resolved the dirty cached word is
written back. `input_last` marks the frame complete: the cache is flushed, the
completion is latched, and `frame_ready` remains high until the next accepted
`input_first`.

`input_first` always discards stale cache state: with `pixel_valid` it starts a
fresh read; without `pixel_valid` it restarts reception and drops the cached
word and any pending read result.

## 8. Algorithm / FSM

Reception is controlled by one encoded state register. `cw_addr`/`cw_data`
(the one-word cache) and `pend_pix`/`pend_nib` (the pixel awaiting its read
result) are datapath registers.

| State | Meaning | `frame_ready` |
|-------|---------|---------------|
| `IDLE` | No frame in progress, waiting for `input_first` | 0 |
| `RX` | Frame in progress, cache empty | 0 |
| `RD` | Cache holds a word, its read result still in flight | 0 |
| `CACHE` | Cache holds a word, read result merged, dirty | 0 |
| `RD_L` | `RD` with `input_last` seen | 0 |
| `CACHE_L` | `CACHE` with `input_last` seen | 0 |
| `READY` | Frame written, completion latched | 1 |

The `take` condition is `accept & pixel_valid & (input_first | active)`, where
`active` is true in `RX`, `RD`, and `CACHE`. After `input_last`, `active` is
false, so only a new `input_first` can start reception.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> RX: accept & input_first & !pixel_valid
    IDLE --> RD: take & input_first
    IDLE --> RD_L: take & input_first & input_last
    RX --> RX: accept & input_first & !pixel_valid
    RX --> RD: take & (input_first | new word)
    RX --> RD_L: take & input_last
    READY --> RD_L: take & input_first & input_last
    RD --> RD: take & different word
    RD --> CACHE: take & same word
    RD --> CACHE: !take (read resolves)
    CACHE --> RD: take & different word
    CACHE --> CACHE: take & same word
    CACHE --> RX: !take (cache flushed)
    RD --> RD_L: take & input_last & new/different word
    RD --> CACHE_L: take & input_last & same word
    CACHE --> RD_L: take & input_last & different word
    CACHE --> CACHE_L: take & input_last & same word
    RD_L --> CACHE_L: !take (read resolves)
    CACHE_L --> READY: !take (cache flushed)
    READY --> READY: !take (ready held)
    READY --> RX: accept & input_first & !pixel_valid
    READY --> RD: take & input_first
```

`frame_ready` is the registered `ready` bit: it is set on the cycle after
`CACHE_L` flushes the cache, matching the 3–4 cycle completion latency. It stays
high until the next accepted `input_first`.

In addition to the edges drawn, `accept & input_first & !pixel_valid` returns
to `RX` from any state, discarding the cached word and any pending read result;
that restart is omitted from the diagram to keep it readable.

## 9. Register Map

None.

## 10. Usage Constraints

- `input_first` must be asserted with `accept = 1`. With `pixel_valid = 1` it
  starts a frame; with `pixel_valid = 0` it restarts reception and discards any
  cached word and pending read.
- `input_last` must mark the true final pixel and be accompanied by
  `pixel_valid = 1`; without `pixel_valid` it is ignored and the frame never
  completes.
- Every pixel in the frame must be supplied exactly once; there is no
  back-pressure and no gap or duplicate detection.
- `pos_x`/`pos_y` define the packing address; they must be in 0–63 for a 64×64
  frame (2048 words, banks 0/1).
- `rd_word` must arrive exactly one cycle after `rd_addr`/`rd_bank`; the merge
  uses the value present in the cycle after the read.
- `accept` must stay asserted until `frame_ready`; deasserting it mid-frame
  stalls acceptance while the cache/pending pipeline still drains.
- `frame_ready` is a level, not a pulse; it clears only on the next accepted
  `input_first`.

## 11. Instantiation Template

```verilog
rx_buffer u_rx (
    .clk         (clk),
    .rst_n       (rst_n),
    .accept      (accept),      // in
    .input_first (input_first), // in
    .input_last  (input_last),  // in
    .pixel_valid (pixel_valid), // in
    .pixel       (pixel),       // in  [3:0]
    .pos_x       (pos_x),       // in  [5:0]
    .pos_y       (pos_y),       // in  [5:0]
    .frame_ready (frame_ready), // out
    .rd_word     (rd_word),     // in  [8:0]
    .rd_addr     (rd_addr),     // out [9:0]
    .rd_bank     (rd_bank),     // out
    .we0         (we0),         // out
    .we1         (we1),         // out
    .wr_addr     (wr_addr),     // out [9:0]
    .wr_data     (wr_data)      // out [8:0]
);
```
