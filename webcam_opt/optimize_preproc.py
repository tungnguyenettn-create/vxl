#!/usr/bin/env python3
"""Systematic preprocessing optimization for PersonCnn v2 (frozen weights & T).

Stage 1: Single-factor ablations across grayscale, crop/scale, tone/glare/CLAHE/
         Retinex, spatial filtering, resize kernel, and 4-bit quantization.
Stage 2: Grid search combining the best stages (both full-software and
         hardware-friendly subsets).
Stage 3: Cross-check baseline + top candidates on cache_val_64.npz (stratified
         subset) to verify generalization and check against overfitting.
Stage 4: Save visual comparison strips (what the 4-bit 64x64 model actually sees)
         and JSON results summary.
"""
import json
import os
import sys
import time
import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from v2_infer import load_weights, forward, metrics  # noqa: E402

IMG = 64


# --------------------------------------------------------------------------- grayscale
def to_gray(rgb, mode="bt601"):
    r = rgb[..., 0].astype(np.float32)
    g = rgb[..., 1].astype(np.float32)
    b = rgb[..., 2].astype(np.float32)
    if mode == "bt601":
        y = 0.299 * r + 0.587 * g + 0.114 * b
    elif mode == "bt709":
        y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    elif mode == "mean":
        y = (r + g + b) / 3.0
    elif mode == "r":
        y = r
    elif mode == "g":
        y = g
    elif mode == "b":
        y = b
    elif mode == "min_rgb":
        y = np.minimum(np.minimum(r, g), b)
    elif mode == "max_rgb":
        y = np.maximum(np.maximum(r, g), b)
    elif mode == "chroma_rg":
        y = np.clip(0.5 * r + 0.5 * g - 0.15 * b, 0, 255)
    elif mode == "antiglare_min":
        # Dark-channel inspired: reduces white ceiling flare while keeping luminance
        y = 0.55 * (0.299 * r + 0.587 * g + 0.114 * b) + 0.45 * np.minimum(np.minimum(r, g), b)
    else:
        raise ValueError(mode)
    return np.clip(np.round(y), 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------- tone / contrast / dehaze
def hist_eq_u8(img):
    hist = np.bincount(img.ravel(), minlength=256).astype(np.float64)
    cdf = hist.cumsum()
    nz = cdf[cdf > 0]
    if len(nz) == 0 or cdf[-1] == nz[0]:
        return img.copy()
    lut = np.clip(np.round((cdf - nz[0]) / (cdf[-1] - nz[0]) * 255.0), 0, 255).astype(np.uint8)
    return lut[img]


def clahe_u8(img, grid=(4, 4), clip_limit=2.0):
    """Pure-NumPy CLAHE with bilinear tile interpolation (handles arbitrary H,W)."""
    h, w = img.shape
    gh, gw = grid
    # Pad edges so tiles divide cleanly
    th = int(np.ceil(h / gh))
    tw = int(np.ceil(w / gw))
    ph = th * gh - h
    pw = tw * gw - w
    pad = np.pad(img, ((0, ph), (0, pw)), mode="edge")
    H, W = pad.shape
    tile_area = th * tw
    clip_val = max(1, int(round(clip_limit * tile_area / 256.0)))

    # Build CDF LUT per tile
    luts = np.empty((gh, gw, 256), dtype=np.float32)
    for iy in range(gh):
        for ix in range(gw):
            tile = pad[iy * th:(iy + 1) * th, ix * tw:(ix + 1) * tw]
            hist = np.bincount(tile.ravel(), minlength=256).astype(np.int64)
            excess = np.maximum(hist - clip_val, 0).sum()
            hist = np.minimum(hist, clip_val)
            add_all, rem = divmod(int(excess), 256)
            hist += add_all
            if rem > 0:
                hist[:rem] += 1
            cdf = hist.cumsum().astype(np.float32)
            luts[iy, ix] = np.clip(cdf / max(1.0, cdf[-1]) * 255.0, 0, 255)

    # Bilinear interpolation across tile centers
    ys = np.arange(h, dtype=np.float32)
    xs = np.arange(w, dtype=np.float32)
    ty = (ys + 0.5) / th - 0.5
    tx = (xs + 0.5) / tw - 0.5
    ty0 = np.clip(np.floor(ty).astype(np.int32), 0, gh - 1)
    ty1 = np.clip(ty0 + 1, 0, gh - 1)
    wy = np.clip(ty - ty0, 0.0, 1.0)[:, None]

    tx0 = np.clip(np.floor(tx).astype(np.int32), 0, gw - 1)
    tx1 = np.clip(tx0 + 1, 0, gw - 1)
    wx = np.clip(tx - tx0, 0.0, 1.0)[None, :]

    v00 = luts[ty0[:, None], tx0[None, :], img]
    v01 = luts[ty0[:, None], tx1[None, :], img]
    v10 = luts[ty1[:, None], tx0[None, :], img]
    v11 = luts[ty1[:, None], tx1[None, :], img]
    top = v00 * (1.0 - wx) + v01 * wx
    bot = v10 * (1.0 - wx) + v11 * wx
    out = top * (1.0 - wy) + bot * wy
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def pct_stretch_u8(img, plo=2, phi=98):
    lo, hi = np.percentile(img, [plo, phi])
    if hi - lo < 1.0:
        return img.copy()
    x = (img.astype(np.float32) - lo) / (hi - lo) * 255.0
    return np.clip(np.round(x), 0, 255).astype(np.uint8)


def gamma_u8(img, g=1.0):
    lut = np.clip(np.round(((np.arange(256, dtype=np.float32) / 255.0) ** g) * 255.0), 0, 255).astype(np.uint8)
    return lut[img]


def sigmoid_contrast_u8(img, gain=6.0, mid=0.5):
    x = np.arange(256, dtype=np.float32) / 255.0
    s = 1.0 / (1.0 + np.exp(-gain * (x - mid)))
    s = (s - s[0]) / max(1e-6, s[-1] - s[0])
    lut = np.clip(np.round(s * 255.0), 0, 255).astype(np.uint8)
    return lut[img]


def match_stats_u8(img, target_mean=113.0, target_std=64.0):
    x = img.astype(np.float32)
    std = x.std()
    if std < 1e-3:
        return img.copy()
    y = (x - x.mean()) / std * target_std + target_mean
    return np.clip(np.round(y), 0, 255).astype(np.uint8)


def highlight_suppress_u8(img, p_cap=88, p_lo=2):
    lo, hi = np.percentile(img, [p_lo, p_cap])
    if hi - lo < 1.0:
        return img.copy()
    x = np.clip(img.astype(np.float32), lo, hi)
    y = (x - lo) / (hi - lo) * 255.0
    return np.clip(np.round(y), 0, 255).astype(np.uint8)


def local_norm_u8(img, radius=12, alpha=0.7, target_mean=113.0, target_std=60.0):
    """Retinex-like local illumination removal: subtract low-pass illumination field."""
    im = Image.fromarray(img, mode="L")
    bg = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=radius)), dtype=np.float32)
    x = img.astype(np.float32)
    hp = x - alpha * bg
    hp = (hp - hp.mean()) / max(1e-3, hp.std()) * target_std + target_mean
    return np.clip(np.round(hp), 0, 255).astype(np.uint8)


def retinex_div_u8(img, radius=15, target_mean=113.0, target_std=60.0):
    """Single-scale Retinex: log(I+eps) - log(blur(I)+eps)."""
    im = Image.fromarray(img, mode="L")
    bg = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=radius)), dtype=np.float32)
    x = img.astype(np.float32)
    r = np.log1p(x) - np.log1p(bg)
    r = (r - r.mean()) / max(1e-4, r.std()) * target_std + target_mean
    return np.clip(np.round(r), 0, 255).astype(np.uint8)


def linear_dehaze_u8(img, haze_frac=0.95, p_hi=99):
    """Simple veil subtraction: black = haze_frac * p1, then scale to 255."""
    lo, hi = np.percentile(img, [1, p_hi])
    lo = lo * haze_frac
    if hi - lo < 1.0:
        return img.copy()
    y = (img.astype(np.float32) - lo) / (hi - lo) * 255.0
    return np.clip(np.round(y), 0, 255).astype(np.uint8)


def sobel_blend_u8(img, alpha=0.4):
    x = img.astype(np.float32)
    p = np.pad(x, 1, mode="edge")
    gx = (p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])
    gy = (p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])
    mag = np.sqrt(gx * gx + gy * gy)
    mag = mag / max(1.0, mag.max()) * 255.0
    out = (1.0 - alpha) * x + alpha * mag
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def dark_invert_blend(img):
    return (255 - img).astype(np.uint8)


def apply_tone(img, tone):
    if tone is None or tone == "none":
        return img
    name = tone[0]
    args = tone[1:]
    if name == "hist_eq":
        return hist_eq_u8(img)
    if name == "clahe":
        return clahe_u8(img, grid=args[0], clip_limit=args[1])
    if name == "pct":
        return pct_stretch_u8(img, args[0], args[1])
    if name == "gamma":
        return gamma_u8(img, args[0])
    if name == "sig":
        return sigmoid_contrast_u8(img, args[0], args[1])
    if name == "match":
        return match_stats_u8(img, args[0], args[1])
    if name == "hcap":
        return highlight_suppress_u8(img, args[0], args[1])
    if name == "lnorm":
        return local_norm_u8(img, radius=args[0], alpha=args[1])
    if name == "ssr":
        return retinex_div_u8(img, radius=args[0])
    if name == "dehaze":
        return linear_dehaze_u8(img, haze_frac=args[0], p_hi=args[1])
    if name == "sobel":
        return sobel_blend_u8(img, alpha=args[0])
    if name == "invert":
        return dark_invert_blend(img)
    raise ValueError(f"unknown tone {tone}")


# --------------------------------------------------------------------------- crop / framing
def apply_crop(gray, crop="full"):
    h, w = gray.shape
    if crop == "full":
        return gray
    if crop == "center":
        s = min(h, w)
        return gray[(h - s) // 2:(h - s) // 2 + s, (w - s) // 2:(w - s) // 2 + s]
    if crop == "letterbox_mean":
        s = max(h, w)
        bg = int(round(gray.mean()))
        out = np.full((s, s), bg, dtype=np.uint8)
        y0, x0 = (s - h) // 2, (s - w) // 2
        out[y0:y0 + h, x0:x0 + w] = gray
        return out
    if crop == "letterbox_zero":
        s = max(h, w)
        out = np.zeros((s, s), dtype=np.uint8)
        y0, x0 = (s - h) // 2, (s - w) // 2
        out[y0:y0 + h, x0:x0 + w] = gray
        return out
    if crop.startswith("topcut_sq_"):
        f = float(crop.split("_")[2])
        y0 = int(round(h * f))
        sub = gray[y0:, :]
        sh, sw = sub.shape
        s = min(sh, sw)
        return sub[:, (sw - s) // 2:(sw - s) // 2 + s]
    if crop.startswith("topcut_"):
        # e.g. topcut_0.25 removes top 25% (glare ceiling)
        f = float(crop.split("_")[1])
        y0 = int(round(h * f))
        return gray[y0:, :]
    if crop.startswith("band_"):
        # band_y0_y1_x0_x1 fractional
        _, y0, y1, x0, x1 = crop.split("_")
        return gray[int(h * float(y0)):int(h * float(y1)), int(w * float(x0)):int(w * float(x1))]
    if crop.startswith("zoomout_"):
        # e.g. zoomout_0.5_edge or zoomout_0.5_mean
        parts = crop.split("_")
        scale = float(parts[1])
        pad_mode = parts[2]
        im = Image.fromarray(gray, mode="L")
        nw = max(8, int(round(w * scale)))
        nh = max(8, int(round(h * scale)))
        small = np.asarray(im.resize((nw, nh), Image.BILINEAR), dtype=np.uint8)
        s = max(h, w)
        if pad_mode == "mean":
            out = np.full((s, s), int(round(gray.mean())), dtype=np.uint8)
        elif pad_mode == "med":
            out = np.full((s, s), int(round(np.median(gray))), dtype=np.uint8)
        elif pad_mode == "zero":
            out = np.zeros((s, s), dtype=np.uint8)
        elif pad_mode == "edge":
            y0, x0 = (s - nh) // 2, (s - nw) // 2
            return np.pad(small, ((y0, s - nh - y0), (x0, s - nw - x0)), mode="edge")
        elif pad_mode == "reflect":
            y0, x0 = (s - nh) // 2, (s - nw) // 2
            return np.pad(small, ((y0, s - nh - y0), (x0, s - nw - x0)), mode="reflect")
        elif pad_mode == "top_pad":
            # place scaled frame near bottom or center-bottom with mean/bg above
            out = np.full((s, s), int(round(np.median(gray))), dtype=np.uint8)
            y0 = s - nh - int(0.05 * s)
            x0 = (s - nw) // 2
            out[y0:y0 + nh, x0:x0 + nw] = small
            return out
        else:
            out = np.full((s, s), 128, dtype=np.uint8)
        y0, x0 = (s - nh) // 2, (s - nw) // 2
        out[y0:y0 + nh, x0:x0 + nw] = small
        return out
    raise ValueError(f"unknown crop {crop}")


# --------------------------------------------------------------------------- spatial filter
def apply_filter(img, flt):
    if flt is None or flt == "none":
        return img
    im = Image.fromarray(img, mode="L")
    if flt[0] == "blur":
        im = im.filter(ImageFilter.GaussianBlur(radius=flt[1]))
    elif flt[0] == "unsharp":
        im = im.filter(ImageFilter.UnsharpMask(radius=flt[1], percent=flt[2], threshold=flt[3]))
    elif flt[0] == "median":
        im = im.filter(ImageFilter.MedianFilter(size=flt[1]))
    else:
        raise ValueError(f"unknown filter {flt}")
    return np.asarray(im, dtype=np.uint8)


# --------------------------------------------------------------------------- quantization (uint8 -> 4-bit 0..15)
BAYER4 = np.array([
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
], dtype=np.float32) / 16.0 - 0.5


def quant4(img, qmode="floor"):
    if qmode == "floor":
        return (img >> 4).astype(np.int64)
    if qmode == "round16":
        return np.clip((img.astype(np.int32) + 8) >> 4, 0, 15).astype(np.int64)
    if qmode == "round17":
        return np.clip(np.round(img.astype(np.float32) / 17.0), 0, 15).astype(np.int64)
    if qmode == "bayer":
        h, w = img.shape
        d = np.tile(BAYER4, (h // 4 + 1, w // 4 + 1))[:h, :w] * 16.0
        return np.clip(np.round((img.astype(np.float32) + d) / 17.0), 0, 15).astype(np.int64)
    if qmode == "sqrt":
        x = np.sqrt(img.astype(np.float32) / 255.0) * 15.0
        return np.clip(np.round(x), 0, 15).astype(np.int64)
    if qmode == "sq":
        x = ((img.astype(np.float32) / 255.0) ** 2) * 15.0
        return np.clip(np.round(x), 0, 15).astype(np.int64)
    raise ValueError(f"unknown quant {qmode}")


RESIZE_MAP = {
    "bilinear": Image.BILINEAR,
    "bicubic": Image.BICUBIC,
    "lanczos": Image.LANCZOS,
    "box": Image.BOX,
    "nearest": Image.NEAREST,
}


def run_pipeline(rgb_batch, cfg, is_gray=False):
    gray_mode = cfg.get("gray", "bt601")
    crop = cfg.get("crop", "full")
    pre_tone = cfg.get("pre_tone", None)
    pre_flt = cfg.get("pre_flt", None)
    resize = cfg.get("resize", "bilinear")
    post_tone = cfg.get("post_tone", None)
    post_flt = cfg.get("post_flt", None)
    qmode = cfg.get("quant", "floor")
    rmode = RESIZE_MAP[resize]

    outs = []
    for f in rgb_batch:
        g = f if is_gray else to_gray(f, gray_mode)
        g = apply_crop(g, crop)
        if pre_flt:
            g = apply_filter(g, pre_flt)
        if pre_tone:
            if isinstance(pre_tone, list):
                for t in pre_tone:
                    g = apply_tone(g, t)
            else:
                g = apply_tone(g, pre_tone)
        if g.shape != (IMG, IMG):
            g = np.asarray(Image.fromarray(g, mode="L").resize((IMG, IMG), rmode), dtype=np.uint8)
        if post_flt:
            g = apply_filter(g, post_flt)
        if post_tone:
            if isinstance(post_tone, list):
                for t in post_tone:
                    g = apply_tone(g, t)
            else:
                g = apply_tone(g, post_tone)
        outs.append(quant4(g, qmode))
    return np.stack(outs)


def eval_cfg(label, cfg, pos_rgb, neg_rgb, model, subsample=1):
    xp = run_pipeline(pos_rgb[::subsample], cfg)
    xn = run_pipeline(neg_rgb[::subsample], cfg)
    dp = forward(xp, model)
    dn = forward(xn, model)
    m_t = metrics(dp, dn, model["T"])
    m_0 = metrics(dp, dn, model["T0"])
    # Best achievable balanced acc if threshold adjusted (diagnostic only)
    scores = np.concatenate([dp, dn])
    best_bal = 0.0
    best_thr = 0
    for thr in np.unique(scores):
        tp = (dp > thr).mean()
        tn = (dn <= thr).mean()
        if 0.5 * (tp + tn) > best_bal:
            best_bal = 0.5 * (tp + tn)
            best_thr = int(thr)
    return dict(
        label=label, cfg=cfg,
        acc_T=m_t["acc"], tpr_T=m_t["tpr"], tnr_T=m_t["tnr"],
        acc_T0=m_0["acc"], tpr_T0=m_0["tpr"], tnr_T0=m_0["tnr"],
        auc=m_t["auc"], cohen_d=m_t["cohen_d"], margin=m_t["margin_min"],
        pos_mean=m_t["pos_mean"], pos_min=m_t["pos_min"], pos_max=m_t["pos_max"],
        neg_mean=m_t["neg_mean"], neg_min=m_t["neg_min"], neg_max=m_t["neg_max"],
        best_bal=best_bal, best_thr=best_thr,
    )


def fmt_row(r):
    return (
        f"{r['label']:34s} | acc@T={r['acc_T']:.3f} (TP={r['tpr_T']:.2f} TN={r['tnr_T']:.2f}) "
        f"| acc@T0={r['acc_T0']:.3f} | AUC={r['auc']:.3f} | d={r['cohen_d']:+5.2f} "
        f"| D+={r['pos_mean']:+7.0f} D-={r['neg_mean']:+7.0f}"
    )


def cfg_to_jsonable(cfg):
    def conv(v):
        if isinstance(v, tuple):
            return [conv(x) for x in v]
        if isinstance(v, list):
            return [conv(x) for x in v]
        return v
    return {k: conv(v) for k, v in cfg.items()}


def main():
    t_start = time.time()
    model = load_weights()
    pos_rgb = np.load(os.path.join(HERE, "person_rgb5.npy"))
    neg_rgb = np.load(os.path.join(HERE, "no_person_rgb5.npy"))
    print(f"Loaded person={pos_rgb.shape}, no_person={neg_rgb.shape}, T={model['T']}, T0={model['T0']}")

    # Stage 1: broad single-factor ablation on 25 frames/class (fast!)
    s1 = []
    def add(name, **kw):
        s1.append((name, kw))

    # Baselines
    add("base_full", crop="full")
    add("base_center", crop="center")

    # Grayscale modes
    for g in ["bt709", "mean", "r", "g", "b", "min_rgb", "max_rgb", "chroma_rg", "antiglare_min"]:
        add(f"gray_{g}", crop="full", gray=g)

    # Crops / framing / scale
    for c in [
        "letterbox_mean", "letterbox_zero",
        "topcut_0.15", "topcut_0.25", "topcut_0.35", "topcut_0.45",
        "topcut_sq_0.20", "topcut_sq_0.30",
        "band_0.2_0.95_0.15_0.85", "band_0.25_1.0_0.0_1.0",
        "zoomout_0.7_mean", "zoomout_0.5_mean", "zoomout_0.35_mean",
        "zoomout_0.5_med", "zoomout_0.5_edge", "zoomout_0.5_reflect",
        "zoomout_0.5_zero", "zoomout_0.35_edge", "zoomout_0.35_reflect",
        "zoomout_0.25_edge", "zoomout_0.25_med",
    ]:
        add(f"crop_{c}", crop=c)

    # Tone / contrast / dehaze (pre-resize)
    for name, tone in [
        ("pre_hist_eq", ("hist_eq",)),
        ("pre_clahe_4x4_2", ("clahe", (4, 4), 2.0)),
        ("pre_clahe_4x4_4", ("clahe", (4, 4), 4.0)),
        ("pre_clahe_8x8_2", ("clahe", (8, 8), 2.0)),
        ("pre_clahe_8x8_4", ("clahe", (8, 8), 4.0)),
        ("pre_clahe_2x2_3", ("clahe", (2, 2), 3.0)),
        ("pre_pct_1_99", ("pct", 1, 99)),
        ("pre_pct_2_98", ("pct", 2, 98)),
        ("pre_pct_5_95", ("pct", 5, 95)),
        ("pre_pct_10_90", ("pct", 10, 90)),
        ("pre_pct_2_90", ("pct", 2, 90)),
        ("pre_pct_5_85", ("pct", 5, 85)),
        ("pre_pct_1_80", ("pct", 1, 80)),
        ("pre_dehaze_0.95_99", ("dehaze", 0.95, 99)),
        ("pre_dehaze_1.0_95", ("dehaze", 1.0, 95)),
        ("pre_hcap_85_2", ("hcap", 85, 2)),
        ("pre_hcap_90_5", ("hcap", 90, 5)),
        ("pre_gamma_0.5", ("gamma", 0.5)),
        ("pre_gamma_0.7", ("gamma", 0.7)),
        ("pre_gamma_1.4", ("gamma", 1.4)),
        ("pre_gamma_1.8", ("gamma", 1.8)),
        ("pre_gamma_2.4", ("gamma", 2.4)),
        ("pre_sig_6_0.5", ("sig", 6.0, 0.5)),
        ("pre_sig_8_0.55", ("sig", 8.0, 0.55)),
        ("pre_sig_10_0.5", ("sig", 10.0, 0.5)),
        ("pre_match_val", ("match", 113.0, 64.0)),
        ("pre_match_lo", ("match", 95.0, 70.0)),
        ("pre_lnorm_20_0.7", ("lnorm", 20, 0.7)),
        ("pre_lnorm_40_0.85", ("lnorm", 40, 0.85)),
        ("pre_lnorm_60_0.9", ("lnorm", 60, 0.9)),
        ("pre_ssr_25", ("ssr", 25)),
        ("pre_ssr_50", ("ssr", 50)),
        ("pre_sobel_0.35", ("sobel", 0.35)),
        ("pre_invert", ("invert",)),
    ]:
        add(name, crop="full", pre_tone=tone)

    # Post-resize tone (on 64x64)
    for name, tone in [
        ("post_hist_eq", ("hist_eq",)),
        ("post_clahe_4x4_2", ("clahe", (4, 4), 2.0)),
        ("post_clahe_4x4_4", ("clahe", (4, 4), 4.0)),
        ("post_clahe_8x8_3", ("clahe", (8, 8), 3.0)),
        ("post_pct_2_98", ("pct", 2, 98)),
        ("post_pct_5_90", ("pct", 5, 90)),
        ("post_match_val", ("match", 113.0, 64.0)),
        ("post_lnorm_6_0.8", ("lnorm", 6, 0.8)),
        ("post_lnorm_10_0.85", ("lnorm", 10, 0.85)),
        ("post_ssr_8", ("ssr", 8)),
    ]:
        add(name, crop="full", post_tone=tone)

    # Filters
    for name, kw in [
        ("preflt_blur1", dict(pre_flt=("blur", 1.0))),
        ("preflt_blur2", dict(pre_flt=("blur", 2.0))),
        ("preflt_blur4", dict(pre_flt=("blur", 4.0))),
        ("preflt_unsharp", dict(pre_flt=("unsharp", 2, 150, 3))),
        ("preflt_med3", dict(pre_flt=("median", 3))),
        ("postflt_unsharp", dict(post_flt=("unsharp", 1, 150, 2))),
        ("postflt_blur0.6", dict(post_flt=("blur", 0.6))),
    ]:
        add(name, crop="full", **kw)

    # Resize kernels
    for rz in ["bicubic", "lanczos", "box", "nearest"]:
        add(f"resize_{rz}", crop="full", resize=rz)

    # Quantization modes
    for q in ["round16", "round17", "bayer", "sqrt", "sq"]:
        add(f"quant_{q}", crop="full", quant=q)

    print(f"\n=== STAGE 1: {len(s1)} single-factor ablations (10 frames/class) ===", flush=True)
    r1 = []
    for idx, (name, cfg) in enumerate(s1, 1):
        r = eval_cfg(name, cfg, pos_rgb, neg_rgb, model, subsample=5)
        r1.append(r)
        if idx % 20 == 0 or idx == len(s1):
            print(f"  stage1 progress {idx}/{len(s1)} ({time.time() - t_start:.1f}s)", flush=True)

    r1_by_acc = sorted(r1, key=lambda x: (x["acc_T"], x["auc"], x["cohen_d"]), reverse=True)
    print("\n--- Top 20 by (acc@T, AUC, cohen_d) ---")
    for r in r1_by_acc[:20]:
        print(fmt_row(r))
    print("\n--- Baselines ---")
    for r in r1[:2]:
        print(fmt_row(r))
    print("\n--- Top 10 by AUC ---")
    for r in sorted(r1, key=lambda x: (x["auc"], x["cohen_d"]), reverse=True)[:10]:
        print(fmt_row(r))

    # Stage 2: targeted combinations (combining best framing + glare/tone + filter + quant)
    print(f"\n=== STAGE 2: Combinations (25 frames/class) ===")
    s2 = []
    def add2(name, **kw):
        s2.append((name, kw))

    crops = [
        "full", "topcut_0.25", "topcut_0.35",
        "zoomout_0.5_edge", "zoomout_0.5_mean", "zoomout_0.5_med",
        "zoomout_0.35_edge", "zoomout_0.35_med",
        "zoomout_0.25_edge",
    ]
    tones = [
        ("none", None),
        ("pct_2_98", ("pct", 2, 98)),
        ("hcap_85_2", ("hcap", 85, 2)),
        ("hist_eq", ("hist_eq",)),
        ("clahe_4x4_3", ("clahe", (4, 4), 3.0)),
        ("lnorm_30_0.85", ("lnorm", 30, 0.85)),
        ("ssr_30", ("ssr", 30)),
        ("match", ("match", 113.0, 64.0)),
        ("gamma_1.8", ("gamma", 1.8)),
        ("pct+clahe", [("pct", 2, 98), ("clahe", (4, 4), 2.5)]),
        ("ssr+match", [("ssr", 30), ("match", 113.0, 64.0)]),
    ]
    # Test top crops x key tones
    for c in crops:
        for tname, tone in tones:
            add2(f"{c}+{tname}", crop=c, pre_tone=tone)

    # Also test post-resize combinations for zoomout + topcut
    for c in ["topcut_0.30", "zoomout_0.35_edge", "zoomout_0.5_edge", "full"]:
        for tname, tone in [
            ("post_clahe4_3", ("clahe", (4, 4), 3.0)),
            ("post_hist_eq", ("hist_eq",)),
            ("post_pct2_98", ("pct", 2, 98)),
            ("post_lnorm8_0.85", ("lnorm", 8, 0.85)),
            ("post_ssr10", ("ssr", 10)),
            ("post_pct+gam1.6", [("pct", 2, 98), ("gamma", 1.6)]),
            ("post_pct+sig8", [("pct", 2, 98), ("sig", 8.0, 0.5)]),
        ]:
            add2(f"{c}+{tname}", crop=c, post_tone=tone)

    # Test top-ranked s1 ideas with antiglare_min and unsharp
    for name, kw in [
        ("full+antiglare+pct2_98", dict(crop="full", gray="antiglare_min", pre_tone=("pct", 2, 98))),
        ("full+antiglare+clahe4_3", dict(crop="full", gray="antiglare_min", pre_tone=("clahe", (4, 4), 3.0))),
        ("full+r+pct2_98", dict(crop="full", gray="r", pre_tone=("pct", 2, 98))),
        ("full+b+pct2_98", dict(crop="full", gray="b", pre_tone=("pct", 2, 98))),
        ("full+min_rgb+pct2_98", dict(crop="full", gray="min_rgb", pre_tone=("pct", 2, 98))),
        ("full+min_rgb+clahe4_3", dict(crop="full", gray="min_rgb", pre_tone=("clahe", (4, 4), 3.0))),
        ("full+min_rgb+hist_eq", dict(crop="full", gray="min_rgb", pre_tone=("hist_eq",))),
        ("full+pct+unsharp", dict(crop="full", pre_tone=("pct", 2, 98), post_flt=("unsharp", 1, 150, 2))),
        ("full+clahe+unsharp", dict(crop="full", pre_tone=("clahe", (4, 4), 3.0), post_flt=("unsharp", 1, 150, 2))),
        ("full+clahe+bayer", dict(crop="full", pre_tone=("clahe", (4, 4), 3.0), quant="bayer")),
        ("full+pct+bayer", dict(crop="full", pre_tone=("pct", 2, 98), quant="bayer")),
        ("topcut30+antiglare+clahe", dict(crop="topcut_0.30", gray="antiglare_min", pre_tone=("clahe", (4, 4), 3.0))),
        ("topcut30+min_rgb+pct", dict(crop="topcut_0.30", gray="min_rgb", pre_tone=("pct", 2, 98))),
        ("zoom0.35_edge+pct+unsharp", dict(crop="zoomout_0.35_edge", pre_tone=("pct", 2, 98), post_flt=("unsharp", 1, 150, 2))),
    ]:
        add2(name, **kw)

    r2 = []
    print(f"  stage2 count: {len(s2)} (10 frames/class)", flush=True)
    for idx, (name, cfg) in enumerate(s2, 1):
        r2.append(eval_cfg(name, cfg, pos_rgb, neg_rgb, model, subsample=5))
        if idx % 25 == 0 or idx == len(s2):
            print(f"  stage2 progress {idx}/{len(s2)} ({time.time() - t_start:.1f}s)", flush=True)

    # Print best by acc@T (webcam), and also best hardware-friendly / no-zoomout!
    r2_sorted = sorted(r2, key=lambda x: (x["acc_T"], x["auc"], x["cohen_d"]), reverse=True)
    print(f"\n--- Top 20 Stage 2 (all) ---")
    for r in r2_sorted[:20]:
        print(fmt_row(r))

    print(f"\n--- Top 10 Stage 2 (NO zoomout, natural framing) ---")
    no_zoom = [r for r in r2_sorted if "zoomout" not in r["label"]]
    for r in no_zoom[:10]:
        print(fmt_row(r))

    print(f"\n--- Top 10 Stage 2 (full/topcut only, by AUC) ---")
    ft = sorted(
        [r for r in r2 if r["label"].startswith(("full+", "topcut_"))],
        key=lambda x: (x["auc"], x["cohen_d"]),
        reverse=True,
    )
    for r in ft[:10]:
        print(fmt_row(r))

    # Stage 3: Full 50-frame evaluation of baseline + top candidates + val-set check!
    print(f"\n=== STAGE 3: Full 50-frame/class re-eval + Val check ===")
    # Select diverse top candidates
    picks = [("base_full", dict(crop="full")), ("base_center", dict(crop="center"))]
    seen = {"base_full", "base_center"}
    for pool in [r2_sorted[:5], no_zoom[:5], ft[:3], r1_by_acc[:3]]:
        for r in pool:
            if r["label"] not in seen:
                picks.append((r["label"], r["cfg"]))
                seen.add(r["label"])

    full_results = []
    for name, cfg in picks:
        full_results.append(eval_cfg(name, cfg, pos_rgb, neg_rgb, model, subsample=1))

    # Load stratified val subset (200 pos + 200 neg = 400 images)
    val_npz = np.load(os.path.join(REPO, "runs", "iter_p2w4a6_in4", "_cache", "cache_val_64.npz"))
    xv, yv = val_npz["x"], val_npz["y"]
    rng = np.random.RandomState(0)
    iv0 = rng.choice(np.where(yv == 0)[0], 200, replace=False)
    iv1 = rng.choice(np.where(yv == 1)[0], 200, replace=False)
    xv_p, xv_n = xv[iv1], xv[iv0]

    print(f"\nEvaluating {len(picks)} finalists on 400 stratified val images...")
    for r in full_results:
        cfg = r["cfg"]
        # Apply ONLY tone/filter/quant (since val cache is already 64x64 grayscale)
        val_cfg = {k: v for k, v in cfg.items() if k in ("pre_tone", "pre_flt", "post_tone", "post_flt", "quant")}
        if "pre_tone" in val_cfg and "post_tone" in val_cfg:
            pass
        val_xp = run_pipeline(xv_p, val_cfg, is_gray=True)
        val_xn = run_pipeline(xv_n, val_cfg, is_gray=True)
        dvp = forward(val_xp, model)
        dvn = forward(val_xn, model)
        mv = metrics(dvp, dvn, model["T"])
        r["val_acc_T"] = mv["acc"]
        r["val_tpr_T"] = mv["tpr"]
        r["val_tnr_T"] = mv["tnr"]
        r["val_auc"] = mv["auc"]
        r["val_d"] = mv["cohen_d"]
        print(
            f"{r['label']:34s} | CAM acc={r['acc_T']:.3f} (TP={r['tpr_T']:.2f} TN={r['tnr_T']:.2f}) AUC={r['auc']:.3f} "
            f"| VAL acc={mv['acc']:.3f} (TP={mv['tpr']:.2f} TN={mv['tnr']:.2f}) AUC={mv['auc']:.3f}"
        )

    # Save JSON
    out_json = os.path.join(HERE, "opt_results.json")
    payload = dict(
        T=model["T"],
        T0=model["T0"],
        stage1=[dict(r, cfg=cfg_to_jsonable(r["cfg"])) for r in r1_by_acc],
        stage2_top50=[dict(r, cfg=cfg_to_jsonable(r["cfg"])) for r in r2_sorted[:50]],
        finalists=[dict(r, cfg=cfg_to_jsonable(r["cfg"])) for r in full_results],
    )
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"\nSaved {out_json} in {time.time() - t_start:.1f}s")

    # Save visual comparison of what the 4-bit 64x64 model actually sees for top 6 finalists
    top_vis = [full_results[0], full_results[1]]
    others = sorted(full_results[2:], key=lambda x: (x["acc_T"], x["auc"], x["val_auc"]), reverse=True)
    top_vis.extend(others[:6])
    rows = []
    for r in top_vis:
        xp = run_pipeline(pos_rgb[25:26], r["cfg"])[0] * 17
        xn = run_pipeline(neg_rgb[25:26], r["cfg"])[0] * 17
        sep = np.full((64, 4), 128, dtype=np.uint8)
        rows.append(np.concatenate([xp.astype(np.uint8), sep, xn.astype(np.uint8)], axis=1))
    # Stack into 2 columns of 4 rows with labels
    from PIL import ImageDraw
    cw = 64 * 2 + 4
    ch = 64 + 18
    canvas = Image.new("RGB", (cw * 2 + 8, ch * 4), (30, 30, 30))
    dr = ImageDraw.Draw(canvas)
    for idx, (r, strip) in enumerate(zip(top_vis, rows)):
        col = idx % 2
        row = idx // 2
        ox = col * (cw + 8)
        oy = row * ch
        canvas.paste(Image.fromarray(strip, mode="L").convert("RGB"), (ox, oy + 18))
        dr.text((ox + 2, oy + 2), f"{r['label'][:16]} {r['acc_T']:.2f}/{r['auc']:.2f}", fill=(240, 240, 120))
    vis_path = os.path.join(HERE, "compare_4bit.png")
    canvas.resize((canvas.width * 2, canvas.height * 2), Image.NEAREST).save(vis_path)
    print(f"Saved {vis_path}")


if __name__ == "__main__":
    main()
