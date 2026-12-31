# person_cnn_top — All-Golden Sweep Test Plan

## Scope

Exhaustive comparison of `person_cnn_top` against every vector in
`golden_output_mem/` (1946 images, indexed by `tb/image_list.txt`).

```text
image -> rx_buffer -> CNN -> D / acc_fc0 / acc_fc1 / people -> golden compare
```

The pixel-stream interface is used for the full sweep because it exercises the
same `rx_buffer → conv → pool → requant → gap_fc` path as the SPI path, without
paying 1.8 s of SPI serialization per image. The SPI boundary is exercised
separately (below).

## Bench

Path: `tb/person_cnn_all/tb_all_golden.cpp`.

| Item | Value |
|------|-------|
| Golden index | `tb/image_list.txt` (`name D people dataset`) |
| Golden files | `golden_output_mem/<name>_in.mem`, `<name>_fc.mem` |
| Checked outputs | `dbg_D` = `fc[31]`, `people`, `dbg_acc_fc0` = `fc[29]`, `dbg_acc_fc1` = `fc[30]` |
| Clock | 50 MHz |
| Reset | synchronous active-low `rst_n`, 5-cycle assert |

For every image the bench also verifies that `image_list.txt`'s `D` matches
`fc[31]`; a mismatch is reported as a golden inconsistency.

## SPI end-to-end sample

The full SPI path (`collector → top → sender`, 32-bit packet in, 48-bit packet
out) runs on:

- all four `corner*` images, and
- every 128th image of the list,

by default. `+SPI_ALL=1` runs it on all 1946 images (about 1 hour).

SPI checks per image: busy rises then falls, CRC-8 valid, `result` = `fc[31]`,
`person` correct, `frame_err = 0`. SCK is 2.5 MHz in this sweep; the dedicated
2.5 MHz full-chip bench is `tb/person_cnn_spi`.

## Commands

```bash
cd tb/person_cnn_all
make run            # all 1946 through the stream; SPI on the sample
make coverage       # same, with Verilator line/toggle coverage
```

`make coverage` writes `coverage.dat`, then
`verilator_coverage --annotate tb/person_cnn_all/coverage_annotated coverage.dat`
prints the code-coverage summary.

## Functional coverage bins

| Bin | Bins |
|-----|------|
| Images | all / pass / fail, pass rate |
| `people` | 0, 1 |
| D sign | D < 0, D = 0, D > 0 |
| Threshold proximity | \|D − 2688\| ≤ 256 |
| Dataset | corner, dataset, uniform_random, other |
| SPI path | run / pass / fail, CRC-ok |

The bench prints every bin at the end, followed by `[FINISH] PASS/FAIL`.

## Pass criteria

- Every image: `D`, `people`, `acc_fc0`, `acc_fc1` match golden.
- `image_list.txt` `D` agrees with `fc[31]`.
- Every sampled SPI frame: CRC-8 valid and golden result.
- `[FINISH] PASS` required.

## Notes

- This bench does not re-implement the CNN reference; it uses the checked-in
  golden outputs.
- Back-to-back frame stress is out of scope (covered by `tb/person_cnn_spi`).
