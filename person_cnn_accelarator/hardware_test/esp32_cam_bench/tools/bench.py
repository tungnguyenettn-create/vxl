#!/usr/bin/env python3
"""PC CLI for ESP32-CAM OTA Test Bench (status, stop, ota, test1, test2)."""
import argparse
import csv
import http.client
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.request

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH_DIR = os.path.dirname(HERE)
REPO_DIR = os.path.abspath(os.path.join(BENCH_DIR, "..", "..", ".."))

CAM_RAW_W = 160
CAM_RAW_H = 120
CAM_RAW_LEN = CAM_RAW_W * CAM_RAW_H
CAM_PACKED64_LEN = 2048

TEST1_CSV_FIELDS = [
    "run_id", "seq", "ts_ms", "img_idx", "img_name",
    "exp_d", "exp_person", "got_d", "got_person",
    "code", "first_code", "tries", "tx_ms", "wait_ms",
    "frame_err", "crc_ok",
]

TEST2_CSV_FIELDS = [
    "seq", "ts_ms", "preproc", "code", "tries", "tx_ms", "wait_ms",
    "frame_err", "crc_ok", "got_d", "got_person", "d_pc", "person_pc", "delta",
]


def _split_host_port(host: str, default_port: int = 80):
    if ":" in host and not host.startswith("["):
        h, p = host.rsplit(":", 1)
        return h, int(p)
    return host, default_port


def parse_camb_payload(data: bytes) -> dict:
    if len(data) < 8 or data[:4] != b"CAMB":
        raise ValueError("invalid CAMB header/magic")
    meta_len = struct.unpack(">I", data[4:8])[0]
    if len(data) < 8 + meta_len:
        raise ValueError("truncated CAMB metadata")
    meta = json.loads(data[8:8 + meta_len].decode("utf-8"))
    raw_len = int(meta.get("raw_len", CAM_RAW_LEN))
    packed_len = int(meta.get("packed_len", CAM_PACKED64_LEN))
    if raw_len != CAM_RAW_LEN or packed_len != CAM_PACKED64_LEN:
        raise ValueError(f"unexpected CAMB lengths raw={raw_len} packed={packed_len}")
    off = 8 + meta_len
    if len(data) != off + raw_len + packed_len:
        raise ValueError(f"truncated CAMB body: got {len(data)}, expected {off + raw_len + packed_len}")
    return {
        "meta": meta,
        "raw": data[off:off + raw_len],
        "packed64": data[off + raw_len:off + raw_len + packed_len],
    }


def unpack_packed64(packed: bytes) -> np.ndarray:
    if len(packed) != CAM_PACKED64_LEN:
        raise ValueError(f"expected {CAM_PACKED64_LEN} packed bytes, got {len(packed)}")
    b = np.frombuffer(packed, dtype=np.uint8)
    px = np.empty(4096, dtype=np.int64)
    px[0::2] = b & 0x0F
    px[1::2] = (b >> 4) & 0x0F
    return px.reshape(64, 64)


class BenchClient:
    def __init__(self, host: str, port: int = 80, timeout: float = 10.0):
        h, p = _split_host_port(host, port)
        self.host = h
        self.port = p
        self.timeout = timeout
        self.base = f"http://{self.host}:{self.port}"

    def _get(self, path: str):
        req = urllib.request.Request(self.base + path, method="GET")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.status, resp.read()

    def _post_json(self, path: str, payload: dict) -> dict:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def status(self) -> dict:
        _, body = self._get("/api/status")
        return json.loads(body.decode("utf-8"))

    def set_mode(self, payload: dict) -> dict:
        return self._post_json("/api/mode", payload)

    def stop(self) -> dict:
        return self.set_mode({"mode": "idle"})

    def results(self, since: int = 0) -> dict:
        _, body = self._get(f"/api/results?since={int(since)}")
        return json.loads(body.decode("utf-8"))

    def cam_latest(self):
        status, body = self._get("/api/cam/latest")
        if status == 204 or not body:
            return None
        return parse_camb_payload(body)

    def upload_ota(self, bin_path: str) -> dict:
        with open(bin_path, "rb") as f:
            blob = f.read()
        conn = http.client.HTTPConnection(self.host, self.port, timeout=max(30.0, self.timeout))
        try:
            conn.request(
                "POST",
                "/ota",
                body=blob,
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(len(blob)),
                },
            )
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            if resp.status != 200:
                raise RuntimeError(f"OTA HTTP {resp.status}: {raw}")
            return json.loads(raw)
        finally:
            conn.close()


def run_ota(client: BenchClient, bin_path: str, wait_s: float = 60.0, poll_interval_s: float = 1.0) -> int:
    before = client.status()
    old_ver = before.get("fw_ver")
    old_slot = before.get("ota_slot")
    print(f"[OTA] current fw='{old_ver}' slot={old_slot}, uploading {bin_path}...")
    ack = client.upload_ota(bin_path)
    if not ack.get("ok"):
        print(f"[OTA] FAIL: unexpected response {ack}")
        return 1

    deadline = time.monotonic() + wait_s
    saw_pending = False
    while time.monotonic() < deadline:
        time.sleep(poll_interval_s)
        try:
            st = client.status()
        except Exception:
            continue
        new_ver = st.get("fw_ver")
        ota_state = st.get("ota_state")
        if ota_state == "pending_verify":
            saw_pending = True
            continue
        if ota_state == "valid" and new_ver != old_ver:
            print(f"[OTA] SUCCESS: fw='{new_ver}' slot={st.get('ota_slot')} state={ota_state}")
            return 0
        if ota_state in ("invalid", "aborted"):
            print(f"[OTA] FAIL: rolled back / state={ota_state} fw='{new_ver}'")
            return 1
        if new_ver == old_ver and not saw_pending and ota_state == "valid":
            # Give brief extra poll in case mock/device is still rebooting, then fail loudly
            continue

    print(f"[OTA] FAIL: timed out or fw_ver unchanged (old='{old_ver}')")
    return 1


def _load_v2_infer():
    wdir = os.path.join(REPO_DIR, "webcam_opt")
    if wdir not in sys.path:
        sys.path.insert(0, wdir)
    from v2_infer import load_weights, forward
    return load_weights(), forward


def render_side_by_side(raw: bytes, img64: np.ndarray, meta: dict, d_pc: int, person_pc: int) -> Image.Image:
    raw_arr = np.frombuffer(raw, dtype=np.uint8).reshape(CAM_RAW_H, CAM_RAW_W)
    raw_im = Image.fromarray(raw_arr, mode="L").resize((480, 360), Image.NEAREST).convert("RGB")
    q_im = Image.fromarray((img64.astype(np.uint8) << 4), mode="L").resize((360, 360), Image.NEAREST).convert("RGB")

    pad = 16
    footer_h = 44
    canvas = Image.new("RGB", (480 + pad + 360 + 2 * pad, 360 + footer_h + 2 * pad), (16, 42, 67))
    canvas.paste(raw_im, (pad, pad))
    canvas.paste(q_im, (pad + 480 + pad, pad))

    got_d = int(meta.get("got_d", 0))
    got_p = int(meta.get("got_person", 0))
    delta = got_d - int(d_pc)
    tag = "MATCH" if delta == 0 else f"DIFF({delta:+d})"
    text = (
        f"seq={meta.get('seq')}  preproc={meta.get('preproc')}  code={meta.get('code')}  |  "
        f"FPGA D={got_d} (p={got_p})  vs  PC D={d_pc} (p={person_pc})  [{tag}]"
    )
    draw = ImageDraw.Draw(canvas)
    color = (120, 255, 180) if delta == 0 else (255, 110, 110)
    draw.text((pad, 360 + pad + 12), text, fill=color)
    return canvas


def run_test1(
    client: BenchClient,
    count: int | None = None,
    duration_s: float | None = None,
    interval_ms: int = 2000,
    jitter_ms: int = 500,
    order: str = "rand",
    csv_path: str | None = None,
    poll_s: float = 0.5,
) -> dict:
    client.set_mode({
        "mode": "test1",
        "interval_ms": interval_ms,
        "jitter_ms": jitter_ms,
        "order": order,
    })

    summary = {
        "sent": 0,
        "pass": 0,
        "fail": 0,
        "retried": 0,
        "dropped_events": 0,
        "run_id_changes": 0,
        "by_code": {},
    }

    csv_file = None
    writer = None
    if csv_path:
        os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
        csv_file = open(csv_path, "w", newline="", encoding="utf-8")
        writer = csv.DictWriter(csv_file, fieldnames=TEST1_CSV_FIELDS)
        writer.writeheader()
        csv_file.flush()

    since_seq = 0
    current_run_id = None
    t_start = time.monotonic()

    try:
        while True:
            if count is not None and summary["sent"] >= count:
                break
            if duration_s is not None and (time.monotonic() - t_start) >= duration_s:
                break

            resp = client.results(since=since_seq)
            rid = resp.get("run_id")
            if current_run_id is None:
                current_run_id = rid
            elif rid != current_run_id:
                print(f"[WARN] run_id changed {current_run_id} -> {rid} (reboot or new session)")
                summary["run_id_changes"] += 1
                current_run_id = rid
                since_seq = 0

            if resp.get("dropped"):
                print(f"[WARN] ring buffer dropped older entries (run_id={rid}, since={since_seq})")
                summary["dropped_events"] += 1

            rows = resp.get("results", [])
            for row in rows:
                since_seq = max(since_seq, int(row["seq"]))
                code = row.get("code", "UNKNOWN")
                tries = int(row.get("tries", 1))
                summary["sent"] += 1
                summary["by_code"][code] = summary["by_code"].get(code, 0) + 1
                if tries > 1:
                    summary["retried"] += 1
                if code == "RUN_OK":
                    summary["pass"] += 1
                else:
                    summary["fail"] += 1

                print(
                    f"[T1] #{row['seq']} {row.get('img_name')} "
                    f"got=({row.get('got_d')},{row.get('got_person')}) "
                    f"exp=({row.get('exp_d')},{row.get('exp_person')}) "
                    f"{code} tries={tries} tx={row.get('tx_ms')}ms wait={row.get('wait_ms')}ms"
                )
                if writer is not None:
                    out_row = {k: row.get(k, "") for k in TEST1_CSV_FIELDS}
                    out_row["run_id"] = rid
                    writer.writerow(out_row)

                if count is not None and summary["sent"] >= count:
                    break

            if csv_file and rows:
                csv_file.flush()
            if count is not None and summary["sent"] >= count:
                break
            time.sleep(poll_s)
    except KeyboardInterrupt:
        print("\n[T1] interrupted by user")
    finally:
        if csv_file:
            csv_file.flush()
            csv_file.close()
        try:
            client.stop()
        except Exception as exc:
            print(f"[WARN] stop failed: {exc}")

    print(
        f"[T1 SUMMARY] sent={summary['sent']} pass={summary['pass']} fail={summary['fail']} "
        f"retried={summary['retried']} dropped={summary['dropped_events']} "
        f"run_id_changes={summary['run_id_changes']} by_code={summary['by_code']}"
    )
    return summary


def run_test2(
    client: BenchClient,
    count: int | None = None,
    interval_ms: int = 2000,
    preproc: str = "topcut_norm",
    csv_path: str | None = None,
    save_dir: str | None = None,
    show: bool = False,
    poll_s: float = 0.5,
) -> dict:
    model, forward_fn = _load_v2_infer()
    cv2_mod = None
    if show:
        try:
            import cv2 as _cv2
            cv2_mod = _cv2
        except ImportError:
            print("[WARN] OpenCV (cv2) not installed; continuing without live window (--show ignored)")

    if save_dir:
        os.makedirs(save_dir, exist_ok=True)

    csv_file = None
    writer = None
    if csv_path:
        os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
        csv_file = open(csv_path, "w", newline="", encoding="utf-8")
        writer = csv.DictWriter(csv_file, fieldnames=TEST2_CSV_FIELDS)
        writer.writeheader()
        csv_file.flush()

    client.set_mode({
        "mode": "test2",
        "interval_ms": interval_ms,
        "preproc": preproc,
    })

    summary = {"frames": 0, "exact_matches": 0, "diffs": 0, "last_delta": None}
    last_seq = -1

    try:
        while True:
            if count is not None and summary["frames"] >= count:
                break
            snap = client.cam_latest()
            if snap is None:
                time.sleep(poll_s)
                continue
            meta = snap["meta"]
            seq = int(meta.get("seq", 0))
            if seq == last_seq:
                time.sleep(poll_s)
                continue
            last_seq = seq

            img64 = unpack_packed64(snap["packed64"])
            d_pc = int(forward_fn(img64[None, :, :], model)[0])
            person_pc = 1 if d_pc > int(model["T"]) else 0
            got_d = int(meta.get("got_d", 0))
            got_p = int(meta.get("got_person", 0))
            delta = got_d - d_pc

            summary["frames"] += 1
            summary["last_delta"] = delta
            if delta == 0:
                summary["exact_matches"] += 1
            else:
                summary["diffs"] += 1

            print(
                f"[T2] #{seq} {meta.get('code')} tries={meta.get('tries')} "
                f"FPGA=({got_d},{got_p}) PC=({d_pc},{person_pc}) delta={delta:+d}"
            )
            if writer is not None:
                writer.writerow({
                    "seq": seq,
                    "ts_ms": meta.get("ts_ms", 0),
                    "preproc": meta.get("preproc", preproc),
                    "code": meta.get("code", ""),
                    "tries": meta.get("tries", 0),
                    "tx_ms": meta.get("tx_ms", 0),
                    "wait_ms": meta.get("wait_ms", 0),
                    "frame_err": meta.get("frame_err", False),
                    "crc_ok": meta.get("crc_ok", False),
                    "got_d": got_d,
                    "got_person": got_p,
                    "d_pc": d_pc,
                    "person_pc": person_pc,
                    "delta": delta,
                })
                csv_file.flush()

            if save_dir or cv2_mod is not None:
                im = render_side_by_side(snap["raw"], img64, meta, d_pc, person_pc)
                if save_dir:
                    im.save(os.path.join(save_dir, f"frame_{seq:06d}.png"))
                    tmp_latest = os.path.join(save_dir, ".latest.tmp.png")
                    im.save(tmp_latest)
                    os.replace(tmp_latest, os.path.join(save_dir, "latest.png"))
                if cv2_mod is not None:
                    arr = np.asarray(im)[:, :, ::-1]
                    cv2_mod.imshow("ESP32-CAM vs FPGA", arr)
                    cv2_mod.waitKey(1)

            if count is not None and summary["frames"] >= count:
                break
            time.sleep(poll_s)
    except KeyboardInterrupt:
        print("\n[T2] interrupted by user")
    finally:
        if csv_file:
            csv_file.flush()
            csv_file.close()
        if cv2_mod is not None:
            cv2_mod.destroyAllWindows()
        try:
            client.stop()
        except Exception as exc:
            print(f"[WARN] stop failed: {exc}")

    print(
        f"[T2 SUMMARY] frames={summary['frames']} exact_matches={summary['exact_matches']} "
        f"diffs={summary['diffs']} last_delta={summary['last_delta']}"
    )
    return summary


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="PC controller for ESP32-CAM OTA Test Bench")
    ap.add_argument("--host", required=True, help="ESP32-CAM IP (or IP:port)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")
    sub.add_parser("stop")

    p_ota = sub.add_parser("ota")
    p_ota.add_argument("bin_path")

    p_t1 = sub.add_parser("test1")
    p_t1.add_argument("--count", type=int, default=None)
    p_t1.add_argument("--duration", type=float, default=None)
    p_t1.add_argument("--interval-ms", type=int, default=2000)
    p_t1.add_argument("--jitter-ms", type=int, default=500)
    p_t1.add_argument("--order", choices=["rand", "seq"], default="rand")
    p_t1.add_argument("--csv", default=None)

    p_t2 = sub.add_parser("test2")
    p_t2.add_argument("--count", type=int, default=None)
    p_t2.add_argument("--interval-ms", type=int, default=2000)
    p_t2.add_argument("--preproc", choices=["topcut_norm", "baseline"], default="topcut_norm")
    p_t2.add_argument("--csv", default=None)
    p_t2.add_argument("--save-dir", default=None)
    p_t2.add_argument("--show", action="store_true")

    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    client = BenchClient(args.host)
    if args.cmd == "status":
        print(json.dumps(client.status(), indent=2))
        return 0
    if args.cmd == "stop":
        print(json.dumps(client.stop(), indent=2))
        return 0
    if args.cmd == "ota":
        return run_ota(client, args.bin_path)
    if args.cmd == "test1":
        run_test1(
            client,
            count=args.count,
            duration_s=args.duration,
            interval_ms=args.interval_ms,
            jitter_ms=args.jitter_ms,
            order=args.order,
            csv_path=args.csv,
        )
        return 0
    if args.cmd == "test2":
        run_test2(
            client,
            count=args.count,
            interval_ms=args.interval_ms,
            preproc=args.preproc,
            csv_path=args.csv,
            save_dir=args.save_dir,
            show=args.show,
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
