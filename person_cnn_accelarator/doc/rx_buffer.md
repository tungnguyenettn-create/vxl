# rx_buffer

## 1. Module Overview

Stream receiver for the 64×64, 4-bit input image. It packs two horizontally
adjacent pixels into one 9-bit memory word via a pipelined read-modify-write,
using a one-word write cache so back-to-back pixels never stall the stream. On
the last pixel of a frame it flushes the cache and asserts `frame_ready`.

## 2. Parameters

None.

## 3. Ports

| Name | Direction | Width | Reset Value | Description |
|------|-----------|-------|-------------|-------------|
| `clk` | input | 1 | — | Clock |
| `rst_n` | input | 1 | — | Async active-low reset |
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

**Pixel stream.** There is no ready/back-pressure. When `accept = 1` and
`pixel_valid = 1`, the pixel is consumed that cycle. `input_first` (with
`accept`) starts a frame and must coincide with the first valid pixel.
`input_last` marks the final pixel. Pixels may be supplied every cycle; the
module sustains one pixel per cycle.

**Memory side.** The module issues a read (`rd_addr`, `rd_bank`) for a word and
expects `rd_word` one cycle later. It writes that word back (`we0`/`we1`,
`wr_addr`, `wr_data`) when it moves on to a different word, or at frame end.
The consumer must return `rd_word` with exactly one cycle of registered latency
(the memories in this project do).

**Framing.** `frame_ready` is asserted 2–3 cycles after the last pixel has been
flushed to memory, and stays high until the next `input_first`.

Word address: `pix_addr = {pos_y, pos_x}`; the packed word is
`pix_addr[11:1]` and `pix_addr[0]` selects the low (0) or high (1) nibble.
Bit 10 of the word address selects the bank (`we0`/`we1`, `rd_bank`); bits 9:0
are the address.

Example transaction (frame start, consecutive pixels):

| Cycle | `pixel_valid`/`pixel` | `pos_x`,`pos_y` | `win`/`nib` | `rd_addr`/`rd_bank` | Write | Internal effect |
|-------|------------------------|-----------------|-------------|---------------------|-------|-----------------|
| 1 | 1 / p0 | 0,0 | 0 / 0 | 0 / 0 | — | `input_first=1`: frame starts, read word 0, cache armed |
| 2 | 1 / p1 | 1,0 | 0 / 1 | — | — | Same word: merge both pixels into cache |
| 3 | 1 / p2 | 2,0 | 1 / 0 | 1 / 0 | word 0 (both pixels), bank 0 | Cache flushes word 0, reads word 1 |
| 4 | 1 / p3 | 3,0 | 1 / 1 | — | — | Same word: merge p2, p3 into cache |
| 5 | 1 / p4 | 4,0 | 2 / 0 | 2 / 0 | word 1, bank 0 | Flush word 1, read word 2 |
| ... | | | | | | one pixel per cycle |
| N | 1 / p_last (`input_last`) | 63,63 | 2047 / 1 | — | — | Last pixel cached; `active` drops |
| N+1 | 0 | — | — | — | — | Resolve pending merge |
| N+2 | 0 | — | — | — | word 2047, bank 1 | Cache flushed |
| N+3 | 0 | — | — | — | — | `frame_ready` asserted |

## 5. Reset Behavior

Asynchronous, active-low (`rst_n`). Resets `active`, `ready`, `last_pending`,
`cw_valid`, `wait_d`, `cw_addr`, `cw_data`, `pend_pix`, `pend_nib` to 0. The
combinational memory outputs (`rd_addr`, `rd_bank`, `we0`, `we1`, `wr_addr`,
`wr_data`) are 0 when idle but are not registered state.

## 6. Timing Characteristics

- Pixel throughput: one pixel per clock while `accept = 1`.
- Read-merge pipeline: 1 cycle from read issue to `rd_word`; a word's merge
  completes 1 cycle after its first pixel when a read was required.
- Frame-ready latency: 2–3 clocks after the `input_last` pixel is accepted.
- Single clock domain.

## 7. Functional Description

A frame occupies 4096 pixels packed into 2048 nine-bit words. For each incoming
pixel the module determines its word and nibble. If the word is already in the
one-entry cache it merges in place with no memory access. Otherwise it requires
the word's current contents: it issues a read and, simultaneously, writes out
the previous cached word (merging it with the pending read result if that one
has not yet arrived). Once a word's pixels are complete and the stream moves on,
the word is written back with `we0`/`we1` selecting the bank.

The module relies on `input_first` to discard any stale cache state from a
previous frame (`cw_v` and `wd_v` are qualified by `~input_first`).

## 8. Algorithm / FSM

No encoded FSM; behavior is driven by three flags:
`active` (inside a frame), `cw_valid` (cache holds a word), `wait_d` (a read
result is awaited), plus `last_pending` (frame ended, cache still to flush).

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Receiving: accept & input_first
    Receiving --> Receiving: take pixel (cache merge / new word)
    Receiving --> Flushing: take & input_last
    Flushing --> Flushing: resolve wait_d, write cache
    Flushing --> Ready: cache empty & last_pending
    Ready --> Idle: input_first (next frame)
```

## 9. Register Map

None.

## 10. Usage Constraints

- `input_first` must be asserted with the first valid pixel of a frame and with
  `accept = 1`; otherwise `take` is false and the frame never starts.
- `input_last` must mark the true final pixel; the module stops accepting after
  it (`active` drops).
- Every pixel in the frame must be supplied exactly once; there is no
  back-pressure and no gap detection.
- `pos_x`/`pos_y` define the packing address; they must match 0–63 for a 64×64
  frame (2048 words, banks 0/1).
- `rd_word` must arrive exactly one cycle after `rd_addr`/`rd_bank`; the merge
  uses the value present in the cycle after the read.
- `accept` must stay asserted until `frame_ready`; deasserting it mid-frame
  stalls acceptance but leaves the cache holding the last word.
- `frame_ready` is level, not a pulse; it clears on the next `input_first`.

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
