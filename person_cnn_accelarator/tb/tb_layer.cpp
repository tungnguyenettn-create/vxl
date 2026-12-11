// Level 3: per-layer bit-exact check (acc taps and pooled/non-pooled out taps).
#include "tb_runner.h"

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string img = arg_val(argc, argv, "+IMG=", "img0000");
    int layer = atoi(arg_val(argc, argv, "+LAYER=", "-1").c_str());
    unsigned mask = (layer >= 0 && layer < 5) ? (1u << layer) : 0x1Fu;
    RunResult r = run_top(img, mask, true);
    printf("tb_layer %s mask=0x%x: cycles=%lld fails=%d coverage_ok=%d\n",
           img.c_str(), mask, r.cycles, r.fails, r.missing == 0);
    return (r.fails == 0 && r.missing == 0) ? 0 : 1;
}
