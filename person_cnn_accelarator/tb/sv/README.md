# iverilog testbenches (`tb/sv`)

SystemVerilog ports of the Verilator `.cpp` benches under `tb/`. Everything runs
with Icarus Verilog 12: no Verilator, no C++ build step.

## Build / run

Run from `tb/sv`. All targets compile `../../rtl/*.v` and run `vvp` from the
project root so `golden_output_mem/`, `weight_mem/` and `rom_packed/` resolve.

```sh
make compile                 # build all benches into build/
make pe_lane                 # unit: pe_lane random vectors (100k)
make requant_pool            # unit: requant + pool vs golden img0000
make rx_proto                # unit: rx_buffer, 7 protocol scenarios
make top    ARGS="+IMG=img0000"
make phase1 ARGS="+IMG=img0000"
make phase2 ARGS="+IMG=img0000"
make layer  ARGS="+IMG=img0000 +LAYER=3"
make proto                   # two-frame SPI protocol
make e2e    ARGS="+IMG=corner0"
make regress ARGS="+N=1 +START=0 +KIND=all"
make all_golden ARGS="+FIRST=0 +LAST=0 [+SPI_ALL=1]"
```

Every bench prints `[FINISH] PASS` or `[FINISH] FAIL`.

## Verilator (recommended, ~45x faster)

The same `.sv` sources also run under Verilator 5.020; the manual `#1` clocking
needs `--timing`. Prefix any test with `vl-`:

```sh
make vl-tb_pe_lane
make vl-tb_top    ARGS="+IMG=img0000"
make vl-tb_layer  ARGS="+IMG=img0000 +LAYER=3"
make vl-tb_spi_e2e ARGS="+IMG=corner0"
make vl-tb_regress ARGS="+N=10"
make vl-tb_all_golden ARGS="+FIRST=0 +LAST=10"
```

Measured wall time (Verilator 5.020, same sources):

| Bench | Verilator | iverilog |
|-------|-----------|----------|
| `tb_pe_lane` | 0.03 s | 1.4 s |
| `tb_requant_pool` | 0.05 s | 1.1 s |
| `tb_rx_proto` | 0.05 s | 1.1 s |
| `tb_top` / `tb_layer` (1 image) | 2.4 s | 120 s |
| `tb_proto_top` (2 frames) | 6.5 s | 270 s |
| `tb_spi_e2e` (8 scenarios) | 37 s | not run (~40 min) |
| `tb_regress +N=1` | 1.8 s | 121 s |
| `tb_all_golden +FIRST=0 +LAST=0` | 6.9 s | 322 s |

Full `tb_regress` over 1946 images measured ~60 min under Verilator (vs ~65 h
with iverilog); full `tb_all_golden` ~95 min including the SPI sample. Still
chunk long runs with `+START=`/`+N=` or `+FIRST=`/`+LAST=` if needed.

Note: Verilator 5.020 mis-folds `cov_spi_run` in `tb_all_golden.sv` (it prints
0 when the initial block is split into timing coroutines); the bench recomputes
it from `pass + fail` before printing, so both simulators report the same
counter.

## Waveform dumps

Every bench includes `tb_wave.svh` (`+WAVE`, `+WAVEFILE=<path>`). One VCD per
run, default `tb/sv/waves/<bench>.vcd`.

```sh
make vlwave-tb_pe_lane                      # Verilator --trace build + run
make vlwave-tb_top ARGS="+IMG=img0000"      # large VCD for a full image
make run-tb_rx_proto ARGS="+WAVE=1"         # iverilog, no extra flag
make run-tb_top ARGS="+IMG=img0000 +WAVE=1 +WAVEFILE=/tmp/top.vcd"
```

iverilog 12 ignores a second `$dumpfile` call, so per-testcase files need one
run per scenario with `+WAVEFILE=`. Standalone SPI benches also have a `wave`
target: `make -C tb/spi_collector_oversample wave`,
`make -C tb/spi_result_sender wave`.

Per-block verification plans are in `doc/vplan/` (index:
`doc/vplan/README.md`).

## Files

| File | Port of | Notes |
|------|---------|-------|
| `tb_common.svh` | `tb/tb_common.h` | CRC-4/8, packet builder, layer dims |
| `tb_runner.svh` | `tb/tb_runner.h` | SPI feed, tap sampling, `run_top` |
| `tb_dut.svh` | — | `person_cnn_top` hookup with `dbg_*` ports |
| `tb_top.sv` | `tb/tb_top.cpp` | Level 4, full taps, 800k cycle limit |
| `tb_phase1.sv` | `tb/tb_phase1.cpp` | mask 0x03 |
| `tb_phase2.sv` | `tb/tb_phase2.cpp` | mask 0x1C |
| `tb_layer.sv` | `tb/tb_layer.cpp` | `+LAYER=0..4`, default all |
| `tb_pe_lane.sv` | `tb/tb_pe_lane.cpp` | unit |
| `tb_requant_pool.sv` | `tb/tb_requant_pool.cpp` | unit, uses `img0000_*_L*.mem` |
| `tb_rx_proto.sv` | `tb/tb_rx_proto.cpp` | unit, 7 scenarios |
| `tb_proto_top.sv` | `tb/tb_proto_top.cpp` | frames A/B, injected burst |
| `tb_spi_e2e.sv` | `tb/spi_e2e/tb_spi_e2e.cpp` | 8 SPI scenarios |
| `tb_regress.sv` | `tb/tb_regress.cpp` | `tb/image_list.txt` sweep |
| `tb_all_golden.sv` | `tb/person_cnn_all/tb_all_golden.cpp` | sweep + coverage + SPI readback |

`tb_spi_result_sender.sv` and `tb_spi_collector_oversample.sv` already exist as
`.sv` in their own directories and are not duplicated here.

## Measured runtime (iverilog 12, one pass)

| Bench | Wall time |
|-------|-----------|
| `pe_lane` | 1.4 s |
| `requant_pool` | 1.1 s |
| `rx_proto` | 1.1 s |
| `top` / `phase1` / `layer` (1 image, all taps) | 107–120 s |
| `proto` (2 frames) | 270 s |
| `all_golden +FIRST=0 +LAST=0` (1 image + SPI readback) | 322 s |
| `regress +N=1` | 121 s |
| `e2e` | not run yet; ~14 frames, estimate 35–40 min |

`regress` over all 1946 images is ~65 h at this speed; chunk it with
`+START=`/`+N=`, and `all_golden` with `+FIRST=`/`+LAST=`.

## Deviations from the C++ benches

- `tb_rx_proto.sv` uses an LCG Fisher-Yates permutation instead of
  `std::mt19937`/`std::shuffle`; the checked memory content is identical.
- `tb_regress.sv` re-runs a failing image with full taps immediately instead of
  at the end. Same verdict.
- `tb_all_golden.sv` detects corners from the `kind` column (`corner`) instead
  of the file-name prefix; `tb/image_list.txt` has the same set.
- `+FIRST=`/`+LAST=` index the full list (not filtered), matching the C++ code.

## Notes

- `rtl/weight_rom.v` and `rtl/bn_rom.v` emit `$readmemh ... Not enough words`
  warnings under iverilog: the arrays are deeper than the hex files. This is
  pre-existing RTL behavior; golden comparisons still pass.
- Sim only starts after `$readmemh` of golden files; a missing file leaves the
  array at X and the bench fails loudly.
