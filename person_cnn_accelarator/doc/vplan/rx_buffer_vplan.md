# rx_buffer verification plan

## 1. Block structure

`rtl/rx_buffer.v` is a single-module, flop-only design with an external memory
interface. There are no submodules. It receives a 64x64 stream of 4-bit pixels
and packs two horizontally adjacent pixels into one 9-bit word
(`{pixel_hi, pixel_lo}`) through a pipelined read-modify-write. One 9-bit write
cache covers back-to-back pixels of the same word.

Storage and control registers:

- `state[2:0]`: one-hot-like encoded FSM with states `S_IDLE=0`, `S_RX=1`,
  `S_RD=2`, `S_CACHE=3`, `S_RD_L=4`, `S_CACHE_L=5`, `S_READY=6`.
- `ready`, `cw_addr[10:0]`, `cw_data[8:0]`, `pend_pix[3:0]`, `pend_nib`.
- Derived wires: `cache_valid`, `read_pending`, `active`, `take`,
  `pix_addr[11:0] = {pos_y, pos_x}`, `win = pix_addr[11:1]`,
  `nibin = pix_addr[0]`, `same_word`.

Pipeline / FSM behavior:

- `S_IDLE` waits for `accept & input_first`. `S_RX` is a frame in progress with
  no cached word. `S_RD` has a cached word whose registered read is still in
  flight. `S_CACHE` holds a dirty cached word; a same-word pixel merges into it.
  `S_RD_L` / `S_CACHE_L` are the same states after `input_last`; `S_READY`
  asserts `frame_ready` until the next frame starts.
- The memory read is registered: the RTL presents `rd_addr`/`rd_bank`
  combinationally and consumes `rd_word` one clock later. `rd_addr`/`rd_bank`/
  `we0`/`we1`/`wr_addr`/`wr_data` are combinational outputs; the FSM state and
  cache registers are sequential.
- `frame_ready` is a registered level that clears on `halt` conditions
  (`input_first` accepted, reset, or next frame start) and sets one cycle after
  `S_CACHE_L` reaches `S_READY`.

Clock/reset: rising-edge `clk`; reset is **synchronous active-low** (`if
(!rst_n)` inside `always @(posedge clk)`), not asynchronous, despite the general
project convention. All state returns to `S_IDLE`, `ready=0`, cache cleared.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | System clock |
| `rst_n` | 1 | input | Synchronous active-low reset |
| `accept` | 1 | input | Stream accepted (top is in IDLE/RX state) |
| `input_first` | 1 | input | First pixel of a new frame |
| `input_last` | 1 | input | Last pixel of the frame |
| `pixel_valid` | 1 | input | Pixel beat is valid |
| `pixel` | 4 | input | 4-bit pixel value |
| `pos_x` | 6 | input | Pixel column, 0..63 |
| `pos_y` | 6 | input | Pixel row, 0..63 |
| `rd_word` | 9 | input | Memory read data for the word being merged |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `frame_ready` | 1 | output | Frame fully written to memory, held level |
| `rd_addr` | 10 | output reg | Read address to memory (combinational) |
| `rd_bank` | 1 | output reg | Read bank select (combinational) |
| `we0` | 1 | output reg | Write enable, bank 0 (combinational) |
| `we1` | 1 | output reg | Write enable, bank 1 (combinational) |
| `wr_addr` | 10 | output reg | Write address (combinational) |
| `wr_data` | 9 | output reg | Write data (combinational) |

## 4. Testbench and helper functions

Existing bench: `tb/sv/tb_rx_proto.sv` (253 lines). It models the external
dual-bank memory in `banks[0:2047]` (16-bit words, lower 9 bits used) and
samples DUT writes on the clock edge.

| Helper | Location | Purpose |
|--------|----------|---------|
| `pix_val(sel,p)` | `tb/sv/tb_rx_proto.sv:43` | Selects expected pixel from `pixA/pixB/pixC` |
| `ord_val(sel,p)` | `tb/sv/tb_rx_proto.sv:55` | Pixel delivery order: raster or LCG permutation |
| `model_step` | `tb/sv/tb_rx_proto.sv:64` | One clock with memory read capture and registered write commit |
| `wait_ready(maxc)` | `tb/sv/tb_rx_proto.sv:85` | Steps up to `maxc` cycles until `frame_ready` |
| `idle(cnt)` | `tb/sv/tb_rx_proto.sv:93` | Deasserts pixel/valid flags for `cnt` cycles (creates stream gaps) |
| `reset_dut` | `tb/sv/tb_rx_proto.sv:102` | Resets, clears banks 0/1024, initializes inputs |
| `feed(order_sel,pix_sel,gap_every)` | `tb/sv/tb_rx_proto.sv:116` | Sends all 4096 pixels; sets `input_first` on the first and `input_last` on the last iteration; inserts `idle(1 + k%3)` every `gap_every` pixels |
| `check_mem(pix_sel,tag)` | `tb/sv/tb_rx_proto.sv:139` | Reads all 4096 nibbles back from both banks and compares to the model |

Planned additions for new tests: an `accept`-controlled wrapper around
`model_step`, a single-pixel-frame driver (`input_first` and `input_last` in one
beat), and a scoreboard that flags any write to an address outside the expected
word map.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| RX1 | implemented | `feed(0,0,0)` raster order, `pixA[i]=i[3:0]`, no gaps | `frame_ready` sets within 20 cycles; `check_mem` 0 mismatches | Sequential full frame |
| RX2 | implemented | `feed(0,1,3)` raster, `pixB[i]=(i*7+3)&15`, idle gaps every 3 pixels | `frame_ready`; all 4096 nibbles match | Stream gaps / cache write-back |
| RX3 | implemented | `feed(2,2,0)` LCG-shuffled order, `pixC[i]=(i*11+5)&15` | `frame_ready`; all nibbles match | Random-order same-word merges |
| RX4 | implemented | First 1000 shuffled pixels, then `feed(0,1,0)` starting with `input_first` | `frame_ready`; memory holds only second frame | Mid-frame restart |
| RX5 | implemented | Valid `(0,0)` pixel with `input_first`, then `input_last` with `pixel_valid=0`; then full `feed(0,2,0)` | No `frame_ready` from bare last; ready after full frame | Last flag without a beat |
| RX6 | implemented | Two consecutive full frames, second with `pixB` | Ready after each frame; memory holds second frame | Back-to-back frames |
| RX7 | implemented | 100 raster pixels, reset mid-frame, then full `feed(0,2,0)` | No ready immediately after reset; ready and correct memory after frame | Reset during dirty cache |
| RX8 | planned | Full raster frame with `accept=0` for 50 cycles in the middle, then `accept=1` | Pixels during `accept=0` dropped; frame completes only if the driver retries them; checker records the drop | Back-pressure |
| RX9 | planned | One-pixel frame: `input_first=1`, `input_last=1`, `pixel_valid=1`, pixel at `(0,0)` | Frame flushes and `frame_ready` sets; word contains one nibble | `input_first` and `input_last` together |
| RX10 | planned | Last pixel at `(63,63)`, then `input_first=1` on the very next beat | Restart wins: the new frame starts; the previous dirty cache/pending read is abandoned (current RTL). Test records this hazard; a required flush would need an RTL change | Frame boundary with no idle gap |
| RX11 | planned | `pixel_valid=1` in `S_IDLE` with `input_first=0` | Pixel is not accepted, no write, no state change | Beat before frame start |
| RX12 | planned | `pixel`/`pos_x`/`pos_y` driven to X or changing values while `pixel_valid=0` | No acceptance and no memory write | X on inactive data |

## 6. Corner cases

- Two pixels of the same word arriving on consecutive cycles: must merge in the
  cache without a memory round-trip.
- A new pixel for a different word while the previous word is still dirty:
  the dirty word must be written back (`we0`/`we1`) before the cache is reused.
- `input_last` attached to a pixel whose read is still in flight (`S_RD_L`):
  the flush must use `d_pend`, not stale `cw_data`.
- A frame restart with `input_first` while the cache is dirty: the old cache
  must be dropped, not written into the new frame.
- `accept=0` while `pixel_valid=1`: `take` is false, so the pixel must not
  enter the cache or memory.
- Bank crossing at word index 1024 (`win[10]`): `we0` and `we1` must be
  mutually exclusive and select the correct bank.
- End-of-stream flush: with an idle stream after `input_last`, `S_RD_L` then
  `S_CACHE_L` write back the final dirty word before `frame_ready`.
- An immediate `input_first` on the next beat abandons the previous frame's
  pending read/cache; test RX10 must pin this restart-priority behavior.
- Address truncation: only `win[9:0]` reaches memory; banks cover 2048 words.
- Reset mid-frame must clear `ready`; a stale `frame_ready` would start a
  spurious compute.
- `rd_word` is captured on a pending read; the memory model must always drive
  valid data on the cycle after `rd_addr` is issued (no X).
- A beat with `pixel_valid=1` but `input_first=0` in `S_IDLE` is ignored.

## 7. Waveform debug

Run from the project root:

```
cd tb/sv && make vlwave-tb_rx_proto ARGS="+WAVE=1"
```

`vlwave-%` builds with Verilator `--trace` and already passes `+WAVE=1`.
Default dump path, from `TB_WAVE(tb_rx_proto, ...)` at
`tb/sv/tb_rx_proto.sv:251`: `tb/sv/waves/tb_rx_proto.vcd`. Override with:

```
cd tb/sv && make vlwave-tb_rx_proto ARGS="+WAVE=1 +WAVEFILE=/tmp/rx_proto.vcd"
```

The iverilog path `make run-tb_rx_proto ARGS="+WAVE=1"` also dumps, using the
same default. Signals to watch: `state`, `take`, `cache_valid`, `read_pending`,
`cw_addr`, `cw_data`, `rd_addr`, `rd_bank`, `we0`, `we1`.

## 8. Coverage status

Covered today by `tb/sv/tb_rx_proto.sv`: reset, full-frame raster, gapped
stream, shuffled order, restart, last-without-valid, two consecutive frames,
reset mid-frame, both memory banks, and a full 4096-nibble readback.

Missing: `accept` deassertion (the bench holds `accept=1` for the whole run),
one-beat frames, immediate frame-to-frame transition, pre-frame beats, and X on
inactive pixel data. These map to RX8-RX12 above.

Exit criteria: RX1-RX7 pass with `[FINISH] PASS`; RX8-RX12 are added and pass;
the corner-case list above has no open item.
