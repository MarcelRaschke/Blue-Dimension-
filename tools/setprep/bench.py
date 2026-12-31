"""Messung der Per-Frame-Kosten des Band-Players (Rig-Check ohne Rig)."""

from __future__ import annotations

import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import player_core

FRAME_BUDGET_MS = {"60 fps": 1000.0 / 60.0, "30 fps": 1000.0 / 30.0}


def time_sample(payload: Dict[str, Any], samples: int = 400) -> Dict[str, Any]:
    frames = int(payload["frames"])
    indices = [int(index * frames / samples) for index in range(samples)]
    durations: List[float] = []
    for index in indices:
        started = time.perf_counter()
        player_core.sample_frame(payload, index)
        durations.append((time.perf_counter() - started) * 1_000_000.0)
    durations.sort()
    return {
        "samples": samples,
        "mean_us": round(statistics.mean(durations), 2),
        "median_us": round(durations[len(durations) // 2], 2),
        "p95_us": round(durations[int(len(durations) * 0.95) - 1], 2),
        "max_us": round(durations[-1], 2),
    }


def time_channel_write(channel_count: int, iterations: int = 400) -> Dict[str, Any]:
    """Schreibt so oft in ein CHOP-aehnliches Objekt, wie der TD-Wrapper es pro Frame tut."""
    channels = {f"ch_{index:03d}": 0.0 for index in range(channel_count)}
    keys = list(channels)
    durations: List[float] = []
    for _ in range(iterations):
        started = time.perf_counter()
        for name in keys:
            channels[name] = 0.5
        durations.append((time.perf_counter() - started) * 1_000_000.0)
    durations.sort()
    return {
        "channels": channel_count,
        "mean_us": round(statistics.mean(durations), 2),
        "p95_us": round(durations[int(len(durations) * 0.95) - 1], 2),
    }


def bench(paths: Dict[str, Path]) -> Dict[str, Any]:
    results: Dict[str, Any] = {"tracks": {}, "budget": FRAME_BUDGET_MS}
    for label, path in paths.items():
        payload = player_core.load_bands(Path(path))
        bands = len(player_core.band_names(payload))
        sampling = time_sample(payload)
        writing = time_channel_write(bands + 2)
        total_us = sampling["mean_us"] + writing["mean_us"]
        results["tracks"][label] = {
            "file": Path(path).name,
            "bands": bands,
            "scale": player_core.scale(payload),
            "sampling": sampling,
            "write": writing,
            "total_us": round(total_us, 2),
            "budget_60fps_percent": round(total_us / (FRAME_BUDGET_MS["60 fps"] * 1000.0) * 100.0, 3),
        }
    return results


def render_markdown(results: Dict[str, Any]) -> str:
    lines = [
        "# Rig-Check: Band-Player",
        "",
        "| Track | Bänder | Sampling Ø | Schreiben Ø | Summe | Anteil 60-fps-Budget |",
        "|---|---|---|---|---|---|",
    ]
    for label, data in results["tracks"].items():
        lines.append(
            f"| {label} | {data['bands']} | {data['sampling']['mean_us']} µs | "
            f"{data['write']['mean_us']} µs | {data['total_us']} µs | "
            f"{data['budget_60fps_percent']:.2f} % |"
        )
    lines.append("")
    return "\n".join(lines)
