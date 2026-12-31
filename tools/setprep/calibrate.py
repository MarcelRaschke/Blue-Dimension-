"""Key/BPM-Schaetzung gegen Referenzwerte pruefen und die beste Key-Variante waehlen."""

from __future__ import annotations

import csv
import json
from difflib import SequenceMatcher
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

import analyze
import keys

FIELD_ALIASES = {
    "file": ("file", "filename", "datei", "audio"),
    "artist": ("artist", "interpret", "künstler", "kuenstler"),
    "title": ("title", "titel", "track"),
    "key": ("key", "tonart", "key_raw"),
    "bpm": ("bpm", "tempo", "bpm_ref"),
}
KEY_TOLERANCE_SEMITONES = 2


def load_references(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        sample = handle.read(4096)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        for index, raw in enumerate(csv.DictReader(handle, dialect=dialect), start=1):
            lowered = {key.strip().lower(): (value or "").strip() for key, value in raw.items() if key}
            row: Dict[str, Any] = {"line": index}
            for field, aliases in FIELD_ALIASES.items():
                row[field] = next((lowered[alias] for alias in aliases if lowered.get(alias)), "")
            reference_key = keys.normalize_key(row["key"]) if row["key"] else None
            row["key_camelot"] = reference_key
            try:
                row["bpm_value"] = float(row["bpm"].replace(",", ".")) if row["bpm"] else None
            except ValueError:
                row["bpm_value"] = None
            if not row["file"] and not (row["artist"] and row["title"]):
                continue
            rows.append(row)
    return rows


def _similarity(first: str, second: str) -> float:
    return SequenceMatcher(None, first.lower(), second.lower()).ratio()


def match_audio(reference: Dict[str, Any], files: Sequence[Path]) -> Optional[Path]:
    if reference.get("file"):
        wanted = Path(reference["file"]).name.lower()
        for path in files:
            if path.name.lower() == wanted:
                return path
    if reference.get("artist") and reference.get("title"):
        wanted = f"{reference['artist']} - {reference['title']}"
        best: Optional[Path] = None
        best_score = 0.0
        for path in files:
            score = _similarity(path.stem, wanted)
            if score > best_score:
                best_score = score
                best = path
        if best is not None and best_score >= 0.6:
            return best
    if reference.get("title"):
        best = None
        best_score = 0.0
        for path in files:
            score = _similarity(path.stem, reference["title"])
            if score > best_score:
                best_score = score
                best = path
        if best is not None and best_score >= 0.7:
            return best
    return None


def score_key(estimated: Optional[str], reference: Optional[str]) -> Dict[str, Any]:
    if not estimated or not reference:
        return {"exact": False, "compatible": False, "distance": None, "mode_confused": False}
    distance = keys.harmonic_distance(estimated, reference)
    exact = estimated == reference
    return {
        "exact": exact,
        "compatible": (not exact) and keys.compatible(estimated, reference, max_distance=1),
        "distance": distance,
        "mode_confused": bool(estimated[:-1] == reference[:-1]),
    }


def score_bpm(estimated: Optional[float], reference: Optional[float]) -> Dict[str, Any]:
    if estimated is None or reference is None or reference <= 0:
        return {"error": None, "ratio": None, "kind": "unbekannt"}
    error = float(estimated) - float(reference)
    ratio = float(estimated) / float(reference)
    if abs(error) <= 0.5:
        kind = "genau"
    elif abs(error) <= 2.0:
        kind = "nah"
    elif 1.9 <= ratio <= 2.1 or 0.45 <= ratio <= 0.55:
        kind = "oktav"
    else:
        kind = "daneben"
    return {"error": round(error, 2), "ratio": round(ratio, 3), "kind": kind}


def run_calibration(
    references: Sequence[Dict[str, Any]],
    audio_dir: Optional[Path] = None,
    variants: Sequence[str] = tuple(analyze.KEY_VARIANTS),
    min_bpm: float = analyze.MIN_BPM,
    max_bpm: float = analyze.MAX_BPM,
    progress: Optional[Any] = None,
) -> Dict[str, Any]:
    files = sorted(
        item
        for item in (Path(audio_dir).rglob("*") if audio_dir else [])
        if item.is_file()
    )
    records: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []
    for reference in references:
        path = match_audio(reference, files) if audio_dir else None
        if path is None:
            unmatched.append(
                {"line": reference["line"], "file": reference.get("file") or "",
                 "artist": reference.get("artist") or "", "title": reference.get("title") or ""}
            )
            continue
        entry: Dict[str, Any] = {
            "reference": {
                "file": path.name,
                "key_camelot": reference.get("key_camelot"),
                "bpm": reference.get("bpm_value"),
            },
            "estimates": {},
        }
        for variant in variants:
            try:
                result = analyze.analyze_file(path, min_bpm=min_bpm, max_bpm=max_bpm, key_variant=variant)
            except (ValueError, RuntimeError) as error:
                entry.setdefault("errors", {})[variant] = str(error)
                continue
            entry["estimates"][variant] = {
                "key_camelot": result["key_camelot"],
                "key": result["key"],
                "key_confidence": result["key_confidence"],
                "bpm": result["bpm"],
                "bpm_confidence": result["bpm_confidence"],
            }
        records.append(entry)
        if progress is not None:
            progress(entry)

    summary: Dict[str, Any] = {}
    for variant in variants:
        estimates = [
            record["estimates"][variant]
            for record in records
            if variant in record["estimates"]
        ]
        key_scores = [
            score_key(estimate["key_camelot"], record["reference"]["key_camelot"])
            for record, estimate in zip(
                [r for r in records if variant in r["estimates"]], estimates
            )
        ]
        bpm_scores = [
            score_bpm(estimate["bpm"], record["reference"]["bpm"])
            for record, estimate in zip(
                [r for r in records if variant in r["estimates"]], estimates
            )
        ]
        scored_bpm = [item for item in bpm_scores if item["kind"] != "unbekannt"]
        summary[variant] = {
            "tracks": len(estimates),
            "key_exact": sum(1 for item in key_scores if item["exact"]),
            "key_compatible": sum(1 for item in key_scores if item["compatible"]),
            "key_mode_confused": sum(1 for item in key_scores if item["mode_confused"]),
            "key_exact_rate": round(
                sum(1 for item in key_scores if item["exact"]) / len(key_scores), 3
            ) if key_scores else 0.0,
            "key_within_tolerance": sum(
                1
                for item in key_scores
                if item["exact"] or item["compatible"]
            ),
            "bpm_scored": len(scored_bpm),
            "bpm_exact": sum(1 for item in scored_bpm if item["kind"] == "genau"),
            "bpm_close": sum(1 for item in scored_bpm if item["kind"] == "nah"),
            "bpm_octave": sum(1 for item in scored_bpm if item["kind"] == "oktav"),
            "bpm_off": sum(1 for item in scored_bpm if item["kind"] == "daneben"),
        }

    ranked = sorted(
        summary.items(),
        key=lambda item: (item[1]["key_exact"] * 2 + item[1]["key_within_tolerance"], item[1]["key_exact"]),
        reverse=True,
    )
    return {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "references": len(references),
        "matched": len(records),
        "unmatched": unmatched,
        "variants": list(variants),
        "summary": summary,
        "recommended_variant": ranked[0][0] if ranked else None,
        "records": records,
    }


def render_markdown(report: Dict[str, Any]) -> str:
    lines: List[str] = [
        "# Key/BPM-Kalibrierung",
        "",
        f"- Erzeugt: {report['generated_at']}",
        f"- Referenzen: {report['references']}, zugeordnet: {report['matched']}, "
        f"ohne Audio: {len(report['unmatched'])}",
    ]
    if report.get("recommended_variant"):
        lines.append(f"- Empfehlung: **{report['recommended_variant']}**")
    lines += ["", "## Varianten", ""]
    lines.append("| Variante | Tracks | Key exakt | kompatibel | Dur/Moll verwechselt | BPM genau | BPM nah | BPM Oktav | BPM daneben |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for variant, data in report["summary"].items():
        lines.append(
            f"| {variant} | {data['tracks']} | {data['key_exact']} ({data['key_exact_rate']:.0%}) | "
            f"{data['key_compatible']} | {data['key_mode_confused']} | {data['bpm_exact']} | "
            f"{data['bpm_close']} | {data['bpm_octave']} | {data['bpm_off']} |"
        )
    if report["unmatched"]:
        lines += ["", "## Ohne Audio", ""]
        for item in report["unmatched"]:
            label = item["file"] or f"{item['artist']} - {item['title']}"
            lines.append(f"- {label}")
    lines += ["", "## Details", "", "| Datei | Referenz | " + " | ".join(report["variants"]) + " |"]
    lines.append("|---|---|" + "---|" * len(report["variants"]))
    for record in report["records"]:
        reference = record["reference"]
        reference_text = f"{reference['key_camelot'] or '?'} / {reference['bpm'] or '?'} BPM"
        cells = []
        for variant in report["variants"]:
            estimate = record["estimates"].get(variant)
            cells.append(
                f"{estimate['key_camelot']} / {estimate['bpm']:.0f}" if estimate else "Fehler"
            )
        lines.append(f"| {reference['file']} | {reference_text} | " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)


def write(report: Dict[str, Any], json_target: Path, markdown_target: Optional[Path] = None) -> Path:
    path = Path(json_target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if markdown_target is not None:
        md = Path(markdown_target)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(render_markdown(report), encoding="utf-8")
    return path
