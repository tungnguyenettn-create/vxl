# PersonCnn — synthesis-ready bundle

Top: `person_cnn_top_synth` (only the stream pins) · clock 12.5 ns (80 MHz) ·
`rst_n` async low.

Pins (23): clk, rst_n, input_first, input_last, pixel_valid, pixel[3:0],
pos_x[5:0], pos_y[5:0], busy, people. `person_cnn_top` keeps the debug/test
ports and is instantiated inside; they are tied off in the synthesis top.

All RTL `*.v` and initialization `*.mem` are flat here; `$readmemh` paths use
the flat names. Open `person_cnn.qpf` (or add the files to your own project)
with this folder as the Quartus working directory.

## Memory (EP4CE6E22C8N, 30 x M9K)
| Block | Shape | M9K |
| --- | --- | --- |
| weight ROM | 2048 + 481 x 32 | 10 (8+2) |
| bank0/1/2 | 3 x 1024 x 9 | 3 |
| T1 | 4096 x 6 | 3-4 |
| BN/FC tables | forced `ramstyle="logic"` | 0 |
| **Total** | | **16 / 30** |

All RAM/ROM reads are registered (M9K-inferable). The RX image read-modify-write
is pipelined by one cycle with a one-word write cache, so the stream still
accepts one pixel per clock.

Verilator reference: 685,319 cycles/image, bit-exact. DSP: 4 DSP9 (2 x 18x18, shared requant).
All RAM/ROM outputs and PE/FC inputs are registered; write ports are registered.

Note: `BN/FC` tables carry `(* ramstyle = "logic" *)`; do not remove it or
they may be inferred as extra M9K blocks.
