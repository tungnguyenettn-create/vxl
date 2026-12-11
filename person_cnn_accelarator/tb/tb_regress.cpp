// Level 5: regression over image_list.txt, plus full-tap rerun on any failure.
#include "tb_runner.h"
#include <algorithm>

int main(int argc, char** argv) {
    setvbuf(stdout, nullptr, _IOLBF, 0);
    Verilated::commandArgs(argc, argv);
    int start = atoi(arg_val(argc, argv, "+START=", "0").c_str());
    int nlimit = atoi(arg_val(argc, argv, "+N=", "0").c_str());
    std::string kind = arg_val(argc, argv, "+KIND=", "all");

    std::ifstream f("tb/image_list.txt");
    if (!f) { printf("cannot open tb/image_list.txt\n"); return 2; }
    struct Ent { std::string name, kind; long long D; int pred; };
    std::vector<Ent> list;
    {
        std::string nm, kd; long long D; int pr;
        while (f >> nm >> D >> pr >> kd) {
            if (kind != "all" && kd != kind) continue;
            list.push_back({nm, kd, D, pr});
        }
    }
    int end = (int)list.size();
    if (nlimit > 0 && end > start + nlimit) end = start + nlimit;

    int fails = 0, tested = 0;
    long long minc = 1LL << 60, maxc = 0, sumc = 0;
    std::vector<std::string> failed;
    for (int i = start; i < end; i++) {
        g_fail = 0;
        RunResult r = run_top(list[i].name, 0, false);
        tested++;
        minc = std::min(minc, r.cycles); maxc = std::max(maxc, r.cycles); sumc += r.cycles;
        if (r.fails != 0 || r.people != list[i].pred || r.cycles >= 800000) {
            fails++;
            failed.push_back(list[i].name);
            printf("FAIL %s D=%lld pred=%d cycles=%lld\n",
                   list[i].name.c_str(), r.D, r.people, r.cycles);
        }
        if (tested % 50 == 0)
            printf("  %d/%d  fails=%d  cycles(avg=%lld)\n", tested, end - start, fails, sumc / tested);
    }

    for (auto& nm : failed) {
        g_fail = 0;
        printf("re-running %s with full taps\n", nm.c_str());
        RunResult r = run_top(nm, 0x1F, true);
        printf("  taps: fails=%d coverage_ok=%d cycles=%lld\n", r.fails, r.missing == 0, r.cycles);
    }

    if (tested)
        printf("tb_regress: %d images, %d fails, cycles min=%lld max=%lld avg=%lld\n",
               tested, fails, minc, maxc, sumc / tested);
    else
        printf("tb_regress: no images selected\n");
    return (fails == 0 && tested > 0) ? 0 : 1;
}
