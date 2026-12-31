"""Sampler-Logik fuer Band-JSON: laden, interpolieren, auf 0..1 begrenzen.

Unterstuetzt 3-Band-Dateien (low/mid/high) und feine Baender (z. B. 250 log-Baender).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

SCHEMA = "djjj.bands.v1"
BAND_NAMES = ("low", "mid", "high")
CHANNELS = BAND_NAMES + ("rms",)


def band_names(payload: Dict[str, Any]) -> tuple:
    """Bandnamen aus dem Payload; Fallback auf das klassische 3-Band-Schema."""
    edges = (payload.get("analysis") or {}).get("band_edges") or []
    names = tuple(edge.get("name") for edge in edges if edge.get("name"))
    return names or BAND_NAMES


def channels(payload: Dict[str, Any]) -> tuple:
    return band_names(payload) + ("rms",)


def scale(payload: Dict[str, Any]) -> float:
    """Teiler für quantisierte Serien; 1.0 bei Fließkomma-Payloads."""
    quantize = (payload.get("analysis") or {}).get("quantize")
    return float(quantize) if quantize else 1.0


def _clamp(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else float(value)


def load_bands(path: Path) -> Dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("schema") != SCHEMA:
        raise ValueError(f"{Path(path).name}: Schema {payload.get('schema')!r} != {SCHEMA!r}")
    frames = int(payload.get("frames") or 0)
    if frames <= 0:
        raise ValueError(f"{Path(path).name}: keine Frames")
    series = payload.get("bands") or {}
    names = band_names(payload)
    if len(names) != len(series):
        raise ValueError(
            f"{Path(path).name}: {len(names)} Bandkanten, aber {len(series)} Bandreihen"
        )
    for name in names:
        values = series.get(name)
        if not isinstance(values, list) or len(values) != frames:
            raise ValueError(f"{Path(path).name}: Band {name!r} unvollstaendig")
    rms = payload.get("rms") or []
    if len(rms) != frames:
        raise ValueError(f"{Path(path).name}: RMS-Kanal unvollstaendig")
    return payload


def frame_index(
    payload: Dict[str, Any],
    seconds: float,
    offset_s: float = 0.0,
    playback_rate: float = 1.0,
) -> int:
    fps = float(payload["analysis"]["fps"])
    frames = int(payload["frames"])
    position = (float(seconds) - float(offset_s)) * float(playback_rate) * fps
    if position < 0:
        return 0
    index = int(position)
    return frames - 1 if index >= frames else index


def sample_frame(payload: Dict[str, Any], index: int) -> Dict[str, float]:
    frames = int(payload["frames"])
    if frames <= 0:
        raise ValueError("keine Frames")
    position = max(0.0, min(float(index), frames - 1.0))
    low_index = int(position)
    high_index = min(low_index + 1, frames - 1)
    blend = position - low_index
    result: Dict[str, float] = {}
    factor = scale(payload)
    for name in band_names(payload):
        series: Sequence[float] = payload["bands"][name]
        a = float(series[low_index]) / factor
        b = float(series[high_index]) / factor
        result[name] = _clamp(a + (b - a) * blend)
    rms_series: Sequence[float] = payload["rms"]
    a_rms = float(rms_series[low_index]) / factor
    b_rms = float(rms_series[high_index]) / factor
    result["rms"] = _clamp(a_rms + (b_rms - a_rms) * blend)
    return result


def levels(
    payload: Dict[str, Any],
    seconds: float,
    offset_s: float = 0.0,
    playback_rate: float = 1.0,
) -> Dict[str, float]:
    fps = float(payload["analysis"]["fps"])
    position = (float(seconds) - float(offset_s)) * float(playback_rate) * fps
    return sample_frame(payload, position)


def bass_level(payload: Dict[str, Any], seconds: float) -> float:
    """Tiefbass-Anteil: bei 3 Baendern `low`, bei feinen Baendern das unterste Zehntel."""
    values = levels(payload, seconds)
    if "low" in values:
        return values["low"]
    names = band_names(payload)
    bass = names[: max(1, len(names) // 10)]
    return sum(values[name] for name in bass) / len(bass)


def ducking(payload: Dict[str, Any], seconds: float, threshold: float = 0.6) -> float:
    """1.0 wenn kein Sub-Bass dominiert, sonst 0.0 - fuer Bloom/DMX-Trigger."""
    value = bass_level(payload, seconds)
    return 0.0 if value >= threshold else 1.0


def describe(payload: Dict[str, Any]) -> str:
    analysis = payload["analysis"]
    band_edges = analysis["band_edges"]
    if len(band_edges) <= 8:
        edges = ", ".join(
            f"{band['name']} {band['low_hz']:.0f}-{band['high_hz']:.0f} Hz"
            for band in band_edges
        )
    else:
        edges = (
            f"{len(band_edges)} Bänder log {band_edges[0]['low_hz']:.0f}-"
            f"{band_edges[-1]['high_hz']:.0f} Hz"
        )
    return (
        f"{payload['source']['file']}: {payload['frames']} Frames @ {analysis['fps']} fps, "
        f"{payload['duration_s']:.1f}s, {edges}"
    )


def parse_args(argv: Optional[Sequence[str]] = None) -> Any:
    import argparse

    parser = argparse.ArgumentParser(description="Band-JSON pruefen und abtasten")
    parser.add_argument("bands", help="Pfad zur *.bands.json")
    parser.add_argument("--seconds", type=float, default=None, help="Abtastzeitpunkt in Sekunden")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    payload = load_bands(Path(args.bands))
    print(describe(payload))
    if args.seconds is not None:
        values = levels(payload, args.seconds)
        names = band_names(payload)
        if len(names) <= 8:
            band_text = " ".join(f"{name} {values[name]:.3f}" for name in names)
        else:
            peaks = sorted(values[name] for name in names)
            band_text = (
                f"{len(names)} Baender min {peaks[0]:.3f} median "
                f"{peaks[len(peaks) // 2]:.3f} max {peaks[-1]:.3f}"
            )
        print(f"  {band_text} rms {values['rms']:.3f}")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
