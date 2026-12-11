#!/usr/bin/env python3
"""Generate bit-exact golden vectors for corner images (all-0, all-15, bright
border, checkerboard) using the arithmetic of golden_model_mem.py, reading the
already-exported weight_mem files (no torch checkpoint required)."""
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "golden_output_mem")
ACC_BITS, SUM_BITS, AMAX = 24, 41, 63
T = 2688
IMG = 64


def read_mem(name):
    with open(os.path.join(ROOT, "weight_mem", name), encoding="utf-8") as f:
        return [int(line.strip(), 16) for line in f if line.strip()]


def sign_extend(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def decode(code):
    e, s = code & 7, code >> 3
    if e == 0:
        return 0
    return (1 - 2 * s) * (1 << (7 - max(e, 1)))


def wrap_signed(v, bits):
    m = 1 << bits
    return ((v + (m >> 1)) & (m - 1)) - (m >> 1)


def conv3x3_hw(x, w):
    n, cin, h, ww = x.shape
    cout = w.shape[0]
    xp = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
    acc = np.zeros((n, cout, h, ww), dtype=np.int64)
    for ky in range(3):
        for kx in range(3):
            acc += np.einsum("oc,nchw->nohw", w[:, :, ky, kx],
                             xp[:, :, ky:ky + h, kx:kx + ww], optimize=True)
    return wrap_signed(acc, ACC_BITS)


def requant_hw(acc, m, bq, sh):
    m = np.asarray(m, dtype=np.int64)[None, :, None, None]
    bq = np.asarray(bq, dtype=np.int64)[None, :, None, None]
    acc_lo = acc & 0xFFF
    acc_hi = acc >> 12
    p_lo = acc_lo * m
    p_hi = acc_hi * m
    total = (p_hi << 12) + (p_lo + bq)
    total = wrap_signed(total, SUM_BITS)
    neg = total < 0
    ov_mask = ((1 << SUM_BITS) - 1) & ~((1 << (sh + 6)) - 1)
    ovf = (total & ov_mask) != 0
    coarse = (total >> (8 * (sh // 8))) & 0x1FFF
    q = (coarse >> (sh & 7)) & 0x3F
    q = np.where(ovf, AMAX, q)
    q = np.where(neg, 0, q)
    return q.astype(np.int64)


def maxpool2(x):
    n, c, h, w = x.shape
    return x.reshape(n, c, h // 2, 2, w // 2, 2).max(axis=(3, 5))


def write_mem(path, values, bits):
    mask = (1 << bits) - 1
    width = (bits + 3) // 4
    flat = np.asarray(values, dtype=np.int64).ravel()
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(f"{int(v) & mask:0{width}x}" for v in flat))
        f.write("\n")


def main():
    params = json.load(open(os.path.join(ROOT, "weight_mem", "params.json"), encoding="utf-8"))
    kept, SH = params["kept"], params["SH"]
    pools = params["pools"]
    nl = len(kept)

    W, M, B = [], [], []
    for i in range(nl):
        cout = kept[i]
        cin = 1 if i == 0 else kept[i - 1]
        codes = read_mem(f"w_L{i}.mem")
        W.append(np.array([decode(c) for c in codes], dtype=np.int64).reshape(cout, cin, 3, 3))
        M.append([sign_extend(v, 16) for v in read_mem(f"bn_M_L{i}.mem")])
        B.append([sign_extend(v, 30) for v in read_mem(f"bn_B_L{i}.mem")])

    fc_codes = read_mem("fc_w.mem")
    FC = np.array([decode(c) for c in fc_codes], dtype=np.int64).reshape(2, kept[-1])

    images = {}
    z = np.zeros((IMG, IMG), dtype=np.int64)
    images["corner0"] = z.copy()
    images["corner1"] = np.full((IMG, IMG), 15, dtype=np.int64)
    border = z.copy()
    border[0, :] = border[-1, :] = border[:, 0] = border[:, -1] = 15
    images["corner2"] = border
    yy, xx = np.mgrid[0:IMG, 0:IMG]
    images["corner3"] = (((yy + xx) & 1) * 15).astype(np.int64)

    for name, img in images.items():
        x = img[None, None, :, :]
        accs, outs = [], []
        for i in range(nl):
            acc = conv3x3_hw(x, W[i])
            q = requant_hw(acc, M[i], B[i], SH[i])
            out = maxpool2(q) if pools[i] else q
            accs.append(acc)
            outs.append(out)
            x = out
        s = x.sum(axis=(2, 3))
        acc_fc = wrap_signed(s @ FC.T, 32)
        d = wrap_signed(acc_fc[:, 1] - acc_fc[:, 0], 32)

        write_mem(os.path.join(OUT, f"{name}_in.mem"), img, 4)
        for i in range(nl):
            write_mem(os.path.join(OUT, f"{name}_acc_L{i}.mem"), accs[i][0], 24)
            write_mem(os.path.join(OUT, f"{name}_out_L{i}.mem"), outs[i][0], 6)
        fc = np.r_[s[0], acc_fc[0], d[0]]
        write_mem(os.path.join(OUT, f"{name}_fc.mem"), fc, 32)
        print(f"{name}: D={int(d[0])} pred={int(d[0] > T)}")


if __name__ == "__main__":
    main()
