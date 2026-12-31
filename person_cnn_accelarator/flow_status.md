# Flow Status — person_cnn_top

Scan date: 2026-12-12.
Change request: merge the two SPI streams into one shared `spi_cs`, make SPI the
only image input, make the readback one-shot, and add a 100-clk post-result
input guard.

| # | Phase | Status | Notes |
|---|-------|--------|-------|
| 1 | Architecture | ✓ DONE | Single-CS protocol approved: `0xA5` upload header, one 48-bit readback, `T_RES`/`T_GAP` states. |
| 2 | Design | ✓ DONE | Collector header/restart, sender one-shot/`read_done`, top FSM and CS routing. |
| 3 | Implementation | ✓ DONE | `rtl/person_cnn_top.v`, `rtl/spi_collector_oversample.v`, `rtl/spi_result_sender.v` (CRC-8 init `8'hFF`, one-shot read). `rx_buffer` needed no change (header drives its existing restart path). |
| 4 | Synthesis | ✗ PENDING | Not re-run this pass. Existing flow is Quartus; `quartus_sh` is not installed. Vivado is available but no project script exists. |
| 5 | IP Testing | ✓ DONE | See results below; CRC-8 init is now `8'hFF`. |
| 6 | Debug | ✓ DONE | No open failures. |
| 7 | Documentation | ✓ DONE | `ddoc/`, `doc/spi_*`, `doc/person_cnn_top.md` (sections 8–10), `doc/person_cnn_top_spi_master_guide.md`, `docs/TEST_COVERAGE.md`. |

## Test results

| Bench | Result |
|-------|--------|
| `tb/spi_e2e` (C++) | `[FINISH] PASS checks=38` |
| `tb/person_cnn_spi` (SV) | `[FINISH] PASS checks=50` |
| `tb/spi_result_sender` (C++, SV) | `[FINISH] PASS checks=113` each |
| `tb/spi_collector_oversample` (SV) | `[FINISH] PASS checks=55` |
| `tb_top +IMG=corner0` | `fails=0 coverage_ok=1` |
| `tb_layer/phase1/phase2 +IMG=img0000` | `fails=0 coverage_ok=1` |
| `tb_regress +START=0 +N=1` | `0 fails` |
| `tb/person_cnn_all` (3 images) | `[FINISH] PASS images=3` |
| `tb/synth_ready_smoke` | `[FINISH] PASS` |
| `iverilog -g2005` lint | pass, no new warnings |
| `verilator --lint-only` | no errors in changed RTL |

## Next action

Optional: re-run synthesis after selecting a supported tool (Vivado project
script does not exist yet; Quartus is not installed).
