# Datenanalyse der Beispieldatensätze

Auswertung der drei CSV-Beispieldateien, die im Umfeld dieses Projekts liegen: Kennzahlen
(Mittelwert, Median, Standardabweichung, Quartile), Verteilungen und Plots. Die Zahlen
beschreiben die **Beispieldaten**, nicht reale Auszahlungssätze oder Marktwerte.

## Quellen

| Datensatz | Herkunft | Zeilen |
|---|---|---:|
| Vertriebsbericht | `demos/beat-architekt/docs/beispiel-vertriebsbericht.csv` im Repo `MarcelRaschke/html` | 36 |
| Beatport-Sample | `tools/setprep/examples/beatport-sample.csv` in diesem Repo | 10 |
| Set-Playlist | `afteraua-second-sleep/set_playlist.csv` im Repo `MarcelRaschke/djjessejay.ch` | 15 |

Die drei Dateien teilen keine Schlüssel; ein Join ist nicht möglich, es sind drei
unabhängige Sichten.

## Dateien

| Datei | Inhalt |
|---|---|
| `analyse.py` | Auswertung, nur Standardbibliothek, Pfade per Option überschreibbar |
| `report.md` | vollständiger Bericht mit allen Kennzahlen und Tabellen |
| `report.html` | derselbe Bericht dunkel, mit fünf Inline-SVG-Charts |
| `kennzahlen.json` | alle Kennzahlen maschinenlesbar |
| `aggregates/` | Aggregat-CSVs je Store, Monat, Genre und Akt |

## Ausführen

Ohne Abhängigkeiten (kein pandas, kein matplotlib; die Plots entstehen als SVG):

```sh
python3 analyse.py \
  --sales /pfad/beispiel-vertriebsbericht.csv \
  --beatport ../tools/setprep/examples/beatport-sample.csv \
  --playlist /pfad/set_playlist.csv \
  --out .
```

Ohne Optionen liest das Skript die Pfade der Sandbox-Ablage. `--out` schreibt Bericht,
`kennzahlen.json` und `aggregates/` in das angegebene Verzeichnis.

## Kernbefunde

- **Vertrieb:** 64.053 Streams, 268,56 USD. Der Erlös je 1.000 Streams ist je Store
  konstant (Spotify 3,50 · Apple Music 7,10 · YouTube Music 1,90 · Amazon Music 4,20) —
  der Umsatz skaliert dort linear mit der Reichweite. Spotify stellt 47 % der Streams,
  aber 39 % des Umsatzes; Apple Music 24 % der Streams bei 41 % des Umsatzes.
- **Wachstum:** 15.747 → 26.918 Streams über drei Monate (+70,9 %), bei konstantem
  Erlös je 1.000 Streams.
- **Datenqualität:** ein Store steht in 2026-11 klein geschrieben (`spotify`); ohne
  Normalisierung entsteht ein Phantom-Store mit einem Drittel der Spotify-Streams.
- **Beatport-Sample:** BPM 123,9 ± 4,0 (Median 124,5), Länge 383,1 s ± 54,9 s. Bei n=10
  ist der Standardfehler des BPM-Mittels 1,28 BPM — Tendenz, nicht belastbar.
- **Playlist:** 15 Tracks auf drei Akte (5 / 6 / 4), 14 verschiedene Artists,
  Availability zu 100 % verifiziert.
