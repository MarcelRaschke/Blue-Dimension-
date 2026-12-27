#!/usr/bin/env python3
"""Self-test: runs the orchestrator against a fake llama.cpp server and a fake TouchDesigner probe."""

import asyncio
import json
import socket
import struct
import tempfile
import threading
import time
import unittest
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import osc_min
import test_orchestrator as orch

STEADY = [1000 / 60]
SPIKY = [1000 / 60] * 59 + [66.7]


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeLlama:
    def __init__(self, delay_s: float = 0.02):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, payload: dict):
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._reply({"status": "ok"})

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                time.sleep(outer.delay_s)
                try:
                    self._reply({"content": "mood: soulful"})
                except OSError:
                    pass

        self.delay_s = delay_s
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class FakeTouchDesigner:
    def __init__(self, listen_port: int, intervals, answer_first=None):
        self.received = Counter()
        self.answer_first = answer_first
        self.answered = 0
        self.intervals = intervals
        self.target = ("127.0.0.1", listen_port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.stop = threading.Event()
        self.threads = [threading.Thread(target=self._rx, daemon=True),
                        threading.Thread(target=self._frames, daemon=True)]
        for t in self.threads:
            t.start()

    def _rx(self):
        while not self.stop.is_set():
            try:
                data, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            for address, args in osc_min.decode_packet(data):
                self.received[address] += 1
                if address == orch.OSC_PING and (self.answer_first is None or self.answered < self.answer_first):
                    self.answered += 1
                    self.out.sendto(osc_min.encode_message(orch.OSC_PONG, args), self.target)

    def _frames(self):
        i = 0
        while not self.stop.is_set():
            interval = self.intervals[i % len(self.intervals)]
            self.out.sendto(osc_min.encode_message(orch.OSC_FRAME, [float(interval)]), self.target)
            i += 1
            time.sleep(0.004)

    def close(self):
        self.stop.set()
        for t in self.threads:
            t.join(timeout=1)
        self.sock.close()
        self.out.close()


class FakeBridge:
    """Stands in for phase-4-tox/osc_bridge.py: counts what the stimulus sends."""

    def __init__(self):
        self.received = Counter()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._rx, daemon=True)
        self.thread.start()

    def _rx(self):
        while not self.stop.is_set():
            try:
                data, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            for address, args in osc_min.decode_packet(data):
                self.received[address] += 1

    def close(self):
        self.stop.set()
        self.thread.join(timeout=1)
        self.sock.close()


class OscCodecTests(unittest.TestCase):
    def test_spec_example(self):
        self.assertEqual(osc_min.encode_message("/foo", [1000]),
                         b"/foo\x00\x00\x00\x00,i\x00\x00\x00\x00\x03\xe8")

    def test_roundtrip(self):
        for length in range(0, 9):
            text = "x" * length
            packet = osc_min.encode_message("/a/b", [7, 2.5, text, True, False, 2**40])
            self.assertEqual(len(packet) % 4, 0)
            (address, args), = osc_min.decode_packet(packet)
            self.assertEqual(address, "/a/b")
            self.assertEqual(args, [7, 2.5, text, True, False, 2**40])

    def test_bundle(self):
        one = osc_min.encode_message("/one", [1])
        two = osc_min.encode_message("/two", ["s"])
        bundle = (osc_min.BUNDLE_TAG + b"\x00" * 8
                  + struct.pack(">i", len(one)) + one + struct.pack(">i", len(two)) + two)
        self.assertEqual(osc_min.decode_packet(bundle), [("/one", [1]), ("/two", ["s"])])

    def test_malformed(self):
        for bad in (b"", b"noslash\x00\x00,\x00\x00\x00", b"/a\x00\x00,i\x00\x00\x00"):
            with self.assertRaises(ValueError):
                osc_min.decode_packet(bad)


class HelperTests(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        self.assertEqual(orch.percentile([4, 1, 3, 2], 50), 2)
        self.assertEqual(orch.percentile(list(range(1, 101)), 95), 95)
        self.assertIsNone(orch.percentile([], 50))

    def test_dropped_frames(self):
        self.assertEqual(orch.count_dropped_frames([1000 / 60, 33.4, 50.0, 26.0], 1000 / 60), 4)

    def test_profile_interpolation(self):
        energy, centroid, mood = orch.profile_at(0.0)
        self.assertEqual((energy, centroid, mood), (40.0, 2000.0, "balanced"))
        energy, _, mood = orch.profile_at(0.1)
        self.assertAlmostEqual(energy, 50.0)
        self.assertEqual(mood, "balanced")
        self.assertEqual(orch.profile_at(1.0)[0], 50.0)

    def test_http_rejects_non_http_schemes(self):
        for url in ("file:///etc/passwd", "ftp://127.0.0.1/x", "gopher://127.0.0.1", "127.0.0.1:8001/health"):
            with self.assertRaises(ValueError, msg=url):
                orch._http("GET", url, None, 1.0)
        cfg = orch.Config(llm_url="file:///etc/passwd")
        self.assertFalse(asyncio.run(orch.llm_is_healthy(cfg)))
        self.assertEqual(asyncio.run(orch.llm_request(cfg, 50.0)), (None, "bad_response"))

    def test_verdict(self):
        ok = orch.check("a", "pass", 1, 1, True)
        info_fail = orch.check("b", "fail", 1, 1, False)
        missing = orch.check("c", "not_measured", None, 1, True)
        failed = orch.check("d", "fail", 1, 1, True)
        self.assertEqual(orch.verdict([ok, info_fail]), "PASS")
        self.assertEqual(orch.verdict([ok, missing]), "INCOMPLETE")
        self.assertEqual(orch.verdict([ok, missing, failed]), "FAIL")


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.report_dir = Path(tmp.name)
        self.listen_port = free_udp_port()
        self.bridge = FakeBridge()
        self.addCleanup(self.bridge.close)

    def cfg(self, llm_url, td_port, **overrides):
        values = dict(duration_s=2.0, llm_url=llm_url, llm_interval_s=0.3, td_port=td_port,
                      listen_port=self.listen_port, bridge_port=self.bridge.port, ping_hz=20,
                      skip_thermal=True, handshake_s=3.0, report_dir=self.report_dir)
        values.update(overrides)
        return orch.Config(**values)

    def start(self, llm_delay=0.02, intervals=STEADY, answer_first=None):
        llm = FakeLlama(llm_delay)
        self.addCleanup(llm.close)
        td = FakeTouchDesigner(self.listen_port, intervals, answer_first)
        self.addCleanup(td.close)
        return llm, td

    def run_cfg(self, cfg):
        metrics, checks, duration, _ = asyncio.run(orch.run_test(cfg))
        return metrics, {c["name"]: c for c in checks}, orch.verdict(checks)

    def test_healthy_system_passes(self):
        llm, td = self.start()
        metrics, checks, result = self.run_cfg(self.cfg(f"http://127.0.0.1:{llm.port}", td.port))
        self.assertEqual(result, "PASS", checks)
        self.assertGreater(self.bridge.received["/djjj/ai/energy"], 30)
        for address in ("/djjj/ai/key", "/djjj/ai/bpm", "/djjj/ai/mood", "/djjj/ai/sonic_descriptor",
                        "/djjj/ai/spectral_centroid", "/djjj/ai/source"):
            self.assertGreater(self.bridge.received[address], 30, address)
        self.assertEqual(td.received["/djjj/ai/energy"], 0)
        self.assertGreater(len(metrics.rtts_ms), 20)
        self.assertGreaterEqual(metrics.llm_requests, 4)
        self.assertEqual(metrics.llm_fallbacks, 0)

    def test_cli_writes_report_and_exit_code(self):
        llm, td = self.start()
        code = orch.main([
            "--duration", "2", "--llm-url", f"http://127.0.0.1:{llm.port}", "--llm-interval", "0.3",
            "--td-port", str(td.port), "--listen-port", str(self.listen_port),
            "--bridge-port", str(self.bridge.port), "--ping-hz", "20",
            "--skip-thermal", "--handshake-s", "3", "--report-dir", str(self.report_dir),
        ])
        self.assertEqual(code, 0)
        (report_file,) = self.report_dir.glob("test_*_report.json")
        report = json.loads(report_file.read_text())
        self.assertEqual(report["verdict"], "PASS")
        self.assertTrue(report["validated"])
        self.assertGreater(report["total_frames"], 100)

    def test_slow_llm_fails_fallback_check(self):
        llm, td = self.start(llm_delay=0.8)
        metrics, checks, result = self.run_cfg(self.cfg(f"http://127.0.0.1:{llm.port}", td.port))
        self.assertEqual(checks["llm_fallback_pct"]["status"], "fail")
        self.assertEqual(metrics.llm_failures.get("timeout"), metrics.llm_requests)
        self.assertEqual(result, "FAIL")

    def test_frame_spikes_fail_frame_checks(self):
        llm, td = self.start(intervals=SPIKY)
        _, checks, result = self.run_cfg(self.cfg(f"http://127.0.0.1:{llm.port}", td.port))
        self.assertEqual(checks["frame_rate_fps"]["status"], "fail")
        self.assertEqual(checks["frame_drop_pct"]["status"], "fail")
        self.assertEqual(result, "FAIL")

    def test_osc_loss_detected(self):
        llm, td = self.start(answer_first=1)
        _, checks, result = self.run_cfg(self.cfg(f"http://127.0.0.1:{llm.port}", td.port))
        self.assertEqual(checks["osc_loss_pct"]["status"], "fail")
        self.assertEqual(result, "FAIL")

    def test_missing_probe_aborts(self):
        llm = FakeLlama()
        self.addCleanup(llm.close)
        cfg = self.cfg(f"http://127.0.0.1:{llm.port}", free_udp_port(), handshake_s=1.0)
        with self.assertRaisesRegex(orch.PreflightError, "TouchDesigner probe not detected"):
            asyncio.run(orch.run_test(cfg))

    def test_llm_down_aborts(self):
        _, td = self.start()
        cfg = self.cfg(f"http://127.0.0.1:{free_tcp_port()}", td.port)
        with self.assertRaisesRegex(orch.PreflightError, "llama.cpp not healthy"):
            asyncio.run(orch.run_test(cfg))

    def test_offline_llm_is_not_required(self):
        _, td = self.start()
        cfg = self.cfg(f"http://127.0.0.1:{free_tcp_port()}", td.port, allow_offline_llm=True)
        metrics, checks, result = self.run_cfg(cfg)
        self.assertEqual(metrics.llm_requests, 0)
        self.assertEqual(checks["llm_fallback_pct"]["status"], "not_measured")
        self.assertFalse(checks["llm_fallback_pct"]["required"])
        self.assertEqual(result, "PASS")


if __name__ == "__main__":
    unittest.main(verbosity=2)
