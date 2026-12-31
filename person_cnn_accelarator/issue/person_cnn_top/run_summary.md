# Test Run Summary: person_cnn_top

## Results

| Metric             | Count |
|--------------------|-------|
| Total run          | 5     |
| Passed             | 5     |
| Failed             | 0     |
| Skipped (vtestgen) | 0     |

## Testcases

| # | Bench | Module | Category | Verdict |
|---|-------|--------|----------|---------|
| 1 | `tb/spi_collector_oversample` | `spi_collector_oversample` | Unit / SPI in | `[FINISH] PASS checks=44` |
| 2 | `tb/spi_result_sender` (SV) | `spi_result_sender` | Unit / SPI out | `[FINISH] PASS checks=112` |
| 3 | `tb/spi_result_sender` (C++) | `spi_result_sender` | Unit / SPI out | `[FINISH] PASS checks=112` |
| 4 | `tb/spi_e2e` | `person_cnn_top` | E2E / C++ | `[FINISH] PASS checks=20` |
| 5 | `tb/person_cnn_spi` | `person_cnn_top` | E2E / Verilog | `[FINISH] PASS checks=35` |

## Golden Cross-Check (multi-image)

SPI e2e (`tb/spi_e2e`, `+IMG=`) and the calculation-only bench (`tb_top`)
were both run on the same `golden_output_mem` vectors. Both report the same
`D` for each image; the SPI path adds no deviation.

| Image | Expected `D` = `fc[31]` | `person` = `D > 2688` | SPI e2e | Calc bench |
|-------|-------------------------|-----------------------|---------|------------|
| `corner0` | -48992 | 0 | PASS checks=20 | `fails=0` |
| `img0000` | 3200 | 1 | PASS checks=20 | `fails=0` |
| `img0007` | 13536 | 1 | PASS checks=20 | `fails=0` |
| `corner3` | 78592 | 1 | PASS checks=20 | `fails=0` |

Input pixel range across these vectors: 0..9, so the 4-bit packet field is not
truncating.

## Re-run at 60 MHz clk / 3 MHz SCK

Target operating point: 60 MHz FPGA clock (73% of the 81.84 MHz fitted Fmax) and
3 MHz SPI SCK. All benches rerun with these constants.

| Bench | Result |
|-------|--------|
| collector unit | `[FINISH] PASS checks=44` |
| sender SV | `[FINISH] PASS checks=112` |
| sender C++ | `[FINISH] PASS checks=112` |
| e2e C++ `tb/spi_e2e` | `[FINISH] PASS checks=20` |
| e2e Verilog `tb/person_cnn_spi` | `[FINISH] PASS checks=35` |
| `synthesis_ready` smoke | `D=-48992/-48992 person=0/0 fe=0 crc=1`, `[FINISH] PASS` |

At 60 MHz the collector sees 20 `clk` per SCK period; the sender sees 20 `clk`
per readback SCK period. Both remain far inside their synchronization margins.

## Synchronous-reset rebuild

All RTL reset processes converted to one synchronous, active-low style
(`always @(posedge clk)`, `if (!rst_n)`); SPI modules keep `rst_n == RS_LV`.
The top reset synchronizer was removed; SPI modules use `rst_n` directly.

| Bench | Result |
|-------|--------|
| collector unit | `[FINISH] PASS checks=44` |
| sender SV / C++ | `[FINISH] PASS checks=112` / `112` |
| e2e C++ | `[FINISH] PASS checks=20` |
| e2e Verilog 60/3 MHz | `[FINISH] PASS checks=35` |
| calculation regression `tb_top +IMG=corner0` | `fails=0`, `D=-48992` |
| `synthesis_ready` smoke | `[FINISH] PASS` |

Re-synthesized (Quartus, EP4CE6E22C8): 4,154 LE (66%), 1,488 registers,
16 M9K (53%), WNS +0.576 ns, Fmax 83.86 MHz, power 112.83 mW.

## All-image SPI sweep (synchronous reset, 60 MHz clk / 3 MHz SCK)

`tb/person_cnn_all` run with `+SPI_ALL=1` in 4 parallel chunks. Every image was
driven through the full SPI input path, the CNN, and the 48-bit SPI readback.

| Chunk | First–Last | Images | Image pass | SPI run | SPI pass | SPI fail | Errors |
|-------|-----------|--------|------------|---------|----------|----------|--------|
| 0 | 0–486 | 487 | 487 | 487 | 487 | 0 | 0 |
| 1 | 487–973 | 487 | 487 | 487 | 487 | 0 | 0 |
| 2 | 974–1459 | 486 | 486 | 486 | 486 | 0 | 0 |
| 3 | 1460–1945 | 486 | 486 | 486 | 486 | 0 | 0 |
| **Total** | **0–1945** | **1946** | **1946** | **1946** | **1946** | **0** | **0** |

Every readback passed CRC-8 and matched `fc[31]` / `fc[29]` / `fc[30]` and
`person`; `frame_err = 0` on every clean frame. No `[ERROR]` lines.

Code coverage was explicitly not run for this pass.

## Re-run at 50 MHz clk / 2.5 MHz SCK

Same RTL; only SDC and bench constants changed. All pass.

| Bench | Result |
|-------|--------|
| collector unit | PASS 44 |
| sender SV / C++ | PASS 112 / 112 |
| e2e C++ | PASS 20 |
| e2e Verilog | PASS 35 |
| synth-ready smoke | PASS |
| Quartus 50 MHz | 4,106 LE (65%), WNS +4.062 ns, Fmax 62.74 MHz, 92.41 mW |

No RTL change in `synthesis_ready`; only `person_cnn.sdc` (period 20.000 ns).

## Failures

None.

## Skipped Testcases

None.

---
> Run completed: 2026-12-12 00:33:11
