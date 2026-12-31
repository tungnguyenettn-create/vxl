# mem_t1 verification plan

## 1. Block structure

`mem_t1` is a single-clock, 4096 x 6-bit RAM holding T1, the pooled output of
the first convolution layer. There are no submodules and no FSM. One
`always @(posedge clk)` block loads `dout_r <= mem[rd_addr]` and writes
`mem[addr] <= din` when `we` is high. Read and write ports are independent.

Storage: `reg [5:0] mem [0:4095]`, annotated `ramstyle = "M9K"`. `dout_r`
implements a fixed one-clock read latency. There is no reset, no read enable,
and no initialization; contents are X until written. Nonblocking assignment
means a same-address read/write collision returns the pre-write value. In
`person_cnn_top`, `u_t1` receives `dst_we & (dst_bank == 2'd3)` and `dst_addr`
from `conv_layer`, and its read port is shared through the `t1_rd` mux.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | Single clock; all state updates on the rising edge |
| `we` | 1 | input | Write enable, sampled on the rising edge |
| `addr` | `[11:0]` | input | Write address, 0-4095 |
| `din` | `[5:0]` | input | Write data, 6-bit activation |
| `rd_addr` | `[11:0]` | input | Read address, 0-4095; read issued every cycle |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `dout` | `[5:0]` | output | Registered read data for the `rd_addr` presented in the previous cycle |

## 4. Testbench and helper functions

No dedicated unit testbench exists. `mem_t1` is exercised indirectly by
`person_cnn_top` benches: every L1 row writes T1 and every L2 row reads it, so
`tb/sv/tb_top.sv`, `tb/sv/tb_phase1.sv`, `tb/sv/tb_phase2.sv`, and
`tb/sv/tb_all_golden.sv` compare the resulting L2 taps. The `tb/rx_proto` and
`tb/requant_pool` unit benches do not touch `mem_t1`.

Existing shared helpers:

- `tb/sv/tb_runner.svh:158` `run_top` drives a full image and checks acc/q taps
  through `sample_taps_mask` (`tb/sv/tb_runner.svh:73`), which catches T1
  addressing errors as L2/L3 mismatches.
- `tb/sv/tb_runner.svh:128` `tick` provides the clock step reusable by a unit
  test.

Planned dedicated testbench: `tb/sv/tb_mem_t1.sv`. Add tasks
`write_word(addr, data)`, `read_word(addr)` with a one-`tick` read latency and
`ref_mem[0:4095]` as an independent model. The Makefile pattern rules
`vl-tb_mem_t1` / `run-tb_mem_t1` work without changing `TESTS`; only
`make compile` needs the bench added to `tb/sv/Makefile:14`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| T1-01 | planned | Write 6'h3F to address 0, read address 0 | `dout=6'h3F` one clock after the read address | Basic round trip, all bits set |
| T1-02 | planned | Write 6'h2A to address 4095, read address 4095 | Correct data at the top address | Upper address boundary |
| T1-03 | planned | Sweep addresses 0..4095 writing `addr[5:0]`, then sweep-read | Every `dout == addr[5:0]` | Full address space, no aliasing |
| T1-04 | planned | Data patterns 6'h00, 6'h3F, 6'h15, 6'h2A, walking-one | Every bit stored and returned | Bit integrity |
| T1-05 | planned | Hold `we=0` while changing `addr`/`din` | Contents unchanged | Write gating |
| T1-06 | planned | Same cycle write and read the same address | `dout` returns the old value | Read-before-write |
| T1-07 | planned | New `rd_addr` every clock for 16 cycles | Data appears exactly one cycle later, one word/clock | Registered-read latency |
| T1-08 | planned | Read an unwritten address | `dout` is X | Uninitialized contents |
| T1-09 | planned | Write 4096 locations, then stream all reads | No lost writes, no stale data | Full-RAM streaming |
| T1-10 | planned | Address wrap 4095 -> 0 and wrap 0 -> 4095 in a sequence | Correct 12-bit decode | Address boundary crossing |

## 6. Corner cases

- Same-address read/write collision: read-before-write is observable; callers
  that read and write the same T1 location must not expect forwarding.
- Free-running read port: `dout` is meaningful only one cycle after a valid
  `rd_addr`; no read enable exists.
- No reset/initialization: X after reset until the first write.
- 12-bit addressing: exactly 4096 entries, matching the T1 activation count
  (16 channels x 16 x 16 = 4096).
- 6-bit data is an unsigned activation at this level; tests must exercise all
  64 values or at least both boundaries and alternating patterns.
- Top-level read mux: `t1_rd` selects `dst_rd_addr` when `dst_rd_en` is set and
  `src_addr` otherwise, so a unit test does not cover the mux; tap benches do.

## 7. Waveform debug

Dedicated unit bench (planned):

```sh
cd tb/sv && make vlwave-tb_mem_t1
# or, with iverilog:
cd tb/sv && make run-tb_mem_t1 ARGS="+WAVE +WAVEFILE=tb/sv/waves/tb_mem_t1.vcd"
```

Indirect, through T1 traffic in the full design:

```sh
cd tb/sv && make vlwave-tb_phase2 ARGS="+IMG=img0000"
# default VCD: tb/sv/waves/tb_phase2.vcd
```

`tb/sv/tb_wave.svh:16` defines `TB_WAVE`: `+WAVE` enables dumping and
`+WAVEFILE=<path>` overrides the default `tb/sv/waves/<tb>.vcd`. Top-level VCDs
are large; `img0000` or the unit bench is preferred.

## 8. Coverage status

Covered today (indirectly): T1 is fully written by L1 pooling and fully read by
L2 convolution on every image; the `tb_top`/`tb_phase1`/`tb_phase2` tap checks
cover normal traffic and all 4096 entries over a frame.

Missing: a direct unit test for read latency, write gating, same-address
collision, full sweep, data patterns, uninitialized reads, and boundary
addresses. No latency or read-before-write assertion exists.

Exit criteria: `tb_mem_t1` passes T1-01..T1-10; full-network tap benches still
pass; `dout` is X only for never-written locations.
