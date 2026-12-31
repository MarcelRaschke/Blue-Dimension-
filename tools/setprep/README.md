# tools/setprep

Set-Pipeline fuer das woechentliche 6h-B2B-Set: Beatport-/Rekordbox-CSV zum Pool normalisieren,
Set-Plan mit Phasen und Key/BPM-Pruefung bauen, 3-Band-Wellenform fuer TouchDesigner exportieren,
TrackIDs aus der Rekordbox-History auswerten.

| Modul | Aufgabe |
|---|---|
| `cli.py` | Einstieg: `pool`, `plan`, `waveform`, `trackids` |
| `pool.py` | CSV-Import (BPM/Key) und `--index`-Import aus Drive-/Library-Listen, Header-Aliase, Flags, Bewaehrt-Markierung |
| `plan.py` | Phasen, B2B-Bloecke, 70/30, Camelot-/BPM-Validierung, Markdown |
| `waveform.py` | Band-Envelopes (numpy) aus WAV/AIFF/MP3/FLAC: 3 Bänder oder `--bands 250` log-Bänder, plus Index-Manifest |
| `player_core.py` | Laden/Interpolieren/Clamping der Envelopes (stdlib, getestet) |
| `analyze.py` | Key/BPM-Heuristik (Chromagramm + Comb-Filter), CSV-Anreicherung, Qualitätstor |
| `fetch_index.py` | Audio aus einem Drive-/Library-Index laden (link-freigegebene Dateien, urllib mit curl-Fallback) |
| `calibrate.py` | Key/BPM gegen Referenz-CSV prüfen, Key-Varianten vergleichen, Empfehlung ableiten |
| `bench.py` | Per-Frame-Kosten des Band-Players (Sampling + CHOP-Schreiben) für die Rig-Abschätzung |
| `weekly.py` | Wochenroutine: Delta → angereicherte CSV → Pool → Set-Plan, mit Kurzbericht |
| `delta.py` | Delta-Messung mit JSONL-Cache, Fingerprints, `--limit`-Fortsetzung und Auto-Fetch |
| `measure.py` | Messliste (Markdown) der Tracks ohne Key/BPM, sortiert und mit Ordnerverteilung |
| `trackids.py` | Rekordbox-History/Text-Tracklist, Matching, Plan-Abweichung |
| `touchdesigner/band_player_dat.py` | TD Text DAT: Envelopes auf CHOP-Kanaele |
| `web/waveform-canvas.html` | Browser-QC: Envelopes als Spuren (≤8 Bänder) oder Spektrogramm (feine Bänder), Set-Plan per Drag-and-drop |

Vollstaendige Doku: [docs/SET-PIPELINE.md](../../docs/SET-PIPELINE.md).
Tests: `python3 -m unittest discover -s tests/setprep -v`.
