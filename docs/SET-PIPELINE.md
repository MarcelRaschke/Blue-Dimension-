# Set-Pipeline: B2B-Set, TrackIDs, Band-Waveform (3 oder 250 Bänder)

**Status:** Produktionsreif (Tooling + Tests) | **Version:** 1.0 | **Modul:** `tools/setprep/`

Die Set-Pipeline bereitet das wöchentliche 6h-B2B-Fenster (Blue Dimension, Do→Fr 00:00–06:00) vor,
wertet nach der Sendung die TrackIDs aus und liefert die 3-Band-Wellenform für TouchDesigner.

## Abgrenzung

| Aufgabe | Werkzeug |
|---|---|
| Track-Pool aus Beatport-/Rekordbox-CSV normalisieren | `cli.py pool` |
| Phasen-Dramaturgie, 70/30-Regel, Key/BPM-Prüfung | `cli.py plan` |
| TrackIDs nach der Sendung aus Rekordbox-History | `cli.py trackids` |
| Band-Envelopes (3 Bänder oder 250 log-Bänder) für TouchDesigner | `cli.py waveform --bands N` |
| Key/BPM **messen** (statt aus der Liste übernehmen) | Phase 4A AI-Track-Analyse, `phase-4-tox/osc_bridge.py` |

Die Pipeline erfindet keine Tracks und misst kein Key/BPM. Sie übernimmt die Metadaten der Liste,
markiert Lücken und verweigert Kern-Slots ohne verifizierte Key/BPM-Daten (siehe `excluded_from_plan`).

## Pipeline

```mermaid
flowchart LR
    A[Beatport / Rekordbox CSV] -->|cli.py pool| B[pool.json]
    H[Bewaehrt-Pools vergangener Sendungen] -->|--proven| B
    B -->|cli.py plan| C[setplan.json]
    B -->|cli.py plan| D[setplan.md]
    W[WAV je Track] -->|cli.py waveform| E[index.json]
    W -->|cli.py waveform| F[track.bands.json]
    F -->|player_core / BandPlayer DAT| G[TouchDesigner CHOPs ch_low / ch_mid / ch_high / ch_rms]
    R[Rekordbox History XML] -->|cli.py trackids| I[trackids.json]
    R -->|cli.py trackids| J[tracklist.md]
    C -->|--plan| I
```

## Voraussetzungen

```bash
python3 -m pip install -r requirements-setprep.txt
```

- Python 3.10+
- `numpy` (nur für `waveform`; `pool`, `plan`, `trackids` laufen stdlib-only)
- `defusedxml` (optional; `trackids` fällt sonst auf `xml.etree` zurück)
- WAV als PCM (8/16/24/32 Bit). MP3/AIFF vorher konvertieren:
  `ffmpeg -i track.mp3 -ac 1 -ar 44100 track.wav`

## Schritt 1: Track-Pool

```bash
python3 tools/setprep/cli.py pool \
  --csv ~/beatport-2026-12-17.csv \
  --out build/setprep/pool.json \
  --proven build/setprep/pool-2026-12-10.json
```

Spaltenerkennung ist tolerant (Beatport, Rekordbox-Export, deutsche Header, `,`/`;`/Tab):

| Zielfeld | erkannte Header (Auszug) |
|---|---|
| `title` | Track Name, Title, Track, Titel, Song |
| `artist` | Artist, Artists, Interpret |
| `bpm` | BPM, Tempo |
| `key` | Key, Initial Key, Tonality, Tonart |
| `genre` | Genre, Style |
| `length` | Length, Duration, Laenge |
| `label`, `isrc`, `released` | Label/Imprint, ISRC, Release Date |

Ausgabe `pool.json` (`schema: djjj.pool.v1`) enthält je Track normalisierte Felder plus `flags`:

- `MISSING_BPM`, `MISSING_KEY`, `MISSING_DURATION` – Datenlücke, Track bleibt aus Kern-Slots
- `COMMERCIAL_EDM` – Ausschluss-Treffer gegen `--exclude-genre` (Default: big room, edm,
  electro house, future house, slap house, hardstyle, hands up, hardcore, trap, dubstep)
- `source: proven|new` – gesetzt über `--proven` (Pool-JSON oder ID-Liste)

`--drop-excluded` entfernt Ausschluss-Tracks hart; ohne Flag werden sie markiert und im Plan als
`excluded_from_plan` geführt (nie stillschweigend eingeplant).

### Variante ohne BPM/Key: Drive-/Library-Index

Liegt nur ein Datei-Index vor (z. B. `Musik.csv` aus dem Drive-Ordner `Musik`: `filename`, `folder_path`),
importiert `--index` die Bibliothek und leitet Artist/Titel/Mix aus dem Dateinamen ab:

```bash
python3 tools/setprep/cli.py pool --index Musik.csv --out build/setprep/pool.json
```

- Präfix-Rauschen (`!!`, `!+!`, `_`) wird entfernt, Klammerzusätze werden zu `mix`
- Jeder Track erhält `MISSING_BPM` und `MISSING_KEY`; der Plan bleibt dadurch bewusst leer und listet alle
  Tracks unter `excluded_from_plan` – das ist die Messliste für die AI-Track-Analyse
- Dateien ohne `Artist - Title`-Muster landen mit `artist: Unbekannt` in derselben Liste (manuell nachpflegen)

### Messliste erzeugen

```bash
python3 tools/setprep/cli.py measure \
  --pool build/setprep/pool.json \
  --out docs/set-prep/messliste-musik.md \
  --title "Musik (Drive-Index, Stand 2026-12-20)"
```

Erzeugt eine alphabetisch sortierte Markdown-Tabelle (Artist · Titel · Mix · Ordner · Grund) mit
Kopfstatistik und Ordnerverteilung; `--limit N` kürzt die Tabelle für Übersichten.

Aktueller Stand aus dem Drive-Ordner `Musik` (`Musik.csv`, 1268 Index-Zeilen):
[docs/set-prep/messliste-musik.md](set-prep/messliste-musik.md) — **1105 Tracks**, davon
**685 direkt messbar**, **420** mit unklarem Artist, **163** Dubletten zusammengefasst.

## Schritt 1c: Key/BPM messen (Audio → CSV)

Liegt nur ein Datei-Index ohne Metadaten vor, schließt dieser Schritt die Lücke: Audio aus Drive ziehen,
Key und BPM heuristisch schätzen, CSV anreichern, danach normal `pool --csv` und `plan`.

```bash
python3 tools/setprep/fetch_index.py --index Musik.csv --out-dir ~/pool-audio \
    --pattern "\.(mp3|aiff?)$" --max-mb 16 --limit 12

python3 tools/setprep/cli.py analyze \
    --pool build/setprep/pool.json --audio-dir ~/pool-audio \
    --out build/setprep/analysis.json --csv build/setprep/enriched.csv

python3 tools/setprep/cli.py pool  --csv build/setprep/enriched.csv --out build/setprep/pool-m.json
python3 tools/setprep/cli.py plan  --pool build/setprep/pool-m.json --out build/setprep/setplan --djs "Jesse Jay" "B2B Guest"
```

**Verfahren** (der in `AI-Track-Analyse-v1.md` spezifizierte heuristische Pfad, ohne LLM):

| Schritt | Umsetzung |
|---|---|
| Audio-I/O | `soundfile` (libsndfile 1.2.2) → AIFF/AIF/MP3/FLAC/WAV, mono, 22 050 Hz, max. 180 s |
| Key | STFT (2048, Hop 512) → Chromagramm 55–2000 Hz → Krumhansl-Kessler-Korrelation über 12 Rotationen × Dur/Moll → Camelot über `keys.py` |
| BPM | Spektralfluss-Onset-Huellkurve → Comb-Filter über 50–300 BPM mit Phasensuche → oktavbewusste Summenbildung (1×, 2×, ½) → Auswahl im DJ-Fenster 100–150 |
| Qualitätstor | `needs_review`, wenn `bpm_confidence < 0.3` oder `key_confidence < 0.15`; Spalte `Review=verify` in der CSV |

**Referenzlauf** (12 Dateien geladen, 11 zugeordnet und gemessen, ~1,2 s je Track):

| Track | BPM | Conf | Key | Prüfen |
|---|---|---|---|---|
| UNER, Coyu & Edu Imbernon – Mi Casa | 124 | 0,71 | D minor (7A) | – |
| Prince – Cream (Mart & Dj Zhukovsky) | 120 | 0,65 | F major (7B) | – |
| Yellow Bus Project – Venere Hope | 120 | 0,57 | C major (8B) | – |
| Coldplay – Clocks (Mark Lower Remix) | 122 | 0,50 | F major (7B) | – |
| Stephan Bodzin vs Marc Romboy – Hyperion | 125 | 0,48 | D minor (7A) | – |
| Stephan Bodzin vs Marc Romboy – Callisto | 125 | 0,42 | F major (7B) | – |
| Paji – Lacerta | 120 | 0,25 | C major (8B) | ja |
| Unbekannt – 04 Na Gori | 123 | 0,23 | C major (8B) | ja |
| Stephan Bodzin vs Marc Romboy – Ferdinand | 125 | 0,16 | C major (8B) | ja |
| Stephan Bodzin vs Marc Romboy – Atlas | 100 | 0,12 | F major (7B) | ja (Oktavfehler) |
| Ost & Kjex – Kaputt (Karmon Remix) | 140 | 0,01 | C major (8B) | ja (falsch) |

Ergebnis im Plan: 9 eindeutige Slots aus 11 gemessenen Tracks, keine Doppelverwendung über Phasen,
plus die Warnung „Nur 4 von 20 Slots belegbar" — die 1094 ungemessenen Tracks bleiben gesperrt.

**Grenzen:** Synthapellas, Ambient-Intros und Tracks mit langen Break-Feldern liefern Oktavfehler
(`Atlas`, `Kaputt`) — dafür ist das Qualitätstor da; solche Werte gehören manuell oder per
CDJ-Metadaten überschrieben. Key-Werte sind nicht gegen eine Referenz geprüft. Der LLM-Pfad
(llama.cpp) bleibt optional und ist hier nicht implementiert.

## Schritt 1d: Delta-Messung (Cache, Fortsetzung, Nachladen)

Fuer den laufenden Betrieb: nur messen, was noch nicht gemessen ist, jederzeit abbrechbar.

```bash
python3 tools/setprep/cli.py delta \
  --pool build/setprep/pool.json --audio-dir ~/pool-audio \
  --cache build/setprep/measurements.jsonl \
  --out build/setprep/delta.json --csv build/setprep/enriched.csv \
  --index Musik.csv --fetch-batch 20 --pattern "\.(mp3|aiff?)$" \
  --limit 20
```

| Baustein | Verhalten |
|---|---|
| Cache | Append-only JSONL (`djjj.measurements.v1`): jede Messung wird sofort geschrieben und ist nach Absturz/Abbruch nutzbar; defekte Zeilen werden ignoriert |
| Fingerprint | `sha256(name:size:mtime)` je Audiodatei — geaenderte oder ersetzte Dateien werden neu gemessen, unveraenderte nicht |
| `--limit N` | Budget je Lauf; der naechste Lauf setzt dort fort, wo dieser aufgehoert hat |
| `--force` | Cache ignorieren, alles neu messen |
| `--index` | fehlendes Audio vor der Messung laden (vorhandene Dateien übersprungen, partieller Download über `.part` + Rename); blockiert die Umgebung `urllib`, wird transparent auf `curl` ausgewichen — der Grund wird gesammelt und am Ende als Hinweis ausgegeben (`FALLBACKS`) |
| Report | `measured_now`, `skipped_cached`, `with_audio_missing`, `failures`, `review` plus Liste der Tracks ohne Audio |
| Ergebnis-CSV | wird aus dem **gesamten** Cache geschrieben, nicht nur aus dem letzten Lauf |

**Nachweis am echten Pool** (1105 Tracks, 11 Dateien im Ordner):

| Lauf | Aktion | Ergebnis |
|---|---|---|
| 1 | ohne Cache | 11 neu gemessen, 1094 ohne Audio, Cache 11 |
| 2 | identisch | 0 neu, 11 aus Cache |
| 3–5 | `--limit 3` dreimal | 3 / 3 / 3 neu, Cache 3 → 6 → 9, keine Doppelmessung |
| 6 | `--index --fetch-batch 2` | 2 AIFF nachgeladen, genau 2 neu gemessen (Beije 122 BPM 0,60; 3rd Eye 112 BPM 0,20 `review`), 11 aus Cache |

Empfehlung fuer die woechentliche Routine: `--index` + `--fetch-batch 20` + `--limit 20` einmal pro Woche,
danach `pool --csv` und `plan` neu bauen.

## Kalibrierung gegen Referenzwerte

Die Heuristik ist unkalibriert, bis echte Referenzen vorliegen. Dafür gibt es `calibrate`:

```bash
python3 tools/setprep/cli.py calibrate \
  --reference docs/set-prep/referenzen.csv --audio-dir ~/pool-audio \
  --out build/setprep/kalibrierung.json
```

**Referenz-CSV** (Vorlage: `docs/set-prep/referenzen-template.csv`): Spalten `file` *oder*
`artist`+`title`, dazu `key` und `bpm`. Aliase werden erkannt (`Datei`/`filename`, `Tonart`/`key`,
`Tempo`/`bpm`), Trennzeichen `,` `;` oder Tab, Komma-Dezimal `120,5` ist erlaubt. Werte dürfen
Camelot (`8A`), Notennamen (`A minor`, `Am`) oder Beatport-Schreibweise sein.

**Was gemessen wird:** pro Key-Variante exakte Treffer, harmonisch kompatible Treffer (±1 Camelot),
Dur/Moll-Verwechslungen; für BPM „genau" (≤0,5), „nah" (≤2), **Oktavfehler** (Faktor 2) und „daneben".
Die Variante mit den meisten exakten Key-Treffern wird empfohlen.

**Varianten** (`--variants krumhansl,temperley,krumhansl-bass`):

| Variante | Chroma-Quelle | Profil |
|---|---|---|
| `krumhansl` (Standard) | 55–2000 Hz | Krumhansl-Kessler |
| `temperley` | 55–2000 Hz | Temperley |
| `krumhansl-bass` | 40–250 Hz (Bass führend) | Krumhansl-Kessler |

**Stand der Evidenz:** Auf drei synthetischen Testakkorden (C-Dur, A-Moll, F-Dur) traf `temperley`
3/3, `krumhansl` 2/3 (F-Dur wurde als A-Moll verwechselt — die typische Terzverwandtschaft bei
reinen Dreiklängen). Das ist ein Funktionsnachweis, **keine** Kalibrierung: für eine belastbare
Entscheidung mindestens 20 echte Tracks mit Referenz-Key/BPM füllen. Danach den Gewinner in
`analyze.DEFAULT_KEY_VARIANT` festlegen (oder `delta --key-variant` nutzen).

## Rig-Generalprobe (ohne Rig)

```bash
python3 tools/setprep/cli.py bench --bands build/bands/*.bands.json
```

Misst die Per-Frame-Kosten, die der TD-Wrapper pro Frame verursacht: Sampling (`player_core.levels`)
und Schreiben in einen CHOP-Stub. Gemessen mit der echten Datei („Mi Casa"):

| Variante | Bänder | Sampling Ø | Schreiben Ø | Summe | Anteil 60-fps-Budget |
|---|---|---|---|---|---|
| 3 Bänder | 3 | 2,6 µs | 0,3 µs | 2,9 µs | 0,02 % |
| 250 Bänder roh | 250 | 103,4 µs | 4,5 µs | 107,8 µs | 0,65 % |
| 250 Bänder quantisiert | 250 | 102,6 µs | 4,4 µs | 107,1 µs | 0,64 % |

Die Python-Seite ist damit **kein** Engpass — 0,65 % des 16,7-ms-Budgets bei 60 fps. Was offen bleibt
und nur am Rig messbar ist:

- CHOP-Performance mit 252 Kanälen (Anlegen, Pufferung, Downstream-TOX)
- `chop.appendChan` beim Laden: passiert einmal pro Track, nicht pro Frame — im Rig gegenprüfen
- Signal-Routing/Uniform-Binding in `particle_system.tox` und `volumetric_renderer.tox`
- Verhalten bei Track-Wechsel im laufenden Betrieb (Kanäle bleiben beim Wechsel von 250 auf 3 zurück)

## Wochenroutine

Ein Befehl für den wöchentlichen Lauf (Delta messen → Pool neu bauen → Set-Plan):

```bash
python3 tools/setprep/cli.py weekly \
  --pool build/setprep/pool.json --cache build/setprep/measurements.jsonl \
  --audio-dir ~/pool-audio --out-dir build/setprep/weekly \
  --index Musik.csv --fetch-batch 20 --limit 20 \
  --duration 360 --djs "Jesse Jay" "B2B Guest" --block 90
```

Ergebnisse in `--out-dir`: `delta.json`, `enriched.csv`, `pool.json`, `setplan.json/.md`,
`week.json` und `week.md` (Kurzbericht). Exit-Code 1 bei Mess- oder Download-Fehlern, damit cron
Alarm auslösen kann.

Cron (Montag 09:00, Ausgabe ins Log):

```cron
0 9 * * 1 cd /pfad/zu/Blue-Dimension- && python3 tools/setprep/cli.py weekly \
  --pool build/setprep/pool.json --cache build/setprep/measurements.jsonl \
  --audio-dir ~/pool-audio --out-dir build/setprep/weekly \
  --index Musik.csv --fetch-batch 20 --limit 20 >> ~/setprep-weekly.log 2>&1
```

Nachweis der Idempotenz (synthetischer Lauf, 3 Tracks): Lauf 1 = 3 neu gemessen, Lauf 2 = 0 neu /
3 aus Cache, Plan in beiden Läufen 3 Slots — der zweite Lauf ändert nur den Zeitstempel.

## Schritt 2: Set-Plan

```bash
python3 tools/setprep/cli.py plan \
  --pool build/setprep/pool.json \
  --out build/setprep/setplan \
  --duration 360 --start 00:00 \
  --djs "Jesse Jay" "B2B Guest" --block 90 \
  --event "Blue Dimension KW 51"
```

Erzeugt `setplan.json` (`djjj.setplan.v1`) und `setplan.md`.

**Dramaturgie** (anteilig auf jede Slot-Dauer übertragen):

| Phase | Fenster (6h) | BPM | Charakter |
|---|---|---|---|
| Organic House | 00:00–02:00 | 115–120 | warme Texturen, akustische Instrumente, World-Samples |
| Deep-Tech & Funky-Groovy | 02:00–04:00 | 122–126 | hypnotische Synth-Lines, Dub-Einflüsse |
| Minimal & Progressive | 04:00–06:00 | 124–128 | Sub-Bässe, Micro-Grooves |

**Regeln, die der Generator durchsetzt:**

1. 70 % neu / 30 % bewährt – Quote je Phase; Unterschreitung erzeugt eine Warnung, keine stille Abweichung.
2. BPM-monotone Kette je Phase (`CHAIN_BPM_HORIZON`, `CHAIN_BPM_WEIGHT`), Key als Tie-Break
   (`CHAIN_KEY_WEIGHT`) – Ergebnis: keine BPM-Rückwärtssprünge innerhalb einer Phase.
3. Key-Abstand je Übergang über Camelot (`keys.harmonic_distance`): 0 = identisch, 1 = kompatibel,
   > 1 wird als `Key-Abstand n (Quelle -> Ziel): Zwischentrack <Zonen>` markiert.
4. BPM-Sprung > 2 wird an der Slot-Zeile und als Phasenwarnung ausgewiesen.
5. BPM-Fenster zu klein → Ausnahme-Tracks aus ±2 BPM werden mit `window_exception: true` und
   Warnung eingeplant, nie unbemerkt.
6. Tracks ohne Key/BPM oder mit EDM-Ausschluss landen in `excluded_from_plan`.
7. Pool-Reserve: bis zu 8 Alternativen je Phase (`reserve`), für spontane Lesungen des Floors.

B2B-Zuordnung: Blöcke à `--block` Minuten alternierend über `--djs`; dramaturgisch läuft die
BPM-/Phasen-Kurve durchgehend weiter, statt pro DJ neu zu starten.

## Schritt 3: Waveform-Envelopes für TouchDesigner

```bash
python3 tools/setprep/cli.py waveform \
  --audio-dir ~/pool-audio \
  --out-dir ~/djjj/bands \
  --pool build/setprep/pool.json \
  --fps 30
```

- **Formate direkt aus dem Ordner:** WAV (PCM über die Standardbibliothek), AIFF, MP3, FLAC über
  `soundfile`/libsndfile — keine manuelle Konvertierung mehr. `--pattern` nimmt mehrere Glob-Muster
  (Standard `*.wav,*.mp3,*.aiff,*.aif,*.flac`), z. B. `--pattern "*.mp3,*.aiff"`.
  Float-WAVs und komprimierte WAVs, die `wave` nicht lesen kann, fallen automatisch auf `soundfile` zurück.

- Bänder: `low` 20–200 Hz, `mid` 200–2000 Hz, `high` 2000–16000 Hz (Hann-Fenster, `n_fft=2048`,
  Bandenergie über Parseval-Summe, dB-Normierung `db_floor=-60 … db_ceiling=0` → 0..1)
- Ausgabe je Track: `<slug>[-<track_id>].bands.json` (`schema: djjj.bands.v1`) mit
  `bands.low/mid/high`, `rms` (je 0..1), `db` (Rohwerte), `analysis` (fps, hop, n_fft, Bandkanten)
- `index.json` (`djjj.bands.index.v1`) mappt Datei → `track_id`, `frames`, `sha256`
- Track-Zuordnung per Dateiname (`Artist - Title`), Ähnlichkeitsschwelle 0.82

Messwerte auf dem Referenzlauf (6-Minuten-Track, 44.1 kHz stereo, 30 fps), erzeugt aus dem WAV:

| Kennzahl | Wert |
|---|---|
| Rechenzeit | ~0.7 s pro 6-Minuten-Track (numpy) |
| Frames | 10 799 bei 360 s / 30 fps |
| JSON-Größe | ~472 KB pro Track (~38 MB für 80 Slots) |
| Bandtrennung | Testsignal 60/700/4000 Hz landet zu 100 % im erwarteten Band |

Die Envelopes sind damit offline, sample-genau und ohne Audio-Roundtrip in der Show abspielbar –
kein FFT-Jitter, keine Latenzabhängigkeit während des Sets.

### 250 Bänder (feines Spektrogramm)

```bash
python3 tools/setprep/cli.py waveform \
  --wav-dir ~/pool-wav --out-dir ~/djjj/bands-250 \
  --bands 250 --no-db
```

- `--bands N` erzeugt **N log-verteilte Bänder** (Standard 30 Hz – 18 kHz), Namen `b000 … b249`;
  `--band-fmin/--band-fmax` verschieben den Bereich, `--no-db` lässt den dB-Block weg.
- **Kein leeres Band:** Bänder schmaler als die FFT-Binbreite (bei `n_fft=2048` ca. 21 Hz) bekommen
  Teilgewichte auf die zwei Nachbarbins (Gewichtsmatrix statt Masken-Summe) — sonst wären alle
  Bänder unterhalb von ~100 Hz dauerhaft 0.
- **Automatische Frame-Rate:** ab 33 Bändern 20 fps statt 30 (`--fps` übersteuert), weil feine Bänder
  sonst unnötig groß werden.
- **`--quantize N`:** Serien als ganze Zahlen `0..N` (`analysis.quantize` dokumentiert den Teiler);
  Player, TD-Wrapper und Canvas teilen automatisch. Maximaler Fehler `0,5 / N`, bei `N=1000` also 0,0005.
- `analysis.band_edges` beschreibt jedes Band mit `name`, `low_hz`, `high_hz`; alle Verbraucher lesen
  die Bandnamen daraus, nicht aus einer festen Liste.

Messwerte am echten Track (UNER, Coyu & Edu Imbernon – „Mi Casa", 405 s, 44.1 kHz stereo):

| Variante | Frames | JSON-Größe | Rechenzeit |
|---|---|---|---|
| 3 Bänder @ 30 fps, mit dB | 12 161 | 568 KB | 1,2 s |
| **250 Bänder @ 20 fps, ohne dB** | 8 107 | **11 MB** | 3,2 s |
| 250 Bänder @ 20 fps, `--quantize 1000` | 8 107 | 5,6 MB | 2,4 s |
| 250 Bänder @ 10 fps, ohne dB | 4 053 | 5,3 MB | 1,6 s |
| **250 Bänder @ 10 fps, `--quantize 1000`** | 4 053 | **2,8 MB** | 1,7 s |

Quantisierung halbiert die Datei (JSON-Ziffern statt `0.4446`), nicht auf ein Drittel — der große Hebel
ist die Frame-Rate. Kombination 10 fps + `--quantize 1000` ergibt 2,8 MB pro Track (60 Slots ≈ 170 MB)
bei einem Fehler von maximal 0,0005.

Plausibilität: höchste mittlere Bandenergie bei **59–72 Hz** (Kick/Bass), 16–18 kHz bei 0,002–0,006 —
also physikalisch stimmig. Größenordnung fürs Set: 60 Tracks à 11 MB ≈ 660 MB; mit `--fps 10` halbiert.

**Direkt aus MP3 und AIFF** (gleiche Datei, keine Vor-Konvertierung):

| Quelle | Frames | JSON | Zeit | Peak-Band |
|---|---|---|---|---|
| WAV 44,1 kHz stereo | 8 107 | 11 MB | 3,2 s | 61–63 Hz (Ø 0,445) |
| MP3 derselben Datei | 8 107 | 11 MB | 2,3 s | 61–63 Hz (Ø 0,445) |
| AIFF 56 s Clip | 1 127 | 1,5 MB | 0,6 s | 48–51 Hz (Ø 0,540) |

MP3 vs. WAV: **maximale Bandabweichung 0,003** über alle 250 Bänder (Median 0,0008) — der Lossy-Codec
verschiebt die Envelopes praktisch nicht. Ein Test sichert diesen Gleichlauf ab.

### TouchDesigner

1. Text DAT anlegen, Inhalt aus `tools/setprep/touchdesigner/band_player_dat.py` einfügen.
2. `SETPREP_PATH` im DAT auf den Pfad `…/tools/setprep` setzen (gleiche Maschine wie der Export).
3. CHOP `chop_bands` anlegen; der DAT erzeugt die Kanäle **aus den Bandnamen der Datei**:
   3-Band-Datei → `ch_low`, `ch_mid`, `ch_high`, `ch_rms`, `ch_playhead`;
   250-Band-Datei → `ch_b000 … ch_b249`, `ch_rms`, `ch_playhead` (252 Kanäle).
4. Execute DAT: `onFrameStart` → `op('band_player').module.BandPlayer(me.parent()).onFrameStart(frame)`.
5. Optional OSC: `/djjj/bands/load s`, `/djjj/bands/play f`, `/djjj/bands/stop`, `/djjj/bands/seek f`
   (Adressschema analog zu `/djjj/ai/*` in `phase-4-tox/osc_bridge.py`).

Die Kanalnamen folgen dem bestehenden `ch_ai_*`-Schema, damit `particle_system.tox` und
`volumetric_renderer.tox` die Bänder ohne Umbau als Uniforms konsumieren können
(siehe `DJJJ-TOX-Prototype-Build-Guide.md`).

**Offline-Generalprobe:** `TestTouchDesignerWrapper` führt den DAT-Code mit einem CHOP-Stub aus
(`op`, `absTime` ersetzt) und prüft: 252 Kanäle für 250-Band-Dateien, klassische 5 Kanäle für 3-Band-Dateien,
Kanalwerte identisch zu `player_core.levels`, `ch_playhead` folgt der Wiedergabezeit. Mit der echten Datei
(`Mi Casa`, 250 Bänder, quantisiert): 252 Kanäle, `ch_playhead` 90,0 s, `ch_rms` 0,775, Ø Bass-Bänder 0,458
gegen Ø Höhen 0,061 — plausibel getrennt. Das ersetzt **nicht** den Lauf am Rig (CHOP-Performance,
Signal-Routing, TOX-Verdrahtung).

**Status:** `player_core` (Laden, Interpolation, Clamping, Ducking-Trigger, beliebig viele Bänder,
quantisierte Serien) und der Wrapper-Aufbau sind unit-getestet;
der TD-Wrapper ist syntaxgeprüft, aber noch nicht auf dem Show-Rig verifiziert – erster Lauf
gehört in die Generalprobe, nicht in die Sendung.

## Waveform-Canvas (Browser-QC)

`tools/setprep/web/waveform-canvas.html` ist eine eigenständige Seite (keine Abhängigkeiten, offline nutzbar):
`*.bands.json` und optional `setplan.json` per Drag-and-drop hineinziehen.

- drei Lanes Low/Mid/High mit gefüllter Envelope und Mittellinie
- Transport mit Play/Pause, Scrub per Klick, Zeit- und Ø-Pegel-Anzeige
- Set-Plan-Streifen mit Startzeit, DJ-Block, Key, BPM und Quelle je Slot (Phasenfarben)

Damit lässt sich der Export vor der Sendung prüfen, ohne TouchDesigner zu starten:
Öffnen mit `xdg-open tools/setprep/web/waveform-canvas.html` (oder im Browser), Dateien hineinziehen.

## Schritt 4: TrackIDs aus der Rekordbox-History

```bash
python3 tools/setprep/cli.py trackids \
  --history ~/rekordbox/history-2026-12-17.xml \
  --pool build/setprep/pool.json \
  --plan build/setprep/setplan.json \
  --out build/setprep/trackids \
  --title "Blue Dimension KW 51 - Tracklist"
```

- Quellen: Rekordbox-XML (`COLLECTION` + `HISTORY`-Knoten, Session-Filter via `--session`),
  alternativ Text-Tracklist (`Artist - Title`, auch mit `1.` oder `[00:00]`-Präfix)
- Matching: exakte Track-ID, sonst Ähnlichkeit ≥ `--threshold` (Default 0.86, `difflib`)
- Ausgabe `trackids.json` (`djjj.trackids.v1`) mit `plays`, `unknown`, `stats` und – bei `--plan` –
  `plan_deviation` (geplant/nicht gespielt, spontan zusätzlich, Positionstreffer)
- Ausgabe `trackids.md` als finale Tracklist für Archiv-Seite und SoundCloud-Upload
  (Anschluss: Skill `sendungs-nachbereitung`)

## Testplan

```bash
python3 -m unittest discover -s tests/setprep -v
python3 -m py_compile tools/setprep/touchdesigner/band_player_dat.py
```

Abgedeckt (25 Tests):

| Bereich | Fälle |
|---|---|
| `keys` | Beatport-/Camelot-Schreibweisen, Enharmonik, Distanz 0/1/n, unbekannt |
| `pool` | Header-Aliase, `;`-Trennung, deutsches Header-Set, Dauer-Formate, Dedupe, Flags, `--proven` |
| `plan` | Phasenfenster, 60-Slot-Vollbelegung, 70/30-Quote, B2B-Wechsel, BPM-Fenster inkl. Ausnahme-Markierung, EDM-/Lücken-Ausschluss, Markdown-Render |
| `waveform` | Bandtrennung 80/1000/5000 Hz, Export + Index, `fps`-Validierung |
| `player_core` | Schema-Validierung, Interpolation, Clamping, Ducking, Beschreibung |
| `trackids` | History-Parse, Session-Filter, Matching/Unbekannt, Plan-Abweichung, Text-Tracklist |
| `cli` | End-to-End `pool` → `plan` und `trackids` |

CI: `.github/workflows/setprep-validation.yml` (numpy gepinnt, `unittest`, `py_compile`).

## Bekannte Grenzen

- Nur PCM-WAV als Waveform-Eingabe (MP3/AIFF vorher mit ffmpeg konvertieren).
- Key/BPM werden aus der Liste übernommen, nicht aus dem Audio gemessen – Lücken markiert das Tool,
  beheben muss sie die AI-Track-Analyse.
- Kein Live-OSC-Feedback während des Sets (bewusst: Offline-JSON statt Echtzeit-FFT).
- Ohne `--proven` startet jede Woche mit 100 % neuen Tracks; die 70/30-Quote braucht den Pool der
  Vorwoche.
- Die Heuristik ersetzt keine CDJ-Metadaten: bei niedriger Confidence messen oder manuell setzen.
- Im Drive-Ordner `Musik` liegen keine belastbaren BPM/Key-Daten: `Musik.csv` hat diese Spalten nicht,
  im Sheet `Musik Index 2026-11-27` sind sie leer, und `collection.nml` (Traktor) ist eine 2008er
  Scratch-Sammlung ohne Key-Angaben. Deshalb: `--index` importieren, messen, dann `--csv` planen.
- JSON-Envelopes sind groß (~472 KB/Track bei 30 fps); Ablage außerhalb des Repos, nicht committen.

## Nächste Schritte

1. Beatport-CSV der aktuellen Woche einspielen und `pool.json` prüfen (Flags-Quote).
2. Pool der Vorwoche als `--proven` setzen, damit die 70/30-Regel greift.
3. Fehlende Key/BPM über die AI-Track-Analyse nachmessen, Pool neu bauen.
4. WAVs der Slot-Tracks exportieren, Envelopes erzeugen, im TOX gegen den Generalproben-Mitschnitt prüfen.
5. TrackID-History nach der Sendung auswerten und `trackids.md` an `sendungs-nachbereitung` übergeben.
