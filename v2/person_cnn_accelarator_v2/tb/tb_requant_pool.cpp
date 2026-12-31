// Level 2: requant (acc*M+Bq, 41-bit, sign/overflow clamp) + 2x2 max pooling.
#include "Vrequant_pool_top.h"
#include "tb_common.h"

static int64_t wrap41(int64_t v) {
    uint64_t u = (uint64_t)v & ((1ULL << 41) - 1);
    return (u & (1ULL << 40)) ? (int64_t)(u | ~((1ULL << 41) - 1)) : (int64_t)u;
}

static int ref_requant(int64_t acc, int64_t m, int64_t bq, int sh) {
    int64_t total = wrap41(acc * m + bq);
    if (total < 0) return 0;
    uint64_t bits = (uint64_t)total & ((1ULL << 41) - 1);
    uint64_t ovmask = ~((1ULL << (sh + 6)) - 1);
    if (bits & ovmask) return 63;
    return (total >> sh) & 63;
}

int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    Vrequant_pool_top* rq = new Vrequant_pool_top;
    int fails = 0;

    for (int L = 0; L < 5; L++) {
        const LayerDims& D = LD[L];
        char p[256];
        snprintf(p, sizeof p, "golden_output_mem/img0000_acc_L%d.mem", L);
        auto acc = read_mem_file(p);
        snprintf(p, sizeof p, "golden_output_mem/img0000_out_L%d.mem", L);
        auto out = read_mem_file(p);
        snprintf(p, sizeof p, "weight_mem/bn_M_L%d.mem", L);
        auto mf = read_mem_file(p);
        snprintf(p, sizeof p, "weight_mem/bn_B_L%d.mem", L);
        auto bf = read_mem_file(p);
        int sh = (L == 0) ? 19 : (L == 1) ? 21 : (L == 2) ? 22 : (L == 3) ? 22 : 23;
        if ((int)acc.size() != D.C * D.H * D.W) { printf("bad acc L%d\n", L); return 2; }

        std::vector<int> q(acc.size());
        for (size_t i = 0; i < acc.size(); i++) {
            int64_t a = sext(acc[i], 24);
            int64_t m = sext(mf[i / (D.H * D.W)], 16);
            int64_t b = sext(bf[i / (D.H * D.W)], 30);
            rq->acc = a & 0xFFFFFF; rq->m = m; rq->bq = b; rq->sh = sh; rq->eval();
            int got = rq->q;
            int exp = ref_requant(a, m, b, sh);
            if (got != exp) {
                if (fails < 10) printf("REQUANT MISMATCH L%d idx=%zu exp=%d got=%d\n", L, i, exp, got);
                fails++;
            }
            q[i] = got;
        }

        // pool / flatten and compare with golden out
        std::vector<int64_t> got_out;
        if (D.pool) {
            for (int c = 0; c < D.C; c++)
                for (int y = 0; y < D.H; y += 2)
                    for (int x = 0; x < D.W; x += 2) {
                        int a = q[((c * D.H + y) * D.W + x)];
                        int b = q[((c * D.H + y) * D.W + x + 1)];
                        int cc = q[((c * D.H + y + 1) * D.W + x)];
                        int dd = q[((c * D.H + y + 1) * D.W + x + 1)];
                        rq->pa = a; rq->pb = b; rq->pc = cc; rq->pd = dd; rq->eval();
                        got_out.push_back(rq->py);
                    }
        } else {
            for (size_t i = 0; i < q.size(); i++) got_out.push_back(q[i]);
        }
        if (got_out.size() != out.size()) { printf("size mismatch L%d\n", L); fails++; continue; }
        for (size_t i = 0; i < out.size(); i++)
            if (got_out[i] != (int64_t)out[i]) {
                if (fails < 10) printf("POOL/OUT MISMATCH L%d idx=%zu exp=%llu got=%lld\n",
                                       L, i, (unsigned long long)out[i], (long long)got_out[i]);
                fails++;
            }
    }

    printf("tb_requant_pool: fails=%d\n", fails);
    delete rq;
    return fails == 0 ? 0 : 1;
}
