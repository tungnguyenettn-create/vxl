# person_cnn_top — Test Coverage

Date: 2026-12-12.
Scope: merged single-chip-select SPI protocol, plus the pre-existing
calculation benches updated to feed images over SPI.

## 1. How to run

```bash
# SPI end-to-end, Verilator C++
cd tb/spi_e2e && make run

# SPI end-to-end, self-checking SV bench
cd tb/person_cnn_spi && make run

# SPI unit benches
cd tb/spi_collector_oversample && make run
cd tb/spi_result_sender && make all

# Core benches (all feed the image over SPI now)
./scripts/run_sim.sh run pe
./scripts/run_sim.sh run requant
./scripts/run_sim.sh run rx
./scripts/run_sim.sh run proto
./scripts/run_sim.sh run top +IMG=corner0
./scripts/run_sim.sh run layer +IMG=img0000
./scripts/run_sim.sh run phase1 +IMG=img0000
./scripts/run_sim.sh run phase2 +IMG=img0000
./scripts/run_sim.sh run regress +START=0 +N=1

# Full golden sweep (1946 images, optional SPI sample)
cd tb/person_cnn_all && make run

# Synthesis-ready bundle smoke
cd tb/synth_ready_smoke && make run
```

The core bench targets are built by `scripts/run_sim.sh build <target>`.
`tb/person_cnn_all` keeps its own Makefile.

## 2. Verification levels

| Level | Bench | DUT | What it checks |
|-------|-------|-----|----------------|
| 1 | `tb/tb_pe_lane.cpp` | `pe_lane` | 100,000 vectors: decode, shift, sign, 24-bit wrap |
| 2 | `tb/tb_requant_pool.cpp` | `requant_pool_top` | `acc*M+Bq` with 41-bit wrap, sign/overflow clamp, 2×2 max pool, per-layer golden |
| 0 | `tb/tb_rx_proto.cpp` | `rx_buffer` | 7 stream scenarios: raster, shuffled, gaps, last-without-valid, back-to-back frames, reset |
| 0b | `tb/tb_proto_top.cpp` | `person_cnn_top` | Two frames over SPI; packets injected during compute are ignored |
| 3 | `tb/tb_layer.cpp` | `person_cnn_top` | Per-layer accumulator and quantized-output taps vs golden |
| 3b | `tb/tb_phase1.cpp` | `person_cnn_top` | Phase 1 (L0+L1) tap check |
| 3b | `tb/tb_phase2.cpp` | `person_cnn_top` | Phase 2 (L2+L3+L4) tap check |
| 4 | `tb/tb_top.cpp` | `person_cnn_top` | Full network `D`, `acc_fc0`, `acc_fc1`, `people`, all taps, cycle bound |
| 5 | `tb/tb_regress.cpp` | `person_cnn_top` | `tb/image_list.txt` sweep with `people` prediction and cycle bound |
| — | `tb/person_cnn_all/tb_all_golden.cpp` | `person_cnn_top` | 1946-image golden sweep, coverage bins, SPI end-to-end sample |
| — | `tb/spi_e2e/tb_spi_e2e.cpp` | `person_cnn_top` | Full single-CS SPI protocol matrix |
| — | `tb/person_cnn_spi/tb_person_cnn_spi.sv` | `person_cnn_top` | Same protocol matrix, self-checking SV bench |
| — | `tb/synth_ready_smoke/smoke.cpp` | `person_cnn_top_synth` | `synthesis_ready/` bundle, header + frame + readback |
| — | `iverilog -g2005`, `verilator --lint-only` | all RTL | Syntax, width, and connectivity lint |

## 3. SPI protocol test matrix

| # | Case | `tb/spi_e2e` | `tb/person_cnn_spi` | Checks |
|---|------|--------------|---------------------|--------|
| A | Clean header + 4096-packet frame | yes | test 1 | `busy` falls, CRC-8, `D`, `person`, `frame_err=0` |
| B | One-shot readback | yes | test 1 | Second read returns zero; `result_ready` stays low |
| C | Bad header refused | yes | test 2 | Top does not start; later clean frame works |
| D | Lost first pixel | yes | test 3 | Frame completes with `frame_err=1`; clean retry is golden |
| E | Lost middle packet | yes | test 4 | `frame_err=1`; clean retry is golden |
| F | Lost last packet + resync | yes | test 5 | No result; repeated header + full frame recovers |
| G | Packets during compute | yes | test 6 | Burst ignored; result unchanged |
| H | 100-clk guard | yes | test 7 | Header/frame inside the guard refused; after 100 `clk` accepted |
| I | Header required | yes | test 15 (collector) | Packets without a header are rejected, top stays idle |
| J | CRC recompute | yes | yes | CRC-8 over the 40 payload bits matches every read |
| K | Read before any result | yes | test 0 | MISO is zero; the all-zero frame fails CRC |
| L | Aborted readback retry | yes | test 8 | CS raised after 10 bits; `result_ready` stays set; full retry is golden |
| M | Header during compute / `T_RES` | yes | tests 6, 7 | Ignored; result is not lost |
| N | Valid `D=0` packet | unit bench | unit bench | `spi_result_sender` test 6: packet is `crc8 = 8'h39`, not all zero |

Readback CRC-8 uses init `8'hFF`: an all-zero 48-bit frame is invalid, so a
second read or a stuck-low MISO cannot pass as a result.

The C++ bench ends with `[FINISH] PASS checks=38`; the SV bench ends with
`[FINISH] PASS checks=50`. Both benches drive only the SPI pads. The unit
benches add `spi_result_sender` (113 checks, C++ and SV) and
`spi_collector_oversample` (55 checks).

## 4. Calculation coverage

- `tb_top` compares `D`, `acc_fc0`, `acc_fc1`, `people`, all five layers'
  accumulator taps, and every quantized-output tap against the golden model.
  Cycle bound: < 800,000 `clk` from `frame_ready`.
- `tb_layer`, `tb_phase1`, `tb_phase2` check the same taps restricted to a
  layer or phase mask.
- `tb_regress` sweeps `tb/image_list.txt` (1946 entries) and checks the
  predicted `people` value and the cycle bound. On a failure it reruns that
  image with all taps enabled.
- `tb_all_golden` runs every image in the list, compares `D`, `people`,
  `acc_fc0`, `acc_fc1`, and reports coverage bins (person class, `D` sign,
  near-threshold, dataset kind). It also runs the SPI end-to-end path on the
  corners, every 128th image, or every image with `+SPI_ALL=1`.

## 5. Last run results (2026-12-12)

| Bench | Result |
|-------|--------|
| `tb/spi_e2e` | `[FINISH] PASS checks=38` |
| `tb/person_cnn_spi` | `[FINISH] PASS checks=50` |
| `tb/spi_result_sender` C++ | `[FINISH] PASS checks=113` |
| `tb/spi_result_sender` SV | `[FINISH] PASS checks=113` |
| `tb/spi_collector_oversample` | `[FINISH] PASS checks=55` |
| `tb_top +IMG=corner0` | `D=-48992 people=0 cycles=685304 fails=0 coverage_ok=1` |
| `tb_layer +IMG=img0000` | `fails=0 coverage_ok=1` |
| `tb_phase1 +IMG=img0000` | `fails=0 coverage_ok=1` |
| `tb_phase2 +IMG=img0000` | `fails=0 coverage_ok=1` |
| `tb_regress +START=0 +N=1` | `1 image, 0 fails` |
| `tb_all_golden +FIRST=0 +LAST=2` | `[FINISH] PASS images=3 checks=3`, SPI 1/1 |
| `tb/synth_ready_smoke` | `[FINISH] PASS` |
| `iverilog -g2005` | pass, no new warnings |
| `verilator --lint-only` | no errors in changed RTL |

## 6. Not covered yet

- Synthesis was not re-run after this change. The existing flow is Quartus and
  `quartus_sh` is not installed; Vivado is present but no project script exists.
- The full 1946-image sweep was not run in this pass; `tb_all_golden` supports
  it with no arguments or `+SPI_ALL=1`.
- Only a sample of non-corner images was run through the SPI path.
- No hardware, timing-closure, metastability, or formal verification was run.
- Multiple masters, CS glitches, and SCK faster than `clk/4` are outside the
  verified envelope.

Related plans: [`../ddoc/person_cnn_top_spi_testplan.md`](../ddoc/person_cnn_top_spi_testplan.md)
and [`../ddoc/person_cnn_all_golden_testplan.md`](../ddoc/person_cnn_all_golden_testplan.md).
