#!/usr/bin/env python3
"""Convert any image or a .mem golden vector to the 64x64 P5 PGM that
tools/uart_img.py / the replay path accept (8-bit grey, high nibble).

Usage: python3 tools/gen_pgm.py in.png out.pgm [WxH]      (WxH = resize target)
       python3 tools/gen_pgm.py img0000_in.mem out.pgm    (.mem = 4096 4-bit pixels)
"""
import sys


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    src, dst = sys.argv[1], sys.argv[2]
    if src.endswith(".mem"):
        with open(src, encoding="utf-8") as f:
            pix = [int(l.strip(), 16) for l in f if l.strip()]
        if len(pix) != 4096:
            raise SystemExit(f"{src}: expected 4096 pixels")
        data = bytes(p << 4 for p in pix)
        w = h = 64
    else:
        from PIL import Image
        im = Image.open(src).convert("L")
        w, h = im.size
        if len(sys.argv) > 3:
            w, h = (int(v) for v in sys.argv[3].lower().split("x"))
            im = im.resize((w, h), Image.BILINEAR)
        data = im.tobytes()
    with open(dst, "wb") as f:
        f.write(f"P5\n{w} {h}\n255\n".encode() + data)
    print(f"{dst}: {w}x{h}")


if __name__ == "__main__":
    main()
