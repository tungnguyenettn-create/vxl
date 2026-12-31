"""Pure-NumPy bit-exact integer forward pass for PersonCnn v2 (no PyTorch needed).

Mirrors golden_model_mem.py and the RTL arithmetic identically:
  - 4-bit unsigned input pixels (0..15)
  - 4-bit pow2 weights [s e2 e1 e0] (scale 2^-7)
  - 24-bit signed wrapping conv accumulator
  - 16-bit signed M, 30-bit signed Bq, 41-bit signed requant sum
  - 6-bit unsigned clipped ReLU activation (0..63)
  - 16-bit unsigned GAP sum, 32-bit signed FC acc and D = acc_fc1 - acc_fc0
"""
import json
import os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DEFAULT_WEIGHTS = os.path.join(REPO, "v2", "person_cnn_rtl_export_new_run", "weight_mem")

ABITS = 6
AMAX = (1 << ABITS) - 1  # 63
ACC_BITS = 24
SUM_BITS = 41
GAP_BITS = 16
FC_ACC_BITS = 32


def read_hex_unsigned(path):
    with open(path, "r", encoding="utf-8") as f:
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


def load_weights(wdir=DEFAULT_WEIGHTS):
    with open(os.path.join(wdir, "params.json"), encoding="utf-8") as f:
        p = json.load(f)
    kept = p["kept"]
    sh = p["SH"]
    pools = p["pools"]
    n_layers = len(kept)
    m_bits = int(p.get("m_bits", 16))
    bq_bits = int(p.get("bq_bits", 30))

    w_int, bn = [], []
    cin = 1
    for i in range(n_layers):
        codes = np.array(read_hex_unsigned(os.path.join(wdir, f"w_L{i}.mem")), dtype=np.int64)
        w = np.array([code_to_w_int(int(c)) for c in codes], dtype=np.int64)
        w_int.append(w.reshape(kept[i], cin, 3, 3))
        cin = kept[i]
        m_vals = read_hex_unsigned(os.path.join(wdir, f"bn_M_L{i}.mem"))
        b_vals = read_hex_unsigned(os.path.join(wdir, f"bn_B_L{i}.mem"))
        m = np.array([sign_extend(v, m_bits) for v in m_vals], dtype=np.int64)
        bq = np.array([sign_extend(v, bq_bits) for v in b_vals], dtype=np.int64)
        bn.append(dict(M=m, Bq=bq, SH=int(sh[i])))

    fc_codes = np.array(read_hex_unsigned(os.path.join(wdir, "fc_w.mem")), dtype=np.int64)
    fc_int = np.array([code_to_w_int(int(c)) for c in fc_codes], dtype=np.int64).reshape(2, kept[-1])

    return dict(
        arch=p["arch"],
        kept=kept,
        pools=pools,
        W_int=w_int,
        BN=bn,
        SH=sh,
        FC_int=fc_int,
        T=int(p["T"]),
        T0=int(p.get("T_at_thr0", 11234)),
        n_layers=n_layers,
    )


def conv3x3_hw(x, w_int):
    n, cin, h, w = x.shape
    cout = w_int.shape[0]
    xp = np.pad(x, ((0, 0), (0, 0), (1, 1), (1, 1)))
    acc = np.zeros((n, cout, h, w), dtype=np.int64)
    for ky in range(3):
        for kx in range(3):
            acc += np.einsum(
                "oc,nchw->nohw",
                w_int[:, :, ky, kx],
                xp[:, :, ky:ky + h, kx:kx + w],
                optimize=True,
            )
    return wrap_signed(acc, ACC_BITS)


def requant_hw(acc, m, bq, sh):
    m = m[None, :, None, None]
    bq = bq[None, :, None, None]
    acc_lo = acc & 0xFFF
    acc_hi = acc >> 12
    p_lo = acc_lo * m
    p_hi = acc_hi * m
    total = wrap_signed((p_hi << 12) + (p_lo + bq), SUM_BITS)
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


def forward(xq, model, batch_size=64):
    """Run bit-exact network on xq (N,1,64,64) or (N,64,64) uint8/int64 in 0..15."""
    xq = np.asarray(xq, dtype=np.int64)
    if xq.ndim == 3:
        xq = xq[:, None, :, :]
    n = xq.shape[0]
    ds = np.empty(n, dtype=np.int64)
    for start in range(0, n, batch_size):
        x = xq[start:start + batch_size]
        for i in range(model["n_layers"]):
            bn = model["BN"][i]
            acc = conv3x3_hw(x, model["W_int"][i])
            q = requant_hw(acc, bn["M"], bn["Bq"], bn["SH"])
            x = maxpool2(q) if model["pools"][i] else q
        s = x.sum(axis=(2, 3))
        acc_fc = wrap_signed(s @ model["FC_int"].T, FC_ACC_BITS)
        ds[start:start + batch_size] = wrap_signed(acc_fc[:, 1] - acc_fc[:, 0], FC_ACC_BITS)
    return ds


def roc_auc(scores, labels):
    """Exact rank-based ROC AUC (no sklearn needed)."""
    scores = np.asarray(scores, dtype=np.float64)
    labels = np.asarray(labels, dtype=np.int64)
    n_pos = int((labels == 1).sum())
    n_neg = int((labels == 0).sum())
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    order = np.argsort(scores, kind="mergesort")
    s_sorted = scores[order]
    ranks = np.empty(len(scores), dtype=np.float64)
    i = 0
    while i < len(scores):
        j = i
        while j + 1 < len(scores) and s_sorted[j + 1] == s_sorted[i]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        ranks[order[i:j + 1]] = avg_rank
        i = j + 1
    sum_pos_ranks = ranks[labels == 1].sum()
    return float((sum_pos_ranks - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg))


def metrics(d_pos, d_neg, thr):
    tp = int((d_pos > thr).sum())
    fn = len(d_pos) - tp
    fp = int((d_neg > thr).sum())
    tn = len(d_neg) - fp
    acc = (tp + tn) / (len(d_pos) + len(d_neg))
    tpr = tp / max(1, len(d_pos))
    tnr = tn / max(1, len(d_neg))
    bal_acc = 0.5 * (tpr + tnr)
    scores = np.concatenate([d_pos, d_neg])
    labels = np.concatenate([np.ones(len(d_pos), dtype=np.int64), np.zeros(len(d_neg), dtype=np.int64)])
    auc = roc_auc(scores, labels)
    # separation gap: (mean_pos - mean_neg) / pooled_std
    s_pool = np.sqrt(0.5 * (d_pos.var() + d_neg.var()) + 1e-9)
    cohen_d = float((d_pos.mean() - d_neg.mean()) / s_pool)
    margin_min = int(d_pos.min() - d_neg.max())
    return dict(
        acc=acc, bal_acc=bal_acc, tpr=tpr, tnr=tnr, auc=auc,
        cohen_d=cohen_d, margin_min=margin_min,
        tp=tp, fn=fn, fp=fp, tn=tn,
        pos_mean=float(d_pos.mean()), pos_min=int(d_pos.min()), pos_max=int(d_pos.max()),
        neg_mean=float(d_neg.mean()), neg_min=int(d_neg.min()), neg_max=int(d_neg.max()),
    )
