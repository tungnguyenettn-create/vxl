import csv
import io
import json
import os
import struct
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from unittest import mock

BENCH_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_DIR = os.path.abspath(os.path.join(BENCH_DIR, "..", "..", ".."))
sys.path.insert(0, os.path.join(BENCH_DIR, "tools"))

import gen_golden_v2 as gen
import bench


def make_camb(meta: dict, raw: bytes, packed64: bytes) -> bytes:
    m = json.dumps(meta).encode("utf-8")
    return b"CAMB" + struct.pack(">I", len(m)) + m + raw + packed64


class MockBenchState:
    def __init__(self):
        self.fw_ver = "old-1.0"
        self.ota_slot = "ota_0"
        self.ota_state = "valid"
        self.mode = "idle"
        self.last_mode_payload = None
        self.ota_uploads = []
        self.ota_next_fw = "new-2.0"
        self.ota_next_slot = "ota_1"
        self.ota_next_state_seq = ["pending_verify", "valid"]
        self.ota_status_calls_after = 0
        self.results_pages = []
        self.cam_responses = []
        self.cam_call_idx = 0
        self.lock = threading.Lock()


class MockBenchServer:
    def __init__(self):
        self.state = MockBenchState()
        st = self.state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send_json(self, code, obj):
                data = json.dumps(obj).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == "/api/status":
                    with st.lock:
                        if st.ota_uploads and st.ota_next_state_seq:
                            idx = min(st.ota_status_calls_after, len(st.ota_next_state_seq) - 1)
                            st.ota_state = st.ota_next_state_seq[idx]
                            st.ota_status_calls_after += 1
                        payload = {
                            "fw_ver": st.fw_ver,
                            "ota_slot": st.ota_slot,
                            "ota_state": st.ota_state,
                            "ip": "127.0.0.1",
                            "rssi": -42,
                            "uptime_s": 12,
                            "mode": st.mode,
                            "run_id": 1,
                            "seq_latest": 0,
                            "cam_ok": True,
                            "spi_rdy_pin": 0,
                            "stats": {"sent": 0, "pass": 0, "fail": 0, "retried": 0},
                            "last_err": "",
                        }
                    self._send_json(200, payload)
                elif parsed.path == "/api/results":
                    _ = parse_qs(parsed.query).get("since", ["0"])[0]
                    with st.lock:
                        if st.results_pages:
                            resp = st.results_pages.pop(0)
                        else:
                            resp = {"run_id": 1, "dropped": False, "results": []}
                    self._send_json(200, resp)
                elif parsed.path == "/api/cam/latest":
                    with st.lock:
                        if st.cam_call_idx < len(st.cam_responses):
                            item = st.cam_responses[st.cam_call_idx]
                            st.cam_call_idx += 1
                        elif st.cam_responses:
                            item = st.cam_responses[-1]
                        else:
                            item = None
                    if item is None:
                        self.send_response(204)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                    else:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(item)))
                        self.end_headers()
                        self.wfile.write(item)
                else:
                    self._send_json(404, {"ok": False, "error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length) if length > 0 else b""
                if self.path == "/api/mode":
                    obj = json.loads(body.decode("utf-8"))
                    with st.lock:
                        st.last_mode_payload = obj
                        st.mode = obj.get("mode", "idle")
                    self._send_json(200, {"ok": True, "mode": st.mode})
                elif self.path == "/ota":
                    with st.lock:
                        st.ota_uploads.append(body)
                        st.fw_ver = st.ota_next_fw
                        st.ota_slot = st.ota_next_slot
                        st.ota_status_calls_after = 0
                    self._send_json(200, {"ok": True, "rebooting": True})
                else:
                    self._send_json(404, {"ok": False, "error": "not found"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


class TestBenchPC(unittest.TestCase):
    def _real_pos00(self):
        gdir = os.path.join(REPO_DIR, "v2", "person_cnn_accelarator_v2", "golden_output_mem")
        with open(os.path.join(gdir, "real_pos00_in.mem"), encoding="utf-8") as f:
            px = [int(line.strip(), 16) for line in f if line.strip()]
        return gen.pack_4bit(px)

    def test_status_and_stop(self):
        with MockBenchServer() as srv:
            c = bench.BenchClient("127.0.0.1", srv.port)
            st = c.status()
            self.assertEqual(st["fw_ver"], "old-1.0")
            c.stop()
            self.assertEqual(srv.state.last_mode_payload, {"mode": "idle"})

    def test_parse_camb_valid_and_corrupt(self):
        raw = bytes([0x40]) * 19200
        packed = bytes([0x12]) * 2048
        meta = {"seq": 3, "raw_len": 19200, "packed_len": 2048}
        blob = make_camb(meta, raw, packed)
        parsed = bench.parse_camb_payload(blob)
        self.assertEqual(parsed["meta"]["seq"], 3)
        self.assertEqual(parsed["raw"], raw)
        self.assertEqual(parsed["packed64"], packed)

        with self.assertRaises(ValueError):
            bench.parse_camb_payload(b"XXXX" + blob[4:])
        with self.assertRaises(ValueError):
            bench.parse_camb_payload(blob[:-10])
        with self.assertRaises(ValueError):
            bench.parse_camb_payload(b"CAMB" + struct.pack(">I", 500) + b"{}")

        with MockBenchServer() as srv:
            c = bench.BenchClient("127.0.0.1", srv.port)
            self.assertIsNone(c.cam_latest())

    def test_ota_success_waits_for_new_fw_ver_and_valid_state(self):
        with MockBenchServer() as srv, tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tf:
            tf.write(b"\xE9FAKEFW" * 16)
            path = tf.name
        try:
            with MockBenchServer() as srv:
                c = bench.BenchClient("127.0.0.1", srv.port)
                rc = bench.run_ota(c, path, wait_s=5.0, poll_interval_s=0.05)
                self.assertEqual(rc, 0)
                self.assertEqual(len(srv.state.ota_uploads), 1)
                self.assertEqual(srv.state.ota_state, "valid")
                self.assertEqual(srv.state.fw_ver, "new-2.0")
        finally:
            os.unlink(path)

    def test_ota_rollback_or_unchanged_fw_returns_nonzero(self):
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tf:
            tf.write(b"\xE9BADFW" * 16)
            path = tf.name
        try:
            with MockBenchServer() as srv:
                srv.state.ota_next_fw = "old-1.0"
                srv.state.ota_next_state_seq = ["valid"]
                c = bench.BenchClient("127.0.0.1", srv.port)
                rc = bench.run_ota(c, path, wait_s=0.5, poll_interval_s=0.05)
                self.assertNotEqual(rc, 0)
        finally:
            os.unlink(path)

    def test_test1_writes_csv_and_counts_pass_mismatch_retry(self):
        with MockBenchServer() as srv, tempfile.TemporaryDirectory() as td:
            csv_path = os.path.join(td, "t1.csv")
            srv.state.results_pages = [
                {
                    "run_id": 1,
                    "dropped": False,
                    "results": [
                        {"seq": 1, "ts_ms": 100, "kind": "test1", "img_idx": 0, "img_name": "edge00_all_zero",
                         "exp_d": 4832, "exp_person": 0, "got_d": 4832, "got_person": 0,
                         "code": "RUN_OK", "first_code": "RUN_OK", "tries": 1, "tx_ms": 75, "wait_ms": 14,
                         "frame_err": False, "crc_ok": True},
                        {"seq": 2, "ts_ms": 2100, "kind": "test1", "img_idx": 3, "img_name": "real_pos00",
                         "exp_d": 101376, "exp_person": 1, "got_d": 999, "got_person": 0,
                         "code": "RUN_MISMATCH", "first_code": "RUN_MISMATCH", "tries": 1, "tx_ms": 76, "wait_ms": 14,
                         "frame_err": False, "crc_ok": True},
                    ],
                },
                {
                    "run_id": 1,
                    "dropped": False,
                    "results": [
                        {"seq": 3, "ts_ms": 4200, "kind": "test1", "img_idx": 9, "img_name": "rnd00",
                         "exp_d": -48384, "exp_person": 0, "got_d": -48384, "got_person": 0,
                         "code": "RUN_OK", "first_code": "RUN_TIMEOUT", "tries": 2, "tx_ms": 77, "wait_ms": 14,
                         "frame_err": False, "crc_ok": True},
                    ],
                },
            ]
            c = bench.BenchClient("127.0.0.1", srv.port)
            summary = bench.run_test1(c, count=3, csv_path=csv_path, poll_s=0.02)
            self.assertEqual(summary["sent"], 3)
            self.assertEqual(summary["pass"], 2)
            self.assertEqual(summary["fail"], 1)
            self.assertEqual(summary["retried"], 1)
            self.assertEqual(summary["by_code"], {"RUN_OK": 2, "RUN_MISMATCH": 1})
            with open(csv_path, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 3)
            self.assertEqual(list(rows[0].keys()), bench.TEST1_CSV_FIELDS)
            self.assertEqual(srv.state.last_mode_payload, {"mode": "idle"})

    def test_test1_handles_dropped_and_run_id_change(self):
        with MockBenchServer() as srv:
            srv.state.results_pages = [
                {
                    "run_id": 1,
                    "dropped": True,
                    "results": [
                        {"seq": 5, "ts_ms": 500, "kind": "test1", "img_idx": 0, "img_name": "edge00_all_zero",
                         "exp_d": 4832, "exp_person": 0, "got_d": 4832, "got_person": 0,
                         "code": "RUN_OK", "first_code": "RUN_OK", "tries": 1, "tx_ms": 75, "wait_ms": 14,
                         "frame_err": False, "crc_ok": True},
                    ],
                },
                {
                    "run_id": 2,
                    "dropped": False,
                    "results": [
                        {"seq": 1, "ts_ms": 100, "kind": "test1", "img_idx": 9, "img_name": "rnd00",
                         "exp_d": -48384, "exp_person": 0, "got_d": -48384, "got_person": 0,
                         "code": "RUN_OK", "first_code": "RUN_OK", "tries": 1, "tx_ms": 75, "wait_ms": 14,
                         "frame_err": False, "crc_ok": True},
                    ],
                },
            ]
            c = bench.BenchClient("127.0.0.1", srv.port)
            summary = bench.run_test1(c, count=2, poll_s=0.02)
            self.assertEqual(summary["dropped_events"], 1)
            self.assertEqual(summary["run_id_changes"], 1)
            self.assertEqual(summary["sent"], 2)
            self.assertEqual(srv.state.last_mode_payload, {"mode": "idle"})

    def test_test1_keyboard_interrupt_stops_device(self):
        with MockBenchServer() as srv, tempfile.TemporaryDirectory() as td:
            csv_path = os.path.join(td, "t1_int.csv")
            srv.state.results_pages = [
                {
                    "run_id": 1,
                    "dropped": False,
                    "results": [
                        {"seq": 1, "ts_ms": 100, "kind": "test1", "img_idx": 0, "img_name": "edge00_all_zero",
                         "exp_d": 4832, "exp_person": 0, "got_d": 4832, "got_person": 0,
                         "code": "RUN_OK", "first_code": "RUN_OK", "tries": 1, "tx_ms": 75, "wait_ms": 14,
                         "frame_err": False, "crc_ok": True},
                    ],
                },
            ]
            c = bench.BenchClient("127.0.0.1", srv.port)
            with mock.patch("bench.time.sleep", side_effect=KeyboardInterrupt):
                summary = bench.run_test1(c, count=5, csv_path=csv_path, poll_s=0.05)
            self.assertEqual(summary["sent"], 1)
            self.assertEqual(srv.state.last_mode_payload, {"mode": "idle"})
            with open(csv_path, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)

    def test_unpack_and_v2_infer_real_pos00(self):
        packed = self._real_pos00()
        img64 = bench.unpack_packed64(packed)
        self.assertEqual(img64.shape, (64, 64))
        sys.path.insert(0, os.path.join(REPO_DIR, "webcam_opt"))
        from v2_infer import load_weights, forward
        m = load_weights()
        d_pc = int(forward(img64[None, :, :], m)[0])
        self.assertEqual(d_pc, 101376)
        self.assertEqual(int(d_pc > m["T"]), 1)

    def test_test2_match_and_diff_and_204_retry(self):
        packed = self._real_pos00()
        raw = bytes([0x77]) * 19200
        s1 = make_camb(
            {"seq": 1, "ts_ms": 1000, "preproc": "topcut_norm", "code": "RUN_OK", "tries": 1,
             "tx_ms": 78, "wait_ms": 14, "frame_err": False, "crc_ok": True,
             "got_d": 101376, "got_person": 1, "raw_w": 160, "raw_h": 120,
             "raw_len": 19200, "packed_len": 2048},
            raw, packed,
        )
        s2 = make_camb(
            {"seq": 2, "ts_ms": 3000, "preproc": "topcut_norm", "code": "RUN_OK", "tries": 1,
             "tx_ms": 79, "wait_ms": 14, "frame_err": False, "crc_ok": True,
             "got_d": 101377, "got_person": 1, "raw_w": 160, "raw_h": 120,
             "raw_len": 19200, "packed_len": 2048},
            raw, packed,
        )
        with MockBenchServer() as srv, tempfile.TemporaryDirectory() as td:
            srv.state.cam_responses = [None, s1, s2]
            csv_path = os.path.join(td, "t2.csv")
            out_dir = os.path.join(td, "imgs")
            c = bench.BenchClient("127.0.0.1", srv.port)
            summary = bench.run_test2(c, count=2, csv_path=csv_path, save_dir=out_dir, poll_s=0.02)
            self.assertEqual(summary["frames"], 2)
            self.assertEqual(summary["exact_matches"], 1)
            self.assertEqual(summary["diffs"], 1)
            self.assertEqual(summary["last_delta"], 1)
            self.assertTrue(os.path.exists(os.path.join(out_dir, "frame_000001.png")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "frame_000002.png")))
            self.assertTrue(os.path.exists(os.path.join(out_dir, "latest.png")))
            with open(csv_path, encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["delta"], "0")
            self.assertEqual(rows[1]["delta"], "1")

    def test_test2_show_without_cv2_does_not_crash(self):
        packed = self._real_pos00()
        raw = bytes([0x55]) * 19200
        s1 = make_camb(
            {"seq": 1, "ts_ms": 1000, "preproc": "topcut_norm", "code": "RUN_OK", "tries": 1,
             "tx_ms": 78, "wait_ms": 14, "frame_err": False, "crc_ok": True,
             "got_d": 101376, "got_person": 1, "raw_w": 160, "raw_h": 120,
             "raw_len": 19200, "packed_len": 2048},
            raw, packed,
        )
        with MockBenchServer() as srv, tempfile.TemporaryDirectory() as td:
            srv.state.cam_responses = [s1]
            c = bench.BenchClient("127.0.0.1", srv.port)
            summary = bench.run_test2(c, count=1, save_dir=td, show=True, poll_s=0.02)
            self.assertEqual(summary["frames"], 1)
            self.assertTrue(os.path.exists(os.path.join(td, "latest.png")))

    def test_render_side_by_side_dimensions(self):
        from PIL import Image
        raw = bytes([0x33]) * 19200
        img64 = bench.unpack_packed64(self._real_pos00())
        meta = {"seq": 1, "preproc": "topcut_norm", "got_d": 101376, "got_person": 1, "code": "RUN_OK"}
        im = bench.render_side_by_side(raw, img64, meta, 101376, 1)
        self.assertIsInstance(im, Image.Image)
        self.assertEqual(im.mode, "RGB")
        self.assertGreater(im.width, 800)
        self.assertGreater(im.height, 360)


if __name__ == "__main__":
    unittest.main()
