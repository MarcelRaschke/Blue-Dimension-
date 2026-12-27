#!/usr/bin/env python3
"""
Integration test orchestrator for Phase 3D + 4A + 4B + 4C at 60 Hz.

Measures against the real system (no simulated latencies):
  - Phase 4A LLM: POST /completion against llama.cpp, 500 ms timeout, fallback rate
  - OSC path: ping/pong round trip to the TouchDesigner probe, packet loss
  - Frame timing: per-frame intervals reported by the TouchDesigner probe
  - Phase 4B/4C stages: optional per-stage GPU times reported by the probe
  - GPU: temperature and memory via nvidia-smi / rocm-smi

The orchestrator also plays the role of Phase 4A and streams synthetic
/djjj/ai/* features to phase-4-tox/osc_bridge.py (port 8000), which forwards
them to TouchDesigner, so the render load is realistic. Pings go directly to
TouchDesigner (port 9000); the bridge hop is therefore not part of the RTT.

Exit codes: 0 = all required checks passed, 1 = a required check failed,
2 = incomplete (setup problem or a required check could not be measured).
"""

import argparse
import asyncio
import json
import logging
import math
import platform
import subprocess
import sys
import time
import http.client
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import osc_min

logger = logging.getLogger("integration-test")

OSC_PING = "/djjj/test/ping"
OSC_PONG = "/djjj/test/pong"
OSC_FRAME = "/djjj/perf/frame_ms"
OSC_STAGE = "/djjj/perf/stage"

STAGE_TARGETS_MS = {"particles": 1.0, "density": 0.5, "raymarch": 2.0, "composite": 0.5}

# (fraction of run, energy 0-100, spectral centroid Hz, mood), see test_audio_sources.md
FEATURE_PROFILE = [
    (0.0, 40.0, 2000.0, "balanced"),
    (0.2, 60.0, 4000.0, "energetic_techno"),
    (0.5, 80.0, 6000.0, "bright_energetic"),
    (0.6, 30.0, 1500.0, "hypnotic_deep"),
    (0.8, 70.0, 5000.0, "soulful"),
    (1.0, 50.0, 3000.0, "balanced"),
]


class PreflightError(Exception):
    """Setup problem found before the measurement started."""


@dataclass
class Config:
    duration_s: float = 300.0
    target_fps: float = 60.0
    llm_url: str = "http://127.0.0.1:8001"
    llm_timeout_ms: float = 500.0
    llm_interval_s: float = 2.0
    allow_offline_llm: bool = False
    td_host: str = "127.0.0.1"
    td_port: int = 9000
    listen_host: str = "127.0.0.1"
    listen_port: int = 9001
    bridge_host: str = "127.0.0.1"
    bridge_port: int = 8000
    ping_hz: float = 10.0
    stimulus: bool = True
    skip_thermal: bool = False
    min_fps: float = 59.5
    max_drop_pct: float = 1.0
    max_thermal_c: float = 85.0
    max_fallback_pct: float = 5.0
    max_osc_loss_pct: float = 1.0
    max_osc_rtt_p95_ms: Optional[float] = None
    handshake_s: float = 10.0
    report_dir: Path = field(default_factory=lambda: Path(__file__).parent / "reports")

    @property
    def target_frame_ms(self) -> float:
        return 1000.0 / self.target_fps

    @property
    def osc_rtt_limit_ms(self) -> float:
        if self.max_osc_rtt_p95_ms is not None:
            return self.max_osc_rtt_p95_ms
        return 2 * self.target_frame_ms


def percentile(values: List[float], pct: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def summarize(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {"count": 0}
    return {
        "count": len(values),
        "min": round(min(values), 3),
        "mean": round(sum(values) / len(values), 3),
        "p50": round(percentile(values, 50), 3),
        "p95": round(percentile(values, 95), 3),
        "p99": round(percentile(values, 99), 3),
        "max": round(max(values), 3),
    }


class Metrics:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.bad_packets = 0
        self.frame_intervals_ms: List[float] = []
        self.last_frame_rx: Optional[float] = None
        self.stage_ms: Dict[str, List[float]] = {}
        self.ping_sent: Dict[int, float] = {}
        self.pongs = 0
        self.rtts_ms: List[float] = []
        self.llm_latencies_ms: List[float] = []
        self.llm_requests = 0
        self.llm_fallbacks = 0
        self.llm_failures: Dict[str, int] = {}
        self.llm_last_ok = False
        self.gpu_temps_c: List[float] = []
        self.gpu_mem_mb: List[float] = []

    def on_pong(self, seq: int, now: float) -> None:
        sent = self.ping_sent.get(seq)
        if sent is None:
            return
        self.pongs += 1
        self.rtts_ms.append((now - sent) * 1000)
        del self.ping_sent[seq]

    def on_frame(self, interval_ms: float, now: float) -> None:
        self.frame_intervals_ms.append(interval_ms)
        self.last_frame_rx = now

    def on_stage(self, name: str, ms: float) -> None:
        self.stage_ms.setdefault(name, []).append(ms)


class ProbeProtocol(asyncio.DatagramProtocol):
    """Receives pong, frame and stage messages from the TouchDesigner probe."""

    def __init__(self, metrics: Metrics) -> None:
        self.metrics = metrics

    def datagram_received(self, data: bytes, addr: Tuple[str, int]) -> None:
        now = time.perf_counter()
        try:
            for address, args in osc_min.decode_packet(data):
                if address == OSC_PONG:
                    self.metrics.on_pong(int(args[0]), now)
                elif address == OSC_FRAME:
                    self.metrics.on_frame(float(args[0]), now)
                elif address == OSC_STAGE:
                    self.metrics.on_stage(str(args[0]), float(args[1]))
        except (ValueError, IndexError, TypeError):
            self.metrics.bad_packets += 1


def profile_at(fraction: float) -> Tuple[float, float, str]:
    fraction = min(max(fraction, 0.0), 1.0)
    for (f0, e0, c0, mood), (f1, e1, c1, _) in zip(FEATURE_PROFILE, FEATURE_PROFILE[1:]):
        if fraction <= f1:
            t = (fraction - f0) / (f1 - f0)
            return e0 + (e1 - e0) * t, c0 + (c1 - c0) * t, mood
    _, energy, centroid, mood = FEATURE_PROFILE[-1]
    return energy, centroid, mood


def sample_gpu() -> Optional[Dict[str, Optional[float]]]:
    """Blocking GPU query; call via asyncio.to_thread."""
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu,memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
        )
        if result.returncode == 0 and result.stdout.strip():
            rows = [line.split(",") for line in result.stdout.strip().splitlines()]
            return {
                "temp_c": max(float(r[0]) for r in rows),
                "mem_mb": max(float(r[1]) for r in rows),
            }
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass

    try:
        result = subprocess.run(["rocm-smi", "--showtemp"], capture_output=True, text=True, timeout=2)
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                if "Temperature" in line:
                    return {"temp_c": float(line.split(":")[-1].split()[0]), "mem_mb": None}
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return None


def _http(method: str, url: str, payload: Optional[dict], timeout_s: float) -> Tuple[int, bytes]:
    """HTTP(S) request via http.client, which cannot open file:// or other schemes.

    Returns (status, body) for any HTTP status; network failures raise OSError,
    protocol failures http.client.HTTPException, an unusable URL ValueError.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"unsupported URL (need http:// or https://): {url!r}")
    connection_class = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_class(parts.hostname, parts.port, timeout=timeout_s)
    try:
        body = json.dumps(payload).encode() if payload is not None else None
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        connection.request(method, target, body=body, headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


async def llm_is_healthy(cfg: Config) -> bool:
    try:
        status, _ = await asyncio.wait_for(
            asyncio.to_thread(_http, "GET", f"{cfg.llm_url}/health", None, 2.0), timeout=3.0
        )
        return status == 200
    except (asyncio.TimeoutError, OSError, ValueError, http.client.HTTPException):
        return False


def build_prompt(energy: float) -> str:
    return (
        "Track: Test – Synthetic 120 BPM\n"
        f"Key: A | BPM: 120 | Energy: {energy:.0f}/100 | Bar: 16\n\n"
        "Assess the vibe in one phrase:\n"
        "mood: [energetic_techno|hypnotic_deep|soulful|melodic|minimal|peak_time]\n"
        "sonic_desc: [2–3 words]\n\n"
        "Answer:"
    )


async def llm_request(cfg: Config, energy: float) -> Tuple[Optional[float], Optional[str]]:
    """One Phase 4A style inference. Returns (latency_ms, None) or (None, failure_reason)."""
    payload = {
        "prompt": build_prompt(energy),
        "n_predict": 50,
        "temperature": 0.3,
        "top_p": 0.95,
        "stop": ["\n"],
    }
    timeout_s = cfg.llm_timeout_ms / 1000
    started = time.perf_counter()
    try:
        status, body = await asyncio.wait_for(
            asyncio.to_thread(_http, "POST", f"{cfg.llm_url}/completion", payload, timeout_s),
            timeout=timeout_s,
        )
        if status != 200:
            return None, f"http_{status}"
        if "content" not in json.loads(body):
            return None, "bad_response"
    except (asyncio.TimeoutError, TimeoutError):
        return None, "timeout"
    except ConnectionError:
        return None, "connection"
    except (ValueError, http.client.HTTPException):
        return None, "bad_response"
    except OSError:
        return None, "connection"
    return (time.perf_counter() - started) * 1000, None


async def _sleep_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=max(seconds, 0))
    except (asyncio.TimeoutError, TimeoutError):
        pass


async def llm_loop(cfg: Config, metrics: Metrics, stop: asyncio.Event, t_start: float) -> None:
    while not stop.is_set():
        started = time.perf_counter()
        energy, _, _ = profile_at((started - t_start) / cfg.duration_s)
        latency_ms, reason = await llm_request(cfg, energy)
        metrics.llm_requests += 1
        if reason is None:
            metrics.llm_latencies_ms.append(latency_ms)
            metrics.llm_last_ok = True
        else:
            metrics.llm_fallbacks += 1
            metrics.llm_failures[reason] = metrics.llm_failures.get(reason, 0) + 1
            metrics.llm_last_ok = False
        await _sleep_or_stop(stop, cfg.llm_interval_s - (time.perf_counter() - started))


async def stimulus_loop(cfg: Config, metrics: Metrics, tx: asyncio.DatagramTransport,
                        stop: asyncio.Event, t_start: float) -> None:
    period = 1 / 30
    next_tick = time.perf_counter()
    while not stop.is_set():
        energy, centroid, mood = profile_at((time.perf_counter() - t_start) / cfg.duration_s)
        for address, args in (
            ("/djjj/ai/key", ["A"]),
            ("/djjj/ai/bpm", [120.0]),
            ("/djjj/ai/energy", [energy]),
            ("/djjj/ai/mood", [mood]),
            ("/djjj/ai/sonic_descriptor", ["rolling deep groove"]),
            ("/djjj/ai/spectral_centroid", [centroid]),
            ("/djjj/ai/source", ["llm" if metrics.llm_last_ok else "heuristic"]),
        ):
            tx.sendto(osc_min.encode_message(address, args))
        next_tick += period
        await _sleep_or_stop(stop, next_tick - time.perf_counter())


async def ping_loop(cfg: Config, metrics: Metrics, tx: asyncio.DatagramTransport,
                    stop: asyncio.Event, first_seq: int) -> None:
    period = 1 / cfg.ping_hz
    seq = first_seq
    next_tick = time.perf_counter()
    while not stop.is_set():
        metrics.ping_sent[seq] = time.perf_counter()
        tx.sendto(osc_min.encode_message(OSC_PING, [seq]))
        seq += 1
        next_tick += period
        await _sleep_or_stop(stop, next_tick - time.perf_counter())


async def gpu_loop(metrics: Metrics, stop: asyncio.Event) -> None:
    while not stop.is_set():
        sample = await asyncio.to_thread(sample_gpu)
        if sample:
            metrics.gpu_temps_c.append(sample["temp_c"])
            if sample["mem_mb"] is not None:
                metrics.gpu_mem_mb.append(sample["mem_mb"])
            if sample["temp_c"] > 80:
                logger.warning("GPU temperature %.0f °C", sample["temp_c"])
        await _sleep_or_stop(stop, 1.0)


async def progress_loop(metrics: Metrics, stop: asyncio.Event, t_start: float) -> None:
    while not stop.is_set():
        await _sleep_or_stop(stop, 5.0)
        if stop.is_set():
            return
        frames = len(metrics.frame_intervals_ms)
        total_ms = sum(metrics.frame_intervals_ms)
        fps = frames / (total_ms / 1000) if total_ms else 0.0
        p50 = percentile(metrics.rtts_ms, 50)
        logger.info(
            "[%3.0fs] frames=%d fps=%.1f | osc rtt p50=%s ms, pongs=%d | llm ok=%d fallback=%d",
            time.perf_counter() - t_start, frames, fps,
            f"{p50:.1f}" if p50 is not None else "-", metrics.pongs,
            metrics.llm_requests - metrics.llm_fallbacks, metrics.llm_fallbacks,
        )


def count_dropped_frames(intervals_ms: List[float], target_ms: float) -> int:
    return sum(max(0, int(dt / target_ms + 0.5) - 1) for dt in intervals_ms)


def check(name: str, status: str, value: Any, threshold: Any, required: bool, detail: str = "") -> dict:
    return {"name": name, "status": status, "value": value, "threshold": threshold,
            "required": required, "detail": detail}


def evaluate(metrics: Metrics, cfg: Config, ended_at: float) -> List[dict]:
    checks: List[dict] = []
    target_ms = cfg.target_frame_ms

    intervals = metrics.frame_intervals_ms
    if intervals:
        total_ms = sum(intervals)
        fps = len(intervals) / (total_ms / 1000)
        dropped = count_dropped_frames(intervals, target_ms)
        drop_pct = dropped / (len(intervals) + dropped) * 100
        alive = metrics.last_frame_rx is not None and ended_at - metrics.last_frame_rx <= 1.0
        checks.append(check("frame_rate_fps", "pass" if fps >= cfg.min_fps else "fail",
                            round(fps, 2), f">= {cfg.min_fps}", True))
        checks.append(check("frame_drop_pct", "pass" if drop_pct <= cfg.max_drop_pct else "fail",
                            round(drop_pct, 3), f"<= {cfg.max_drop_pct}", True,
                            f"{dropped} dropped of {len(intervals) + dropped} expected frames"))
        checks.append(check("frame_stream_alive", "pass" if alive else "fail", alive, True, True,
                            "probe still sending at the end of the run"))
    else:
        for name, threshold in (("frame_rate_fps", f">= {cfg.min_fps}"),
                                ("frame_drop_pct", f"<= {cfg.max_drop_pct}"),
                                ("frame_stream_alive", True)):
            checks.append(check(name, "not_measured", None, threshold, True, "no frame messages received"))

    llm_required = not cfg.allow_offline_llm
    if metrics.llm_requests:
        pct = metrics.llm_fallbacks / metrics.llm_requests * 100
        checks.append(check("llm_fallback_pct", "pass" if pct <= cfg.max_fallback_pct else "fail",
                            round(pct, 2), f"<= {cfg.max_fallback_pct}", llm_required,
                            f"{metrics.llm_fallbacks}/{metrics.llm_requests} requests, reasons={metrics.llm_failures}"))
    else:
        checks.append(check("llm_fallback_pct", "not_measured", None, f"<= {cfg.max_fallback_pct}",
                            llm_required, "no LLM requests (offline mode)" if cfg.allow_offline_llm else "no LLM requests"))

    evaluated = metrics.pongs + sum(1 for sent in metrics.ping_sent.values() if ended_at - sent > 1.0)
    if evaluated:
        loss_pct = (evaluated - metrics.pongs) / evaluated * 100
        rtt_p95 = percentile(metrics.rtts_ms, 95)
        checks.append(check("osc_loss_pct", "pass" if loss_pct <= cfg.max_osc_loss_pct else "fail",
                            round(loss_pct, 3), f"<= {cfg.max_osc_loss_pct}", True,
                            f"{evaluated - metrics.pongs}/{evaluated} pings without pong"))
        if rtt_p95 is None:
            checks.append(check("osc_rtt_p95_ms", "fail", None, f"<= {cfg.osc_rtt_limit_ms:.1f}", True, "no pong received"))
        else:
            checks.append(check("osc_rtt_p95_ms", "pass" if rtt_p95 <= cfg.osc_rtt_limit_ms else "fail",
                                round(rtt_p95, 3), f"<= {cfg.osc_rtt_limit_ms:.1f}", True,
                                "round trip incl. the probe's frame-boundary delay"))
    else:
        for name, threshold in (("osc_loss_pct", f"<= {cfg.max_osc_loss_pct}"),
                                ("osc_rtt_p95_ms", f"<= {cfg.osc_rtt_limit_ms:.1f}")):
            checks.append(check(name, "not_measured", None, threshold, True, "no pings evaluated"))

    thermal_required = not cfg.skip_thermal
    if metrics.gpu_temps_c:
        peak = max(metrics.gpu_temps_c)
        checks.append(check("gpu_thermal_c", "pass" if peak <= cfg.max_thermal_c else "fail",
                            peak, f"<= {cfg.max_thermal_c}", thermal_required))
    else:
        checks.append(check("gpu_thermal_c", "not_measured", None, f"<= {cfg.max_thermal_c}", thermal_required,
                            "skipped by option" if cfg.skip_thermal else "nvidia-smi / rocm-smi not available"))

    for stage, target in STAGE_TARGETS_MS.items():
        values = metrics.stage_ms.get(stage)
        if values:
            p95 = percentile(values, 95)
            checks.append(check(f"stage_{stage}_p95_ms", "pass" if p95 <= target else "fail",
                                round(p95, 3), f"<= {target}", False, "informational"))
        else:
            checks.append(check(f"stage_{stage}_p95_ms", "not_measured", None, f"<= {target}", False,
                                "probe sends no stage timings"))
    return checks


def verdict(checks: List[dict]) -> str:
    required = [c for c in checks if c["required"]]
    if any(c["status"] == "fail" for c in required):
        return "FAIL"
    if any(c["status"] == "not_measured" for c in required):
        return "INCOMPLETE"
    return "PASS"


async def handshake(cfg: Config, metrics: Metrics, tx: asyncio.DatagramTransport) -> int:
    """Wait for the probe. Returns the next unused ping sequence number."""
    deadline = time.perf_counter() + cfg.handshake_s
    seq = 0
    while time.perf_counter() < deadline:
        metrics.ping_sent[seq] = time.perf_counter()
        tx.sendto(osc_min.encode_message(OSC_PING, [seq]))
        seq += 1
        await asyncio.sleep(0.25)
        if metrics.pongs and metrics.frame_intervals_ms:
            return seq
    missing = []
    if not metrics.pongs:
        missing.append(f"no {OSC_PONG} reply (TouchDesigner listening on {cfg.td_host}:{cfg.td_port}?)")
    if not metrics.frame_intervals_ms:
        missing.append(f"no {OSC_FRAME} messages on {cfg.listen_host}:{cfg.listen_port}")
    raise PreflightError(
        "TouchDesigner probe not detected: " + "; ".join(missing)
        + ". Install integration-test/touchdesigner_probe.py in the .toe (see README)."
    )


async def run_test(cfg: Config) -> Tuple[Metrics, List[dict], float, float]:
    loop = asyncio.get_running_loop()
    metrics = Metrics()
    rx = tx = bridge_tx = None
    try:
        try:
            rx, _ = await loop.create_datagram_endpoint(
                lambda: ProbeProtocol(metrics), local_addr=(cfg.listen_host, cfg.listen_port))
            tx, _ = await loop.create_datagram_endpoint(
                asyncio.DatagramProtocol, remote_addr=(cfg.td_host, cfg.td_port))
            if cfg.stimulus:
                bridge_tx, _ = await loop.create_datagram_endpoint(
                    asyncio.DatagramProtocol, remote_addr=(cfg.bridge_host, cfg.bridge_port))
        except OSError as exc:
            raise PreflightError(f"Cannot open OSC sockets: {exc}") from exc

        if not cfg.allow_offline_llm and not await llm_is_healthy(cfg):
            raise PreflightError(
                f"llama.cpp not healthy at {cfg.llm_url}/health. Start llama-server "
                "(see README) or pass --allow-offline-llm for a heuristic-only run.")

        if not cfg.skip_thermal and await asyncio.to_thread(sample_gpu) is None:
            logger.warning("No GPU sensor found (nvidia-smi / rocm-smi): thermal check will be incomplete")

        next_seq = await handshake(cfg, metrics, tx)
        metrics.reset()

        started_at = time.perf_counter()
        wall_start = time.time()
        stop = asyncio.Event()
        tasks = [
            asyncio.create_task(ping_loop(cfg, metrics, tx, stop, next_seq)),
            asyncio.create_task(progress_loop(metrics, stop, started_at)),
        ]
        if not cfg.skip_thermal:
            tasks.append(asyncio.create_task(gpu_loop(metrics, stop)))
        if cfg.stimulus:
            tasks.append(asyncio.create_task(stimulus_loop(cfg, metrics, bridge_tx, stop, started_at)))
        if not cfg.allow_offline_llm:
            tasks.append(asyncio.create_task(llm_loop(cfg, metrics, stop, started_at)))

        logger.info("Measuring for %.0f s (target %.0f fps)", cfg.duration_s, cfg.target_fps)
        try:
            await asyncio.sleep(cfg.duration_s)
        finally:
            stop.set()
            await asyncio.gather(*tasks, return_exceptions=True)
        ended_at = time.perf_counter()
        return metrics, evaluate(metrics, cfg, ended_at), ended_at - started_at, wall_start
    finally:
        for transport in (rx, tx, bridge_tx):
            if transport is not None:
                transport.close()


def build_report(cfg: Config, metrics: Metrics, checks: List[dict], duration: float, wall_start: float) -> dict:
    by_name = {c["name"]: c for c in checks}

    def value(name: str) -> Any:
        return by_name[name]["value"]

    intervals = metrics.frame_intervals_ms
    dropped = count_dropped_frames(intervals, cfg.target_frame_ms)
    return {
        "run_id": f"test_{int(wall_start)}",
        "timestamp": datetime.fromtimestamp(wall_start).isoformat(),
        "verdict": verdict(checks),
        "validated": verdict(checks) == "PASS",
        "duration_sec": round(duration, 2),
        "total_frames": len(intervals),
        "dropped_frames": dropped,
        "frame_rate": value("frame_rate_fps"),
        "frame_drop_pct": value("frame_drop_pct"),
        "max_thermal_c": value("gpu_thermal_c"),
        "llm_fallback_count": metrics.llm_fallbacks,
        "osc_p50_latency_ms": percentile(metrics.rtts_ms, 50),
        "osc_max_latency_ms": max(metrics.rtts_ms) if metrics.rtts_ms else None,
        "checks": checks,
        "frame_interval_ms": summarize(intervals),
        "osc_rtt_ms": summarize(metrics.rtts_ms),
        "llm_latency_ms": summarize(metrics.llm_latencies_ms),
        "llm_requests": metrics.llm_requests,
        "llm_failures": metrics.llm_failures,
        "stage_ms": {name: summarize(vals) for name, vals in metrics.stage_ms.items()},
        "gpu_mem_mb_max": max(metrics.gpu_mem_mb) if metrics.gpu_mem_mb else None,
        "bad_osc_packets": metrics.bad_packets,
        "not_covered": ["Phase 4A feature accuracy", "Phase 4B particle behavior", "Phase 4C visual quality"],
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "config": {k: str(v) if isinstance(v, Path) else v for k, v in vars(cfg).items()},
    }


def print_summary(report: dict, report_path: Path) -> None:
    print("=" * 70)
    print(f"Integration test {report['run_id']}: {report['verdict']}")
    print("=" * 70)
    for c in report["checks"]:
        marker = {"pass": "PASS", "fail": "FAIL", "not_measured": "N/A "}[c["status"]]
        tag = "" if c["required"] else " (info)"
        print(f"[{marker}] {c['name']}{tag}: {c['value']}  (limit {c['threshold']})"
              + (f"  - {c['detail']}" if c["detail"] and c["status"] != "pass" else ""))
    print(f"Report: {report_path}")
    if report["verdict"] != "PASS":
        print("Not a validation: at least one required check failed or was not measured.")
    print("=" * 70)


def parse_args(argv: Optional[List[str]] = None) -> Config:
    d = Config()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--duration", type=float, default=d.duration_s, help="measurement time in seconds")
    p.add_argument("--target-fps", type=float, default=d.target_fps)
    p.add_argument("--llm-url", default=d.llm_url)
    p.add_argument("--llm-timeout-ms", type=float, default=d.llm_timeout_ms)
    p.add_argument("--llm-interval", type=float, default=d.llm_interval_s, help="seconds between LLM requests")
    p.add_argument("--allow-offline-llm", action="store_true", help="run without llama.cpp (LLM check not required)")
    p.add_argument("--td-host", default=d.td_host)
    p.add_argument("--td-port", type=int, default=d.td_port)
    p.add_argument("--listen-host", default=d.listen_host)
    p.add_argument("--listen-port", type=int, default=d.listen_port)
    p.add_argument("--bridge-host", default=d.bridge_host, help="osc_bridge.py host (Phase 4A input)")
    p.add_argument("--bridge-port", type=int, default=d.bridge_port, help="osc_bridge.py listen port")
    p.add_argument("--ping-hz", type=float, default=d.ping_hz)
    p.add_argument("--no-stimulus", action="store_true",
                   help="do not stream synthetic /djjj/ai/* features to the OSC bridge")
    p.add_argument("--skip-thermal", action="store_true", help="GPU thermal check not required")
    p.add_argument("--min-fps", type=float, default=d.min_fps)
    p.add_argument("--max-drop-pct", type=float, default=d.max_drop_pct)
    p.add_argument("--max-thermal-c", type=float, default=d.max_thermal_c)
    p.add_argument("--max-fallback-pct", type=float, default=d.max_fallback_pct)
    p.add_argument("--max-osc-loss-pct", type=float, default=d.max_osc_loss_pct)
    p.add_argument("--max-osc-rtt-p95-ms", type=float, default=None, help="default: two frame times")
    p.add_argument("--handshake-s", type=float, default=d.handshake_s)
    p.add_argument("--report-dir", type=Path, default=d.report_dir)
    a = p.parse_args(argv)
    return Config(
        duration_s=a.duration, target_fps=a.target_fps, llm_url=a.llm_url.rstrip("/"),
        llm_timeout_ms=a.llm_timeout_ms, llm_interval_s=a.llm_interval,
        allow_offline_llm=a.allow_offline_llm, td_host=a.td_host, td_port=a.td_port,
        listen_host=a.listen_host, listen_port=a.listen_port,
        bridge_host=a.bridge_host, bridge_port=a.bridge_port, ping_hz=a.ping_hz,
        stimulus=not a.no_stimulus, skip_thermal=a.skip_thermal, min_fps=a.min_fps,
        max_drop_pct=a.max_drop_pct, max_thermal_c=a.max_thermal_c,
        max_fallback_pct=a.max_fallback_pct, max_osc_loss_pct=a.max_osc_loss_pct,
        max_osc_rtt_p95_ms=a.max_osc_rtt_p95_ms, handshake_s=a.handshake_s, report_dir=a.report_dir,
    )


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    cfg = parse_args(argv)
    try:
        metrics, checks, duration, wall_start = asyncio.run(run_test(cfg))
    except PreflightError as exc:
        logger.error("%s", exc)
        return 2

    report = build_report(cfg, metrics, checks, duration, wall_start)
    cfg.report_dir.mkdir(parents=True, exist_ok=True)
    report_path = cfg.report_dir / f"{report['run_id']}_report.json"
    report_path.write_text(json.dumps(report, indent=2))
    print_summary(report, report_path)
    return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 2}[report["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
