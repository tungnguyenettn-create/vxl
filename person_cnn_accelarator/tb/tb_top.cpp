// Level 4: full network through the stream interface, bit-exact tap comparison.
#include "tb_runner.h"

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    std::string img = arg_val(argc, argv, "+IMG=", "img0000");
    RunResult r = run_top(img, 0x1F, true);
    printf("%s: D=%lld people=%d cycles=%lld fails=%d coverage_ok=%d\n",
           img.c_str(), r.D, r.people, r.cycles, r.fails, r.missing == 0);
    if (r.cycles >= 800000) printf("FAIL: %lld cycles >= 800000\n", r.cycles);
    return (r.fails == 0 && r.missing == 0 && r.cycles < 800000) ? 0 : 1;
}
