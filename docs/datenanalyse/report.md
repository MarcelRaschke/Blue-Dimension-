# Datenanalyse — drei Datensätze

## 1. Vertriebsbericht — `beispiel-vertriebsbericht.csv`

Aufbau: 36 Zeilen = 3 Monate × 3 Titel × 4 Stores. Länder: CH, DE, GB, US. Vollständig balanciertes Raster, keine fehlenden Kombinationen.

### Kennzahlen je Zeile

- **Quantity** (Streams): n=36  MW=1779.25  Median=1307.00  SD=1355.59  Min=368.00  Max=6397.00  Q1=909.00  Q3=2156.00  CV=76.2%
- **Earnings**: n=36  MW=7.46 USD  Median=5.32 USD  SD=6.10 USD  Min=0.82 USD  Max=22.51 USD  Q1=2.66 USD  Q3=11.64 USD  CV=81.8%
- **Erlös je 1.000 Streams**: n=36  MW=4.18 USD  Median=3.85 USD  SD=1.91 USD  Min=1.90 USD  Max=7.10 USD  Q1=3.50 USD  Q3=4.21 USD  CV=45.7%

Die Streuung ist beim Erlös je 1.000 Streams am kleinsten (CV 45.7 %), bei Earnings am größten (CV 81.8 %). Entscheidend: innerhalb eines Stores ist der Erlös je 1.000 Streams praktisch konstant (SD ≤ 0,01 USD) — der Umsatz skaliert dort linear mit der Reichweite, und die Streuung über alle Zeilen entsteht allein aus dem Store-Mix.

### Je Store

| Store | Streams | Anteil | Erlös USD | Anteil | Erlös/1k (MW) | SD |
|---|---:|---:|---:|---:|---:|---:|
| Spotify | 30,169 | 47.1 % | 105.59 | 39.3 % | 3.50 | 0.00 |
| Apple Music | 15,426 | 24.1 % | 109.52 | 40.8 % | 7.10 | 0.00 |
| YouTube Music | 10,470 | 16.3 % | 19.90 | 7.4 % | 1.90 | 0.00 |
| Amazon Music | 7,988 | 12.5 % | 33.55 | 12.5 % | 4.20 | 0.01 |

Der Preisunterschied ist der eigentliche Befund: **Apple Music** zahlt im Schnitt 7.10 USD je 1.000 Streams, **YouTube Music** nur 1.90 — Faktor 3.7. Spotify stellt 47 % der Streams, aber nur 39 % des Umsatzes; Apple Music umgekehrt 24 % der Streams bei 41 % des Umsatzes. Die SD-Spalte ist der Beleg für den konstanten Tarif je Store.

### Verlauf je Monat

| Monat | Streams | Δ zum Vormonat | Erlös USD | Δ | Erlös/1k |
|---|---:|---:|---:|---:|---:|
| 2026-09 | 15,747 | — | 66.09 | — | 4.20 |
| 2026-10 | 21,388 | +35.8 % | 89.64 | +35.6 % | 4.19 |
| 2026-11 | 26,918 | +25.9 % | 112.83 | +25.9 % | 4.19 |

Über 3 Monate wachsen die Streams um **+70.9 %** (15,747 → 26,918).

### Je Titel

| Titel | Streams | Erlös USD | Erlös/1k | Sep→Nov |
|---|---:|---:|---:|---:|
| Blue Dimension | 31,733 | 132.68 | 4.18 | +73.5 % |
| Unison Nights | 21,276 | 89.00 | 4.18 | +70.2 % |
| Nachtfahrt, Part 2 | 11,044 | 46.88 | 4.24 | +65.2 % |

### Je Land

| Land | Streams | Anteil | Erlös USD | Erlös/1k |
|---|---:|---:|---:|---:|
| US | 18,298 | 28.6 % | 75.53 | 4.13 |
| GB | 15,736 | 24.6 % | 72.12 | 4.58 |
| DE | 15,422 | 24.1 % | 63.41 | 4.11 |
| CH | 14,597 | 22.8 % | 57.50 | 3.94 |

### Datenqualität

- Store-Schreibweisen nicht einheitlich: 'spotify' neben `Spotify`. Für Aggregation normalisiert (Title-Case), sonst entstünde ein Phantom-Store mit einem Drittel der Spotify-Streams.
- Titel mit Komma korrekt gequotet (`"Nachtfahrt, Part 2"`), Parser liefert 3 distinkte Titel.
- Alle 36 Zeilen haben ISRC gesetzt; keine Dubletten in (Monat, Store, Titel).

## 2. Beatport-Sample — `beatport-sample.csv`

10 Tracks, 6 Artists, 4 Labels, 5 Genres.

### Kennzahlen

- **BPM**: n=10  MW=123.90  Median=124.50  SD=4.04  Min=116.00  Max=128.00  Q1=123.00  Q3=127.00  CV=3.3%
- **Länge**: n=10  MW=383.10 s  Median=390.00 s  SD=54.86 s  Min=252.00 s  Max=452.00 s  Q1=365.00 s  Q3=414.00 s  CV=14.3%  (≈ 6.39 min im Mittel)

Das Set liegt in einem engen Korridor: Spannweite 116–128 BPM, SD 4.0. 124 BPM ist der Median, also mehr als die Hälfte im Bereich Deep Tech/Minimal.

### Genre und Tonart

| Genre | Tracks | BPM (MW) |
|---|---:|---:|
| Deep Tech | 3 | 124.0 |
| Organic House | 2 | 117.0 |
| Minimal | 2 | 125.0 |
| Progressive House | 2 | 127.5 |
| Big Room | 1 | 128.0 |

Tonarten: Amin ×2, Gmin ×2, Am ×2, Dmin ×1, F#min ×1, Cmaj ×1, Emin ×1. 7 verschiedene Tonarten auf 10 Tracks — harmonisch breit gestreut, nur Am und Gmin doppelt.

Ausreißer: **Mainstage Weapon** (Big Room, 128 BPM, 4:12) ist der kürzeste Track im Sample und das einzige Big-Room-Stück — passt nicht zur Deep-Tech/Minimal-Linie der übrigen neun.

## 3. Set-Playlist — `set_playlist.csv`

15 Tracks, 14 distinct Artists, 3 Akte. Keine numerischen Zielgrößen außer der Position, daher Häufigkeiten statt Streuung.

| Akt | Tracks | Positionen | Anteil |
|---|---:|---|---:|
| Akt 1 | 5 | 1–5 | 33 % |
| Akt 2 | 6 | 6–11 | 40 % |
| Akt 3 | 4 | 12–15 | 27 % |

Verteilung: Akt 1 5, Akt 2 6, Akt 3 4 — Akt 2 (Peaktime) ist der längste Block mit 40 %.

Wiederholungen: Aphex Twin ×2. Availability ist zu 100 % `verifiziert`, keine offenen Lücken.

Positionen sind lückenlos 1–15 vergeben, keine Dubletten. Stilistisch geschlossen: alle 15 Tracks sind Techno/Ambient/Deep-House-nahe Produktionen ohne kommerzielles EDM.

## Querschnitt

| Datensatz | Zeilen | Numerische Spalten | Aussagekraft |
|---|---:|---|---|
| Vertriebsbericht | 36 | Quantity, Earnings | hoch — balanciertes Raster, 3 Monate |
| Beatport-Sample | 10 | BPM, Länge | mittel — kleine Stichprobe |
| Set-Playlist | 15 | nur Position | niedrig — kategorial |

Die drei Datensätze teilen keine Schlüssel: Vertrieb nennt drei Titel von DJ Jesse Jay, das Beatport-Sample zehn fremde Promo-Tracks anderer Artists, die Playlist 14 weitere Artists. Ein Join ist nicht möglich — es sind drei unabhängige Sichten, keine eine Tabelle.

Bei n=10 liegt der Standardfehler des BPM-Mittels bei 1.28 BPM — jede Aussage über „das Genre" ist damit nur eine Tendenz, nicht belastbar.
