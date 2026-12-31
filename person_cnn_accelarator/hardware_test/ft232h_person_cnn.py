#!/usr/bin/env python3
"""Webcam -> FT232H (MPSSE SPI) -> person_cnn_top.   Needs: pip install pyftdi opencv-python numpy
Put image.h next to this file (used for the self-test).  Press q to quit.

FT232H:  D0=SCK  D1=MOSI  D2=MISO  D3=CS  D4<-result_ready  D5<-busy  D6->rst_n  + GND
FPGA (EP4CE6E22C8, person_cnn_top_synth):
         spi_sck=38  spi_mosi=39  spi_cs=42  spi_miso=43
         spi_result_ready=50  spi_busy=49  rst_n=51  (VIOB J5 pins 1/3 = 3.3V)
"""
import argparse, re, time
from pathlib import Path
import numpy as np

SCK, MOSI, MISO, CS, READY, BUSY, RST = (1 << n for n in range(7))
DIRECTION = SCK | MOSI | CS | RST
IDLE = CS | RST
SPI_HZ = 2_500_000

def crc(data, width, poly, init):
    top, mask, c = 1 << (width - 1), (1 << width) - 1, init
    for byte in data:
        for i in range(7, -1, -1):
            fb = bool(c & top) ^ bool((byte >> i) & 1)
            c = (c << 1) & mask
            if fb:
                c ^= poly
    return c

def pixel_packet(i, pix):
    b = bytes([0x40 | (pix << 2) | 2, 0xC0 | (i & 63), (i >> 6) & 63])
    return b + bytes([0xA0 | crc(b, 4, 0x3, 0xF)])

def parse_readback(b):
    ok = crc(b[:5], 8, 0x07, 0xFF) == b[5] and not b[4] & 0x3F
    return int.from_bytes(b[:4], "big", signed=True), b[4] >> 7, (b[4] >> 6) & 1, ok

def gpio(value, repeat=6):   # repeated so that CS setup/hold/high is well above 60 ns
    return bytes([0x80, value, DIRECTION]) * repeat

def interval(data):          # one CS-low interval, mode 0, MSB first
    n = len(data) - 1
    return gpio(IDLE & ~CS) + bytes([0x11, n & 0xFF, n >> 8]) + data + gpio(IDLE & ~CS) + gpio(IDLE)

# All 4096 x 16 packets are built once, so each frame is just a lookup and a join.
TABLE = [[interval(pixel_packet(i, p)) for p in range(16)] for i in range(4096)]

def frame_commands(pixels):
    return interval(b"\xA5") + b"".join(TABLE[i][p] for i, p in enumerate(pixels))

def find_image_h(script_file):
    here = Path(script_file).with_name("image.h")
    if here.exists():
        return here
    alt = Path(script_file).resolve().parent / "esp32_cnn_spi" / "main" / "image.h"
    if alt.exists():
        return alt
    return here

def load_golden(path):
    text = Path(path).read_text()
    body = re.search(r"IMG_PACKED\[2048\]\s*=\s*\{(.*?)\};", text, re.S).group(1)
    packed = [int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]{2}", body)]
    pixels = [n for b in packed for n in (b & 15, b >> 4)]
    num = lambda name: int(re.search(name + r"\s+\(?(-?\d+)", text).group(1))
    return pixels, num("EXPECTED_RESULT"), num("EXPECTED_PERSON")

class Fpga:
    def __init__(self, url):
        from pyftdi.ftdi import Ftdi
        self.ftdi = Ftdi()
        self.ftdi.open_mpsse_from_url(url, direction=DIRECTION, initial=IDLE,
                                      frequency=SPI_HZ, latency=1)
        self.reset()

    def pins(self):
        self.ftdi.write_data(bytes([0x81, 0x87]))
        return self.ftdi.read_data_bytes(1, attempt=20)[0]

    def reset(self):
        self.ftdi.write_data(gpio(IDLE & ~RST, 1)); time.sleep(0.005)
        self.ftdi.write_data(gpio(IDLE, 1));        time.sleep(0.005)

    def read_result(self):   # exactly 48 SCK, one-shot
        self.ftdi.write_data(gpio(IDLE & ~CS) + bytes([0x20, 5, 0])
                             + gpio(IDLE & ~CS) + gpio(IDLE) + b"\x87")
        data = bytes(self.ftdi.read_data_bytes(6, attempt=50))
        time.sleep(0.001)    # FPGA ignores SPI for 2 us after a read
        return data

    def wait(self, mask, level, timeout):
        end = time.monotonic() + timeout
        while bool(self.pins() & mask) != level:
            if time.monotonic() > end:
                return False
        return True

    def infer(self, pixels):
        if not self.wait(BUSY, False, 0.2):
            return None
        if self.pins() & READY:          # drain a stale result
            self.read_result()
        self.ftdi.write_data(frame_commands(pixels))
        if not self.wait(READY, True, 0.5):
            return None
        data = self.read_result()
        if len(data) != 6:
            return None
        d, person, frame_err, ok = parse_readback(data)
        return (d, person) if ok and not frame_err else None

def prepare(frame, flip):
    import cv2
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    s = min(h, w)
    gray = gray[(h - s) // 2:(h + s) // 2, (w - s) // 2:(w + s) // 2]
    small = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)
    if flip:
        small = cv2.flip(small, 1)
    return (small >> 4).astype(np.uint8)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="ftdi://ftdi:232h/1")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--flip", action="store_true", help="mirror the image sent to the FPGA")
    ap.add_argument("--selftest", action="store_true", help="run the golden self-test and exit")
    ap.add_argument("--frames", type=int, default=0, help="stop after N camera frames (0 = until q)")
    args = ap.parse_args()

    fpga = Fpga(args.url)
    pixels, exp_d, exp_person = load_golden(find_image_h(__file__))
    got = fpga.infer(pixels)
    print("self-test:", got, "expected:", (exp_d, exp_person), flush=True)
    if got != (exp_d, exp_person):
        raise SystemExit("Self-test FAILED: check wiring and FPGA")
    if args.selftest:
        return

    import cv2
    cam = cv2.VideoCapture(args.camera)
    if not cam.isOpened():
        raise SystemExit("Cannot open webcam")
    failures = 0
    n = 0
    while True:
        t0 = time.monotonic()
        ok, frame = cam.read()
        if not ok:
            break
        small = prepare(frame, args.flip)
        res = fpga.infer(small.ravel().tolist())
        failures = 0 if res else failures + 1
        if failures >= 3:
            fpga.reset(); failures = 0
        label = f"{'PERSON' if res[1] else 'no person'}  D={res[0]}" if res else "frame error"
        label += f"  {1 / (time.monotonic() - t0):.1f} fps"
        print(f"frame {n}: {label}", flush=True)
        n += 1
        if args.frames and n >= args.frames:
            break
        try:
            cv2.putText(frame, label, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
            cv2.imshow("webcam", frame)
            cv2.imshow("FPGA input", cv2.resize(small * 17, (256, 256), interpolation=cv2.INTER_NEAREST))
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
        except cv2.error:
            pass   # headless OpenCV: keep running without windows
    cam.release()
    try:
        cv2.destroyAllWindows()
    except cv2.error:
        pass

if __name__ == "__main__":
    main()
