"""Key- und BPM-Schaetzung nach dem heuristischen Pfad aus AI-Track-Analyse-v1.md.

Chromagram-Korrelation nach Krumhansl-Kessler fuer den Key, Comb-Filter-Autokorrelation
auf der Onset-Huellkurve fuer das Tempo. Reine numpy-Verarbeitung, Audio-I/O via soundfile.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import keys

TARGET_SR = 22050
N_FFT = 2048
HOP = 512
MAX_ANALYSIS_SECONDS = 180.0
MIN_BPM = 100.0
MAX_BPM = 150.0
BPM_STEP = 0.25

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

KRUMHANSL_MAJOR = (
    6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88,
)
KRUMHANSL_MINOR = (
    6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17,
)
TEMPERLEY_MAJOR = (
    5.0, 2.0, 3.5, 2.0, 4.5, 4.0, 2.0, 4.5, 2.0, 3.5, 1.5, 4.0,
)
TEMPERLEY_MINOR = (
    5.0, 2.0, 3.5, 4.5, 2.0, 4.0, 2.0, 4.5, 3.5, 2.0, 1.5, 4.0,
)
KEY_VARIANTS = {
    "krumhansl": ("full", KRUMHANSL_MAJOR, KRUMHANSL_MINOR),
    "temperley": ("full", TEMPERLEY_MAJOR, TEMPERLEY_MINOR),
    "krumhansl-bass": ("bass", KRUMHANSL_MAJOR, KRUMHANSL_MINOR),
}
DEFAULT_KEY_VARIANT = "krumhansl"
BASS_CHROMA_RANGE = (40.0, 250.0)


def _numpy() -> Any:
    try:
        import numpy
    except ImportError as error:
        raise RuntimeError(
            "numpy fehlt: python3 -m pip install -r requirements-setprep.txt"
        ) from error
    return numpy


def load_audio(path: Path, target_sr: int = TARGET_SR, max_seconds: float = MAX_ANALYSIS_SECONDS) -> Tuple[Any, int]:
    """Laedt AIFF/WAV/FLAC/MP3 mono, auf Zielrate heruntergerechnet und zeitlich begrenzt."""
    numpy = _numpy()
    try:
        import soundfile
    except ImportError as error:
        raise RuntimeError(
            "soundfile fehlt: python3 -m pip install -r requirements-setprep.txt"
        ) from error

    data, sr = soundfile.read(str(path), dtype="float32", always_2d=True)
    if data.size == 0:
        raise ValueError(f"{path.name}: keine Audio-Frames")
    samples = data.mean(axis=1).astype(numpy.float32)
    if sr != target_sr and samples.size:
        ratio = target_sr / float(sr)
        target_length = max(1, int(len(samples) * ratio))
        positions = numpy.linspace(0.0, len(samples) - 1.0, target_length)
        samples = numpy.interp(positions, numpy.arange(len(samples)), samples).astype(numpy.float32)
        sr = target_sr
    limit = int(max_seconds * sr)
    if samples.size > limit:
        samples = samples[:limit]
    if not numpy.any(samples):
        raise ValueError(f"{path.name}: Stille - keine Analyse moeglich")
    return samples, sr


def frames(samples: Any, sr: int, n_fft: int = N_FFT, hop: int = HOP) -> Tuple[Any, Any]:
    numpy = _numpy()
    if samples.size < n_fft:
        samples = numpy.pad(samples, (0, n_fft - samples.size))
    count = 1 + (samples.size - n_fft) // hop
    window = numpy.hanning(n_fft).astype(numpy.float32)
    block = 256
    spectra = []
    for start in range(0, count, block):
        stop = min(start + block, count)
        offsets = numpy.arange(start, stop) * hop
        indices = offsets[:, None] + numpy.arange(n_fft)[None, :]
        spectra.append(numpy.abs(numpy.fft.rfft(samples[indices] * window, axis=1)))
    return numpy.vstack(spectra), numpy.fft.rfftfreq(n_fft, 1.0 / sr)


def chromagram(magnitude: Any, freqs: Any, fmin: float = 55.0, fmax: float = 2000.0) -> Any:
    numpy = _numpy()
    mask = (freqs >= fmin) & (freqs <= fmax)
    selected = magnitude[:, mask]
    selected_freqs = freqs[mask]
    if selected.size == 0:
        raise ValueError("kein Spektralanteil im Analyseband")
    midi = numpy.round(69 + 12 * numpy.log2(selected_freqs / 440.0))
    pitch_class = numpy.mod(midi, 12).astype(int)
    chroma = numpy.zeros(12, dtype=numpy.float64)
    for index in range(12):
        columns = pitch_class == index
        if numpy.any(columns):
            chroma[index] = float(selected[:, columns].sum())
    total = chroma.sum()
    if total <= 0:
        raise ValueError("Chromagramm leer")
    return chroma / total


def _pearson(a: Any, b: Any) -> float:
    numpy = _numpy()
    a_centered = a - a.mean()
    b_centered = b - b.mean()
    denominator = float(numpy.sqrt((a_centered ** 2).sum() * (b_centered ** 2).sum()))
    if denominator <= 1e-12:
        return 0.0
    return float((a_centered * b_centered).sum() / denominator)


def estimate_key(chroma: Any, variant: str = DEFAULT_KEY_VARIANT) -> Dict[str, Any]:
    """Profilkorrelation ueber 12 Rotationen und beide Tongeschlechter."""
    if variant not in KEY_VARIANTS:
        raise ValueError(f"unbekannte Key-Variante {variant!r}, erlaubt: {sorted(KEY_VARIANTS)}")
    numpy = _numpy()
    _, major_profile, minor_profile = KEY_VARIANTS[variant]
    major = numpy.asarray(major_profile)
    minor = numpy.asarray(minor_profile)
    best: Optional[Tuple[float, int, str]] = None
    scores: List[Tuple[float, int, str]] = []
    for rotation in range(12):
        rotated = numpy.roll(chroma, -rotation)
        for mode, profile in (("major", major), ("minor", minor)):
            score = _pearson(rotated, profile)
            scores.append((score, rotation, mode))
            if best is None or score > best[0]:
                best = (score, rotation, mode)
    assert best is not None
    score, rotation, mode = best
    tonic = NOTE_NAMES[rotation]
    suffix = "maj" if mode == "major" else "min"
    camelot = keys.normalize_key(f"{tonic}{suffix}")
    ordered = sorted(score for score, _, _ in scores)
    runner_up = ordered[-2] if len(ordered) > 1 else 0.0
    confidence = max(0.0, min(1.0, (score - runner_up) * 4))
    return {
        "key": f"{tonic} {mode}",
        "key_variant": variant,
        "key_camelot": camelot,
        "key_correlation": round(score, 4),
        "key_confidence": round(confidence, 3),
    }


def onset_envelope(magnitude: Any, sr: int, hop: int = HOP) -> Any:
    numpy = _numpy()
    log_magnitude = numpy.log1p(magnitude * 100.0)
    flux = numpy.diff(log_magnitude, axis=0)
    flux[flux < 0] = 0.0
    envelope = flux.sum(axis=1)
    if envelope.size == 0:
        raise ValueError("Onset-Huellkurve leer")
    envelope = envelope - envelope.mean()
    return numpy.maximum(envelope, 0.0)


def estimate_bpm(envelope: Any, sr: int, hop: int = HOP, min_bpm: float = MIN_BPM, max_bpm: float = MAX_BPM) -> Dict[str, Any]:
    """Comb-Filter ueber Kandidaten-Tempi mit Phasensuche und Oktavkorrektur ins DJ-Fenster."""
    numpy = _numpy()
    frame_rate = sr / float(hop)
    duration = envelope.size / frame_rate
    if duration < 4.0:
        raise ValueError("zu kurz fuer Tempo-Schaetzung (min. 4 s)")
    scan_min = min_bpm / 2.0
    scan_max = max_bpm * 2.0
    scan = numpy.arange(scan_min, scan_max + BPM_STEP, BPM_STEP)
    phases = 8
    raw_scores = numpy.zeros(scan.size)
    for index, bpm in enumerate(scan):
        period = frame_rate * 60.0 / float(bpm)
        if period < 1.5:
            continue
        total = 0.0
        for phase in range(phases):
            offset = phase * (period / phases)
            positions = numpy.arange(offset, envelope.size - 1, period)
            if positions.size < 4:
                continue
            sampled = numpy.interp(positions, numpy.arange(envelope.size), envelope)
            total = max(total, float(sampled.mean()))
        raw_scores[index] = total

    def score_at(bpm: float) -> float:
        position = (bpm - scan_min) / BPM_STEP
        if position < 0 or position > scan.size - 1:
            return 0.0
        return float(numpy.interp(position, numpy.arange(scan.size), raw_scores))

    candidates = numpy.arange(min_bpm, max_bpm + BPM_STEP, BPM_STEP)
    scores = numpy.zeros(candidates.size)
    for index, bpm in enumerate(candidates):
        value = float(bpm)
        scores[index] = score_at(value) + 0.5 * score_at(value * 2.0) + 0.5 * score_at(value / 2.0)

    best_index = int(numpy.argmax(scores))
    best_score = float(scores[best_index])
    best_bpm = float(candidates[best_index])
    ordered = numpy.sort(scores)
    runner_up = float(ordered[-2]) if ordered.size > 1 else 0.0
    confidence = max(0.0, min(1.0, (best_score - runner_up) / best_score if best_score > 0 else 0.0))
    return {
        "bpm": round(best_bpm, 2),
        "bpm_confidence": round(confidence, 3),
        "bpm_candidates": [
            {"bpm": round(float(candidates[i]), 2), "score": round(float(scores[i]), 4)}
            for i in numpy.argsort(scores)[-3:][::-1]
        ],
    }


def analyze_file(
    path: Path,
    min_bpm: float = MIN_BPM,
    max_bpm: float = MAX_BPM,
    key_variant: str = DEFAULT_KEY_VARIANT,
) -> Dict[str, Any]:
    samples, sr = load_audio(path)
    magnitude, freqs = frames(samples, sr)
    source = KEY_VARIANTS[key_variant][0]
    if source == "bass":
        chroma = chromagram(magnitude, freqs, fmin=BASS_CHROMA_RANGE[0], fmax=BASS_CHROMA_RANGE[1])
        full_chroma = chromagram(magnitude, freqs)
    else:
        chroma = chromagram(magnitude, freqs)
        full_chroma = chroma
    envelope = onset_envelope(magnitude, sr)
    key_result = estimate_key(chroma, variant=key_variant)
    bpm_result = estimate_bpm(envelope, sr, min_bpm=min_bpm, max_bpm=max_bpm)
    return {
        "file": Path(path).name,
        "analyzed_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "sample_rate": sr,
        "analyzed_seconds": round(samples.size / sr, 2),
        **key_result,
        **bpm_result,
        "chroma": [round(float(value), 4) for value in full_chroma],
        "method": (
            f"heuristic: chroma profile {key_variant} + comb-filter onsets"
        ),
    }


def find_audio(pool: Dict[str, Any], audio_dir: Path) -> List[Tuple[Dict[str, Any], Path]]:
    """Ordnet Pool-Tracks den Audiodateien im Verzeichnis zu (Dateiname oder Artist-Titel)."""
    directory = Path(audio_dir)
    by_name = {item.name.lower(): item for item in directory.rglob("*") if item.is_file()}
    pairs: List[Tuple[Dict[str, Any], Path]] = []
    extensions = (".aiff", ".aif", ".wav", ".mp3", ".flac", ".m4a", ".ogg")
    for track in pool.get("tracks", []):
        candidates = []
        filename = (track.get("filename") or "").strip()
        if filename:
            candidates.append(filename.lower())
        artist = (track.get("artist") or "").strip()
        title = (track.get("title") or "").strip()
        mix = (track.get("mix") or "").strip()
        if artist and title:
            stem = f"{artist} - {title}"
            if mix:
                candidates.append(f"{stem} ({mix})".lower())
            candidates.append(stem.lower())
        matched: Optional[Path] = None
        for candidate in candidates:
            if candidate.endswith(extensions) and candidate in by_name:
                matched = by_name[candidate]
                break
            for extension in extensions:
                if candidate + extension in by_name:
                    matched = by_name[candidate + extension]
                    break
            if matched is not None:
                break
        if matched is not None:
            pairs.append((track, matched))
    return pairs


def enrich_pool(
    pool: Dict[str, Any],
    audio_dir: Path,
    limit: Optional[int] = None,
    min_bpm: float = MIN_BPM,
    max_bpm: float = MAX_BPM,
) -> Dict[str, Any]:
    pairs = find_audio(pool, audio_dir)
    if limit is not None:
        pairs = pairs[:limit]
    measurements: List[Dict[str, Any]] = []
    failures: List[Dict[str, str]] = []
    for track, path in pairs:
        try:
            result = analyze_file(path, min_bpm=min_bpm, max_bpm=max_bpm)
        except (ValueError, RuntimeError) as error:
            failures.append({"file": path.name, "error": str(error)})
            continue
        needs_review = result["bpm_confidence"] < 0.3 or result["key_confidence"] < 0.15
        measurements.append(
            {
                "needs_review": needs_review,
                "track_id": track.get("id"),
                "artist": track.get("artist"),
                "title": track.get("title"),
                "mix": track.get("mix"),
                "file": path.name,
                **result,
            }
        )
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "matched": len(pairs),
        "measured": len(measurements),
        "failures": failures,
        "measurements": measurements,
    }


def write_enriched_csv(pool: Dict[str, Any], report: Dict[str, Any], target: Path) -> Path:
    """Schreibt eine CSV, die `pool --csv` direkt wieder einlesen kann."""
    measured = {item["track_id"]: item for item in report.get("measurements", [])}
    rows: List[Dict[str, Any]] = []
    for track in pool.get("tracks", []):
        measurement = measured.get(track.get("id"))
        bpm = measurement["bpm"] if measurement else track.get("bpm")
        key = measurement["key_camelot"] if measurement else track.get("key")
        rows.append(
            {
                "Artist": track.get("artist") or "",
                "Title": track.get("title") or "",
                "Mix": track.get("mix") or "",
                "Label": track.get("label") or "",
                "Genre": track.get("genre") or "",
                "BPM": f"{bpm:.2f}" if isinstance(bpm, (int, float)) else "",
                "Key": key or "",
                "Length": f"{track['duration_s']:.0f}" if track.get("duration_s") else "",
                "File": track.get("filename") or "",
                "BPM-Confidence": measurement["bpm_confidence"] if measurement else "",
                "Key-Confidence": measurement["key_confidence"] if measurement else "",
                "Measured": "yes" if measurement else "no",
                "Review": (
                    "verify" if measurement and measurement.get("needs_review") else ""
                ),
            }
        )
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()) if rows else ["Artist"])
        writer.writeheader()
        writer.writerows(rows)
    return path
