"""Band-Wellenform (3 oder N log-Baender) als vorberechnetes JSON fuer TouchDesigner."""

from __future__ import annotations

import hashlib
import json
import re
import wave
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

SCHEMA = "djjj.bands.v1"
DEFAULT_BANDS: Tuple[Tuple[str, float, float], ...] = (
    ("low", 20.0, 200.0),
    ("mid", 200.0, 2000.0),
    ("high", 2000.0, 16000.0),
)
DEFAULT_FPS = 30
FINE_BANDS_FPS = 20
FINE_BANDS_THRESHOLD = 32
DEFAULT_N_FFT = 2048
DEFAULT_DB_FLOOR = -60.0
DEFAULT_DB_CEILING = 0.0
MAX_FRAMES = 200_000
AUDIO_PATTERNS = "*.wav,*.mp3,*.aiff,*.aif,*.flac"


def _require_numpy() -> Any:
    try:
        import numpy
    except ImportError as error:
        raise RuntimeError(
            "numpy fehlt: python3 -m pip install -r requirements-setprep.txt"
        ) from error
    return numpy


def _decode_pcm(raw: bytes, width: int, numpy: Any) -> Any:
    if width == 1:
        data = numpy.frombuffer(raw, dtype=numpy.uint8).astype(numpy.float32)
        return (data - 128.0) / 128.0
    if width == 2:
        data = numpy.frombuffer(raw, dtype="<i2").astype(numpy.float32)
        return data / 32768.0
    if width == 3:
        trimmed = numpy.frombuffer(raw, dtype=numpy.uint8)
        trimmed = trimmed[: (len(trimmed) // 3) * 3].reshape(-1, 3).astype(numpy.int32)
        packed = trimmed[:, 0] | (trimmed[:, 1] << 8) | (trimmed[:, 2] << 16)
        packed = numpy.where(packed >= 0x800000, packed - 0x1000000, packed)
        return packed.astype(numpy.float32) / 8388608.0
    if width == 4:
        data = numpy.frombuffer(raw, dtype="<i4").astype(numpy.float32)
        return data / 2147483648.0
    raise ValueError(f"PCM-Breite {width * 8} Bit nicht unterstuetzt")


def _read_with_soundfile(path: Path) -> Tuple[Any, int, int]:
    """Liest AIFF/MP3/FLAC/OGG (und alles, was stdlib-WAV nicht kann) via soundfile."""
    numpy = _require_numpy()
    try:
        import soundfile
    except ImportError as error:
        raise RuntimeError(
            f"{Path(path).name}: {Path(path).suffix} braucht soundfile - "
            "python3 -m pip install -r requirements-setprep.txt"
        ) from error
    try:
        data, rate = soundfile.read(str(path), dtype="float32", always_2d=True)
    except Exception as error:  # noqa: BLE001 - soundfile wirft diverse Typen
        raise ValueError(f"{Path(path).name}: Audio nicht lesbar ({error})") from error
    if data.size == 0:
        raise ValueError(f"{Path(path).name}: keine Audio-Frames")
    channels = int(data.shape[1])
    samples = data.mean(axis=1).astype(numpy.float32)
    return samples, int(rate), channels


def read_audio(path: Path) -> Tuple[Any, int, int]:
    """PCM-WAV ueber die Standardbibliothek, alle anderen Formate ueber soundfile."""
    path = Path(path)
    if path.suffix.lower() == ".wav":
        try:
            return read_wav(path)
        except (wave.Error, ValueError):
            return _read_with_soundfile(path)
    return _read_with_soundfile(path)


def read_wav(path: Path) -> Tuple[Any, int, int]:
    """Liest eine PCM-WAV-Datei und mischt sie zu Mono herunter."""
    numpy = _require_numpy()
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        compression = handle.getcomptype()
        if compression != "NONE":
            raise ValueError(f"{path.name}: komprimiertes WAV ({compression}) nicht unterstuetzt")
        frames = handle.readframes(handle.getnframes())
    samples = _decode_pcm(frames, width, numpy)
    if channels > 1:
        usable = (len(samples) // channels) * channels
        samples = samples[:usable].reshape(-1, channels).mean(axis=1)
    return samples, rate, channels


def default_fps(band_count: int) -> int:
    """Feine Baender (z. B. 250) laufen mit weniger Frames, sonst waechst das JSON unnoetig."""
    return FINE_BANDS_FPS if band_count > FINE_BANDS_THRESHOLD else DEFAULT_FPS


def log_bands(
    count: int,
    fmin: float = 30.0,
    fmax: float = 18000.0,
    prefix: str = "b",
) -> Tuple[Tuple[str, float, float], ...]:
    """Log-verteilte Frequenzbaender, z. B. 250 Baender von 30 Hz bis 18 kHz."""
    if count < 1:
        raise ValueError("count muss mindestens 1 sein")
    if not 0 < fmin < fmax:
        raise ValueError("fmin muss kleiner als fmax und groesser 0 sein")
    ratio = (fmax / fmin) ** (1.0 / count)
    width = max(3, len(str(count - 1)))
    edges: List[Tuple[str, float, float]] = []
    low = fmin
    for index in range(count):
        high = fmin * (ratio ** (index + 1))
        edges.append((f"{prefix}{index:0{width}d}", round(low, 3), round(high, 3)))
        low = high
    return tuple(edges)


def _band_bins(freqs: Any, edges: Iterable[Tuple[str, float, float]], numpy: Any) -> List[Any]:
    masks = []
    for _, low, high in edges:
        masks.append((freqs >= low) & (freqs < high))
    return [numpy.asarray(mask) for mask in masks]


def _band_weights(freqs: Any, edges: Sequence[Tuple[str, float, float]], numpy: Any) -> Any:
    """Matrix (Bins x Baender); schmale Baender ohne eigenen Bin bekommen Teilgewichte.

    Ohne diesen Fallback waeren bei 250 log-Baendern alle Baender unterhalb der
    FFT-Binbreite (bei 2048 @ 44,1 kHz ca. 21 Hz) dauerhaft leer.
    """
    weights = numpy.zeros((freqs.size, len(edges)), dtype=numpy.float64)
    for index, (_, low, high) in enumerate(edges):
        inside = numpy.nonzero((freqs >= low) & (freqs < high))[0]
        if inside.size:
            weights[inside, index] = 1.0
            continue
        if freqs.size < 2:
            continue
        position = int(numpy.searchsorted(freqs, max(low, float(freqs[0]))))
        lower = min(max(position - 1, 0), freqs.size - 1)
        upper = min(lower + 1, freqs.size - 1)
        span = float(freqs[upper] - freqs[lower]) or 1.0
        blend = (min(max(low, freqs[lower]), freqs[upper]) - float(freqs[lower])) / span
        weights[lower, index] = 1.0 - blend
        weights[upper, index] = blend
    empty = ~weights.any(axis=0)
    if bool(empty.any()):
        weights[0, empty] = 1.0
    return weights


def _normalize(db_values: Any, db_floor: float, db_ceiling: float, numpy: Any) -> Any:
    span = max(db_ceiling - db_floor, 1e-6)
    return numpy.clip((db_values - db_floor) / span, 0.0, 1.0)


def _series(values: Any, quantize: Optional[int], numpy: Any) -> List[float]:
    """Serie als Liste; mit `quantize` als ganze Zahl 0..quantize (spart rund zwei Drittel Groesse)."""
    if quantize:
        scale = float(quantize)
        return [int(round(float(value) * scale)) for value in values]
    return [round(float(value), 4) for value in values]


def analyze(
    path: Path,
    fps: int = DEFAULT_FPS,
    bands: Sequence[Tuple[str, float, float]] = DEFAULT_BANDS,
    n_fft: int = DEFAULT_N_FFT,
    db_floor: float = DEFAULT_DB_FLOOR,
    db_ceiling: float = DEFAULT_DB_CEILING,
    include_db: bool = True,
    quantize: Optional[int] = None,
) -> Dict[str, Any]:
    """Berechnet Band-Envelopes (0..1) je Frame sowie Gesamt-RMS."""
    if fps <= 0:
        raise ValueError("fps muss groesser 0 sein")
    numpy = _require_numpy()
    samples, rate, channels = read_audio(path)
    if samples.size == 0:
        raise ValueError(f"{path.name}: keine Audio-Frames")
    if rate < 4000:
        raise ValueError(f"{path.name}: Abtastrate {rate} Hz zu niedrig")

    hop = max(1, int(round(rate / fps)))
    window = numpy.hanning(n_fft).astype(numpy.float32)
    freqs = numpy.fft.rfftfreq(n_fft, 1.0 / rate)
    weights = _band_weights(freqs, bands, numpy)

    if samples.size < n_fft:
        samples = numpy.pad(samples, (0, n_fft - samples.size))
    frame_count = 1 + (samples.size - n_fft) // hop
    frame_count = min(frame_count, MAX_FRAMES)
    energies = numpy.zeros((len(bands), frame_count), dtype=numpy.float64)
    overall = numpy.zeros(frame_count, dtype=numpy.float64)

    block = 512
    for start in range(0, frame_count, block):
        stop = min(start + block, frame_count)
        offsets = numpy.arange(start, stop) * hop
        indices = offsets[:, None] + numpy.arange(n_fft)[None, :]
        chunk = samples[indices] * window
        power = numpy.abs(numpy.fft.rfft(chunk, axis=1)) ** 2
        overall[start:stop] = power.sum(axis=1)
        energies[:, start:stop] = (power @ weights).T

    scale = float(n_fft) ** 2
    with numpy.errstate(divide="ignore"):
        db = 10.0 * numpy.log10(energies / scale + 1e-12)
        rms_db = 10.0 * numpy.log10(overall / scale + 1e-12)
    normalized = _normalize(db, db_floor, db_ceiling, numpy)
    rms = _normalize(rms_db, db_floor, db_ceiling, numpy)

    payload = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": {
            "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "sample_rate": rate,
            "channels": channels,
        },
        "analysis": {
            "fps": fps,
            "hop": hop,
            "n_fft": n_fft,
            "window": "hann",
            "db_floor": db_floor,
            "db_ceiling": db_ceiling,
            "band_edges": [
                {"name": name, "low_hz": low, "high_hz": high} for name, low, high in bands
            ],
        },
        "frames": frame_count,
        "duration_s": round(samples.size / rate, 3),
        "bands": {
            name: _series(normalized[index], quantize, numpy)
            for index, (name, _, _) in enumerate(bands)
        },
        "rms": _series(rms, quantize, numpy),
    }
    if quantize:
        payload["analysis"]["quantize"] = int(quantize)
    if include_db:
        payload["db"] = {
            name: [round(float(value), 2) for value in db[index]]
            for index, (name, _, _) in enumerate(bands)
        }
    return payload


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return cleaned or "track"


def match_track_id(filename: str, pool: Dict[str, Any], threshold: float = 0.82) -> Optional[str]:
    stem = Path(filename).stem
    normalized = re.sub(r"\s+", " ", re.sub(r"[_\.]+", " ", stem)).strip().lower()
    best: Tuple[float, Optional[str]] = (0.0, None)
    for track in pool.get("tracks", []):
        candidate = f"{track.get('artist', '')} {track.get('title', '')} {track.get('mix', '')}"
        candidate = re.sub(r"\s+", " ", candidate).strip().lower()
        score = SequenceMatcher(None, normalized, candidate).ratio()
        if score > best[0]:
            best = (score, track.get("id"))
    return best[1] if best[0] >= threshold else None


def write_atomic(payload: Any, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target


def collect_audio(directory: Path, pattern: str = AUDIO_PATTERNS) -> List[Path]:
    """Sammelt Audiodateien; `pattern` darf mehrere Glob-Muster enthalten (Komma/Leerzeichen)."""
    raw = str(pattern or AUDIO_PATTERNS).replace(",", " ").split()
    found = set()
    for item in raw:
        for path in Path(directory).glob(item):
            if path.is_file():
                found.add(path)
    return sorted(found)


def export_directory(
    wav_dir: Path,
    out_dir: Path,
    pool: Optional[Dict[str, Any]] = None,
    fps: int = DEFAULT_FPS,
    pattern: str = AUDIO_PATTERNS,
    db_floor: float = DEFAULT_DB_FLOOR,
    bands: Sequence[Tuple[str, float, float]] = DEFAULT_BANDS,
    include_db: bool = True,
    quantize: Optional[int] = None,
) -> Dict[str, Any]:
    """Analysiert alle Audio-Dateien eines Ordners und schreibt JSON plus Index-Manifest."""
    files = collect_audio(Path(wav_dir), pattern)
    index: Dict[str, Any] = {
        "schema": "djjj.bands.index.v1",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "fps": fps,
        "pattern": pattern,
        "band_edges": [
            {"name": name, "low_hz": low, "high_hz": high} for name, low, high in bands
        ],
        "entries": [],
    }
    failures: List[Dict[str, str]] = []
    for path in files:
        try:
            payload = analyze(
                path,
                fps=fps,
                db_floor=db_floor,
                bands=bands,
                include_db=include_db,
                quantize=quantize,
            )
        except (ValueError, RuntimeError) as error:
            failures.append({"file": path.name, "error": str(error)})
            continue
        identifier = match_track_id(path.name, pool) if pool else None
        name = f"{slugify(path.stem)}{'-' + identifier if identifier else ''}.bands.json"
        target = write_atomic(payload, Path(out_dir) / name)
        index["entries"].append(
            {
                "track_id": identifier,
                "wav": path.name,
                "bands_file": target.name,
                "frames": payload["frames"],
                "duration_s": payload["duration_s"],
                "sha256": payload["source"]["sha256"],
            }
        )
    index["count"] = len(index["entries"])
    index["failures"] = failures
    write_atomic(index, Path(out_dir) / "index.json")
    return index
