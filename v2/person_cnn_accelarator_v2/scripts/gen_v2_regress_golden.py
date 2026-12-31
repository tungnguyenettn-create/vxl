#!/usr/bin/env python3
"""Generate 60 bit-exact golden regression vectors for PersonCnn v2 RTL:
  - 20 real images from dataset_full/val (10 no_person + 10 person)
  - 20 uniform random 4-bit (0..15) images
  - 20 edge / full-scale corner & sparse hot-pixel images

Writes golden_output_mem/{<name>_in.mem, <name>_acc_L0..4.mem,
<name>_out_L0..4.mem, <name>_fc.mem, images.json} inside
v2/person_cnn_accelarator_v2/.
"""
import json
import os
import sys
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WMEM = os.path.join(ROOT, "weight_mem")
OUT_DIR = os.path.join(ROOT, "golden_output_mem")
DATASET_VAL = "/media/void-dreamers/984e19db-b468-405a-a6a2-95abb78dad4e1/sw/dataset_full/val"
IMG_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

IMG_SIZE = 64
ABITS = 6
AMAX = 63
ACC_BITS = 24
SUM_BITS = 41
GAP_BITS = 16
FC_ACC_BITS = 32
SEED = 2026


def read_hex_u(path):
    with open(path, encoding="utf-8") as f:
        return [int(line.strip(), 16) for line in f if line.strip()]


def sign_extend(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def wrap_signed(values, bits):
    mod = 1 << bits
    return ((values + (mod >> 1)) & (mod - 1)) - (mod >> 1)


def code_to_w_int(code):
    s = (code >> 3) & 1
    e = code & 7
    if e == 0:
        return 0
    return (1 - 2 * s) * (1 << (7 - e))


def write_mem(path, values, bits):
    mask = (1 << bits) - 1
    width = (bits + 3) // 4
    flat = np.asarray(values, dtype=np.int64).ravel()
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(f"{int(v) & mask:0{width}x}" for v in flat))
        f.write("\n")


def load_model(wdir):
    with open(os.path.join(wdir, "params.json"), encoding="utf-8") as f:
        p = json.load(f)
    kept, sh, pools = p["kept"], p["SH"], p["pools"]
    m_bits, bq_bits = int(p["m_bits"]), int(p["bq_bits"])
    w_int, bn = [], []
    cin = 1
    for i, cout in enumerate(kept):
        codes = np.array(read_hex_u(os.path.join(wdir, f"w_L{i}.mem")), dtype=np.int64)
        w = np.array([code_to_w_int(int(c)) for c in codes], dtype=np.int64).reshape(cout, cin, 3, 3)
        w_int.append(w)
        m = np.array([sign_extend(v, m_bits) for v in read_hex_u(os.path.join(wdir, f"bn_M_L{i}.mem"))], dtype=np.int64)
        bq = np.array([sign_extend(v, bq_bits) for v in read_hex_u(os.path.join(wdir, f"bn_B_L{i}.mem"))], dtype=np.int64)
        bn.append(dict(M=m, Bq=bq, SH=int(sh[i])))
        cin = cout
    fc_codes = np.array(read_hex_u(os.path.join(wdir, "fc_w.mem")), dtype=np.int64)
    fc_int = np.array([code_to_w_int(int(c)) for c in fc_codes], dtype=np.int64).reshape(2, kept[-1])
    return dict(kept=kept, pools=pools, W_int=w_int, BN=bn, FC_int=fc_int, T=int(p["T"]), SH=sh, n_layers=len(kept))


def conv3x3_hw(x, w_int):
    n, cin, h, w = x.shape
    xp = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
    acc = np.zeros((n, w_int.shape[0], h, w), dtype=np.int64)
    for ky in range(3):
        for kx in range(3):
            acc += np.einsum("oc,nchw->nohw", w_int[:, :, ky, kx], xp[:, :, ky:ky + h, kx:kx + w], optimize=True)
    return wrap_signed(acc, ACC_BITS)


def requant_hw(acc, m, bq, sh):
    m = m[None, :, None, None]
    bq = bq[None, :, None, None]
    acc_lo = acc & 0xFFF
    acc_hi = acc >> 12
    total = wrap_signed((acc_hi * m << 12) + (acc_lo * m + bq), SUM_BITS)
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


def forward_trace(xq, model):
    x = np.asarray(xq, dtype=np.int64)
    accs, outs = [], []
    for i in range(model["n_layers"]):
        bn = model["BN"][i]
        acc = conv3x3_hw(x, model["W_int"][i])
        q = requant_hw(acc, bn["M"], bn["Bq"], bn["SH"])
        out = maxpool2(q) if model["pools"][i] else q
        accs.append(acc)
        outs.append(out)
        x = out
    s = x.sum(axis=(2, 3))
    assert s.max() < (1 << GAP_BITS), f"GAP overflow: {s.max()}"
    fc = wrap_signed(s @ model["FC_int"].T, FC_ACC_BITS)
    d = wrap_signed(fc[:, 1] - fc[:, 0], FC_ACC_BITS)
    pred = (d > model["T"]).astype(np.int64)
    return dict(accs=accs, outs=outs, S=s, fc=fc, D=d, pred=pred)


def load_real_img_4bit(path):
    im = Image.open(path).convert("L")
    if im.size != (IMG_SIZE, IMG_SIZE):
        im = im.resize((IMG_SIZE, IMG_SIZE), Image.BILINEAR)
    return (np.asarray(im, dtype=np.uint8) >> 4).astype(np.int64)


def build_edge_images(rng):
    yy, xx = np.mgrid[0:64, 0:64]
    imgs = []

    def add(label, arr):
        imgs.append((label, np.asarray(arr, dtype=np.int64)))

    add("all_zero", np.zeros((64, 64)))
    add("all_max_15", np.full((64, 64), 15))
    add("all_mid_7", np.full((64, 64), 7))
    add("all_mid_8", np.full((64, 64), 8))
    add("checker_0_15", ((yy + xx) & 1) * 15)
    add("checker_15_0", (1 - ((yy + xx) & 1)) * 15)
    add("checker2_0_15", (((yy // 2) + (xx // 2)) & 1) * 15)
    add("stripes_h_0_15", (yy & 1) * 15)
    add("stripes_v_0_15", (xx & 1) * 15)

    b15 = np.zeros((64, 64), dtype=np.int64)
    b15[0, :] = 15; b15[-1, :] = 15; b15[:, 0] = 15; b15[:, -1] = 15
    add("border_15", b15)
    add("border_0", 15 - b15)

    sc = np.zeros((64, 64), dtype=np.int64)
    sc[32, 32] = 15
    add("single_center_15", sc)

    fc = np.zeros((64, 64), dtype=np.int64)
    fc[0, 0] = fc[0, 63] = fc[63, 0] = fc[63, 63] = 15
    add("four_corners_15", fc)

    diag = np.where((yy == xx) | (yy + xx == 63), 15, 0)
    add("diag_cross_15", diag)

    # Full-scale sparse & binary random points
    add("sparse_1pct_15", (rng.random((64, 64)) < 0.01).astype(np.int64) * 15)
    add("sparse_5pct_15", (rng.random((64, 64)) < 0.05).astype(np.int64) * 15)
    add("sparse_5pct_0",  (rng.random((64, 64)) >= 0.05).astype(np.int64) * 15)
    add("binary_rand_50", (rng.random((64, 64)) < 0.50).astype(np.int64) * 15)
    add("binary_rand_25", (rng.random((64, 64)) < 0.25).astype(np.int64) * 15)
    add("grad_ramp_0_15", ((xx // 4 + yy // 4) % 16))
    assert len(imgs) == 20
    return imgs


def main():
    rng = np.random.default_rng(SEED)
    model = load_model(WMEM)
    os.makedirs(OUT_DIR, exist_ok=True)
    items = []

    # 1) 20 real images from dataset_full/val (10 no_person + 10 person)
    for cname, label in [("no_person", 0), ("person", 1)]:
        sub = os.path.join(DATASET_VAL, cname)
        fns = sorted(f for f in os.listdir(sub) if os.path.splitext(f)[1].lower() in IMG_EXT)
        chosen = rng.choice(fns, size=10, replace=False)
        for j, fn in enumerate(chosen):
            prefix = "real_neg" if label == 0 else "real_pos"
            name = f"{prefix}{j:02d}"
            arr = load_real_img_4bit(os.path.join(sub, fn))
            items.append((name, f"dataset_{cname}", os.path.join(cname, fn), label, arr))

    # 2) 20 uniform random 4-bit images
    for j in range(20):
        arr = rng.integers(0, 16, size=(64, 64), dtype=np.int64)
        items.append((f"rnd{j:02d}", "uniform_random", None, None, arr))

    # 3) 20 edge / full-scale images
    for j, (tag, arr) in enumerate(build_edge_images(rng)):
        items.append((f"edge{j:02d}_{tag}", "edge", tag, None, arr))

    print(f"Generating {len(items)} golden vectors -> {OUT_DIR}  (T={model['T']})")
    records = []
    batch_sz = 10
    for start in range(0, len(items), batch_sz):
        chunk = items[start:start + batch_sz]
        xq = np.stack([it[4] for it in chunk])[:, None, :, :]
        res = forward_trace(xq, model)
        for j, (name, kind, src, label, arr) in enumerate(chunk):
            write_mem(os.path.join(OUT_DIR, f"{name}_in.mem"), arr, 4)
            for L in range(model["n_layers"]):
                write_mem(os.path.join(OUT_DIR, f"{name}_acc_L{L}.mem"), res["accs"][L][j], ACC_BITS)
                write_mem(os.path.join(OUT_DIR, f"{name}_out_L{L}.mem"), res["outs"][L][j], ABITS)
            fc_vec = np.r_[res["S"][j], res["fc"][j], res["D"][j]]
            write_mem(os.path.join(OUT_DIR, f"{name}_fc.mem"), fc_vec, 32)
            rec = dict(name=name, kind=kind, source=src, label=label, D=int(res["D"][j]), pred=int(res["pred"][j]))
            records.append(rec)
        print(f"  progress {start + len(chunk)}/{len(items)}", flush=True)

    manifest = dict(
        arch="8p-16p-24-32p-32", kept=model["kept"], SH=model["SH"], T=model["T"],
        total=len(records), seed=SEED, images=records,
    )
    with open(os.path.join(OUT_DIR, "images.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)

    # Summary by category
    for k in ["dataset_no_person", "dataset_person", "uniform_random", "edge"]:
        sub = [r for r in records if r["kind"] == k]
        p1 = sum(r["pred"] for r in sub)
        ds = [r["D"] for r in sub]
        print(f"  {k:18s}: n={len(sub):2d}  pred=1: {p1:2d}/{len(sub):2d}  D=[{min(ds):+7d}..{max(ds):+7d}]")


if __name__ == "__main__":
    main()
