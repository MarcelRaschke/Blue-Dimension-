"""Messliste: Tracks ohne verifizierte Key/BPM-Daten als Markdown aufbereiten."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

UNKNOWN_ARTIST = "Unbekannt"


def track_reasons(track: Dict[str, Any]) -> List[str]:
    reasons: List[str] = []
    flags = track.get("flags") or []
    if "MISSING_KEY" in flags or not track.get("key"):
        reasons.append("Key")
    if "MISSING_BPM" in flags or not track.get("bpm"):
        reasons.append("BPM")
    if "COMMERCIAL_EDM" in flags:
        reasons.append("EDM-Verdacht")
    if (track.get("artist") or UNKNOWN_ARTIST) == UNKNOWN_ARTIST:
        reasons.append("Artist unklar")
    return reasons


def build_measure_list(pool: Dict[str, Any], title: str = "Musik") -> Dict[str, Any]:
    tracks: List[Dict[str, Any]] = []
    folders: Dict[str, int] = {}
    reasons_counter: Dict[str, int] = {}

    source_tracks = pool.get("tracks", [])
    for track in source_tracks:
        reasons = track_reasons(track)
        for reason in reasons:
            reasons_counter[reason] = reasons_counter.get(reason, 0) + 1
        folder = track.get("folder") or "(ohne Ordner)"
        folders[folder] = folders.get(folder, 0) + 1
        tracks.append(
            {
                "artist": track.get("artist") or UNKNOWN_ARTIST,
                "title": track.get("title") or "",
                "mix": track.get("mix") or "",
                "folder": folder,
                "filename": track.get("filename") or "",
                "reasons": reasons,
            }
        )

    def sort_key(item: Dict[str, Any]) -> tuple:
        unknown = 1 if item["artist"] == UNKNOWN_ARTIST else 0
        return (unknown, item["artist"].lower(), item["title"].lower(), item["mix"].lower())

    tracks.sort(key=sort_key)
    for position, track in enumerate(tracks, start=1):
        track["position"] = position

    actionable = sum(1 for track in tracks if "Artist unklar" not in track["reasons"])
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "title": title,
        "source": pool.get("source", {}),
        "summary": pool.get("summary", {}),
        "total": len(tracks),
        "actionable": actionable,
        "unparsed": len(tracks) - actionable,
        "reasons": reasons_counter,
        "folders": dict(sorted(folders.items(), key=lambda item: (-item[1], item[0]))),
        "tracks": tracks,
    }


def _cell(value: str) -> str:
    return (value or "").replace("|", "\\|")


def render_markdown(report: Dict[str, Any], limit: Optional[int] = None) -> str:
    source = report.get("source", {})
    lines: List[str] = [
        f"# Messliste — {report['title']}",
        "",
        f"- Quelle: `{source.get('file', 'unbekannt')}`"
        + (f" (sha256 `{source.get('sha256', '')[:12]}…`)" if source.get("sha256") else ""),
        f"- Erzeugt: {report['generated_at']}",
        f"- Tracks gesamt: **{report['total']}**",
        f"- Direkt messbar (Artist/Titel erkannt): **{report['actionable']}**",
        f"- Artist unklar (Dateiname ohne `Artist - Title`): **{report['unparsed']}**",
    ]
    duplicates = (report.get("summary") or {}).get("duplicates")
    if duplicates:
        rows = (report.get("summary") or {}).get("rows")
        lines.append(
            f"- Mehrfach gelistete Dateien zusammengefasst: {duplicates}"
            + (f" (aus {rows} Index-Zeilen)" if rows else "")
        )
    reasons = report.get("reasons", {})
    if reasons:
        detail = ", ".join(f"{name}: {count}" for name, count in sorted(reasons.items()))
        lines.append(f"- Gründe: {detail}")
    lines.append("")

    if report.get("folders"):
        lines.append("## Verteilung nach Ordner")
        lines.append("")
        lines.append("| Ordner | Tracks |")
        lines.append("|---|---|")
        for folder, count in report["folders"].items():
            lines.append(f"| {_cell(folder)} | {count} |")
        lines.append("")

    tracks = report["tracks"]
    shown = tracks if limit is None else tracks[:limit]
    lines.append(f"## Tracks ({len(shown)} von {len(tracks)})")
    lines.append("")
    lines.append("| # | Artist | Titel | Mix | Ordner | Grund |")
    lines.append("|---|---|---|---|---|---|")
    for track in shown:
        lines.append(
            f"| {track['position']} | {_cell(track['artist'])} | {_cell(track['title'])} | "
            f"{_cell(track['mix']) or '–'} | {_cell(track['folder'])} | "
            f"{', '.join(track['reasons']) or '–'} |"
        )
    if limit is not None and limit < len(tracks):
        lines.append("")
        lines.append(f"_Gekürzt: {len(tracks) - limit} weitere Tracks nicht gelistet._")
    lines.append("")
    lines.append("## Ablauf")
    lines.append("")
    lines.append(
        "1. `python3 tools/setprep/cli.py waveform` je Track laufen lassen "
        "(oder AI-Track-Analyse für Key/BPM)."
    )
    lines.append("2. Gemessene Werte in die CSV/den Pool zurückschreiben (`bpm`, `key_raw`).")
    lines.append("3. `python3 tools/setprep/cli.py pool --csv …` und `plan` erneut ausführen.")
    lines.append(
        "4. Verbleibende `Artist unklar`-Einträge manuell nachpflegen "
        "(Dateiname ohne `Artist - Titel`-Muster)."
    )
    lines.append("")
    return "\n".join(lines)


def write(report: Dict[str, Any], target: Any, limit: Optional[int] = None) -> Any:
    from pathlib import Path

    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(report, limit=limit), encoding="utf-8")
    return path
