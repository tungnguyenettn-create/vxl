#!/usr/bin/env python3
"""Webcam UI for the FT232H -> person_cnn_top pipeline.

Shows the live webcam, the 64x64 image actually sent to the FPGA, the model
result (PERSON / no person), D / threshold ratio and FPS.

Threshold is 2688 (strict D > 2688 -> person), same as the RTL people output.

Run:
    /home/void-dreamers/.venvs/ft232h/bin/python hardware_test/ft232h_person_cnn_ui.py
Keys: q / ESC quit, f toggle flip (mirror image sent to FPGA).
"""
import argparse
import math
import time
import numpy as np
import cv2

from ft232h_person_cnn import (
    Fpga, find_image_h, frame_commands, load_golden,
)

THRESHOLD = 2688
BAR_MAX = 2.0          # bar scale: 0 .. 2 x threshold
PANEL_W = 380
WIN = "PersonCNN - FT232H"

# Colours (BGR)
BG = (24, 24, 28)
FG = (235, 235, 235)
DIM = (150, 150, 155)
GREEN = (80, 220, 90)
RED = (70, 80, 230)
AMBER = (60, 190, 245)
BAR_BG = (55, 55, 62)


def hsv_gradient(t):
    """t in [0,1] -> BGR from green to red."""
    t = max(0.0, min(1.0, t))
    hue = int((1.0 - t) * 60)          # 60=green .. 0=red in OpenCV H
    hsv = np.uint8([[[hue, 210, 235]]])
    return tuple(int(c) for c in cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0, 0])


def text(img, s, org, scale, color, thick=1, bold=False):
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color,
                thick + (1 if bold else 0), cv2.LINE_AA)


def draw_panel(panel, frame_bgr, small64, res, ratio, fps, frame_err, n):
    h, w = panel.shape[:2]
    panel[:] = BG

    y = 34
    text(panel, "PersonCNN", (16, y), 0.85, FG, 2)
    text(panel, "EP4CE6 + FT232H", (250, y), 0.48, DIM)
    y += 22
    cv2.line(panel, (16, y), (w - 16, y), (70, 70, 78), 1)
    y += 42

    if res is not None:
        d, person = res
        is_person = bool(person)
        accent = RED if is_person else GREEN
        text(panel, "RESULT", (16, y - 22), 0.42, DIM)
        text(panel, "PERSON" if is_person else "NO PERSON", (16, y + 16),
             1.05, accent, 2)
        y += 54
        text(panel, f"D = {d}", (16, y), 0.85, FG, 2)
        y += 34
        if ratio is None:
            text(panel, "D / threshold = n/a", (16, y), 0.6, DIM)
        else:
            pct = ratio * 100.0
            txt = f"{ratio:.2f}x threshold ({pct:.0f}%)"
            col = accent
            text(panel, txt, (16, y), 0.72, col, 1, bold=True)
            y += 30
            # meter: 0 .. BAR_MAX*threshold, marker at 1.0x
            bx0, bx1 = 16, w - 16
            by0, by1 = y, y + 20
            cv2.rectangle(panel, (bx0, by0), (bx1, by1), BAR_BG, -1)
            frac = max(0.0, min(1.0, ratio / BAR_MAX)) if d > 0 else 0.0
            fill = int((bx1 - bx0) * frac)
            if fill > 0:
                cv2.rectangle(panel, (bx0, by0), (bx0 + fill, by1),
                              hsv_gradient(ratio), -1)
            tx = bx0 + int((bx1 - bx0) / BAR_MAX)
            cv2.line(panel, (tx, by0 - 4), (tx, by1 + 4), FG, 1, cv2.LINE_AA)
            text(panel, "0", (bx0, by1 + 16), 0.42, DIM)
            text(panel, "thr", (tx - 10, by1 + 16), 0.42, FG)
            text(panel, "2x", (bx1 - 18, by1 + 16), 0.42, DIM)
            y += 62
        text(panel, f"threshold = D > {THRESHOLD}", (16, y), 0.5, DIM)
        y += 26
    else:
        text(panel, "RESULT", (16, y - 22), 0.42, DIM)
        text(panel, "FRAME ERROR", (16, y + 16), 1.0, AMBER, 2)
        y += 54
        text(panel, "retrying / reset after 3 fails", (16, y), 0.55, DIM)
        y += 34
        text(panel, f"frame_err = {frame_err}", (16, y), 0.55, DIM)
        y += 26

    text(panel, "FPGA INPUT 64x64", (16, y + 6), 0.45, DIM)
    y += 18
    if small64 is not None:
        # 4-bit pixels 0..15 -> 0..255, nearest-neighbour upscale
        preview = cv2.resize((small64.astype(np.uint8) * 17),
                             (176, 176), interpolation=cv2.INTER_NEAREST)
        preview = cv2.cvtColor(preview, cv2.COLOR_GRAY2BGR)
        panel[y:y + 176, 16:16 + 176] = preview
    y += 176 + 30

    cv2.line(panel, (16, y), (w - 16, y), (70, 70, 78), 1)
    y += 32
    text(panel, f"FPS  {fps:5.1f}", (16, y), 0.8, FG, 2)
    text(panel, f"frame #{n}", (250, y), 0.5, DIM)

    # webcam frame on the left, scaled to the panel height if needed
    fh, fw = frame_bgr.shape[:2]
    canvas_w = max(fw, 640)
    canvas_h = max(fh, h)
    canvas = np.full((canvas_h, canvas_w + PANEL_W, 3), BG, np.uint8)
    x0 = (canvas_w - fw) // 2
    y0 = (canvas_h - fh) // 2
    canvas[y0:y0 + fh, x0:x0 + fw] = frame_bgr
    canvas[:, canvas_w:] = panel
    return canvas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ftdi://ftdi:232h/1")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--flip", action="store_true", help="mirror image sent to FPGA")
    ap.add_argument("--frames", type=int, default=0, help="stop after N frames (0 = until q)")
    ap.add_argument("--save", default="", help="save one composed frame to this PNG path")
    ap.add_argument("--no-selftest", action="store_true")
    args = ap.parse_args()

    fpga = Fpga(args.url)
    if not args.no_selftest:
        pixels, exp_d, exp_person = load_golden(find_image_h(__file__))
        got = fpga.infer(pixels)
        print("self-test:", got, "expected:", (exp_d, exp_person), flush=True)
        if got != (exp_d, exp_person):
            raise SystemExit("Self-test FAILED: check wiring and FPGA")

    cam = cv2.VideoCapture(args.camera)
    if not cam.isOpened():
        raise SystemExit("Cannot open webcam")
    cam.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cam.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    for _ in range(5):          # camera warm-up: discard early slow frames
        cam.read()

    panel = np.zeros((600, PANEL_W, 3), np.uint8)
    fps = 0.0
    end_times = []
    failures = 0
    n = 0
    saved = False
    flip = args.flip

    # First imshow (window creation / font cache) can take ~1 s on Qt; do it
    # before the FPS window starts so it does not skew the measurement.
    try:
        cv2.namedWindow(WIN, cv2.WINDOW_AUTOSIZE)
        draw_panel(panel, np.zeros((480, 640, 3), np.uint8), None, None, None, 0.0, 0, 0)
        cv2.imshow(WIN, np.zeros((600, 640 + PANEL_W, 3), np.uint8))
        cv2.waitKey(1)
    except cv2.error:
        pass

    while True:
        t0 = time.monotonic()
        ok, frame = cam.read()
        if not ok:
            break

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        fh, fw = gray.shape
        s = min(fh, fw)
        gray = gray[(fh - s) // 2:(fh + s) // 2, (fw - s) // 2:(fw + s) // 2]
        small = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)
        if flip:
            small = cv2.flip(small, 1)
        small = (small >> 4).astype(np.uint8)

        res = fpga.infer(small.ravel().tolist())
        frame_err = 0
        if res is not None:
            failures = 0
        else:
            failures += 1
            if failures >= 3:
                fpga.reset()
                failures = 0

        d = res[0] if res is not None else None
        person = res[1] if res is not None else None
        ratio = (d / THRESHOLD) if (d is not None and d > 0) else (
            (d / THRESHOLD) if d is not None else None)

        t_end = time.monotonic()
        dt = t_end - t0
        inst_fps = 1.0 / dt if dt > 0 else 0.0
        end_times.append(t_end)
        if len(end_times) > 9:
            end_times.pop(0)
        if len(end_times) >= 2 and end_times[-1] > end_times[0]:
            fps = (len(end_times) - 1) / (end_times[-1] - end_times[0])
        else:
            fps = inst_fps

        canvas = draw_panel(panel, frame, small, res, ratio, fps, frame_err, n)

        n += 1
        save_at = (args.frames - 1) if args.frames else 0
        if args.save and not saved and (n - 1) == save_at:
            cv2.imwrite(args.save, canvas)
            saved = True
        try:
            cv2.imshow(WIN, canvas)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break
            if key == ord("f"):
                flip = not flip
        except cv2.error:
            print(f"frame {n}: res={res} ratio={ratio} fps={fps:.1f}", flush=True)

        if args.frames and n >= args.frames:
            break

    cam.release()
    try:
        cv2.destroyAllWindows()
    except cv2.error:
        pass
    print(f"done: frames={n} fps={fps:.1f}")


if __name__ == "__main__":
    main()
