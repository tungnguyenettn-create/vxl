#!/usr/bin/env python3
"""Bit-exact integer golden model for PersonCnn, exported as Verilog-readable .mem files.

The arithmetic mirrors test.scala, including the hardware bit widths:

    input pixel         4 bit unsigned     (top 4 bits of the uint8 image)
    weight code         4 bit              [s e2 e1 e0], |w| = 2^-e, e = 0 means zero
    conv accumulator    24 bit signed      wraps modulo 2^24
    BN multiplier M     16 bit signed
    BN bias Bq          30 bit signed
    requant sum         41 bit signed      (acc * M + Bq)
    activation          6 bit unsigned     0..63
    GAP sum             16 bit unsigned
    FC accumulator      32 bit signed
    D                   32 bit signed      acc_fc[1] - acc_fc[0]

Requant matches the RTL pipeline:
    q = 0 if sign(sum) else 63 if any bit >= SH+6 is set else (sum >> SH) & 63

Outputs:
    weight_mem/          weights, folded BN parameters, params.json
    golden_output_mem/   one set of vectors per image:
                           <name>_in.mem      4-bit pixels, [y][x]
                           <name>_acc_L<i>.mem 24-bit accumulator, [c][y][x]
                           <name>_out_L<i>.mem 6-bit activation after pool, [c][y][x]
                           <name>_fc.mem       S[0..C-1] (16-bit), acc_fc0, acc_fc1, D (32-bit)
                         images.json manifest

Every .mem file is one hexadecimal value per line, zero-padded to the value's bit width
(ceil(bits/4) hex digits), which is what $readmemh expects.
"""

import argparse
import hashlib
import json
import math
import os
import sys

import numpy as np
import torch

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from qnn.config import IN_BITS, ABITS, W_EMIN, W_EMAX, CLASSES, IMG_EXT  # noqa: E402

FRAC = -W_EMIN                 # 7
AMAX = (1 << ABITS) - 1        # 63
M_BITS = 16
BQ_BITS = 30
ACC_BITS = 24
SUM_BITS = 41
GAP_BITS = 16
FC_ACC_BITS = 32
HW_T = 2688                    # CnnConfig.threshold in test.scala
BN_EPS = 1e-5
IMG_SIZE = 64

CKPT = os.path.join(HERE, "runs", "iter_p2w4a6_in4", "model.pt")
DATASET = os.path.join(os.path.dirname(HERE), "human_detection_dataset_split")


# --------------------------------------------------------------------------- helpers
def wrap_signed(values, bits):
    """Wrap integers to a signed two's-complement register of `bits` bits."""
    mod = 1 << bits
    return ((values + (mod >> 1)) & (mod - 1)) - (mod >> 1)


def write_mem(path, values, bits):
    """Write integers as zero-padded hexadecimal, one value per line ($readmemh format)."""
    mask = (1 << bits) - 1
    width = (bits + 3) // 4
    flat = np.asarray(values, dtype=np.int64).ravel()
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(f"{int(v) & mask:0{width}x}" for v in flat))
        f.write("\n")


def read_hex_unsigned(path):
    with open(path, "r", encoding="utf-8") as f:
        return [int(line.strip(), 16) for line in f if line.strip()]


def sign_extend(value, bits):
    return value - (1 << bits) if value >= (1 << (bits - 1)) else value


# --------------------------------------------------------------------------- model load
def pow2_code(weights):
    """float weights -> 4-bit pow2 codes and integer weights, exactly as training did."""
    w = torch.as_tensor(np.asarray(weights), dtype=torch.float32)
    a = w.abs()
    ex = torch.round(torch.log2(a.clamp(min=2.0 ** W_EMIN / 2))).clamp(W_EMIN, W_EMAX)
    zero = a < 2.0 ** W_EMIN
    e = torch.where(zero, torch.zeros_like(ex), -ex).numpy().astype(np.int64)
    s = ((w < 0) & ~zero).numpy().astype(np.int64)
    code = (s << 3) | e
    w_int = np.where(e == 0, 0, (1 - 2 * s) * (1 << (FRAC - np.maximum(e, 1))))
    return code, w_int


def load_model(ckpt_path):
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    sd = {k: v.detach().double() for k, v in ck["state_dict"].items()}
    from qnn.config import parse_arch
    arch = parse_arch(ck["arch"])
    n_layers = len(arch)
    pools = [p for _, p in arch]
    kept = [np.nonzero(sd[f"mask{i}"].numpy())[0] for i in range(n_layers)]

    w_code, w_int = [], []
    for i in range(n_layers):
        code, wint = pow2_code(sd[f"convs.{i}.weight"].float())
        cin_keep = np.arange(1) if i == 0 else kept[i - 1]
        w_code.append(code[kept[i]][:, cin_keep])
        w_int.append(wint[kept[i]][:, cin_keep])

    fc_code, fc_int = pow2_code(sd["fc.weight"].float())
    fc_code, fc_int = fc_code[:, kept[-1]], fc_int[:, kept[-1]]

    # Activation clip is forced to a power of two.
    c_clip = [
        2.0 ** int(torch.round(torch.log2(torch.tensor(
            abs(float(sd[f"acts.{i}.clip"])), dtype=torch.float32))).item())
        for i in range(n_layers)
    ]
    s_act = [c / AMAX for c in c_clip]

    # Fold BatchNorm into integer multiplier M and bias Bq.
    bn = []
    for i in range(n_layers):
        k = kept[i]
        gamma = sd[f"bns.{i}.weight"].numpy()[k]
        beta = sd[f"bns.{i}.bias"].numpy()[k]
        mu = sd[f"bns.{i}.running_mean"].numpy()[k]
        var = sd[f"bns.{i}.running_var"].numpy()[k]
        inv = gamma / np.sqrt(var + BN_EPS)
        s_in = 1.0 / ((1 << IN_BITS) - 1) if i == 0 else s_act[i - 1]
        a = inv * s_in * 2.0 ** -FRAC * AMAX / c_clip[i]
        b = (beta - inv * mu) * AMAX / c_clip[i]
        sh = int(math.floor(math.log2(((1 << (M_BITS - 1)) - 1) / np.abs(a).max())))
        m = np.round(a * 2.0 ** sh).astype(np.int64)
        bq = np.round(b * 2.0 ** sh).astype(np.int64) + (1 << (sh - 1))
        assert np.abs(m).max() < (1 << (M_BITS - 1)), f"layer {i}: M does not fit {M_BITS} bits"
        assert np.abs(bq).max() < (1 << (BQ_BITS - 1)), f"layer {i}: Bq does not fit {BQ_BITS} bits"
        bn.append(dict(M=m, Bq=bq, SH=sh))

    # Integer decision threshold, folded from the float threshold in the checkpoint.
    fc_scale = float(sd["fc_scale"])
    fc_bias = sd["fc.bias"].numpy()
    hw_last = None
    h_last = IMG_SIZE
    for p in pools:
        if p:
            h_last //= 2
    hw_last = h_last * h_last
    fc_k = s_act[-1] / hw_last / 2.0 ** FRAC
    threshold = math.floor((float(ck["thr"]) / fc_scale - (fc_bias[1] - fc_bias[0])) / fc_k)
    assert threshold == HW_T, f"computed threshold {threshold} != test.scala constant {HW_T}"

    return dict(
        arch=ck["arch"],
        kept=kept,
        kept_idx=[k.tolist() for k in kept],
        pools=pools,
        W_code=w_code,
        W_int=w_int,
        FC_code=fc_code,
        FC_int=fc_int,
        BN=bn,
        SH=[d["SH"] for d in bn],
        T=HW_T,
        n_layers=n_layers,
    )


# --------------------------------------------------------------------------- hardware ops
def conv3x3_hw(x, w_int):
    """3x3 same convolution with integer pow2 weights, accumulated in a 24-bit register."""
    n, cin, h, w = x.shape
    cout = w_int.shape[0]
    xp = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
    acc = np.zeros((n, cout, h, w), dtype=np.int64)
    for ky in range(3):
        for kx in range(3):
            acc += np.einsum(
                "oc,nchw->nohw", w_int[:, :, ky, kx],
                xp[:, :, ky:ky + h, kx:kx + w], optimize=True,
            )
    # RTL accumulation wraps; wrapping once at the end is equivalent modulo 2^24.
    return wrap_signed(acc, ACC_BITS)


def requant_hw(acc, m, bq, sh):
    """Apply acc*M + Bq in a 41-bit register, then the RTL sign/overflow/clamp logic."""
    m = np.asarray(m, dtype=np.int64)[None, :, None, None]
    bq = np.asarray(bq, dtype=np.int64)[None, :, None, None]

    acc_lo = acc & 0xFFF              # 12 low bits, zero-extended to 13 bits
    acc_hi = acc >> 12                # signed high part
    p_lo = acc_lo * m                 # 13x16 -> 29 bit
    p_hi = acc_hi * m                 # 12x16 -> 28 bit
    lo10b = p_lo + bq                 # 31 bit
    total = (p_hi << 12) + lo10b      # 41 bit signed
    total = wrap_signed(total, SUM_BITS)

    neg = total < 0
    # Bit SH+6 and above set means the shifted result would exceed 63.
    ov_mask = ((1 << SUM_BITS) - 1) & ~((1 << (sh + 6)) - 1)
    ovf = (total & ov_mask) != 0
    coarse = (total >> (8 * (sh // 8))) & 0x1FFF
    q = (coarse >> (sh & 7)) & 0x3F  # 6 low bits
    q = np.where(ovf, AMAX, q)
    q = np.where(neg, 0, q)
    return q.astype(np.int64)


def maxpool2(x):
    n, c, h, w = x.shape
    return x.reshape(n, c, h // 2, 2, w // 2, 2).max(axis=(3, 5))


def forward(xq, model, keep_trace):
    """Run the bit-exact network on xq (N,1,64,64) integer pixels in 0..15."""
    x = np.asarray(xq, dtype=np.int64)
    accs, outs = [], []
    for i in range(model["n_layers"]):
        bn = model["BN"][i]
        acc = conv3x3_hw(x, model["W_int"][i])
        q = requant_hw(acc, bn["M"], bn["Bq"], bn["SH"])
        out = maxpool2(q) if model["pools"][i] else q
        if keep_trace:
            accs.append(acc)
            outs.append(out)
        x = out

    s = x.sum(axis=(2, 3))                       # GAP without the divide
    assert s.max() < (1 << GAP_BITS), "GAP sum exceeds the 16-bit hardware register"
    acc_fc = wrap_signed(s @ model["FC_int"].T, FC_ACC_BITS)
    d = wrap_signed(acc_fc[:, 1] - acc_fc[:, 0], FC_ACC_BITS)
    pred = (d > model["T"]).astype(np.int64)
    return dict(accs=accs, outs=outs, S=s, acc_fc=acc_fc, D=d, pred=pred)


# --------------------------------------------------------------------------- dataset
def list_root_images(folder):
    """Same ordering as qnn.data.list_images for a folder with no_person/ and person/."""
    files = []
    for label, cname in enumerate(CLASSES):
        sub = os.path.join(folder, cname)
        if not os.path.isdir(sub):
            continue
        for dp, _, fns in os.walk(sub):
            for fn in sorted(fns):
                if os.path.splitext(fn)[1].lower() in IMG_EXT:
                    files.append((os.path.join(dp, fn), label))
    return files


def path_label(path):
    parts = set(os.path.normpath(path).split(os.sep))
    if "no_person" in parts:
        return 0
    if "person" in parts:
        return 1
    return None


def unique_dataset_images(root):
    """Every image under root, deduplicated by content. Returns representative records."""
    groups = {}
    for dp, _, fns in os.walk(root):
        for fn in fns:
            if os.path.splitext(fn)[1].lower() not in IMG_EXT:
                continue
            path = os.path.join(dp, fn)
            with open(path, "rb") as f:
                digest = hashlib.md5(f.read()).hexdigest()
            groups.setdefault(digest, []).append(path)

    records = []
    for digest, paths in groups.items():
        paths = sorted(paths)
        labels = {path_label(p) for p in paths}
        labels.discard(None)
        record = dict(
            source=os.path.relpath(paths[0], os.path.dirname(root)),
            label=path_label(paths[0]),
            md5=digest,
            duplicates=[os.path.relpath(p, os.path.dirname(root)) for p in paths],
        )
        if len(labels) > 1:
            record["label_conflict"] = sorted(labels)
        records.append(record)
    records.sort(key=lambda r: r["source"])
    return records


def load_image(path):
    from PIL import Image
    im = Image.open(path).convert("L")
    if im.size != (IMG_SIZE, IMG_SIZE):
        im = im.resize((IMG_SIZE, IMG_SIZE), Image.BILINEAR)
    u8 = np.asarray(im, dtype=np.uint8)
    return (u8.astype(np.int64) >> (8 - IN_BITS))[None, :, :]


# --------------------------------------------------------------------------- export
def write_weights(model, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    merged = []
    for i in range(model["n_layers"]):
        write_mem(os.path.join(out_dir, f"w_L{i}.mem"), model["W_code"][i], 4)
        write_mem(os.path.join(out_dir, f"bn_M_L{i}.mem"), model["BN"][i]["M"], M_BITS)
        write_mem(os.path.join(out_dir, f"bn_B_L{i}.mem"), model["BN"][i]["Bq"], BQ_BITS)
        merged.append(model["W_code"][i].ravel())
    write_mem(os.path.join(out_dir, "fc_w.mem"), model["FC_code"], 4)
    write_mem(os.path.join(out_dir, "w_all_merged.mem"), np.concatenate(merged), 4)

    params = dict(
        arch=model["arch"],
        kept=[len(k) for k in model["kept"]],
        kept_idx=model["kept_idx"],
        pools=model["pools"],
        in_bits=IN_BITS,
        abits=ABITS,
        w_frac=FRAC,
        m_bits=M_BITS,
        bq_bits=BQ_BITS,
        acc_bits=ACC_BITS,
        sum_bits=SUM_BITS,
        gap_bits=GAP_BITS,
        fc_acc_bits=FC_ACC_BITS,
        SH=model["SH"],
        T=model["T"],
        requant="q = 0 if sum<0 else 63 if any bit >= SH+6 set else (sum >> SH) & 63",
        decision="person if D = acc_fc1 - acc_fc0 > T",
        weight_code="[s e2 e1 e0], |w| = 2^-e, e=0 -> 0; product = +/- (x << (7-e))",
        mem_format="hexadecimal, one value per line, zero-padded to ceil(bits/4) digits",
        file_layout=dict(
            w_Li="[cout][cin][ky][kx], 4-bit",
            bn_M_Li="[cout], signed 16-bit",
            bn_B_Li="[cout], signed 30-bit",
            fc_w="[class][cin], 4-bit",
            w_all_merged="w_L0..w_L4 concatenated, 4-bit",
            image_in="[y][x], 4-bit",
            image_acc="[c][y][x], signed 24-bit (before requant)",
            image_out="[c][y][x], 6-bit (after pool when the layer pools)",
            image_fc="S[0..C-1] unsigned 16-bit, then acc_fc0, acc_fc1, D signed 32-bit",
        ),
    )
    with open(os.path.join(out_dir, "params.json"), "w", encoding="utf-8") as f:
        json.dump(params, f, indent=1)


def write_image_vectors(name, xq, result, out_dir, record):
    write_mem(os.path.join(out_dir, f"{name}_in.mem"), xq[0], IN_BITS)
    for i in range(len(result["accs"])):
        write_mem(os.path.join(out_dir, f"{name}_acc_L{i}.mem"), result["accs"][i][0], ACC_BITS)
        write_mem(os.path.join(out_dir, f"{name}_out_L{i}.mem"), result["outs"][i][0], ABITS)
    fc = np.r_[result["S"][0], result["acc_fc"][0], result["D"][0]]
    write_mem(os.path.join(out_dir, f"{name}_fc.mem"), fc, 32)
    record.update(D=int(result["D"][0]), pred=int(result["pred"][0]))


def verify_existing(model, golden_dir):
    """Compare weights and the two notebook-traced images against golden_out/, when present."""
    if not os.path.isdir(golden_dir):
        return
    root_images = list_root_images(DATASET)
    if not root_images:
        return
    checks = []

    for i in range(model["n_layers"]):
        old = read_hex_unsigned(os.path.join(golden_dir, f"w_L{i}.hex"))
        checks.append(np.array_equal(np.array(old, np.int64), model["W_code"][i].ravel()))
        old_m = [sign_extend(v, M_BITS) for v in read_hex_unsigned(os.path.join(golden_dir, f"bn_M_L{i}.hex"))]
        checks.append(np.array_equal(np.array(old_m), model["BN"][i]["M"]))
        old_bq = [sign_extend(v, BQ_BITS) for v in read_hex_unsigned(os.path.join(golden_dir, f"bn_B_L{i}.hex"))]
        checks.append(np.array_equal(np.array(old_bq), model["BN"][i]["Bq"]))
    old_fc = read_hex_unsigned(os.path.join(golden_dir, "fc_w.hex"))
    checks.append(np.array_equal(np.array(old_fc), model["FC_code"].ravel()))
    print(f"  weight/BN match golden_out: {'OK' if all(checks) else 'MISMATCH'}")

    params_path = os.path.join(golden_dir, "params.json")
    if not os.path.exists(params_path):
        return
    with open(params_path, encoding="utf-8") as f:
        old_params = json.load(f)
    for entry in old_params.get("images", []):
        idx = entry["idx"]
        path, _ = root_images[idx]
        xq = load_image(path)[None]
        result = forward(xq, model, keep_trace=True)
        ok_d = int(result["D"][0]) == entry["D"]
        ok_acc = all(
            np.array_equal(
                np.array([sign_extend(v, 32) for v in read_hex_unsigned(
                    os.path.join(golden_dir, f"img{idx}_acc_L{i}.hex"))]),
                result["accs"][i][0].ravel(),
            )
            for i in range(model["n_layers"])
        )
        ok_out = all(
            np.array_equal(
                np.array(read_hex_unsigned(os.path.join(golden_dir, f"img{idx}_out_L{i}.hex"))),
                result["outs"][i][0].ravel(),
            )
            for i in range(model["n_layers"])
        )
        print(f"  image {idx}: D={int(result['D'][0])} (expected {entry['D']}) "
              f"acc={'OK' if ok_acc else 'MISMATCH'} out={'OK' if ok_out else 'MISMATCH'}")


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Export bit-exact golden .mem vectors for PersonCnn.")
    ap.add_argument("--ckpt", default=CKPT)
    ap.add_argument("--dataset", default=DATASET)
    ap.add_argument("--out-root", default=HERE)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--random-count", type=int, default=1024,
                    help="uniform-random 4-bit 64x64 test vectors (0 disables)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--limit-images", type=int, default=0, help="debug: process only N real images")
    ap.add_argument("--skip-images", action="store_true")
    ap.add_argument("--skip-random", action="store_true")
    ap.add_argument("--skip-verify", action="store_true")
    args = ap.parse_args()

    weight_dir = os.path.join(args.out_root, "weight_mem")
    vector_dir = os.path.join(args.out_root, "golden_output_mem")
    os.makedirs(vector_dir, exist_ok=True)

    print(f"loading checkpoint {args.ckpt}")
    model = load_model(args.ckpt)
    print(f"  arch {model['arch']}  kept {model['kept_idx']}  SH {model['SH']}  T {model['T']}")
    write_weights(model, weight_dir)
    print(f"weights -> {weight_dir}")

    if not args.skip_verify:
        verify_existing(model, os.path.join(HERE, "golden_out"))

    records = []
    if not args.skip_images:
        records = unique_dataset_images(args.dataset)
        if args.limit_images:
            records = records[:args.limit_images]
        total = len(records)
        print(f"dataset: {total} unique images under {args.dataset}")
        for start in range(0, total, args.batch):
            chunk = records[start:start + args.batch]
            xq = np.stack([load_image(os.path.join(os.path.dirname(args.dataset), r["source"]))
                           for r in chunk])
            result = forward(xq, model, keep_trace=True)
            for j, r in enumerate(chunk):
                name = f"img{start + j:04d}"
                r["name"] = name
                r["kind"] = "dataset"
                write_image_vectors(name, xq[j:j + 1], {
                    "accs": [a[j:j + 1] for a in result["accs"]],
                    "outs": [o[j:j + 1] for o in result["outs"]],
                    "S": result["S"][j:j + 1],
                    "acc_fc": result["acc_fc"][j:j + 1],
                    "D": result["D"][j:j + 1],
                    "pred": result["pred"][j:j + 1],
                }, vector_dir, r)
            print(f"  images {start + len(chunk)}/{total}", flush=True)

    if not args.skip_random and args.random_count > 0:
        rng = np.random.default_rng(args.seed)
        total = args.random_count
        print(f"random: {total} uniform 4-bit images (seed {args.seed})")
        for start in range(0, total, args.batch):
            n = min(args.batch, total - start)
            xq = rng.integers(0, 1 << IN_BITS, size=(n, 1, IMG_SIZE, IMG_SIZE), dtype=np.int64)
            result = forward(xq, model, keep_trace=True)
            for j in range(n):
                name = f"rnd{start + j:04d}"
                records.append(dict(
                    name=name, kind="uniform_random", source=None, label=None,
                    seed=args.seed, index=start + j,
                ))
                write_image_vectors(name, xq[j:j + 1], {
                    "accs": [a[j:j + 1] for a in result["accs"]],
                    "outs": [o[j:j + 1] for o in result["outs"]],
                    "S": result["S"][j:j + 1],
                    "acc_fc": result["acc_fc"][j:j + 1],
                    "D": result["D"][j:j + 1],
                    "pred": result["pred"][j:j + 1],
                }, vector_dir, records[-1])
            print(f"  random {start + n}/{total}", flush=True)

    manifest = dict(
        total=len(records),
        dataset_images=sum(1 for r in records if r["kind"] == "dataset"),
        random_images=sum(1 for r in records if r["kind"] == "uniform_random"),
        random_seed=args.seed,
        random_distribution="uniform integers 0..15",
        T=model["T"],
        images=records,
    )
    with open(os.path.join(vector_dir, "images.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1)
    print(f"vectors -> {vector_dir}  ({len(records)} images)")


if __name__ == "__main__":
    main()
