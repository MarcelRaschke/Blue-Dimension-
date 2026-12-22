"""Beatport-/CSV-Trackliste in einen normalisierten Set-Pool ueberfuehren."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from keys import normalize_key

SCHEMA = "djjj.pool.v1"

DEFAULT_EXCLUDED_GENRES = (
    "big room",
    "edm",
    "electro house",
    "future house",
    "slap house",
    "hardstyle",
    "hands up",
    "hardcore",
    "trap",
    "dubstep",
)

HEADER_ALIASES = {
    "title": (
        "title", "track", "trackname", "tracktitle", "name", "song", "songtitle",
        "titel", "bezeichnung",
    ),
    "artist": ("artist", "artists", "artistname", "interpret", "kuenstler"),
    "mix": ("mix", "mixname", "version", "remix", "remixer", "edit"),
    "bpm": ("bpm", "tempo", "beatsperminute"),
    "key": ("key", "initialkey", "musicalkey", "tonart", "keytext"),
    "genre": ("genre", "style", "stil", "subgenre"),
    "label": ("label", "imprint", "publisher", "verlag"),
    "duration": ("length", "duration", "tracklength", "time", "laenge", "dauer"),
    "isrc": ("isrc",),
    "released": ("releasedate", "date", "released", "release", "datum"),
    "purchase": ("purchasedate", "purchase", "added", "kaufdatum"),
    "filename": ("filename", "dateiname", "file", "files"),
    "folder": ("folderpath", "pfad", "path", "ordner", "verzeichnis"),
}


def _header_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def _build_header_map(fieldnames: Iterable[str]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    for name in fieldnames:
        normalized = _header_key(name)
        for target, aliases in HEADER_ALIASES.items():
            if target in mapping:
                continue
            if normalized in {_header_key(alias) for alias in aliases}:
                mapping[target] = name
                break
    return mapping


def parse_duration(raw: Any) -> Optional[float]:
    """Sekunden aus '6:12', '372', '372.5' oder ISO-8601 'PT6M12S'."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    iso = re.match(r"^PT(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+(?:[.,]\d+)?)S)?$", text, re.I)
    if iso and any(iso.groups()):
        return (
            float(iso.group("h") or 0) * 3600
            + float(iso.group("m") or 0) * 60
            + float((iso.group("s") or "0").replace(",", "."))
        )
    clock = re.match(r"^(?:(?P<h>\d+):)?(?P<m>\d{1,2}):(?P<s>\d{1,2}(?:[.,]\d+)?)$", text)
    if clock:
        return (
            float(clock.group("h") or 0) * 3600
            + float(clock.group("m")) * 60
            + float(clock.group("s").replace(",", "."))
        )
    number = re.match(r"^\d+(?:[.,]\d+)?$", text)
    if number:
        return float(text.replace(",", "."))
    return None


def parse_bpm(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    match = re.search(r"\d+(?:[.,]\d+)?", str(raw))
    if not match:
        return None
    value = float(match.group(0).replace(",", "."))
    return value if 40.0 <= value <= 220.0 else None


_EXTENSION_RE = re.compile(r"\.[A-Za-z0-9]{2,5}$")
_SEPARATOR_RE = re.compile(r"^(?P<artist>.+?)\s+[-\u2013]\s+(?P<title>.+)$")
_LEADING_NOISE_RE = re.compile(r"^[\s!+*#\-\u2013.\]]+")
_PAREN_RE = re.compile(r"\s*\(([^()]*)\)\s*$")
_NUMBERING_RE = re.compile(r"^\s*(?:\(\d{1,3}\)|\d{1,3}\s*[.\-)]|a!)\s*")
_MOJIBAKE_HINTS = ("Ã", "Â", "â€")


_TRAILING_SEPARATOR_RE = re.compile(r"\s*[-\u2013]\s*$")
TRUNCATED_TITLE = "(Titel im Dateinamen abgeschnitten)"


def strip_numbering(value: str) -> str:
    previous = None
    current = value
    while previous != current:
        previous = current
        current = _NUMBERING_RE.sub("", current)
    return current.strip()


def clean_prefix(value: str) -> str:
    """Entfernt wiederholt Rauschzeichen und Track-Nummern am Namensanfang."""
    previous = None
    current = value
    while previous != current:
        previous = current
        cleaned = _NUMBERING_RE.sub("", _LEADING_NOISE_RE.sub("", current))
        current = cleaned.strip()
    return current


def repair_mojibake(value: str) -> str:
    """Repariert doppelt kodierte UTF-8-Sequenzen, wenn sie eindeutig erkennbar sind."""
    current = value
    for _ in range(2):
        if not any(hint in current for hint in _MOJIBAKE_HINTS):
            return current
        try:
            candidate = current.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return current
        if candidate == current:
            return current
        current = candidate
    return current


def parse_index_filename(filename: str) -> Tuple[str, str, str]:
    """Artist, Titel und Mix aus einem Dateinamen wie 'Guy J - Fixation (Original Mix).aiff'."""
    stem = _EXTENSION_RE.sub("", str(filename)).strip()
    candidate = clean_prefix(stem.replace("_", " ").strip())
    if _TRAILING_SEPARATOR_RE.search(candidate):
        artist = clean_prefix(_TRAILING_SEPARATOR_RE.sub("", candidate))
        if artist:
            return (repair_mojibake(artist), TRUNCATED_TITLE, "")
    match = _SEPARATOR_RE.match(candidate)
    if match:
        artist = _LEADING_NOISE_RE.sub("", match.group("artist")).strip()
        title = match.group("title").strip()
    else:
        artist = ""
        title = _LEADING_NOISE_RE.sub("", candidate).strip()
    mix_match = _PAREN_RE.search(title)
    mix = mix_match.group(1).strip() if mix_match else ""
    if mix:
        title = title[: mix_match.start()].strip()
    artist = repair_mojibake(strip_numbering(artist))
    title = repair_mojibake(title)
    mix = repair_mojibake(mix)
    return (artist or "Unbekannt", title or strip_numbering(candidate), mix)


def load_index(
    path: Path,
    excluded_genres: Iterable[str] = DEFAULT_EXCLUDED_GENRES,
    stats: Optional[Dict[str, int]] = None,
) -> List[Dict[str, Any]]:
    """Liest einen Drive-/Library-Index (Dateiname, Ordner) ohne BPM/Key-Spalten."""
    rows, fieldnames = _read_rows(path)
    mapping = _build_header_map(fieldnames)
    name_column = mapping.get("filename") or mapping.get("title")
    if name_column is None:
        raise ValueError(
            f"Keine Dateinamen-Spalte in {path.name} erkannt (Header: {', '.join(fieldnames) or 'leer'})"
        )
    folder_column = mapping.get("folder")
    excluded = {genre.lower() for genre in excluded_genres}
    tracks: List[Dict[str, Any]] = []
    seen = set()

    for row in rows:
        filename = (row.get(name_column, "") or "").strip()
        if not filename:
            continue
        folder = (row.get(folder_column, "") or "").strip() if folder_column else ""
        artist, title, mix = parse_index_filename(filename)
        identifier = track_id(artist, title, mix)
        if identifier in seen:
            if stats is not None:
                stats["duplicates"] = stats.get("duplicates", 0) + 1
            continue
        seen.add(identifier)

        flags = ["MISSING_BPM", "MISSING_KEY"]
        if any(token in folder.lower() for token in excluded if token):
            flags.append("COMMERCIAL_EDM")

        tracks.append(
            {
                "id": identifier,
                "title": title,
                "artist": artist,
                "mix": mix,
                "label": "",
                "genre": "",
                "bpm": None,
                "key_raw": "",
                "key": None,
                "duration_s": None,
                "isrc": "",
                "released": "",
                "folder": folder,
                "filename": filename,
                "flags": flags,
                "source": "new",
            }
        )
    return tracks


def build_pool_from_index(
    csv_path: Path,
    excluded_genres: Iterable[str] = DEFAULT_EXCLUDED_GENRES,
    proven_ids: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    stats: Dict[str, int] = {}
    tracks = load_index(csv_path, excluded_genres=excluded_genres, stats=stats)
    proven_hits = mark_proven(tracks, proven_ids or [])
    summary = summarize(tracks)
    summary["duplicates"] = stats.get("duplicates", 0)
    summary["rows"] = len(tracks) + summary["duplicates"]
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": {
            "kind": "index",
            "file": csv_path.name,
            "sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
            "note": "Index ohne BPM/Key - Tracks sind im Plan gesperrt, bis die AI-Track-Analyse misst",
        },
        "excluded_genres": sorted({genre for genre in excluded_genres}),
        "proven_hits": proven_hits,
        "summary": summary,
        "tracks": tracks,
    }


def track_id(artist: str, title: str, mix: str = "") -> str:
    payload = "|".join(part.strip().lower() for part in (artist, title, mix or ""))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def display_title(track: Dict[str, Any]) -> str:
    artist = track.get("artist") or "Unbekannt"
    title = track.get("title") or "Unbenannt"
    mix = track.get("mix") or ""
    suffix = f" ({mix})" if mix else ""
    return f"{artist} - {title}{suffix}"


def _detect_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        counts = {",": sample.count(","), ";": sample.count(";"), "\t": sample.count("\t")}
        return max(counts, key=lambda candidate: counts[candidate])


def _read_rows(path: Path) -> Tuple[List[Dict[str, str]], List[str]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    delimiter = _detect_delimiter(text[:4096])
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    rows = [dict(row) for row in reader]
    return rows, list(reader.fieldnames or [])


def load_csv(
    path: Path,
    excluded_genres: Iterable[str] = DEFAULT_EXCLUDED_GENRES,
) -> List[Dict[str, Any]]:
    """Liest eine Beatport-/Rekordbox-CSV und liefert normalisierte Tracks."""
    rows, fieldnames = _read_rows(path)
    mapping = _build_header_map(fieldnames)
    if "title" not in mapping:
        raise ValueError(
            f"Keine Titel-Spalte in {path.name} erkannt (Header: {', '.join(fieldnames) or 'leer'})"
        )
    excluded = {genre.lower() for genre in excluded_genres}
    tracks: List[Dict[str, Any]] = []
    seen = set()

    for row in rows:
        title = (row.get(mapping.get("title", ""), "") or "").strip()
        if not title:
            continue
        artist = (row.get(mapping.get("artist", ""), "") or "").strip()
        mix = (row.get(mapping.get("mix", ""), "") or "").strip()
        genre = (row.get(mapping.get("genre", ""), "") or "").strip()
        key_raw = (row.get(mapping.get("key", ""), "") or "").strip()
        bpm = parse_bpm(row.get(mapping.get("bpm", ""), ""))
        duration = parse_duration(row.get(mapping.get("duration", ""), ""))
        identifier = track_id(artist, title, mix)
        if identifier in seen:
            continue
        seen.add(identifier)

        flags: List[str] = []
        if bpm is None:
            flags.append("MISSING_BPM")
        if normalize_key(key_raw) is None:
            flags.append("MISSING_KEY")
        if any(token in genre.lower() for token in excluded if token):
            flags.append("COMMERCIAL_EDM")
        if duration is None:
            flags.append("MISSING_DURATION")

        tracks.append(
            {
                "id": identifier,
                "title": title,
                "artist": artist or "Unbekannt",
                "mix": mix,
                "label": (row.get(mapping.get("label", ""), "") or "").strip(),
                "genre": genre,
                "bpm": bpm,
                "key_raw": key_raw,
                "key": normalize_key(key_raw),
                "duration_s": duration,
                "isrc": (row.get(mapping.get("isrc", ""), "") or "").strip(),
                "released": (row.get(mapping.get("released", ""), "") or "").strip(),
                "flags": flags,
                "source": "new",
            }
        )
    return tracks


def mark_proven(tracks: List[Dict[str, Any]], proven_ids: Iterable[str]) -> int:
    known = set(proven_ids)
    hits = 0
    for track in tracks:
        if track["id"] in known:
            track["source"] = "proven"
            hits += 1
    return hits


def summarize(tracks: List[Dict[str, Any]]) -> Dict[str, Any]:
    flagged = sum(1 for track in tracks if track["flags"])
    return {
        "tracks": len(tracks),
        "flagged": flagged,
        "missing_bpm": sum(1 for track in tracks if "MISSING_BPM" in track["flags"]),
        "missing_key": sum(1 for track in tracks if "MISSING_KEY" in track["flags"]),
        "commercial_edm": sum(1 for track in tracks if "COMMERCIAL_EDM" in track["flags"]),
        "proven": sum(1 for track in tracks if track["source"] == "proven"),
        "bpm_min": min((t["bpm"] for t in tracks if t["bpm"]), default=None),
        "bpm_max": max((t["bpm"] for t in tracks if t["bpm"]), default=None),
    }


def build_pool(
    csv_path: Path,
    excluded_genres: Iterable[str] = DEFAULT_EXCLUDED_GENRES,
    proven_ids: Optional[Iterable[str]] = None,
    drop_excluded: bool = False,
) -> Dict[str, Any]:
    tracks = load_csv(csv_path, excluded_genres=excluded_genres)
    if drop_excluded:
        tracks = [track for track in tracks if "COMMERCIAL_EDM" not in track["flags"]]
    proven_hits = mark_proven(tracks, proven_ids or [])
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": {
            "file": csv_path.name,
            "sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
        },
        "excluded_genres": sorted({genre for genre in excluded_genres}),
        "proven_hits": proven_hits,
        "summary": summarize(tracks),
        "tracks": tracks,
    }


def write_json(payload: Any, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def proven_ids_from(paths: Iterable[Path]) -> List[str]:
    """Sammelt Track-IDs aus Pool-JSONs oder reinen ID/Tracklisten."""
    ids: List[str] = []
    for path in paths:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            data = json.loads(text)
            if isinstance(data, dict) and isinstance(data.get("tracks"), list):
                ids.extend(track["id"] for track in data["tracks"] if track.get("id"))
            elif isinstance(data, dict) and isinstance(data.get("plays"), list):
                ids.extend(play["id"] for play in data["plays"] if play.get("id"))
        else:
            ids.extend(line.strip() for line in text.splitlines() if line.strip())
    return ids
