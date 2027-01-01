#!/usr/bin/env python3
"""PC side of the UART image-upload protocol (CONFIG_SPICAM_MODE_UART).

Sends 8-bit grey images to the board on UART0; the firmware resizes them with
the Pillow-identical bilinear filter to 64x64, packs 4-bit pixels and runs
person_cnn_top over SPI.  A 64x64 input skips the resize.

Image formats: .pgm (P5 8-bit), .png, .jpg (Pillow), or a 4096-line .mem file
of 4-bit pixels (one hex digit per line, the RTL golden format).

Usage:
    python3 tools/uart_img.py --port /dev/ttyUSB0 --size 320x240 photo.png
    python3 tools/uart_img.py --port /dev/ttyUSB0 --mem  img0000_in.mem
    python3 tools/uart_img.py --port /dev/ttyUSB0 --zero            # self-test
"""
import argparse
import struct
import sys
import time
import zlib

HEADER = b"SPICAM RUN"
BAUD = 115200


def load_gray(path, size):
    """Return (width, height, bytes) of 8-bit grey, or 4-bit expanded to 8-bit."""
    from PIL import Image

    if path.endswith(".mem"):
        with open(path, encoding="utf-8") as f:
            pix = [int(l.strip(), 16) for l in f if l.strip()]
        if len(pix) != 4096:
            raise SystemExit(f"{path}: expected 4096 pixels, got {len(pix)}")
        return 64, 64, bytes(p << 4 for p in pix)

    im = Image.open(path).convert("L")
    w, h = size
    if im.size != (w, h):
        im = im.resize((w, h), Image.BILINEAR)
    return w, h, im.tobytes()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?")
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=BAUD)
    ap.add_argument("--size", default="320x240", choices=["320x240", "640x480", "64x64"])
    ap.add_argument("--mem", action="store_true", help="the image is a 4096-line .mem file")
    ap.add_argument("--zero", action="store_true", help="send an all-zero 64x64 image")
    ap.add_argument("--raw", metavar="WxH", help="send raw bytes, no resize (WxH = 320x240 / 640x480)")
    args = ap.parse_args()

    import serial

    if args.zero:
        w, h, data = 64, 64, bytes(4096)
    elif args.raw:
        w, h = (int(v) for v in args.raw.lower().split("x"))
        data = sys.stdin.buffer.read()
        if len(data) != w * h:
            raise SystemExit(f"raw input must be {w*h} bytes, got {len(data)}")
    else:
        if not args.image:
            raise SystemExit("no image given (or use --zero)")
        w, h = (int(v) for v in args.size.split("x"))
        w, h, data = load_gray(args.image, (w, h))

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    time.sleep(0.05)

    line = f"SPICAM RUN {len(data)} {zlib.crc32(data) & 0xFFFFFFFF:08x} {w} {h}\n".encode()
    ser.write(line)
    ser.write(data)
    ser.flush()

    deadline = time.time() + 15
    while time.time() < deadline:
        resp = ser.readline().decode(errors="replace").strip()
        if not resp:
            continue
        if resp.startswith("SPICAM D "):
            _, tag, d, person, crc_err, frame_err, t_send, t_wait = resp.split()
            print(f"D={d} person={person} crc_err={crc_err} frame_err={frame_err} "
                  f"t_send={t_send}us t_wait={t_wait}us")
            return 0 if crc_err == "0" and frame_err == "0" else 1
        if resp.startswith("SPICAM ERR"):
            print(resp, file=sys.stderr)
            return 2
    print("timeout waiting for the board", file=sys.stderr)
    return 3


if __name__ == "__main__":
    sys.exit(main())
