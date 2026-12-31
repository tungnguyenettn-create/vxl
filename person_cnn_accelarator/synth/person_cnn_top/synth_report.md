# Synthesis Report: person_cnn_top

## Configuration

| Field            | Value |
|------------------|-------|
| Scope            | Full IP (`person_cnn_top_synth` wrapping `person_cnn_top` + 18 RTL modules) |
| Target Part      | Cyclone IV E EP4CE6E22C8 (6,272 LE, 30 M9K, 30 9-bit multipliers) |
| Clock Constraint | 20.000 ns (50 MHz) |
| Synthesis Mode   | Quartus Prime full compile (Lite 25.1std.0 Build 1129) |
| Date             | 2026-12-12 (50 MHz synchronous-reset build) |

Project: `synthesis_ready/person_cnn.qpf`, top `person_cnn_top_synth`.
Command: `quartus_sh --flow compile person_cnn`, followed by
`quartus_pow person_cnn`.

## Resource Utilization

Final fitter results.

| Resource | Used | Available | Utilization |
|----------|------|-----------|-------------|
| Logic elements | 4,106 | 6,272 | 65% |
| Combinational functions | 3,836 | 6,272 | 61% |
| Dedicated logic registers | 1,488 | 6,272 | 24% |
| M9K blocks | 16 | 30 | 53% |
| Memory bits | 129,024 | 276,480 | 47% |
| Embedded multiplier 9-bit | 4 | 30 | 13% |
| PLLs | 0 | 2 | 0% |
| I/O pins | 11 | 92 | 12% |

Memory map: weight ROM 10 M9K (8 low bank + 2 high bank), three `mem_bank6`
instances 3 M9K, `mem_t1` 3 M9K. `bn_rom` / `gap_fc` tables inferred as logic.

## Timing Summary

Slow 1200 mV 85 °C model, `clk` constrained to 20.000 ns.

| Metric | Value |
|--------|-------|
| Clock period | 20.000 ns (50 MHz) |
| WNS (setup) | +4.062 ns |
| TNS (setup) | 0.000 ns |
| Hold slack | +0.452 ns |
| Hold TNS | 0.000 ns |
| **Fmax** | **62.74 MHz** |
| Status | **PASS** |

Fmax = 1000 / (20.000 − 4.062) = 62.74 MHz. The fitter relaxes placement at the
looser 20 ns constraint, so the achieved Fmax is below the 80 MHz-constrained
83.86 MHz run; 50 MHz still passes with 4.06 ns slack. Reset changed to a single synchronous active-low style; the design is not
fully constrained for input/output paths beyond the SPI false-paths and the
registered status outputs. The reported Fmax is the internal
register-to-register limit.

## Power Estimate

PowerPlay Power Analyzer, default (vectorless) toggle activity.

| Domain | Power |
|--------|-------|
| Core dynamic | 30.06 mW |
| Core static | 43.49 mW |
| I/O thermal | 18.86 mW |
| **Total thermal** | **92.41 mW** |

## Synthesis Warnings

Total: 184 warnings in the map/fit/sta reports, 0 errors, 1 critical warning (full compile).

By message code:

| Count | Code | Meaning |
|-------|------|---------|
| 111 | 10230 | Verilog truncated assignment (e.g. `conv_layer.v:83`, 9-bit RHS to 8-bit target) |
| 39 | 10030 | Net has no driver / initial value; default 0 used (`weight_rom.v` memory init nets) |
| 12 | 127007 | MIF/HEX file contains "don't care" values; overwritten with 0 |
| 11 | 10850 | Memory file word count shorter than address range (`weight_rom.v:15`, 481 vs 512) |
| 3 | 18236 | `NUM_PARALLEL_PROCESSORS` not set |
| 2 | 14320 | Node synthesized away (unused `mem_bank6` ninth bit) |
| 2 | 10036 | Object assigned but never read (`conv_layer.v:71` `valid_p`) |
| 1 each | 169085 | Critical: no exact pin location assignments (portable project; assign pins in the board project) |
| 1 each | 292013 | LogicLock licensed feature notice |
| 1 each | 15714 | Incomplete I/O assignments |
| 1 each | 127005/14284/14285 | Minor memory/assignment notices |

Notable inference warnings: none. No inferred latches, no multi-driven nets,
no undriven ports introduced by the SPI integration. The truncated-assignment
warnings are pre-existing in the calculation RTL and were not modified.

Full synthesis artifacts: `synth/person_cnn_top/`
