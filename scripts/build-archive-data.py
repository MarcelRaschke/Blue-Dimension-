#!/usr/bin/env python3
"""Generiert public/assets/js/archive-data.js aus content/music.json.

Usage: python3 scripts/build-archive-data.py
Aufrufen nach jeder Änderung an content/music.json (bzw. nach
`php scripts/build-content.php`), danach committen.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "content" / "music.json"
DST = ROOT / "public" / "assets" / "js" / "archive-data.js"

def main() -> None:
    tracks = json.loads(SRC.read_text(encoding="utf-8"))
    entries = []
    for t in tracks:
        url = t["play"].strip()
        m = re.search(r"((?:19|20)\d{2})(\d{2})(\d{2})\.rm", url)
        date = f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else None
        year = int(m.group(1)) if m else None
        if "player-overlay" in url:
            fmt = "Archiv-Verweis"
        elif "soundcloud.com" in url:
            fmt = "SoundCloud"
        else:
            fmt = "RealMedia-Archiv"
        entries.append({
            "id": t["id"],
            "eventId": t["eventId"],
            "style": t["style"].strip(),
            "date": date,
            "year": year,
            "format": fmt,
            "url": url,
            "playable": fmt == "SoundCloud",
        })
    entries.sort(key=lambda e: (e["year"] or 0, e["id"]))

    header = (
        "// Automatisch generiert aus content/music.json - nicht von Hand editieren.\n"
        "// Regenerieren: python3 scripts/build-archive-data.py\n"
    )
    body = "window.BLUE_DIMENSION_ARCHIVE = " + json.dumps(entries, ensure_ascii=False, indent=2) + ";\n"
    DST.write_text(header + body, encoding="utf-8")
    print(f"wrote {DST.relative_to(ROOT)} ({len(entries)} entries)")

if __name__ == "__main__":
    main()
