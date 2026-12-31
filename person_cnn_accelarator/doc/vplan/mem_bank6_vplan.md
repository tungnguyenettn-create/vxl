# mem_bank6 verification plan

## 1. Block structure

`mem_bank6` is a single-clock, 1024 x 9-bit memory with one write port and one
registered read port, sized for one M9K block. There are no submodules and no
FSM. The only sequential logic is one `always @(posedge clk)` block that loads
`dout_r <= mem[rd_addr]` and, when `we` is high, writes `mem[addr] <= din`. The
read and write ports operate independently in the same cycle.

Storage: `reg [8:0] mem [0:1023]`, annotated `ramstyle = "M9K"`. The register
`dout_r` gives a fixed one-clock read latency. There is no reset, no read
enable, and no initialization; contents are X until written. Because the read
assignment and the write assignment are nonblocking, a same-address read/write
collision returns the pre-write value (read-before-write). `person_cnn_top`
instantiates three copies (`u_b0`, `u_b1`, `u_b2`): banks 0/1 hold the packed
4-bit image in phase 1 and the L2 ring in phase 2; bank 2 holds the L0 ring in
phase 1 and the L3 ring in phase 2.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | Single clock; all state updates on the rising edge |
| `we` | 1 | input | Write enable, sampled on the rising edge |
| `addr` | `[9:0]` | input | Write address, 0-1023 |
| `din` | `[8:0]` | input | Write data, 9 bits |
| `rd_addr` | `[9:0]` | input | Read address, 0-1023; read issued every cycle |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `dout` | `[8:0]` | output | Registered read data for the `rd_addr` presented in the previous cycle |

## 4. Testbench and helper functions

No dedicated unit testbench exists for `mem_bank6`. It is exercised indirectly
through the `person_cnn_top` benches, where `u_b0`, `u_b1`, and `u_b2` are
written by `rx_buffer`/`conv_layer` and read during convolution:
`tb/sv/tb_top.sv`, `tb/sv/tb_phase1.sv`, `tb/sv/tb_phase2.sv`,
`tb/sv/tb_all_golden.sv`, and `tb/sv/tb_regress.sv`.

Existing shared helpers relevant to the indirect path:

- `tb/sv/tb_runner.svh:158` `run_top` streams an image and compares all
  convolution taps, so an addressing or read-latency bug in a bank shows up as
  an `acc`/`q` mismatch from `report_mismatch` (`tb/sv/tb_runner.svh:39`).
- `tb/sv/tb_runner.svh:128` `tick` advances one clock; planned unit tests can
  reuse it.
- `tb/sv/tb_common.svh:88` `mk_packet` builds image packets; not needed by a
  pure memory test.

Planned dedicated testbench: `tb/sv/tb_mem_bank6.sv`, reusing only a local
clock/reset and the `tick`-style clocking convention. Add local tasks
`write_word(addr, data)`, `read_word(addr)` that issue the address, wait one
`tick`, and sample `dout`. A reference array `ref_mem[0:1023]` should model
expected contents independently of the DUT. Direct `make vl-tb_mem_bank6` /
`make run-tb_mem_bank6` targets work through the Makefile pattern rules; adding
the bench to `TESTS` in `tb/sv/Makefile:14` is required only for `make compile`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| MB6-01 | planned | Write `0x1FF` to address 0 with `we=1`, then read address 0 | `dout=9'h1FF` exactly one clock after the read address | Basic write/read round trip |
| MB6-02 | planned | Sweep addresses 0..1023, write `addr[8:0]`, then sweep-read | Every `dout == addr[8:0]`; no aliasing | Full address space |
| MB6-03 | planned | Data patterns `0x000`, `0x1FF`, `0x155`, `0x0AA`, walking-one across all 9 bits | All bits stored and returned without inversion | Bit-level integrity |
| MB6-04 | planned | Hold `we=0` and change `addr`/`din`; read back | Contents unchanged | Write-enable gating |
| MB6-05 | planned | Same cycle: write new value to address A and read address A | `dout` returns the old value, pre-write | Read-before-write collision |
| MB6-06 | planned | Present a new `rd_addr` every clock for 16 cycles | Data appears exactly one cycle after each address; one word/clock | Registered-read latency and throughput |
| MB6-07 | planned | Read an address never written | `dout` is X | Uninitialized memory |
| MB6-08 | planned | Write all 1024 locations, then read all 1024 back-to-back | No lost updates, no stale data | Full-bank streaming |
| MB6-09 | planned | Re-write an address while continuously reading it | Each read returns the value written two cycles earlier | Back-to-back mixed traffic |
| MB6-10 | planned | End-of-bank addresses 1023 -> 0 wrap in stimulus sequence | Correct address decoding, no out-of-range access | Boundary addresses |

## 6. Corner cases

- Same-address read/write in one cycle: the nonblocking order gives
  read-before-write; a test must pin this or a caller relying on forwarding
  breaks silently.
- No read enable: `dout` always reflects the previous `rd_addr`; consumers must
  ignore it on cycles where they did not intend a read.
- No reset and no initialization: X propagation after reset is expected, and a
  memory test must write before reading.
- Address width is exactly 10 bits: software-style addresses above 1023 wrap.
- The ninth bit is data, not parity: patterns must exercise bit 8.
- In `person_cnn_top`, bank 0/1 write data is `{3'b000,dst_data}` in compute
  phase but `rx_wdata[8:0]` (two packed nibbles) in receive phase; the unit test
  must not assume the upper bits are zero.

## 7. Waveform debug

Dedicated unit bench (planned):

```sh
cd tb/sv && make vlwave-tb_mem_bank6
# or, with iverilog:
cd tb/sv && make run-tb_mem_bank6 ARGS="+WAVE +WAVEFILE=tb/sv/waves/tb_mem_bank6.vcd"
```

Indirect debug through the full design (small image, large VCD):

```sh
cd tb/sv && make vlwave-tb_top ARGS="+IMG=img0000"
# default VCD: tb/sv/waves/tb_top.vcd
```

The dump macro is `tb/sv/tb_wave.svh:16` (`TB_WAVE`): `+WAVE` enables dumping,
`+WAVEFILE=<path>` overrides the default `tb/sv/waves/<tb>.vcd`. Top-level VCDs
are large because they cover 4096 packets and the whole network; prefer
`img0000` or a dedicated unit bench.

## 8. Coverage status

Covered today (indirectly, through full-network benches): all three instances
are written and read during image upload and convolution; address decoding,
read latency, and data integrity are implicitly checked because any bank error
produces a tap mismatch in `tb_top`/`tb_phase1`/`tb_phase2`/`tb_all_golden`.

Missing: a direct unit test for write/read, write-enable gating, same-address
collision, full address sweep, data patterns, uninitialized reads, and bit-8
handling. There is no assertion on one-cycle read latency or on read-before-
write behavior.

Exit criteria: `tb_mem_bank6` passes MB6-01..MB6-10; all full-network tap
benches still pass; no X on `dout` when reading written locations.
