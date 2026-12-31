# Verification plans (`doc/vplan`)

One plan per RTL block. Each plan follows the same eight sections:

1. Block structure (submodules, FSM/pipeline, storage, clock/reset)
2. Inputs (signal, width, direction, meaning)
3. Outputs (same table)
4. Testbench and helper functions (existing tasks/functions and planned helpers)
5. Test cases (ID, status, stimulus, expected result, corner case)
6. Corner cases
7. Waveform debug (`+WAVE` / `+WAVEFILE`, exact commands)
8. Coverage status (implemented now, missing, exit criteria)

Status values in section 5 are honest: `implemented` means the cited testbench
already contains the scenario; `planned` means it is a proposal, not run.

## Index

| Block | Plan | Primary bench | Current coverage |
|-------|------|---------------|------------------|
| `person_cnn_top` | [person_cnn_top_vplan.md](person_cnn_top_vplan.md) | `tb/sv/tb_top.sv`, `tb_phase1/2`, `tb_layer`, `tb_proto_top`, `tb_spi_e2e`, `tb_regress`, `tb_all_golden` | full top + SPI + regression |
| `rx_buffer` | [rx_buffer_vplan.md](rx_buffer_vplan.md) | `tb/sv/tb_rx_proto.sv` | 7 protocol scenarios |
| `spi_collector_oversample` | [spi_collector_oversample_vplan.md](spi_collector_oversample_vplan.md) | `tb/spi_collector_oversample/tb_spi_collector_oversample.sv` | 55 checks |
| `spi_result_sender` | [spi_result_sender_vplan.md](spi_result_sender_vplan.md) | `tb/spi_result_sender/tb_spi_result_sender.sv` | 113 checks |
| `conv_layer` | [conv_layer_vplan.md](conv_layer_vplan.md) | top benches (tap checks) | indirect only, no unit TB |
| `pe_array` | [pe_array_vplan.md](pe_array_vplan.md) | top benches (tap checks) | indirect only, no unit TB |
| `pe_lane` | [pe_lane_vplan.md](pe_lane_vplan.md) | `tb/sv/tb_pe_lane.sv` | 100k random vectors |
| `requant` | [requant_vplan.md](requant_vplan.md) | `tb/sv/tb_requant_pool.sv` | golden img0000, 5 layers |
| `pool_unit` | [pool_unit_vplan.md](pool_unit_vplan.md) | `tb/sv/tb_requant_pool.sv` | golden 2x2 pooling |
| `requant_pool_top` | [requant_pool_top_vplan.md](requant_pool_top_vplan.md) | `tb/sv/tb_requant_pool.sv` | wrapper-level golden |
| `job_sched` | [job_sched_vplan.md](job_sched_vplan.md) | top benches | indirect only |
| `gap_fc` | [gap_fc_vplan.md](gap_fc_vplan.md) | top benches | indirect only |
| `layer_cfg` | [layer_cfg_vplan.md](layer_cfg_vplan.md) | top benches | indirect only |
| `mem_bank6` | [mem_bank6_vplan.md](mem_bank6_vplan.md) | top benches | indirect only |
| `mem_t1` | [mem_t1_vplan.md](mem_t1_vplan.md) | top benches | indirect only |
| `weight_rom` | [weight_rom_vplan.md](weight_rom_vplan.md) | top benches | indirect only |
| `bn_rom` | [bn_rom_vplan.md](bn_rom_vplan.md) | top benches | indirect only |
| `addr_gen` | [addr_gen_vplan.md](addr_gen_vplan.md) | none | **not instantiated in RTL** |

## Waveform dumps

All `tb/sv/*.sv` benches include `tb/sv/tb_wave.svh`:

```sh
cd tb/sv
make vlwave-tb_pe_lane                       # Verilator, --trace build
make vlwave-tb_top  ARGS="+IMG=img0000"      # top VCD is large
make run-tb_rx_proto ARGS="+WAVE=1"          # iverilog
```

- `+WAVE` enables dumping; `+WAVEFILE=<path>` overrides the default
  `tb/sv/waves/<bench>.vcd`.
- One VCD per bench run. iverilog 12 ignores a second `$dumpfile` call, so
  per-testcase files are not supported; use a separate run per scenario with
  `+WAVEFILE`.
- Top-level VCDs for a full image are large; prefer `img0000`, or use
  `tb_layer +LAYER=n` with a reduced run.

## Latest suite result (2026-12-13, Verilator 5.020)

| Run | Result |
|-----|--------|
| `tb_regress` all images | **PASS**, 1946/1946, 0 fails, cycles 685304 (min=max) |
| `tb_all_golden` all images | **PASS**, 1946/1946, SPI readback 20/20, `person[2/2]`, `Dsign[2/3]`, `dataset[3/4]`, `SPI[1/1]` |
| `tb_top` / `tb_phase1` / `tb_phase2` / `tb_layer` (img0000) | PASS, all taps match |
| `tb_proto_top` | PASS (frames A/B) |
| `tb_spi_e2e` (corner0) | PASS, 38 checks |
| `tb_pe_lane` | PASS, 100k vectors |
| `tb_requant_pool` | PASS, 5 layers |
| `tb_rx_proto` | PASS, 7 scenarios |
| `spi_collector_oversample` | PASS, 55 checks |
| `spi_result_sender` (SV) | PASS, 113 checks |
| `person_cnn_spi` | PASS, 50 checks |

Wall time: `tb_regress` full ~60 min; `tb_all_golden` full ~95 min (includes
20 in-sweep SPI end-to-end frames). Both were run in parallel on 4 cores.

## Cross-cutting findings

- Reset style: `CLAUDE.md` requires asynchronous active-low reset, but all RTL
  modules implement synchronous active-low reset (`always @(posedge clk) if
  (!rst_n)`). Plans document the RTL as coded. Resolve spec-vs-RTL before
  sign-off.
- `addr_gen` is not instantiated anywhere in `rtl/`; it has no coverage. Either
  waive it or integrate it and add a unit TB.
- The `people` threshold is strict `D > 2688`; no golden image in
  `tb/image_list.txt` has D = 2688 or 2689. Boundary behavior is `planned`.
- The 800k cycle limit is enforced only by `tb_top.sv` and `tb_regress.sv`, not
  by the shared runner.
- Direct unit TBs for `conv_layer`, `pe_array`, `job_sched`, `gap_fc`,
  `layer_cfg`, `mem_bank6`, `mem_t1`, `weight_rom`, `bn_rom`, `addr_gen` are
  proposals only.
