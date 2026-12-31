// Level 3b: phase 1 (L0 + L1) stream check against golden taps.
#include "tb_runner.h"

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string img = arg_val(argc, argv, "+IMG=", "img0000");
    RunResult r = run_top(img, 0x03, true);
    printf("tb_phase1 %s: cycles=%lld fails=%d coverage_ok=%d\n",
           img.c_str(), r.cycles, r.fails, r.missing == 0);
    return (r.fails == 0 && r.missing == 0) ? 0 : 1;
}
