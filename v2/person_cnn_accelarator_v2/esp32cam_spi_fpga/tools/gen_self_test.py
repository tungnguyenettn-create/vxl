#!/usr/bin/env python3
"""Golden D of the all-zero image for the v2 model (self-test reference).

Computes the bit-exact forward pass (same arithmetic as
v2/person_cnn_accelarator_v2/rtl and golden_model_mem.py) using the v2
weight_mem files and prints:

    CONFIG_SPICAM_GOLDEN_D=<D>     (for the selftest mode)

Usage: python3 tools/gen_self_test.py [weight_mem_dir]
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
DEFAULT_W = os.path.join(REPO, "weight_mem")

ACC_BITS, SUM_BITS, AMAX = 24, 41, 63
FC_ACC_BITS = 32


def read_hex_unsigned(path):
    with open(path, encoding="utf-8") as f:
        return [int(line.strip(), 16) for line in f if line.strip()]


def sign_extend(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def wrap_signed(values, bits):
    mod = 1 << bits
    return ((values + (mod >> 1)) & (mod - 1)) - (mod >> 1)


def code_to_w_int(code):
    s, e = (code >> 3) & 1, code & 7
    if e == 0:
        return 0
    return (1 - 2 * s) * (1 << (7 - e))


def load_weights(wdir):
    with open(os.path.join(wdir, "params.json"), encoding="utf-8") as f:
        p = json.load(f)
    kept, sh = p["kept"], p["SH"]
    w, bn, cin = [], [], 1
    for i, cout in enumerate(kept):
        codes = np.array(read_hex_unsigned(os.path.join(wdir, f"w_L{i}.mem")), dtype=np.int64)
        w.append(np.array([code_to_w_int(int(c)) for c in codes], dtype=np.int64).reshape(cout, cin, 3, 3))
        m = np.array([sign_extend(v, 16) for v in read_hex_unsigned(os.path.join(wdir, f"bn_M_L{i}.mem"))], dtype=np.int64)
        bq = np.array([sign_extend(v, 30) for v in read_hex_unsigned(os.path.join(wdir, f"bn_B_L{i}.mem"))], dtype=np.int64)
        bn.append(dict(M=m, Bq=bq, SH=int(sh[i])))
        cin = cout
    fc = np.array([code_to_w_int(int(c)) for c in read_hex_unsigned(os.path.join(wdir, "fc_w.mem"))], dtype=np.int64)
    return dict(kept=kept, pools=p["pools"], W=w, BN=bn, FC=fc.reshape(2, kept[-1]), T=int(p["T"]))


def conv3x3_hw(x, w):
    n, cin, h, ww = x.shape
    xp = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
    acc = np.zeros((n, w.shape[0], h, ww), dtype=np.int64)
    for ky in range(3):
        for kx in range(3):
            acc += np.einsum("oc,nchw->nohw", w[:, :, ky, kx], xp[:, :, ky:ky + h, kx:kx + ww])
    return wrap_signed(acc, ACC_BITS)


def requant_hw(acc, m, bq, sh):
    m = np.asarray(m, dtype=np.int64)[None, :, None, None]
    bq = np.asarray(bq, dtype=np.int64)[None, :, None, None]
    acc_lo, acc_hi = acc & 0xFFF, acc >> 12
    total = wrap_signed((acc_hi * m << 12) + (acc_lo * m + bq), SUM_BITS)
    neg = total < 0
    ov_mask = ((1 << SUM_BITS) - 1) & ~((1 << (sh + 6)) - 1)
    ovf = (total & ov_mask) != 0
    coarse = (total >> (8 * (sh // 8))) & 0x1FFF
    q = (coarse >> (sh & 7)) & 0x3F
    return np.where(neg, 0, np.where(ovf, AMAX, q)).astype(np.int64)


def maxpool2(x):
    n, c, h, w = x.shape
    return x.reshape(n, c, h // 2, 2, w // 2, 2).max(axis=(3, 5))


def forward_zero(model):
    x = np.zeros((1, 1, 64, 64), dtype=np.int64)
    for i in range(len(model["W"])):
        bn = model["BN"][i]
        acc = conv3x3_hw(x, model["W"][i])
        q = requant_hw(acc, bn["M"], bn["Bq"], bn["SH"])
        x = maxpool2(q) if model["pools"][i] else q
    s = x.sum(axis=(2, 3))
    acc_fc = wrap_signed(s @ model["FC"].T, FC_ACC_BITS)
    return int(wrap_signed(acc_fc[0, 1] - acc_fc[0, 0], FC_ACC_BITS))


def main():
    wdir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_W
    model = load_weights(wdir)
    d = forward_zero(model)
    print(f"# weights: {wdir}")
    print(f"# zero image D = {d}   threshold T = {model['T']}   person = {int(d > model['T'])}")
    print(f"CONFIG_SPICAM_GOLDEN_D={d}")


if __name__ == "__main__":
    main()
