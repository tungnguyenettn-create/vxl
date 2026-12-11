#!/usr/bin/env python3
"""Pack weight_mem/w_L*.mem into 32-bit ROM words (8 pow2 codes per word).

Word address layout, identical to conv_layer.v:
    base[layer] + (g * Cin + cin) * 9 + (ky * 3 + kx)
Lane l of a word is output channel g*8 + l.  Lanes past Cout are zero.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

def parse_arch(spec):
    return [(int(t.rstrip("p")), t.endswith("p")) for t in spec.split("-")]


def read_mem(path):
    with open(path, encoding="utf-8") as f:
        return [int(line.strip(), 16) for line in f if line.strip()]


def main():
    with open(os.path.join(ROOT, "weight_mem", "params.json"), encoding="utf-8") as f:
        params = json.load(f)
    arch = parse_arch(params["arch"])
    couts = params["kept"]
    groups = [(c + 7) // 8 for c in couts]

    words = []
    base = 0
    bases = []
    for i, cout in enumerate(couts):
        w = read_mem(os.path.join(ROOT, "weight_mem", f"w_L{i}.mem"))
        cin = 1 if i == 0 else couts[i - 1]
        assert len(w) == cout * cin * 9, (i, len(w), cout * cin * 9)
        bases.append(base)
        for g in range(groups[i]):
            for ci in range(cin):
                for k in range(9):
                    word = 0
                    for lane in range(8):
                        c = g * 8 + lane
                        if c < cout:
                            code = w[(c * cin + ci) * 9 + k]
                            word |= (code & 0xF) << (4 * lane)
                    words.append(word)
        base += groups[i] * cin * 9

    out = os.path.join(ROOT, "rom_packed")
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "w_packed.mem")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(f"{w & 0xFFFFFFFF:08x}" for w in words))
        f.write("\n")
    # split ROM: 2048 words + remainder (encourages 8+2 M9K packing)
    def wfile(name, vals):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            f.write("\n".join(f"{w & 0xFFFFFFFF:08x}" for w in vals))
            f.write("\n")
    wfile("w_packed_lo.mem", words[:2048])
    wfile("w_packed_hi.mem", words[2048:])

    # Cross-check against the flat merged file (unpadded layout).
    merged = read_mem(os.path.join(ROOT, "weight_mem", "w_all_merged.mem"))
    merged_iter = iter(merged)
    ok = True
    for i, cout in enumerate(couts):
        cin = 1 if i == 0 else couts[i - 1]
        for c in range(cout):
            for ci in range(cin):
                for k in range(9):
                    g, lane, ci2 = c // 8, c % 8, ci
                    addr = bases[i] + (g * cin + ci2) * 9 + k
                    got = (words[addr] >> (4 * lane)) & 0xF
                    if got != next(merged_iter):
                        ok = False
    print(f"packed {len(words)} words -> {path}")
    print(f"cross-check w_all_merged: {'OK' if ok and next(merged_iter, None) is None else 'MISMATCH'}")
    json.dump(dict(bases=bases, groups=groups, words=len(words)),
              open(os.path.join(out, "rom_map.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
