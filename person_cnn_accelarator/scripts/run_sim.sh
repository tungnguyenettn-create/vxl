#!/usr/bin/env bash
# Build and run the Verilator testbenches.
#   ./scripts/run_sim.sh build  top|layer|phase1|phase2|rx|pe|requant|regress
#   ./scripts/run_sim.sh run    top|layer|phase1|phase2|rx|pe|requant|regress [args]
#   ./scripts/run_sim.sh all
set -euo pipefail
cd "$(dirname "$0")/.."

FLAGS=(-O3 -Wall -Wno-fatal -Wno-lint -Irtl -Itb)

need_rom() {
    [[ -f rom_packed/w_packed.mem ]] || python3 scripts/pack_rom.py
    [[ -f golden_output_mem/corner0_in.mem ]] || python3 scripts/gen_corner_golden.py
    [[ -f tb/image_list.txt ]] || python3 scripts/gen_tb_lists.py
}

build() {
    case "$1" in
        top)      topmod=person_cnn_top; tb=tb/tb_top.cpp;;
        layer)    topmod=person_cnn_top; tb=tb/tb_layer.cpp;;
        phase1)   topmod=person_cnn_top; tb=tb/tb_phase1.cpp;;
        phase2)   topmod=person_cnn_top; tb=tb/tb_phase2.cpp;;
        regress)  topmod=person_cnn_top; tb=tb/tb_regress.cpp;;
        rx)       topmod=rx_buffer;      tb=tb/tb_rx_proto.cpp;;
        proto)    topmod=person_cnn_top; tb=tb/tb_proto_top.cpp;;
        pe)       topmod=pe_lane;        tb=tb/tb_pe_lane.cpp;;
        requant)  topmod=requant_pool_top; tb=tb/tb_requant_pool.cpp;;
        *) echo "unknown target $1"; exit 1;;
    esac
    need_rom
    echo "building $1 ($topmod)"
    verilator --cc --exe --build "${FLAGS[@]}" rtl/*.v "$tb" \
        --Mdir "obj_$1" --top-module "$topmod" -o "Vtb_$1" >/dev/null
}

run() {
    local t="$1"; shift
    [[ -x "obj_$t/Vtb_$t" ]] || build "$t"
    "./obj_$t/Vtb_$t" "$@"
}

case "${1:-all}" in
    build) build "$2";;
    run)   shift; run "$@";;
    all)
        for t in pe requant rx proto top layer phase1 phase2; do build "$t"; done
        echo "=== level 1 ===";        run pe
        echo "=== level 2 ===";        run requant
        echo "=== level 0 ===";        run rx
        echo "=== level 0b ===";       run proto
        echo "=== level 4 ===";        run top +IMG=img0000
        echo "=== level 3 ===";        run layer +IMG=img0000
        echo "=== level 3b phase1 ==="; run phase1 +IMG=img0000
        echo "=== level 3b phase2 ==="; run phase2 +IMG=img0000
        echo "=== corner cases ==="
        for c in corner0 corner1 corner2 corner3; do run top +IMG=$c; done
        ;;
    *)
        echo "usage: $0 {build|run|all} ..."; exit 1;;
esac
