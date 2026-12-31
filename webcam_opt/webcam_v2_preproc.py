#!/usr/bin/env python3
"""Webcam & video runner for PersonCnn v2 with optimized preprocessing.

Keeps the v2 model weights AND hardware threshold T=12912 completely unchanged
(bit-exact integer forward pass via v2_infer.py, no PyTorch required).

Presets (from webcam_opt/opt_results.json):
    best        topcut_0.35 + local_norm(r=30, alpha=0.85)   [CAM 100%, VAL 78.7%]
    pct_clahe   topcut_0.35 + pct(2,98) + clahe(4x4, 2.5)    [CAM  98%, VAL 79.0%]
    clahe_fast  topcut_0.30 -> 64x64 -> clahe(4x4, 3.0)      [CAM  95%, VAL 80.0%]
    baseline    full -> 64x64 -> >>4                         [CAM  50%, VAL 78.0%]

Usage:
    python3 webcam_opt/webcam_v2_preproc.py                        # live GUI (best)
    python3 webcam_opt/webcam_v2_preproc.py --preset clahe_fast    # live GUI (fast)
    python3 webcam_opt/webcam_v2_preproc.py --verify-videos        # test ALL frames of person.mkv & no_person.mkv
"""
import argparse
import os
import subprocess
import sys
import threading
import time
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from v2_infer import load_weights, forward, metrics  # noqa: E402
from optimize_preproc import clahe_u8, local_norm_u8, pct_stretch_u8  # noqa: E402

IMG = 64


def preprocess_frame(gray_u8, preset="best"):
    """gray_u8: (H, W) uint8 -> (64, 64) int64 in 0..15."""
    h, w = gray_u8.shape
    if preset == "baseline":
        g = gray_u8
        im = Image.fromarray(g, mode="L").resize((IMG, IMG), Image.BILINEAR)
        return (np.asarray(im, dtype=np.uint8) >> 4).astype(np.int64)

    if preset == "best":
        # 1) Cut top 35% ceiling glare
        g = gray_u8[int(round(h * 0.35)):, :]
        # 2) Illumination normalization (local low-pass subtraction + val-stat match)
        g = local_norm_u8(g, radius=30, alpha=0.85, target_mean=113.0, target_std=60.0)
        # 3) Resize to 64x64 & 4-bit shift
        im = Image.fromarray(g, mode="L").resize((IMG, IMG), Image.BILINEAR)
        return (np.asarray(im, dtype=np.uint8) >> 4).astype(np.int64)

    if preset == "pct_clahe":
        g = gray_u8[int(round(h * 0.35)):, :]
        g = pct_stretch_u8(g, 2, 98)
        g = clahe_u8(g, grid=(4, 4), clip_limit=2.5)
        im = Image.fromarray(g, mode="L").resize((IMG, IMG), Image.BILINEAR)
        return (np.asarray(im, dtype=np.uint8) >> 4).astype(np.int64)

    if preset == "clahe_fast":
        g = gray_u8[int(round(h * 0.30)):, :]
        im = Image.fromarray(g, mode="L").resize((IMG, IMG), Image.BILINEAR)
        g64 = np.asarray(im, dtype=np.uint8)
        g64 = clahe_u8(g64, grid=(4, 4), clip_limit=3.0)
        return (g64 >> 4).astype(np.int64)

    raise ValueError(f"unknown preset {preset}")


def load_video_gray(path, width=640, height=480):
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-",
    ]
    raw = subprocess.check_output(cmd)
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, height, width)


def verify_videos(model, presets):
    pos_path = os.path.join(HERE, "person.mkv")
    neg_path = os.path.join(HERE, "no_person.mkv")
    pos_g = load_video_gray(pos_path)
    neg_g = load_video_gray(neg_path)
    print(f"Loaded FULL videos: person={len(pos_g)} frames, no_person={len(neg_g)} frames, T={model['T']}")
    for preset in presets:
        t0 = time.time()
        xp = np.stack([preprocess_frame(f, preset) for f in pos_g])
        xn = np.stack([preprocess_frame(f, preset) for f in neg_g])
        t_pre = (time.time() - t0) * 1000.0 / (len(pos_g) + len(neg_g))
        dp = forward(xp, model)
        dn = forward(xn, model)
        mt = metrics(dp, dn, model["T"])
        print(
            f"{preset:12s} | acc@T={mt['acc']:.4f} "
            f"(TP={mt['tp']}/{len(pos_g)}={mt['tpr']:.3f}, TN={mt['tn']}/{len(neg_g)}={mt['tnr']:.3f}) "
            f"| AUC={mt['auc']:.4f} | d={mt['cohen_d']:+5.2f} | margin={mt['margin_min']:+7d} "
            f"| D+=[{mt['pos_min']}..{mt['pos_max']}] D-=[{mt['neg_min']}..{mt['neg_max']}] "
            f"| preproc={t_pre:.2f}ms/f"
        )


class Camera:
    def __init__(self, device, width, height, fps):
        self.w, self.h = width, height
        self.frame_bytes = width * height
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "v4l2", "-input_format", "yuyv422",
            "-video_size", f"{width}x{height}", "-framerate", str(fps),
            "-i", device, "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=self.frame_bytes * 2)
        self.latest = None
        self.stop = False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stop:
            buf = self.proc.stdout.read(self.frame_bytes)
            if len(buf) < self.frame_bytes:
                break
            self.latest = buf

    def get(self):
        if self.latest is None:
            return None
        return np.frombuffer(self.latest, dtype=np.uint8).reshape(self.h, self.w)

    def close(self):
        self.stop = True
        try:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()


def run_gui(model, device, width, height, fps, preset):
    import tkinter as tk

    presets = ["best", "pct_clahe", "clahe_fast", "baseline"]
    thrs = [("T=12912", model["T"]), ("T0=11234", model["T0"])]
    state = dict(preset=preset, thr_idx=0, snap=0, last=None, frames=0, t_fps=time.time(), fps=0.0)
    cam = Camera(device, width, height, fps)
    root = tk.Tk()
    root.title("PersonCnn v2 — Optimized Preprocessing (Bit-Exact Integer)")
    lbl = tk.Label(root)
    lbl.pack()
    dw, dh = 480, 360

    def pil_to_photoimage(im):
        rgb = im.convert("RGB")
        header = f"P6 {rgb.width} {rgb.height} 255\n".encode("ascii")
        return tk.PhotoImage(data=header + rgb.tobytes())

    def on_key(ev):
        ch = (ev.char or "").lower()
        if ch == "q":
            root.quit()
        elif ch == "p":
            i = (presets.index(state["preset"]) + 1) % len(presets)
            state["preset"] = presets[i]
            print(f"preset -> {state['preset']}", flush=True)
        elif ch == "t":
            state["thr_idx"] = (state["thr_idx"] + 1) % len(thrs)
            print(f"threshold -> {thrs[state['thr_idx']]}", flush=True)
        elif ch == "s" and state["last"] is not None:
            state["snap"] += 1
            fn = os.path.join(HERE, f"live_snap_{state['snap']}_{state['preset']}.png")
            state["last"].save(fn)
            print(f"saved {fn}", flush=True)

    root.bind("<Key>", on_key)

    def tick():
        fr = cam.get()
        if fr is not None:
            state["frames"] += 1
            now = time.time()
            if now - state["t_fps"] >= 1.0:
                state["fps"] = state["frames"] / (now - state["t_fps"])
                state["frames"], state["t_fps"] = 0, now

            t0 = time.perf_counter()
            xq = preprocess_frame(fr, state["preset"])
            d = int(forward(xq[None, :, :], model)[0])
            ms = (time.perf_counter() - t0) * 1000.0
            tname, tval = thrs[state["thr_idx"]]
            is_person = d > tval

            vis = Image.fromarray(fr, mode="L").convert("RGB").resize((dw, dh), Image.BILINEAR)
            dr = ImageDraw.Draw(vis)
            bar_col = (200, 40, 40) if is_person else (25, 130, 45)
            dr.rectangle([0, 0, dw, 28], fill=bar_col)
            dr.rectangle([0, 28, dw, 50], fill=(15, 15, 15))
            dr.text((8, 7), f"{'PERSON' if is_person else 'NO PERSON'}    D = {d:+d}    {tname}", fill=(255, 255, 255))
            dr.text((8, 34), f"preset={state['preset']}   {ms:.1f}ms   {state['fps']:.1f}fps   [p]reset [t]hr [s]nap [q]uit",
                    fill=(230, 230, 230))
            # Draw crop guide line for topcut presets
            if state["preset"] in ("best", "pct_clahe"):
                gy = int(round(dh * 0.35))
                dr.line([(0, gy), (dw, gy)], fill=(255, 220, 0), width=1)
            elif state["preset"] == "clahe_fast":
                gy = int(round(dh * 0.30))
                dr.line([(0, gy), (dw, gy)], fill=(255, 220, 0), width=1)
            # Show exact 4-bit 64x64 model input preview
            prev = Image.fromarray((xq * 17).astype(np.uint8), mode="L").resize((128, 128), Image.NEAREST).convert("RGB")
            dr.rectangle([dw - 134, 54, dw - 2, 186], fill=(255, 220, 0))
            vis.paste(prev, (dw - 132, 56))
            dr.text((dw - 132, 189), "4-bit 64x64 input", fill=(255, 220, 0))
            state["last"] = vis
            img = pil_to_photoimage(vis)
            lbl.configure(image=img)
            lbl.image = img
        root.after(20, tick)

    try:
        tick()
        root.protocol("WM_DELETE_WINDOW", root.quit)
        root.mainloop()
    finally:
        cam.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", choices=["best", "pct_clahe", "clahe_fast", "baseline"], default="best")
    ap.add_argument("--device", default="/dev/video0")
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--verify-videos", action="store_true")
    args = ap.parse_args()

    model = load_weights()
    if args.verify_videos:
        verify_videos(model, ["baseline", "clahe_fast", "pct_clahe", "best"])
        return 0
    run_gui(model, args.device, args.width, args.height, args.fps, args.preset)
    return 0


if __name__ == "__main__":
    sys.exit(main())
