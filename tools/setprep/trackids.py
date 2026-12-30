"""TrackID-Auswertung: Rekordbox-History oder Text-Tracklist gegen den Pool matchen."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    from defusedxml.ElementTree import fromstring as _safe_fromstring
except ImportError:
    _safe_fromstring = None

from keys import normalize_key
from pool import track_id

SCHEMA = "djjj.trackids.v1"
HISTORY_NAMES = ("history", "historie", "verlauf")


# defusedxml liefert Elemente des Standard-Parsers; der Typ wird hier nur als Hinweis geführt.
Element = Any


def _parse_xml(raw: bytes) -> Element:
    """Rekordbox-XML nur mit defusedxml lesen (kein Rückfall auf den ungesicherten Standard-Parser)."""
    if _safe_fromstring is None:
        raise RuntimeError(
            "defusedxml fehlt, Rekordbox-XML wird nicht ungeschützt gelesen. "
            "Installieren mit: python3 -m pip install -r requirements-setprep.txt"
        )
    return _safe_fromstring(raw)


def _float(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(str(value).replace(",", "."))
    except ValueError:
        return None


def _collection(root: Element) -> Dict[str, Dict[str, Any]]:
    tracks: Dict[str, Dict[str, Any]] = {}
    collection = root.find("COLLECTION")
    if collection is None:
        return tracks
    for element in collection.findall("TRACK"):
        identifier = element.get("TrackID")
        if not identifier:
            continue
        tracks[identifier] = {
            "artist": element.get("Artist") or "",
            "title": element.get("Name") or "",
            "mix": element.get("MixName") or "",
            "bpm": _float(element.get("AverageBpm")),
            "key": normalize_key(element.get("Tonality")),
            "duration_s": _float(element.get("TotalTime")),
            "genre": element.get("Genre") or "",
            "label": element.get("Label") or "",
        }
    return tracks


def _history_nodes(root: Element) -> List[Element]:
    history: List[Element] = []
    playlists = root.find("PLAYLISTS")
    if playlists is None:
        return history
    for node in playlists.iter("NODE"):
        name = (node.get("Name") or "").strip().lower()
        if name in HISTORY_NAMES:
            history.append(node)
    return history


def parse_rekordbox(
    xml_path: Path,
    session: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Liest gespielte Tracks aus einer Rekordbox-XML (History oder Playlist)."""
    root = _parse_xml(Path(xml_path).read_bytes())
    collection = _collection(root)
    sessions = _history_nodes(root)

    if not sessions:
        playlist = root.find("PLAYLISTS")
        sessions = [node for node in playlist.iter("NODE")] if playlist is not None else []

    selected: List[Tuple[str, Element]] = []
    for node in sessions:
        entries = [
            child
            for child in node
            if child.tag == "TRACK"
        ]
        name = (node.get("Name") or "").strip()
        if not entries:
            for child in node.iter("NODE"):
                if child.findall("TRACK"):
                    entries = child.findall("TRACK")
                    name = (child.get("Name") or name).strip()
        if session and name and session not in name:
            continue
        if entries:
            selected.append((name or str(xml_path.stem), entries))

    plays: List[Dict[str, Any]] = []
    position = 0
    for session_name, entries in selected:
        for entry in entries:
            key = entry.get("Key") or entry.get("TrackID")
            record = collection.get(key or "", {})
            artist = record.get("artist") or entry.get("Artist") or ""
            title = record.get("title") or entry.get("Name") or ""
            mix = record.get("mix") or entry.get("MixName") or ""
            if not title:
                continue
            position += 1
            plays.append(
                {
                    "position": position,
                    "session": session_name,
                    "track_id": track_id(artist, title, mix),
                    "artist": artist,
                    "title": title,
                    "mix": mix,
                    "bpm": record.get("bpm") or _float(entry.get("AverageBpm")),
                    "key": record.get("key") or normalize_key(entry.get("Tonality")),
                    "genre": record.get("genre") or entry.get("Genre") or "",
                }
            )
    return plays


def parse_text_tracklist(path: Path) -> List[Dict[str, Any]]:
    plays: List[Dict[str, Any]] = []
    position = 0
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        cleaned = re.sub(r"^\s*(?:\d+[\).\-\s]+|\[\d+:\d+\]\s*)", "", line).strip()
        if not cleaned or cleaned.startswith("#"):
            continue
        parts = re.split(r"\s+[-\u2013]\s+", cleaned, maxsplit=1)
        artist, title = (parts[0], parts[1]) if len(parts) == 2 else ("", parts[0])
        position += 1
        plays.append(
            {
                "position": position,
                "session": "tracklist",
                "track_id": track_id(artist, title),
                "artist": artist,
                "title": title,
                "mix": "",
                "bpm": None,
                "key": None,
                "genre": "",
            }
        )
    return plays


def load_plays(path: Path, session: Optional[str] = None) -> List[Dict[str, Any]]:
    suffix = Path(path).suffix.lower()
    if suffix in {".xml", ".rekordbox"}:
        return parse_rekordbox(path, session=session)
    return parse_text_tracklist(path)


def _normalize_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def match_play(play: Dict[str, Any], pool: Dict[str, Any], threshold: float = 0.86) -> Tuple[Optional[Dict[str, Any]], float]:
    direct = {track["id"]: track for track in pool.get("tracks", [])}
    if play["track_id"] in direct:
        return direct[play["track_id"]], 1.0
    target = _normalize_text(f"{play.get('artist', '')} {play.get('title', '')} {play.get('mix', '')}")
    best: Tuple[float, Optional[Dict[str, Any]]] = (0.0, None)
    for track in pool.get("tracks", []):
        candidate = _normalize_text(
            f"{track.get('artist', '')} {track.get('title', '')} {track.get('mix', '')}"
        )
        score = SequenceMatcher(None, target, candidate).ratio()
        if score > best[0]:
            best = (score, track)
    if best[1] is not None and best[0] >= threshold:
        return best[1], best[0]
    return None, best[0]


def build_report(
    plays: List[Dict[str, Any]],
    pool: Optional[Dict[str, Any]] = None,
    plan: Optional[Dict[str, Any]] = None,
    threshold: float = 0.86,
) -> Dict[str, Any]:
    entries: List[Dict[str, Any]] = []
    matched = 0
    for play in plays:
        pool_track, score = (None, 0.0)
        if pool is not None:
            pool_track, score = match_play(play, pool, threshold=threshold)
        if pool_track is not None:
            matched += 1
        entries.append(
            {
                **play,
                "matched": pool_track is not None,
                "match_score": round(score, 3),
                "pool_source": (pool_track or {}).get("source"),
            }
        )

    report: Dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "stats": {
            "plays": len(entries),
            "matched": matched,
            "unmatched": len(entries) - matched,
            "match_rate": round(matched / len(entries), 3) if entries else 0.0,
        },
        "plays": entries,
        "unknown": [
            {
                "position": entry["position"],
                "artist": entry["artist"],
                "title": entry["title"],
                "match_score": entry["match_score"],
            }
            for entry in entries
            if not entry["matched"]
        ],
    }
    if plan is not None:
        report["plan_deviation"] = compare_with_plan(entries, plan)
    return report


def _plan_slots(plan: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    for phase in plan.get("phases", []):
        for slot in phase.get("slots", []):
            yield slot


def compare_with_plan(entries: List[Dict[str, Any]], plan: Dict[str, Any]) -> Dict[str, Any]:
    planned = [
        {
            "position": index + 1,
            "id": slot["track"]["id"],
            "title": f"{slot['track']['artist']} - {slot['track']['title']}",
            "phase": phase["name"],
            "slot_position": slot["position"],
        }
        for index, (phase, slot) in enumerate(
            (phase, slot) for phase in plan.get("phases", []) for slot in phase.get("slots", [])
        )
    ]
    played_ids = [entry["track_id"] for entry in entries]
    played_set = set(played_ids)
    planned_set = {item["id"] for item in planned}
    order_matches = 0
    for index, item in enumerate(planned):
        if index < len(played_ids) and played_ids[index] == item["id"]:
            order_matches += 1
    return {
        "planned": len(planned),
        "played": len(played_ids),
        "planned_not_played": [
            {"id": item["id"], "title": item["title"], "phase": item["phase"]}
            for item in planned
            if item["id"] not in played_set
        ],
        "played_not_planned": [
            entry["track_id"] for entry in entries if entry["track_id"] not in planned_set
        ],
        "position_matches": order_matches,
    }


def render_markdown(report: Dict[str, Any], title: str = "Tracklist") -> str:
    stats = report["stats"]
    lines: List[str] = [
        f"# {title}",
        "",
        f"- Tracks gespielt: {stats['plays']}",
        f"- Im Pool erkannt: {stats['matched']} ({stats['match_rate']:.0%})",
        f"- Unbekannt: {stats['unmatched']}",
        "",
        "| # | Artist | Titel | Key | BPM | Pool |",
        "|---|---|---|---|---|---|",
    ]
    for entry in report["plays"]:
        key = entry.get("key") or "-"
        bpm = f"{entry['bpm']:.0f}" if entry.get("bpm") else "-"
        pool_state = "ja" if entry["matched"] else "nein"
        mix = f" ({entry['mix']})" if entry.get("mix") else ""
        lines.append(
            f"| {entry['position']} | {entry['artist'] or '-'} | {entry['title']}{mix} | "
            f"{key} | {bpm} | {pool_state} |"
        )
    lines.append("")
    if report.get("unknown"):
        lines.append("## Unbekannte TrackIDs")
        lines.append("")
        for item in report["unknown"]:
            lines.append(
                f"- Platz {item['position']}: {item['artist'] or '?'} - {item['title']} "
                f"(Aehnlichkeit {item['match_score']:.2f})"
            )
        lines.append("")
    deviation = report.get("plan_deviation")
    if deviation:
        lines.append("## Abweichung zum Set-Plan")
        lines.append("")
        lines.append(
            f"- Geplant {deviation['planned']}, gespielt {deviation['played']}, "
            f"Positionstreffer {deviation['position_matches']}"
        )
        for item in deviation["planned_not_played"]:
            lines.append(f"- Nicht gespielt: {item['title']} ({item['phase']})")
        if deviation["played_not_planned"]:
            lines.append(
                f"- Spontan zusaetzlich: {len(deviation['played_not_planned'])} Track(s)"
            )
        lines.append("")
    return "\n".join(lines)


def write_report(report: Dict[str, Any], json_path: Path, markdown_path: Optional[Path] = None, title: str = "Tracklist") -> None:
    Path(json_path).parent.mkdir(parents=True, exist_ok=True)
    Path(json_path).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    if markdown_path is not None:
        Path(markdown_path).parent.mkdir(parents=True, exist_ok=True)
        Path(markdown_path).write_text(render_markdown(report, title=title), encoding="utf-8")
