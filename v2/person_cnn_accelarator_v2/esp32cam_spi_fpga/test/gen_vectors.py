#!/usr/bin/env python3
"""Generate reference preprocessing vectors for the host test.

Uses the same formula as test/host_main.c make_gray() and Pillow's BILINEAR
resize (the bit-exact reference pipeline: convert("L") -> resize 64x64 ->
uint8 >> 4), then packs the 4096 nibbles into 2048 bytes.

Usage:  python3 test/gen_vectors.py
Writes: test/vectors/gray_<w>x<h>.bin   (8-bit grey, row major)
        test/vectors/packed_<w>x<h>.bin (2048 bytes, low nibble = even i)
"""
import os
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "vectors")


def make_gray(w, h):
    y, x = np.mgrid[0:h, 0:w].astype(np.int64)
    return ((x * 7 + y * 13 + (x * y >> 3) + 37) & 0xFF).astype(np.uint8)


def pack(q):
    q = q.astype(np.uint8).ravel()
    return (q[0::2] | (q[1::2] << 4)).astype(np.uint8).tobytes()


def main():
    os.makedirs(OUT, exist_ok=True)
    for w, h in ((320, 240), (640, 480), (96, 96), (64, 64)):
        gray = make_gray(w, h)
        im = Image.fromarray(gray, mode="L")
        if im.size != (64, 64):
            im = im.resize((64, 64), Image.BILINEAR)
        q = (np.asarray(im, dtype=np.uint8) >> 4).astype(np.uint8)
        open(os.path.join(OUT, f"gray_{w}x{h}.bin"), "wb").write(gray.tobytes())
        open(os.path.join(OUT, f"packed_{w}x{h}.bin"), "wb").write(pack(q))
        print(f"{w}x{h}: packed 2048 B")
    # golden readback packet for D = 0: crc8(00 00 00 00 00) == 0x39
    print("crc8(all-zero 5 bytes) =", hex(crc8(bytes(5))))


def crc8(b):
    c = 0xFF
    for byte in b:
        for i in range(7, -1, -1):
            bit = (byte >> i) & 1
            msb = (c >> 7) & 1
            c = (c << 1) & 0xFF
            if msb ^ bit:
                c ^= 0x07
    return c


if __name__ == "__main__":
    main()
