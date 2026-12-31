#!/usr/bin/env bash
# Rebuild the flat synthesis_ready bundle (RTL + initialization .mem).
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p synthesis_ready
cp rtl/*.v synthesis_ready/
cp weight_mem/*.mem weight_mem/params.json synthesis_ready/
cp rom_packed/w_packed.mem rom_packed/w_packed_lo.mem rom_packed/w_packed_hi.mem synthesis_ready/
cp constraints/person_cnn.sdc synthesis_ready/

python3 - <<'PY'
import glob, re
for f in glob.glob('synthesis_ready/*.v'):
    s = open(f).read()
    s = s.replace('rom_packed/w_packed_lo.mem', 'w_packed_lo.mem')
    s = s.replace('rom_packed/w_packed_hi.mem', 'w_packed_hi.mem')
    s = s.replace('rom_packed/w_packed.mem', 'w_packed.mem')
    s = re.sub(r'weight_mem/(bn_[MB]_L\d\.mem|fc_w\.mem)', r'\1', s)
    open(f, 'w').write(s)
PY

cat > synthesis_ready/person_cnn_top_synth.v <<'EOF'
`timescale 1ns/1ps
// Synthesis top: only the shared SPI pins and the status outputs.
// Debug/test ports of person_cnn_top stay internal (tied off).
module person_cnn_top_synth (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        spi_sck,
    input  wire        spi_mosi,
    input  wire        spi_cs,
    output wire        spi_miso,
    output wire        spi_busy,
    output wire        spi_result_ready,
    output wire        busy,
    output wire        people
);
    person_cnn_top u_cnn (
        .clk(clk), .rst_n(rst_n),
        .spi_sck(spi_sck), .spi_mosi(spi_mosi), .spi_cs(spi_cs),
        .spi_miso(spi_miso), .spi_busy(spi_busy),
        .spi_result_ready(spi_result_ready),
        .busy(busy), .people(people),
        .dbg_s_c(5'd0),
        .dbg_s_data(), .dbg_D(), .dbg_acc_fc0(), .dbg_acc_fc1(),
        .dbg_acc_v(), .dbg_acc_layer(), .dbg_acc_y(), .dbg_acc_x(),
        .dbg_acc_cbase(), .dbg_acc_mask(),
        .dbg_acc_d0(), .dbg_acc_d1(), .dbg_acc_d2(), .dbg_acc_d3(),
        .dbg_acc_d4(), .dbg_acc_d5(), .dbg_acc_d6(), .dbg_acc_d7(),
        .dbg_q_v(), .dbg_q_layer(), .dbg_q_c(), .dbg_q_y(), .dbg_q_x(),
        .dbg_q_data()
    );
endmodule
EOF

cat > synthesis_ready/person_cnn.qpf <<'EOF'
PROJECT_REVISION = "person_cnn"
EOF

{
echo 'set_global_assignment -name FAMILY "Cyclone IV E"'
echo 'set_global_assignment -name DEVICE EP4CE6E22C8'
echo 'set_global_assignment -name TOP_LEVEL_ENTITY person_cnn_top_synth'
echo 'set_global_assignment -name SDC_FILE person_cnn.sdc'
echo ''
echo '# Board pin assignment (EP4CE6E22C8 core board)'
echo '# clk = CLK50M (X2), rst_n = SW11 reset key, SPI + status on J5 (VIOB).'
echo '# VIOB (J5 pins 1/3) must be tied to 3.3 V; bank 3/4 has no onboard rail.'
echo 'set_location_assignment PIN_24 -to clk'
echo 'set_location_assignment PIN_51 -to rst_n'
echo 'set_location_assignment PIN_38 -to spi_sck'
echo 'set_location_assignment PIN_39 -to spi_mosi'
echo 'set_location_assignment PIN_42 -to spi_cs'
echo 'set_location_assignment PIN_43 -to spi_miso'
echo 'set_location_assignment PIN_44 -to busy'
echo 'set_location_assignment PIN_46 -to people'
echo 'set_location_assignment PIN_49 -to spi_busy'
echo 'set_location_assignment PIN_50 -to spi_result_ready'
for p in clk rst_n spi_sck spi_mosi spi_cs spi_miso busy people spi_busy spi_result_ready; do
    echo "set_instance_assignment -name IO_STANDARD \"3.3-V LVTTL\" -to $p"
done
for v in synthesis_ready/*.v; do
    echo "set_global_assignment -name VERILOG_FILE $(basename "$v")"
done
} > synthesis_ready/person_cnn.qsf

cat > synthesis_ready/README_SYNTHESIS.md <<'EOF'
# PersonCnn v2 — synthesis-ready bundle

Top: `person_cnn_top_synth` (shared SPI pins + status) · clock 12.5 ns (80 MHz) ·
`rst_n` async low.

Model `v2`: `8p-16p-24-32p-32`, `kept=[8,16,24,29,29]`, `SH=[19,21,22,23,22]`, `T=12912`.

Pins (10): clk, rst_n, spi_sck, spi_mosi, spi_cs, spi_miso, spi_busy,
spi_result_ready, busy, people. `person_cnn_top` keeps the debug/test
ports and is instantiated inside; they are tied off in the synthesis top.

All RTL `*.v` and initialization `*.mem` are flat here; `$readmemh` paths use
the flat names. Open `person_cnn.qpf` (or add the files to your own project)
with this folder as the Quartus working directory.

## Memory (EP4CE6E22C8N, 30 x M9K)
| Block | Shape | M9K |
| --- | --- | --- |
| weight ROM | 2048 + 445 x 32 | 10 (8+2) |
| bank0/1/2 | 3 x 1024 x 9 | 3 |
| T1 | 4096 x 6 | 3-4 |
| BN/FC tables | forced `ramstyle="logic"` | 0 |
| **Total** | | **16 / 30** |

All RAM/ROM reads are registered (M9K-inferable). The RX image read-modify-write
is pipelined by one cycle with a one-word write cache, so the stream still
accepts one pixel per clock.

Verilator reference: 689,912 cycles/image (60/60 regress + 5/5 full-tap PASS, bit-exact).
DSP: 4 DSP9 (2 x 18x18, shared requant).
All RAM/ROM outputs and PE/FC inputs are registered; write ports are registered.

Note: `BN/FC` tables carry `(* ramstyle = "logic" *)`; do not remove it or
they may be inferred as extra M9K blocks.
EOF

echo "synthesis_ready: $(ls synthesis_ready | wc -l) files"
