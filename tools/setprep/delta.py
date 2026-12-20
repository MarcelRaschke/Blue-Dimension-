"""Delta-Messung: nur ungemessene Tracks, mit Cache und Fortsetzung nach Abbruch."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import analyze
import fetch_index

SCHEMA = "djjj.measurements.v1"


def fingerprint(path: Path) -> str:
    stat = Path(path).stat()
    payload = f"{Path(path).name}:{stat.st_size}:{int(stat.st_mtime)}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


class MeasurementCache:
    """Append-only JSONL-Cache: jede Messung ist sofort auf Platte und nach Abbruch nutzbar."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.records: Dict[str, Dict[str, Any]] = {}

    def load(self) -> "MeasurementCache":
        if not self.path.exists():
            return self
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            identifier = record.get("track_id")
            if identifier and record.get("fingerprint"):
                self.records[identifier] = record
        return self

    def get(self, track_id: str, file_fingerprint: str) -> Optional[Dict[str, Any]]:
        record = self.records.get(track_id)
        if record is None or record.get("fingerprint") != file_fingerprint:
            return None
        return record

    def add(self, record: Dict[str, Any]) -> Dict[str, Any]:
        self.records[record["track_id"]] = record
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
        return record

    def __len__(self) -> int:
        return len(self.records)


def _record(track: Dict[str, Any], path: Path, result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "track_id": track.get("id"),
        "fingerprint": fingerprint(path),
        "artist": track.get("artist"),
        "title": track.get("title"),
        "mix": track.get("mix"),
        "file": Path(path).name,
        "measured_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        **result,
    }


def fetch_missing(
    pool: Dict[str, Any],
    index_path: Path,
    audio_dir: Path,
    batch: Optional[int] = None,
    pattern: Optional[str] = None,
) -> Dict[str, int]:
    """Laedt Audio fuer Tracks, die im Zielordner fehlen (Index-Zeile ueber Dateiname zugeordnet)."""
    directory = Path(audio_dir)
    directory.mkdir(parents=True, exist_ok=True)
    present = {item.name.lower() for item in directory.rglob("*") if item.is_file()}
    rows = fetch_index.read_index(Path(index_path))
    by_name = {row["filename"].lower(): row for row in rows}
    downloaded = 0
    failed = 0
    skipped = 0
    for track in pool.get("tracks", []):
        filename = (track.get("filename") or "").strip()
        if not filename:
            skipped += 1
            continue
        if filename.lower() in present:
            skipped += 1
            continue
        row = by_name.get(filename.lower())
        if row is None:
            skipped += 1
            continue
        if pattern and not re.search(pattern, filename, re.IGNORECASE):
            skipped += 1
            continue
        if batch is not None and downloaded + failed >= batch:
            break
        try:
            fetch_index.download(row["id"], directory / fetch_index.slugify_filename(filename))
            downloaded += 1
        except Exception:  # noqa: BLE001
            failed += 1
    return {"downloaded": downloaded, "failed": failed, "skipped": skipped}


def run_delta(
    pool: Dict[str, Any],
    audio_dir: Path,
    cache_path: Path,
    limit: Optional[int] = None,
    force: bool = False,
    min_bpm: float = analyze.MIN_BPM,
    max_bpm: float = analyze.MAX_BPM,
    progress: Optional[Any] = None,
) -> Dict[str, Any]:
    cache = MeasurementCache(cache_path).load()
    pairs = analyze.find_audio(pool, audio_dir)
    matched_ids = {track.get("id") for track, _ in pairs}
    missing = [
        {"track_id": track.get("id"), "artist": track.get("artist"), "title": track.get("title"),
         "filename": track.get("filename")}
        for track in pool.get("tracks", [])
        if track.get("id") not in matched_ids
    ]

    measured: List[Dict[str, Any]] = []
    skipped_cached = 0
    failures: List[Dict[str, str]] = []
    for track, path in pairs:
        if limit is not None and len(measured) >= limit:
            break
        file_fingerprint = fingerprint(path)
        if not force and cache.get(track.get("id", ""), file_fingerprint) is not None:
            skipped_cached += 1
            continue
        try:
            result = analyze.analyze_file(path, min_bpm=min_bpm, max_bpm=max_bpm)
        except (ValueError, RuntimeError) as error:
            failures.append({"file": path.name, "error": str(error)})
            continue
        needs_review = result["bpm_confidence"] < 0.3 or result["key_confidence"] < 0.15
        record = cache.add({**_record(track, path, result), "needs_review": needs_review})
        measured.append(record)
        if progress is not None:
            progress(record)

    merged = [
        cache.records[track.get("id")]
        for track, _ in pairs
        if track.get("id") in cache.records
    ]
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "cache": str(cache_path),
        "cache_entries": len(cache),
        "matched": len(pairs),
        "measured_now": len(measured),
        "skipped_cached": skipped_cached,
        "with_audio_missing": len(missing),
        "missing_audio": missing[:200],
        "failures": failures,
        "review": sum(1 for item in merged if item.get("needs_review")),
        "measurements": merged,
    }


def summary_line(report: Dict[str, Any]) -> str:
    return (
        f"Delta: {report['measured_now']} neu gemessen, {report['skipped_cached']} aus Cache, "
        f"{report['with_audio_missing']} ohne Audio, {len(report['failures'])} Fehler, "
        f"Cache {report['cache_entries']} Einträge, {report['review']} zu prüfen"
    )
