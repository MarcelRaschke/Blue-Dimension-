"""Camelot-Notation, Key-Normalisierung und harmonische Kompatibilitaet."""

from __future__ import annotations

import re
from typing import Optional, Tuple

PITCH_CLASS = {
    "c": 0, "b#": 0,
    "c#": 1, "db": 1,
    "d": 2,
    "d#": 3, "eb": 3,
    "e": 4, "fb": 4,
    "f": 5, "e#": 5,
    "f#": 6, "gb": 6,
    "g": 7,
    "g#": 8, "ab": 8,
    "a": 9,
    "a#": 10, "bb": 10,
    "b": 11, "cb": 11,
}

MINOR_CAMELOT = {8: 1, 3: 2, 10: 3, 5: 4, 0: 5, 7: 6, 2: 7, 9: 8, 4: 9, 11: 10, 6: 11, 1: 12}
MAJOR_CAMELOT = {11: 1, 6: 2, 1: 3, 8: 4, 3: 5, 10: 6, 5: 7, 0: 8, 7: 9, 2: 10, 9: 11, 4: 12}

CAMELOT_TO_NAME = {
    "1A": "Ab minor", "2A": "Eb minor", "3A": "Bb minor", "4A": "F minor",
    "5A": "C minor", "6A": "G minor", "7A": "D minor", "8A": "A minor",
    "9A": "E minor", "10A": "B minor", "11A": "F# minor", "12A": "C# minor",
    "1B": "B major", "2B": "F# major", "3B": "Db major", "4B": "Ab major",
    "5B": "Eb major", "6B": "Bb major", "7B": "F major", "8B": "C major",
    "9B": "G major", "10B": "D major", "11B": "A major", "12B": "E major",
}

_ACCIDENTALS = str.maketrans({"\u266f": "#", "\u266d": "b", "\u266e": "", " ": ""})
_KEY_RE = re.compile(r"^(?P<note>[a-g])(?P<acc>[#b]?)(?P<mode>maj|min|m|major|minor|moll|dur)?$")
_CAMELOT_RE = re.compile(r"^(?P<num>1[0-2]|[1-9])(?P<letter>[ab])$")
_MINOR_MODES = {"m", "min", "minor", "moll"}
_MAJOR_MODES = {"maj", "major", "dur"}


def normalize_key(raw: Optional[str]) -> Optional[str]:
    """Wandelt Beatport-/Rekordbox-/Camelot-Schreibweisen in Camelot-Code um."""
    if raw is None:
        return None
    text = str(raw).strip().translate(_ACCIDENTALS).lower()
    if not text or text in {"-", "0", "none", "unknown"}:
        return None

    camelot = _CAMELOT_RE.match(text)
    if camelot:
        return f"{int(camelot.group('num'))}{camelot.group('letter').upper()}"

    match = _KEY_RE.match(text)
    if not match:
        return None
    pitch = PITCH_CLASS.get(match.group("note") + match.group("acc"))
    if pitch is None:
        return None
    mode = match.group("mode") or "maj"
    if mode in _MINOR_MODES:
        return f"{MINOR_CAMELOT[pitch]}A"
    if mode in _MAJOR_MODES:
        return f"{MAJOR_CAMELOT[pitch]}B"
    return None


def parse_camelot(code: Optional[str]) -> Optional[Tuple[int, str]]:
    if not code:
        return None
    match = _CAMELOT_RE.match(str(code).strip().lower())
    if not match:
        return None
    return int(match.group("num")), match.group("letter").upper()


def harmonic_distance(first: Optional[str], second: Optional[str]) -> Optional[int]:
    """Abstand auf dem Camelot-Rad in Schritten, None wenn nicht bewertbar.

    0 = identischer Key, 1 = relative Dur/Moll-Parallele oder Nachbarfeld,
    2 = Nachbarfeld plus Moduswechsel, >2 = harmonisch nicht kompatibel.
    """
    a = parse_camelot(first)
    b = parse_camelot(second)
    if a is None or b is None:
        return None
    if a == b:
        return 0
    ring_distance = min((a[0] - b[0]) % 12, (b[0] - a[0]) % 12)
    same_mode = a[1] == b[1]
    if same_mode:
        return ring_distance
    return 1 if ring_distance == 0 else ring_distance + 1


def compatible(first: Optional[str], second: Optional[str], max_distance: int = 1) -> bool:
    distance = harmonic_distance(first, second)
    return distance is not None and distance <= max_distance


def describe(zone: Optional[str]) -> str:
    if not zone:
        return "unbekannt"
    return f"{zone} ({CAMELOT_TO_NAME.get(zone, 'unbekannt')})"
