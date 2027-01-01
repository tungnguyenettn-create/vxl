#!/usr/bin/env python3
"""Local HTTP live viewer for ESP32-CAM + FPGA Test 2 results (zero reflash needed).

Connects to the ESP32-CAM HTTP API (`http://<esp-ip>/api/cam/latest`), runs
bit-exact `webcam_opt/v2_infer.py` cross-check on the PC, and serves a live
browser dashboard at http://127.0.0.1:8080.
"""
import argparse
import io
import json
import os
import signal
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bench  # noqa: E402

HTML_PAGE = """<!doctype html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP32-CAM + FPGA Live Viewer</title>
<style>
  :root {
    --bg:#0b1929; --card:#102a43; --border:#243b53; --text:#f0f4f8;
    --muted:#9fb3c8; --teal:#14b8a6; --ok:#22c55e; --bad:#ef4444; --warn:#f59e0b;
  }
  * { box-sizing:border-box; }
  body { margin:0; padding:18px; font-family:system-ui,-apple-system,Segoe UI,sans-serif; background:var(--bg); color:var(--text); }
  .wrap { max-width:1040px; margin:0 auto; }
  header { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; margin-bottom:14px; }
  h1 { margin:0; font-size:20px; letter-spacing:0.2px; }
  .sub { color:var(--muted); font-size:13px; margin-top:2px; }
  .badge { padding:7px 16px; border-radius:999px; font-weight:700; font-size:15px; background:var(--card); border:1px solid var(--border); }
  .badge.person { background:#14532d; border-color:var(--ok); color:#bbf7d0; }
  .badge.noperson { background:#1e293b; border-color:#475569; color:#cbd5e1; }
  .badge.err { background:#7f1d1d; border-color:var(--bad); color:#fecaca; }
  .card { background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px; margin-bottom:14px; }
  .img-box { text-align:center; background:#07131f; border-radius:8px; padding:8px; min-height:220px; display:flex; align-items:center; justify-content:center; }
  img { max-width:100%; height:auto; border-radius:6px; image-rendering:pixelated; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(145px,1fr)); gap:10px; margin-top:12px; }
  .kpi { background:#0c2238; border:1px solid var(--border); border-radius:8px; padding:9px 11px; }
  .kpi .k { font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:0.4px; }
  .kpi .v { font-size:18px; font-weight:700; margin-top:2px; font-variant-numeric:tabular-nums; }
  .controls { display:flex; flex-wrap:wrap; align-items:center; gap:10px; }
  select, button { background:#0c2238; color:var(--text); border:1px solid var(--border); border-radius:6px; padding:7px 11px; font-size:13px; cursor:pointer; }
  button.primary { background:var(--teal); color:#042f2e; border-color:var(--teal); font-weight:700; }
  button.danger { background:#7f1d1d; border-color:var(--bad); }
  table { width:100%; border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; }
  th, td { text-align:left; padding:6px 8px; border-bottom:1px solid #1d354d; }
  th { color:var(--muted); font-weight:600; font-size:12px; }
  .ok { color:#86efac; font-weight:600; }
  .bad { color:#fca5a5; font-weight:600; }
  .warn { color:#fde68a; font-weight:600; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>ESP32-CAM + FPGA <code>person_cnn_top</code> (v2) — Live Viewer</h1>
      <div class="sub" id="sub">Đang kết nối ESP32-CAM...</div>
    </div>
    <div id="verdict" class="badge">CHỜ KHUNG ĐẦU...</div>
  </header>

  <div class="card">
    <div class="img-box">
      <img id="frame" alt="Chờ khung camera..." style="display:none">
      <span id="placeholder" style="color:var(--muted)">Đang chờ khung đầu tiên từ ESP32-CAM...</span>
    </div>
    <div class="grid">
      <div class="kpi"><div class="k">FPGA D</div><div class="v" id="k_df">-</div></div>
      <div class="kpi"><div class="k">PC v2_infer D</div><div class="v" id="k_dp">-</div></div>
      <div class="kpi"><div class="k">Delta (Match)</div><div class="v" id="k_delta">-</div></div>
      <div class="kpi"><div class="k">Mã / Retry</div><div class="v" id="k_code">-</div></div>
      <div class="kpi"><div class="k">TX / Wait (ms)</div><div class="v" id="k_time">-</div></div>
      <div class="kpi"><div class="k">OK / Match / Err</div><div class="v" id="k_cnt">0 / 0 / 0</div></div>
    </div>
  </div>

  <div class="card controls">
    <label>Tiền xử lý:
      <select id="sel_preproc">
        <option value="topcut_norm">topcut_norm (cắt trần 35% + norm)</option>
        <option value="baseline">baseline (nguyên khung 4:3)</option>
      </select>
    </label>
    <label>Chu kỳ:
      <select id="sel_interval">
        <option value="500">0.5 s</option>
        <option value="1000">1.0 s</option>
        <option value="2000" selected>2.0 s</option>
        <option value="3000">3.0 s</option>
      </select>
    </label>
    <button class="primary" onclick="applyCfg(true)">Áp dụng / Tiếp tục</button>
    <button class="danger" onclick="applyCfg(false)">Tạm dừng (Idle)</button>
    <span id="cfg_msg" style="color:var(--muted);font-size:12px;"></span>
  </div>

  <div class="card">
    <div style="font-weight:700;margin-bottom:8px;">20 khung gần nhất (T = 12912)</div>
    <div style="overflow-x:auto">
      <table>
        <thead><tr><th>#seq</th><th>Trạng thái</th><th>FPGA D</th><th>PC D</th><th>Delta</th><th>Person</th><th>TX/Wait</th><th>Tries</th><th>Preproc</th></tr></thead>
        <tbody id="hist"></tbody>
      </table>
    </div>
  </div>
</div>

<script>
let lastSeq = -1;
async function applyCfg(active) {
  const preproc = document.getElementById('sel_preproc').value;
  const interval_ms = parseInt(document.getElementById('sel_interval').value, 10);
  const msg = document.getElementById('cfg_msg');
  msg.textContent = 'Đang gửi...';
  try {
    const r = await fetch('/config', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(active ? {mode:'test2', preproc, interval_ms} : {mode:'idle'})
    });
    const j = await r.json();
    msg.textContent = j.ok ? (active ? 'Đã cập nhật' : 'Đã tạm dừng') : ('Lỗi: ' + j.error);
  } catch (e) {
    msg.textContent = 'Lỗi kết nối: ' + e;
  }
}

async function poll() {
  try {
    const r = await fetch('/state.json', {cache: 'no-store'});
    const s = await r.json();
    document.getElementById('sub').textContent =
      `ESP32: ${s.esp_host} | mode=${s.active_mode} | preproc=${s.preproc} | interval=${s.interval_ms}ms | last_err=${s.last_err || 'none'}`;
    document.getElementById('k_cnt').textContent = `${s.stats.ok} / ${s.stats.match} / ${s.stats.err}`;

    if (s.latest) {
      const l = s.latest;
      if (l.seq !== lastSeq) {
        lastSeq = l.seq;
        const im = document.getElementById('frame');
        im.src = `/latest.png?seq=${l.seq}&t=${Date.now()}`;
        im.style.display = 'block';
        document.getElementById('placeholder').style.display = 'none';
      }
      document.getElementById('k_df').textContent = l.got_d;
      document.getElementById('k_dp').textContent = l.d_pc;
      const de = document.getElementById('k_delta');
      de.textContent = l.code === 'RUN_OK' ? (l.delta === 0 ? '0 (MATCH)' : `${l.delta >= 0 ? '+' : ''}${l.delta}`) : 'N/A';
      de.className = 'v ' + (l.code === 'RUN_OK' && l.delta === 0 ? 'ok' : 'bad');
      const ce = document.getElementById('k_code');
      ce.textContent = `${l.code} (x${l.tries})`;
      ce.className = 'v ' + (l.code === 'RUN_OK' ? 'ok' : 'warn');
      document.getElementById('k_time').textContent = `${l.tx_ms} / ${l.wait_ms}`;

      const vb = document.getElementById('verdict');
      if (l.code !== 'RUN_OK') {
        vb.textContent = `LỖI SPI: ${l.code}`;
        vb.className = 'badge err';
      } else if (l.got_person) {
        vb.textContent = `CÓ NGƯỜI (D=${l.got_d})`;
        vb.className = 'badge person';
      } else {
        vb.textContent = `KHÔNG NGƯỜI (D=${l.got_d})`;
        vb.className = 'badge noperson';
      }
    }

    const tbody = document.getElementById('hist');
    tbody.innerHTML = (s.history || []).map(h => {
      const cls = h.code === 'RUN_OK' ? (h.delta === 0 ? 'ok' : 'bad') : 'warn';
      const ptxt = h.code === 'RUN_OK' ? (h.got_person ? 'YES (1)' : 'no (0)') : '-';
      return `<tr>
        <td>#${h.seq}</td>
        <td class="${cls}">${h.code}</td>
        <td>${h.got_d}</td>
        <td>${h.d_pc}</td>
        <td class="${h.delta===0 && h.code==='RUN_OK' ? 'ok' : 'bad'}">${h.code==='RUN_OK' ? (h.delta>=0?'+':'')+h.delta : '-'}</td>
        <td>${ptxt}</td>
        <td>${h.tx_ms}/${h.wait_ms} ms</td>
        <td>${h.tries}</td>
        <td>${h.preproc}</td>
      </tr>`;
    }).join('');
  } catch (e) {
    document.getElementById('sub').textContent = 'Mất kết nối tới server viewer: ' + e;
  }
}

setInterval(poll, 400);
poll();
</script>
</body>
</html>
"""


class LiveState:
    def __init__(self, esp_host: str, preproc: str, interval_ms: int):
        self.lock = threading.Lock()
        self.esp_host = esp_host
        self.active_mode = "test2"
        self.preproc = preproc
        self.interval_ms = interval_ms
        self.latest = None
        self.latest_png = None
        self.history = deque(maxlen=20)
        self.stats = {"ok": 0, "match": 0, "err": 0}
        self.last_err = ""
        self.stop_ev = threading.Event()
        self.last_seq = -1


def poller_loop(client: bench.BenchClient, state: LiveState):
    model, forward_fn = bench._load_v2_infer()
    try:
        client.set_mode({
            "mode": "test2",
            "interval_ms": state.interval_ms,
            "preproc": state.preproc,
        })
    except Exception as exc:
        with state.lock:
            state.last_err = f"start test2 failed: {exc}"

    while not state.stop_ev.is_set():
        with state.lock:
            active = (state.active_mode == "test2")
        if not active:
            time.sleep(0.25)
            continue

        try:
            snap = client.cam_latest()
        except Exception as exc:
            with state.lock:
                state.last_err = str(exc)
            time.sleep(0.5)
            continue

        if snap is None:
            time.sleep(0.25)
            continue

        meta = snap["meta"]
        seq = int(meta.get("seq", 0))
        with state.lock:
            if seq == state.last_seq:
                time.sleep(0.25)
                continue
            state.last_seq = seq

        img64 = bench.unpack_packed64(snap["packed64"])
        d_pc = int(forward_fn(img64[None, :, :], model)[0])
        person_pc = 1 if d_pc > int(model["T"]) else 0
        got_d = int(meta.get("got_d", 0))
        got_p = int(meta.get("got_person", 0))
        code = meta.get("code", "UNKNOWN")
        delta = got_d - d_pc

        im = bench.render_side_by_side(snap["raw"], img64, meta, d_pc, person_pc)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        png_bytes = buf.getvalue()

        entry = {
            "seq": seq,
            "ts_ms": meta.get("ts_ms", 0),
            "preproc": meta.get("preproc", state.preproc),
            "code": code,
            "tries": int(meta.get("tries", 0)),
            "tx_ms": int(meta.get("tx_ms", 0)),
            "wait_ms": int(meta.get("wait_ms", 0)),
            "got_d": got_d,
            "got_person": got_p,
            "d_pc": d_pc,
            "person_pc": person_pc,
            "delta": delta,
        }
        with state.lock:
            state.latest = entry
            state.latest_png = png_bytes
            state.history.appendleft(entry)
            if code == "RUN_OK":
                state.stats["ok"] += 1
                if delta == 0:
                    state.stats["match"] += 1
            else:
                state.stats["err"] += 1
            state.last_err = "" if code == "RUN_OK" else f"seq={seq} {code}"

        time.sleep(0.2)


def make_handler(client: bench.BenchClient, state: LiveState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send(self, code: int, ctype: str, data: bytes):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/" or path == "/index.html":
                self._send(200, "text/html; charset=utf-8", HTML_PAGE.encode("utf-8"))
                return
            if path == "/state.json":
                with state.lock:
                    payload = {
                        "esp_host": state.esp_host,
                        "active_mode": state.active_mode,
                        "preproc": state.preproc,
                        "interval_ms": state.interval_ms,
                        "latest": state.latest,
                        "stats": dict(state.stats),
                        "last_err": state.last_err,
                        "history": list(state.history),
                    }
                self._send(200, "application/json", json.dumps(payload).encode("utf-8"))
                return
            if path == "/latest.png":
                with state.lock:
                    png = state.latest_png
                if png is None:
                    self._send(204, "image/png", b"")
                else:
                    self._send(200, "image/png", png)
                return
            self._send(404, "text/plain", b"not found")

        def do_POST(self):
            if self.path != "/config":
                self._send(404, "application/json", b'{"ok":false,"error":"not found"}')
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                obj = json.loads(self.rfile.read(length).decode("utf-8"))
                mode = obj.get("mode", "test2")
                if mode == "idle":
                    client.stop()
                    with state.lock:
                        state.active_mode = "idle"
                elif mode == "test2":
                    preproc = obj.get("preproc", state.preproc)
                    interval_ms = int(obj.get("interval_ms", state.interval_ms))
                    client.set_mode({"mode": "test2", "preproc": preproc, "interval_ms": interval_ms})
                    with state.lock:
                        state.active_mode = "test2"
                        state.preproc = preproc
                        state.interval_ms = interval_ms
                        state.last_seq = -1
                else:
                    raise ValueError(f"unsupported mode: {mode}")
                self._send(200, "application/json", b'{"ok":true}')
            except Exception as exc:
                self._send(400, "application/json", json.dumps({"ok": False, "error": str(exc)}).encode("utf-8"))

    return Handler


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Live HTTP viewer for ESP32-CAM + FPGA Test 2")
    ap.add_argument("--host", required=True, help="ESP32-CAM IP")
    ap.add_argument("--bind", default="127.0.0.1", help="HTTP bind address (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8080, help="HTTP port (default 8080)")
    ap.add_argument("--interval-ms", type=int, default=2000)
    ap.add_argument("--preproc", choices=["topcut_norm", "baseline"], default="topcut_norm")
    args = ap.parse_args(argv)

    client = bench.BenchClient(args.host)
    state = LiveState(args.host, args.preproc, args.interval_ms)
    httpd = ThreadingHTTPServer((args.bind, args.port), make_handler(client, state))

    def _shutdown(signum, frame):
        state.stop_ev.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    th = threading.Thread(target=poller_loop, args=(client, state), daemon=True)
    th.start()

    print(f"Live viewer running at http://{args.bind}:{args.port}  (ESP32-CAM: {args.host})", flush=True)
    try:
        httpd.serve_forever()
    finally:
        state.stop_ev.set()
        httpd.server_close()
        th.join(timeout=2)
        try:
            client.stop()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
