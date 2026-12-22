"""Set-Plan-Generator: Phasen-Dramaturgie, 70/30-Regel, Key/BPM-Kohaerenz."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Sequence

import keys
from pool import display_title

SCHEMA = "djjj.setplan.v1"

PHASES: Sequence[Dict[str, Any]] = (
    {
        "name": "Organic House",
        "bpm": (115, 120),
        "share": 1 / 3,
        "mood": "warme, fliessende Texturen, akustische Instrumente, World-Samples",
    },
    {
        "name": "Deep-Tech & Funky-Groovy",
        "bpm": (122, 126),
        "share": 1 / 3,
        "mood": "hypnotische Synth-Lines, Dub-Einfluesse, federnder Groove",
    },
    {
        "name": "Minimal & Progressive",
        "bpm": (124, 128),
        "share": 1 / 3,
        "mood": "chirurgische Arrangements, Sub-Baesse, Micro-Grooves",
    },
)

MAX_BPM_JUMP = 2.0
MAX_KEY_DISTANCE = 1
CHAIN_BPM_HORIZON = 1.0
CHAIN_BPM_WEIGHT = 4.0
CHAIN_KEY_WEIGHT = 1.0


def _clock(minutes: float) -> str:
    total = int(round(minutes)) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def _eligible(tracks: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        track
        for track in tracks
        if track.get("bpm")
        and track.get("key")
        and "COMMERCIAL_EDM" not in track.get("flags", [])
    ]


def _phase_windows(duration_min: float, phases: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    windows: List[Dict[str, Any]] = []
    cursor = 0.0
    for phase in phases:
        length = duration_min * phase["share"]
        windows.append(
            {
                "name": phase["name"],
                "bpm": phase["bpm"],
                "mood": phase["mood"],
                "start_min": cursor,
                "end_min": cursor + length,
                "length_min": length,
            }
        )
        cursor += length
    return windows


def _key_distance(first: Optional[str], second: Optional[str]) -> Optional[int]:
    return keys.harmonic_distance(first, second)


def _compatible_zones(code: Optional[str]) -> set:
    parsed = keys.parse_camelot(code)
    if parsed is None:
        return set()
    number, letter = parsed
    other = "B" if letter == "A" else "A"
    return {
        f"{number}{letter}",
        f"{number}{other}",
        f"{(number - 2) % 12 + 1}{letter}",
        f"{number % 12 + 1}{letter}",
    }


def bridge_zones(first: Optional[str], second: Optional[str]) -> List[str]:
    """Camelot-Zonen, die zu beiden Nachbarn kompatibel sind (Zwischentrack-Kandidaten)."""
    shared = _compatible_zones(first) & _compatible_zones(second)
    if shared:
        return sorted(shared)
    return sorted(_compatible_zones(first) | _compatible_zones(second))


def _build_chain(
    candidates: List[Dict[str, Any]],
    size: int,
    proven_quota: int,
    lookahead: int = 6,
) -> Dict[str, Any]:
    """Baut eine BPM-monotone Kette mit minimalem Key-Abstand und 70/30-Quote."""
    remaining = sorted(candidates, key=lambda track: (float(track["bpm"]), track.get("key") or ""))
    if not remaining or size <= 0:
        return {"chain": [], "relaxed": False}
    chain: List[Dict[str, Any]] = [remaining.pop(0)]
    proven_used = 1 if chain[0].get("source") == "proven" else 0
    relaxed = False
    warnings: List[str] = []

    while remaining and len(chain) < size:
        current = chain[-1]
        current_bpm = float(current["bpm"])
        remaining = [track for track in remaining if float(track["bpm"]) >= current_bpm]
        if not remaining:
            break
        best: Optional[Dict[str, Any]] = None
        best_score: Optional[float] = None
        horizon = [
            track for track in remaining if float(track["bpm"]) <= current_bpm + CHAIN_BPM_HORIZON
        ]
        if not horizon:
            horizon = remaining[:1]
        for track in horizon[:lookahead]:
            is_proven = track.get("source") == "proven"
            if is_proven and proven_used >= proven_quota:
                continue
            distance = keys.harmonic_distance(current.get("key"), track.get("key"))
            distance = 4 if distance is None else distance
            bpm_delta = float(track["bpm"]) - float(current["bpm"])
            score = (
                bpm_delta * CHAIN_BPM_WEIGHT
                + min(distance, 4) * CHAIN_KEY_WEIGHT
                + (2 if is_proven else 0)
            )
            if best_score is None or score < best_score:
                best_score = score
                best = track
        if best is None:
            compatible_only = horizon[:lookahead]
            if not compatible_only:
                break
            relaxed = True
            warnings.append("Bewaehrt-Quote fuer diese Phase aufgeweicht (zu wenige neue Tracks)")
            best = compatible_only[0]
        for index, track in enumerate(remaining):
            if track is best:
                remaining.pop(index)
                break
        chain.append(best)
        if best.get("source") == "proven":
            proven_used += 1
    return {"chain": chain, "relaxed": relaxed, "warnings": warnings}


def _slot_record(
    position: int,
    start_min: float,
    length_min: float,
    track: Dict[str, Any],
    dj: str,
    previous: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    bpm_delta = None
    key_distance = None
    notes: List[str] = []
    if previous is not None:
        bpm_delta = round(float(track["bpm"]) - float(previous["bpm"]), 2)
        key_distance = _key_distance(previous.get("key"), track.get("key"))
        if abs(bpm_delta) > MAX_BPM_JUMP:
            notes.append(f"BPM-Sprung {bpm_delta:+.1f} ueber Limit {MAX_BPM_JUMP:.0f}")
        if key_distance is not None and key_distance > MAX_KEY_DISTANCE:
            bridge = bridge_zones(previous.get("key"), track.get("key"))
            hint = f"Zwischentrack {', '.join(bridge[:3])}" if bridge else "Pitch-Play"
            notes.append(
                f"Key-Abstand {key_distance} ({previous.get('key')} -> {track.get('key')}): {hint}"
            )
        if track.get("_window_exception"):
            notes.append("BPM ausserhalb Phasenfenster (Ausnahme)")
        if key_distance == 0:
            notes.append("identischer Key, Layer-/Loop-Uebergang empfohlen")
        elif key_distance == 1:
            notes.append("harmonisch kompatibel")
    return {
        "position": position,
        "start": _clock(start_min),
        "end": _clock(start_min + length_min),
        "dj": dj,
        "track": {
            "id": track["id"],
            "artist": track.get("artist"),
            "title": track.get("title"),
            "mix": track.get("mix"),
            "bpm": track["bpm"],
            "key": track.get("key"),
            "genre": track.get("genre"),
            "label": track.get("label"),
            "source": track.get("source", "new"),
        },
        "bpm_delta": bpm_delta,
        "key_distance": key_distance,
        "window_exception": bool(track.get("_window_exception")),
        "notes": notes,
    }


def build_plan(
    pool: Dict[str, Any],
    duration_min: float = 360.0,
    djs: Sequence[str] = ("DJ A", "DJ B"),
    block_min: float = 90.0,
    session_start: str = "00:00",
    avg_track_min: float = 6.0,
    new_ratio: float = 0.7,
    bpm_tolerance: float = 0.0,
    event: str = "Blue Dimension",
    run_date: Optional[str] = None,
) -> Dict[str, Any]:
    tracks = pool.get("tracks", [])
    eligible = _eligible(tracks)
    eligible_ids = {track["id"] for track in eligible}
    flagged_out = [track for track in tracks if track["id"] not in eligible_ids]
    windows = _phase_windows(duration_min, PHASES)
    start_offset = _parse_clock(session_start)
    warnings: List[str] = []

    if len(eligible) < 8:
        warnings.append(
            f"Nur {len(eligible)} verwertbare Tracks (BPM+Key vorhanden, kein kommerzielles EDM) "
            "- Pool vor der Sendung aufstocken."
        )

    phase_plans: List[Dict[str, Any]] = []
    used_ids: set = set()
    previous_track: Optional[Dict[str, Any]] = None
    previous_end_bpm: Optional[float] = None
    cursor_min = 0.0

    for window in windows:
        slots_target = max(1, int(round(window["length_min"] / avg_track_min)))
        proven_quota = max(0, int(round(slots_target * (1 - new_ratio))))
        low, high = window["bpm"]
        phase_warnings: List[str] = []

        candidates = [
            track
            for track in eligible
            if track["id"] not in used_ids
            and low - bpm_tolerance <= float(track["bpm"]) <= high + bpm_tolerance
        ]
        if len(candidates) < slots_target:
            widened = []
            for track in eligible:
                if track["id"] in used_ids:
                    continue
                bpm = float(track["bpm"])
                if low - 2 <= bpm <= high + 2:
                    if low <= bpm <= high:
                        widened.append(track)
                    else:
                        widened.append({**track, "_window_exception": True})
            extra = sum(1 for track in widened if track.get("_window_exception"))
            if len(widened) > len(candidates):
                phase_warnings.append(
                    f"BPM-Fenster {low:.0f}-{high:.0f} zu klein: {extra} Track(s) aus +/-2 BPM "
                    "als Ausnahme markiert"
                )
                candidates = widened
        if not candidates:
            phase_warnings.append(
                f"Kein Track im BPM-Fenster {low:.0f}-{high:.0f} - Phase bleibt offen."
            )
            phase_plans.append(
                {
                    **{key: window[key] for key in ("name", "bpm", "mood")},
                    "start": _clock(start_offset + window["start_min"]),
                    "end": _clock(start_offset + window["end_min"]),
                    "slots": [],
                    "reserve": [],
                    "warnings": phase_warnings,
                }
            )
            cursor_min = window["end_min"]
            continue

        built_chain = _build_chain(candidates, slots_target, proven_quota)
        ordered = built_chain["chain"]
        phase_warnings.extend(built_chain.get("warnings", []))

        proven_used = sum(1 for track in ordered if track.get("source") == "proven")
        if proven_used > proven_quota:
            phase_warnings.append(
                f"Bewaehrt-Anteil {proven_used}/{len(ordered)} ueber Quote {proven_quota} "
                "- neue Tracks fehlen im Fenster."
            )
        if len(ordered) < slots_target:
            phase_warnings.append(
                f"Nur {len(ordered)} von {slots_target} Slots belegbar - Pool-Reserve pruefen."
            )
        used_ids.update(track["id"] for track in ordered)

        slot_length = window["length_min"] / max(len(ordered), 1)
        slots: List[Dict[str, Any]] = []
        for index, track in enumerate(ordered):
            slot_start = cursor_min + index * slot_length
            dj_index = int((start_offset + slot_start) // block_min) % len(djs)
            record = _slot_record(
                position=index + 1,
                start_min=start_offset + slot_start,
                length_min=slot_length,
                track=track,
                dj=djs[dj_index],
                previous=previous_track,
            )
            if index == 0 and previous_end_bpm is not None:
                jump = float(track["bpm"]) - previous_end_bpm
                if abs(jump) > MAX_BPM_JUMP:
                    phase_warnings.append(
                        f"Phasenwechsel-Sprung {jump:+.1f} BPM ({window['name']})"
                    )
            slots.append(record)
            previous_track = track
        if ordered:
            previous_end_bpm = float(ordered[-1]["bpm"])

        reserve = [track for track in candidates if track["id"] not in used_ids]
        reserve.sort(key=lambda track: (track["bpm"], track["key"] or ""))
        phase_plans.append(
            {
                **{key: window[key] for key in ("name", "bpm", "mood")},
                "start": _clock(start_offset + window["start_min"]),
                "end": _clock(start_offset + window["end_min"]),
                "slots": slots,
                "reserve": [
                    {
                        "id": track["id"],
                        "artist": track.get("artist"),
                        "title": track.get("title"),
                        "mix": track.get("mix"),
                        "bpm": track["bpm"],
                        "key": track.get("key"),
                        "source": track.get("source", "new"),
                    }
                    for track in reserve[:8]
                ],
                "warnings": phase_warnings,
            }
        )
        cursor_min = window["end_min"]

    total_slots = sum(len(phase["slots"]) for phase in phase_plans)
    proven_total = sum(
        1 for phase in phase_plans for slot in phase["slots"] if slot["track"]["source"] == "proven"
    )
    new_total = total_slots - proven_total
    actual_ratio = round(new_total / total_slots, 3) if total_slots else 0.0
    if total_slots and abs(actual_ratio - new_ratio) > 0.05:
        warnings.append(
            f"Neu-Anteil {actual_ratio:.0%} weicht von Ziel {new_ratio:.0%} ab "
            f"({new_total} neu / {proven_total} bewaehrt)."
        )

    todos = [
        "Pool in Rekordbox importieren und Hot-Cues je Slot pruefen",
        "USB-Pool (2x identisch) inkl. Fallback-Ordner pro Phase erstellen",
        "Verifizierte Key/BPM-Daten fuer markierte Tracks nachmessen (AI-Track-Analyse)",
        "3-Band-Waveform je Slot-Track exportieren (tools/setprep waveform) und in TouchDesigner laden",
        "TrackID-History nach der Sendung auswerten (tools/setprep trackids)",
    ]

    return {
        "schema": SCHEMA,
        "event": {
            "anlass": event,
            "datum": run_date or date.today().isoformat(),
            "fenster": f"{session_start}-{_clock(start_offset + duration_min)}",
            "dauer_min": duration_min,
            "b2b": len(djs) > 1,
            "djs": list(djs),
            "block_min": block_min,
        },
        "ratio": {
            "ziel_neu": new_ratio,
            "ist_neu": actual_ratio,
            "slots_gesamt": total_slots,
            "neu": new_total,
            "bewaehrt": proven_total,
        },
        "phases": phase_plans,
        "excluded_from_plan": [
            {
                "id": track.get("id"),
                "titel": display_title(track),
                "flags": track.get("flags", []),
            }
            for track in flagged_out
        ],
        "warnings": warnings,
        "todos": todos,
    }


def _parse_clock(value: str) -> float:
    parts = value.split(":")
    if len(parts) != 2:
        return 0.0
    return float(parts[0]) * 60 + float(parts[1])


def render_markdown(plan: Dict[str, Any]) -> str:
    event = plan["event"]
    ratio = plan["ratio"]
    lines: List[str] = [
        f"# Set-Plan {event['anlass']}",
        "",
        f"- Datum: {event['datum']}",
        f"- Fenster: {event['fenster']} ({event['dauer_min']:.0f} Min.)",
        f"- Format: {'B2B' if event['b2b'] else 'Solo'} - {', '.join(event['djs'])} "
        f"(Wechsel alle {event['block_min']:.0f} Min.)",
        f"- Slots: {ratio['slots_gesamt']} - Neu {ratio['neu']} ({ratio['ist_neu']:.0%}) / "
        f"Bewaehrt {ratio['bewaehrt']} (Ziel {ratio['ziel_neu']:.0%} neu)",
        "",
    ]
    for phase in plan["phases"]:
        low, high = phase["bpm"]
        lines.append(f"## Phase: {phase['name']} ({phase['start']}-{phase['end']})")
        lines.append("")
        lines.append(f"- BPM-Fenster: {low:.0f}-{high:.0f}")
        lines.append(f"- Charakter: {phase['mood']}")
        lines.append("")
        if not phase["slots"]:
            lines.append("_Keine Slots belegbar._")
            lines.append("")
            continue
        lines.append("| # | Zeit | DJ | Track | Key | BPM | Quelle | Uebergang |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for slot in phase["slots"]:
            track = slot["track"]
            transition = "; ".join(slot["notes"]) or "frei"
            lines.append(
                f"| {slot['position']} | {slot['start']} | {slot['dj']} | "
                f"{track['artist']} - {track['title']} | {track['key']} | "
                f"{float(track['bpm']):.0f} | {track['source']} | {transition} |"
            )
        lines.append("")
        if phase["reserve"]:
            lines.append("**Pool-Reserve:** " + ", ".join(
                f"{item['artist']} - {item['title']} ({item['key']}, {float(item['bpm']):.0f})"
                for item in phase["reserve"]
            ))
            lines.append("")
        for warning in phase["warnings"]:
            lines.append(f"- WARNUNG: {warning}")
        if phase["warnings"]:
            lines.append("")
    if plan["warnings"]:
        lines.append("## Warnungen")
        lines.append("")
        lines.extend(f"- {warning}" for warning in plan["warnings"])
        lines.append("")
    if plan["excluded_from_plan"]:
        lines.append("## Nicht eingeplant (Datenluecke oder Ausschluss)")
        lines.append("")
        for item in plan["excluded_from_plan"]:
            lines.append(f"- {item['titel']}: {', '.join(item['flags']) or 'ausgeschlossen'}")
        lines.append("")
    lines.append("## Offene To-dos")
    lines.append("")
    lines.extend(f"- [ ] {todo}" for todo in plan["todos"])
    lines.append("")
    return "\n".join(lines)
