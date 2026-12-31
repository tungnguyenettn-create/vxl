#!/usr/bin/env python3
"""Webcam demo for PersonCnn v2 (8p-16p-24-32p-32, W4 pow2 / A6 / in4).

Runs the bit-exact integer forward pass from the exported v2 weight_mem/
directory (same arithmetic as golden_model_mem.py and the RTL), not the float
PyTorch checkpoint, so the result shown on screen matches what the hardware
would output.

Preprocessing matches qnn/data.py exactly:
    PIL convert("L") -> resize 64x64 BILINEAR -> uint8 >> 4

Camera capture uses ffmpeg (v4l2 rawvideo) because OpenCV is not installed.
GUI uses tkinter + PIL.ImageTk.

Usage:
    python webcam_v2_demo.py                       # GUI on /dev/video0
    python webcam_v2_demo.py --self-test 30        # headless: capture N frames
    python webcam_v2_demo.py --val-check 256       # check bit-exact loader on val
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from golden_model_mem import (  # noqa: E402
    conv3x3_hw,
    forward,
    maxpool2,
    read_hex_unsigned,
    requant_hw,
    wrap_signed,
)

DEFAULT_WEIGHTS = os.path.join(HERE, "v2", "person_cnn_rtl_export_new_run", "weight_mem")
VAL_DIR = os.path.join(HERE, "..", "dataset_full", "val")
IMG_SIZE = 64


def sign_extend(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def code_to_w_int(code):
    """4-bit pow2 code [s e2 e1 e0] -> signed integer weight, scale 2^-7."""
    s = (code >> 3) & 1
    e = code & 7
    if e == 0:
        return 0
    return (1 - 2 * s) * (1 << (7 - e))


def load_weights(wdir):
    """Load an exported golden_model_mem weight_mem/ directory into the model dict."""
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
        w = w.reshape(kept[i], cin, 3, 3)
        w_int.append(w)
        cin = kept[i]
        m_vals = read_hex_unsigned(os.path.join(wdir, f"bn_M_L{i}.mem"))
        b_vals = read_hex_unsigned(os.path.join(wdir, f"bn_B_L{i}.mem"))
        m = np.array([sign_extend(v, m_bits) for v in m_vals], dtype=np.int64)
        bq = np.array([sign_extend(v, bq_bits) for v in b_vals], dtype=np.int64)
        bn.append(dict(M=m, Bq=bq, SH=int(sh[i])))

    fc_codes = np.array(read_hex_unsigned(os.path.join(wdir, "fc_w.mem")), dtype=np.int64)
    fc_int = np.array([code_to_w_int(int(c)) for c in fc_codes], dtype=np.int64).reshape(2, kept[-1])

    return dict(
        arch=p["arch"], kept=kept, pools=pools, W_int=w_int, BN=bn,
        SH=sh, FC_int=fc_int, T=int(p["T"]), n_layers=n_layers,
    )


def preprocess_gray(gray_u8, crop_mode="full", gamma=1.0, gain=1.0):
    """gray_u8: HxW uint8 numpy. Returns (1,1,64,64) int64 pixels 0..15."""
    im = Image.fromarray(gray_u8, mode="L")
    w, h = im.size
    if crop_mode == "center":
        s = min(w, h)
        im = im.crop(((w - s) // 2, (h - s) // 2, (w - s) // 2 + s, (h - s) // 2 + s))
    if im.size != (IMG_SIZE, IMG_SIZE):
        im = im.resize((IMG_SIZE, IMG_SIZE), Image.BILINEAR)
    a = np.asarray(im, dtype=np.float32)
    if gamma != 1.0:
        a = ((a / 255.0) ** gamma) * 255.0
    if gain != 1.0:
        a = a * gain
    x = (np.clip(a, 0, 255).astype(np.uint8) >> 4).astype(np.int64)
    return x[None, None, :, :]


def infer(model, xq):
    t0 = time.perf_counter()
    r = forward(xq, model, keep_trace=False)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    d = int(r["D"][0])
    return dict(person=bool(d > model["T"]), D=d, T=model["T"], ms=dt_ms, gain=1.0, sat=False)


def infer_frame(model, gray_u8, crop_mode="full", gamma=1.0):
    """Preprocess + infer. If GAP sum would overflow the 16-bit hardware register
    (overexposed/out-of-range input), retry with reduced gain instead of crashing."""
    gain = 1.0
    while True:
        xq = preprocess_gray(gray_u8, crop_mode, gamma, gain)
        try:
            r = infer(model, xq)
            r["gain"] = gain
            return r
        except AssertionError:
            if gain <= 0.15:
                return dict(person=False, D=0, T=model["T"], ms=0.0, gain=gain, sat=True)
            gain *= 0.75


class Camera:
    """ffmpeg v4l2 reader producing latest gray frame (bytes)."""

    def __init__(self, device, width, height, fps):
        self.w, self.h, self.fps = width, height, fps
        self.frame_bytes = width * height
        self.cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "v4l2", "-video_size", f"{width}x{height}", "-framerate", str(fps),
            "-i", device, "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ]
        self.proc = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, bufsize=self.frame_bytes * 2)
        self.latest = None
        self.count = 0
        self.stop = False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        out = self.proc.stdout
        while not self.stop:
            buf = out.read(self.frame_bytes)
            if len(buf) < self.frame_bytes:
                break
            self.latest = buf
            self.count += 1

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


def val_check(model, n):
    """Run bit-exact loader on first n val images, compare with eval.json."""
    files, labels = [], []
    per_class = max(1, n // 2)
    for label, cname in enumerate(("no_person", "person")):
        d = os.path.join(VAL_DIR, cname)
        if not os.path.isdir(d):
            print(f"val check skipped: missing {d}")
            return
        fns = sorted(f for f in os.listdir(d) if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp")))
        for fn in fns[:per_class]:
            files.append(os.path.join(d, fn))
            labels.append(label)
    xs = []
    for f in files:
        im = Image.open(f).convert("L")
        if im.size != (IMG_SIZE, IMG_SIZE):
            im = im.resize((IMG_SIZE, IMG_SIZE), Image.BILINEAR)
        xs.append(np.asarray(im, dtype=np.uint8) >> 4)
    xq = np.stack(xs)[:, None, :, :].astype(np.int64)
    r = forward(xq, model, keep_trace=False)
    pred = r["pred"].astype(np.int64)
    y = np.array(labels[:len(files)], dtype=np.int64)
    acc = float((pred == y).mean())
    print(f"val-check: {len(files)} images  acc={acc:.4f}  "
          f"TP={int(((pred == 1) & (y == 1)).sum())} TP_total={int(y.sum())}  "
          f"T={model['T']}  D range=[{int(r['D'].min())}, {int(r['D'].max())}]")


def run_self_test(model, cam, n, crop_mode, gamma):
    got, results = 0, []
    deadline = time.time() + 15
    while got < n and time.time() < deadline:
        fr = cam.get()
        if fr is None:
            time.sleep(0.02)
            continue
        r = infer_frame(model, fr, crop_mode, gamma)
        results.append(r)
        got += 1
    if got == 0:
        print("self-test: NO FRAMES captured")
        return 1
    ds = [r["D"] for r in results]
    ms = [r["ms"] for r in results]
    print(f"self-test: frames={got}  person={sum(r['person'] for r in results)}/{got}  "
          f"D=[{min(ds)}, {max(ds)}]  T={model['T']}  "
          f"gain=[{min(r['gain'] for r in results):.2f}, {max(r['gain'] for r in results):.2f}]  "
          f"infer_ms avg={sum(ms)/len(ms):.2f} min={min(ms):.2f} max={max(ms):.2f}")
    return 0


def run_gui(model, cam, crop_mode, gamma):
    import tkinter as tk
    from PIL import ImageTk

    root = tk.Tk()
    root.title("PersonCnn v2 webcam (bit-exact integer)")
    label = tk.Label(root)
    label.pack()
    state = dict(crop=crop_mode, frames=0, t_fps=time.time(), fps=0.0, snap=0, last=None)
    disp_w, disp_h = 480, 360

    def on_key(ev):
        if ev.char == "q":
            root.quit()
        elif ev.char == "c":
            state["crop"] = "center" if state["crop"] == "full" else "full"
        elif ev.char == "s":
            state["snap"] += 1
            if state["last"] is not None:
                fn = os.path.join(HERE, f"webcam_snap_{state['snap']}.png")
                state["last"].save(fn)
                print(f"saved {fn}")

    root.bind("<Key>", on_key)

    def tick():
        fr = cam.get()
        if fr is not None:
            state["frames"] += 1
            now = time.time()
            if now - state["t_fps"] >= 1.0:
                state["fps"] = state["frames"] / (now - state["t_fps"])
                state["frames"], state["t_fps"] = 0, now
            xq = preprocess_gray(fr, state["crop"])
            r = infer(model, xq)
            vis = Image.fromarray(fr, mode="L").convert("RGB")
            vis = vis.resize((disp_w, disp_h), Image.BILINEAR)
            dr = ImageDraw.Draw(vis)
            txt = "PERSON" if r["person"] else "NO PERSON"
            col = (255, 60, 60) if r["person"] else (60, 255, 60)
            dr.rectangle([0, 0, disp_w, 26], fill=(0, 0, 0))
            dr.rectangle([0, 28, disp_w, 50], fill=(0, 0, 0))
            dr.text((6, 6), f"{txt}   D={r['D']}  T={r['T']}", fill=col)
            dr.text((6, 34), f"infer {r['ms']:.1f} ms  cap {state['fps']:.1f} fps  crop={state['crop']}  [q]uit [c]rop [s]nap",
                    fill=(230, 230, 230))
            prev = Image.fromarray(xq[0, 0].astype(np.uint8) * 17, mode="L").resize((96, 96), Image.NEAREST).convert("RGB")
            vis.paste(prev, (disp_w - 100, 54))
            state["last"] = vis
            img = ImageTk.PhotoImage(vis)
            label.configure(image=img)
            label.image = img
        root.after(16, tick)

    tick()
    root.protocol("WM_DELETE_WINDOW", root.quit)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", default=DEFAULT_WEIGHTS)
    ap.add_argument("--device", default="/dev/video0")
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--crop", choices=["full", "center"], default="center")
    ap.add_argument("--self-test", type=int, default=0)
    ap.add_argument("--val-check", type=int, default=0)
    args = ap.parse_args()

    model = load_weights(args.weights)
    print(f"loaded {args.weights}: arch={model['arch']} kept={model['kept']} "
          f"SH={model['SH']} T={model['T']}")

    if args.val_check:
        val_check(model, args.val_check)

    if args.self_test:
        cam = Camera(args.device, args.width, args.height, args.fps)
        try:
            rc = run_self_test(model, cam, args.self_test, args.crop)
        finally:
            cam.close()
        return rc

    cam = Camera(args.device, args.width, args.height, args.fps)
    try:
        run_gui(model, cam, args.crop)
    finally:
        cam.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
