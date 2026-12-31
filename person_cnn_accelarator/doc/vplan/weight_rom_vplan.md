# weight_rom verification plan

## 1. Block structure

`weight_rom` is a 2529 x 32-bit read-only memory with a registered read, split
into two arrays so Quartus packs it into 10 M9K blocks. Storage:

- `lo_mem [0:2047]`, 32-bit, annotated `romstyle = "M9K"`;
- `hi_mem [0:511]`, 32-bit, annotated `romstyle = "M9K"`.

`lo_mem` is initialized from `rom_packed/w_packed_lo.mem` and `hi_mem` from
`rom_packed/w_packed_hi.mem` by `initial $readmemh`. One
`always @(posedge clk)` block registers `lo_q <= lo_mem[addr[10:0]]`,
`hi_q <= hi_mem[addr[8:0]]`, and the bank select `sel_q <= addr[11]`. The output
mux `dout = sel_q ? hi_q : lo_q` therefore has a one-clock latency, and the bank
select is registered in parallel with the data so mixed-bank sequences are safe.
There is no reset, no write port, and no FSM. Addresses 0-2047 select the low
bank; addresses 2048-2528 select high-bank entries 0-480. Addresses 2529-4095
are undefined and must not be used.

## 2. Inputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `clk` | 1 | input | Single clock; read address registered on the rising edge |
| `addr` | `[11:0]` | input | Word address; 0-2528 valid, `addr[11]` selects the bank |

## 3. Outputs

| Signal | Width | Direction | Description |
|--------|-------|-----------|-------------|
| `dout` | `[31:0]` | output | Registered 32-bit packed weight word for the previous cycle's `addr` |

## 4. Testbench and helper functions

No dedicated unit testbench exists. `weight_rom` is instantiated inside
`conv_layer` and is exercised indirectly by every full-network bench:
`tb/sv/tb_top.sv`, `tb/sv/tb_phase1.sv`, `tb/sv/tb_phase2.sv`,
`tb/sv/tb_layer.sv`, `tb/sv/tb_all_golden.sv`, and `tb/sv/tb_regress.sv`. A
wrong weight address or an off-by-one bank boundary corrupts convolution
accumulators, which `tb/sv/tb_runner.svh:73` `sample_taps_mask` reports through
`report_mismatch` (`tb/sv/tb_runner.svh:39`).

Existing helpers reusable by a unit test:

- `tb/sv/tb_runner.svh:128` `tick` advances one clock.
- `tb/sv/tb_common.svh:88` `mk_packet` and CRC helpers are not needed here.

Planned dedicated testbench: `tb/sv/tb_weight_rom.sv`. It should load two
reference arrays with the same `$readmemh` files, or read expected words with
`$fopen`/`$fscanf`, then drive addresses and compare `dout` one `tick` later.
Tasks: `read_word(addr)` returning `dout` after one clock. Testbench must run
from the project root so `rom_packed/` resolves (the Makefile already runs
`vvp` from `../..`). The Makefile pattern targets `vl-tb_weight_rom` and
`run-tb_weight_rom` work directly; add the bench to `TESTS` at
`tb/sv/Makefile:14` only for `make compile`.

## 5. Test cases

| ID | Status | Stimulus / sequence | Expected result | Corner case |
|----|--------|---------------------|-----------------|-------------|
| WR-01 | planned | Read address 0 | `dout == lo_mem[0]` from `w_packed_lo.mem` | First low-bank word |
| WR-02 | planned | Read address 2047 | `dout == lo_mem[2047]` | Last low-bank word |
| WR-03 | planned | Read address 2048 | `dout == hi_mem[0]` from `w_packed_hi.mem` | First high-bank word, bank switch |
| WR-04 | planned | Read address 2528 | `dout == hi_mem[480]` | Last valid word |
| WR-05 | planned | Sequence 0, 2048, 1, 2049, 2047, 2528 | Each word appears one clock later with the correct bank | Alternating bank select |
| WR-06 | planned | Present the same address for 100 cycles | `dout` stable | Idle/steady read |
| WR-07 | planned | New valid address every clock | One 32-bit word per clock, fixed one-clock latency | Back-to-back throughput |
| WR-08 | planned | Read before elapsed initialization (simulation start) | X or undefined; no functional claim | No reset/load race |
| WR-09 | planned | Addresses 2529, 3000, 4095 | Values are undefined/unused; test only checks no crash | Out-of-range access |
| WR-10 | planned | Sweep all 2529 valid addresses and compare against the `.mem` files | Every word matches exactly | Full ROM content |

## 6. Corner cases

- Bank boundary 2047 -> 2048 is the highest-risk address decode point; the
  registered `sel_q` must stay aligned with the registered data.
- `addr[10:0]` aliases the low bank and `addr[8:0]` aliases the high bank, so
  out-of-range addresses silently read a valid array location rather than
  faulting.
- Only 481 of the 512 high-bank entries are loaded by
  `w_packed_hi.mem`; entries 481-511 are undefined.
- The `.mem` files are shallower than the arrays. `iverilog` emits
  "Not enough words" warnings at elaboration (documented in `tb/sv/README.md`);
  this is expected and is not a failure.
- There is no reset. Simulation depends entirely on the `initial $readmemh`;
  synthesis relies on Quartus memory initialization, so post-synthesis
  verification must not assume the same file paths.
- Consumers issue the address one cycle ahead (for example `conv_layer`), so a
  unit test must check latency, not just data.

## 7. Waveform debug

Dedicated unit bench (planned):

```sh
cd tb/sv && make vlwave-tb_weight_rom
# or, with iverilog:
cd tb/sv && make run-tb_weight_rom ARGS="+WAVE +WAVEFILE=tb/sv/waves/tb_weight_rom.vcd"
```

Indirect, through convolution weight reads:

```sh
cd tb/sv && make vlwave-tb_phase1 ARGS="+IMG=img0000"
# default VCD: tb/sv/waves/tb_phase1.vcd
```

`tb/sv/tb_wave.svh:16` defines `TB_WAVE`: `+WAVE` enables dumping and
`+WAVEFILE=<path>` overrides the default `tb/sv/waves/<tb>.vcd`. Full-design
VCDs are large; use the unit bench or `img0000`.

## 8. Coverage status

Covered today (indirectly): every convolution job reads its weights, so the
full-image tap benches exercise a large fraction of the ROM, including both
banks. Any address-latency error would break `acc` comparisons.

Missing: a direct content check of all 2529 words, an explicit bank-boundary
test, alternating-bank latency, out-of-range behavior, and a documented
expectation for the `$readmemh` "Not enough words" warning.

Exit criteria: `tb_weight_rom` passes WR-01..WR-10 with exact data from the
packed `.mem` files; full-network tap benches still pass.
