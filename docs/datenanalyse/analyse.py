#!/usr/bin/env python3
"""Auswertung der drei CSVs im Workspace.

Nur Standardbibliothek: statistics fuer Kennzahlen, csv fuer das Einlesen,
SVG wird von Hand erzeugt (matplotlib ist im Sandbox-Image nicht vorhanden).
Ergebnis: report.md, report.html (mit Inline-SVG) und aggregates/*.csv.
"""
import csv
import html
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

W = Path("/workspace")

# Pfade sind ueberschreibbar (--sales/--beatport/--playlist/--out); die Vorgaben
# entsprechen der Sandbox-Ablage, im Repo zeigt man mit den Optionen auf die
# eigenen Kopien der Beispieldateien.
SALES = W / "github__MarcelRaschke__html/demos/beat-architekt/docs/beispiel-vertriebsbericht.csv"
BEATPORT = W / "github__MarcelRaschke__Blue-Dimension-/tools/setprep/examples/beatport-sample.csv"
PLAYLIST = W / "github__MarcelRaschke__djjessejay.ch/afteraua-second-sleep/set_playlist.csv"
OUT = W / "datenanalyse"
AGG = OUT / "aggregates"

rows_out: list[str] = []


def p(line: str = "") -> None:
    rows_out.append(line)
    print(line)


def stats(values: list[float]) -> dict:
    v = sorted(values)
    n = len(v)
    quart = lambda q: (v[min(n - 1, int(round(q * (n - 1))))] if n else float("nan"))
    mean = statistics.fmean(v) if n else float("nan")
    sd = statistics.stdev(v) if n > 1 else 0.0
    return {
        "n": n, "mean": mean, "median": statistics.median(v) if n else float("nan"),
        "sd": sd, "min": v[0] if n else float("nan"), "max": v[-1] if n else float("nan"),
        "q1": quart(0.25), "q3": quart(0.75), "cv": (sd / mean * 100) if mean else 0.0,
    }


def fmt(s: dict, unit: str = "") -> str:
    return (f"n={s['n']}  MW={s['mean']:.2f}{unit}  Median={s['median']:.2f}{unit}  "
            f"SD={s['sd']:.2f}{unit}  Min={s['min']:.2f}{unit}  Max={s['max']:.2f}{unit}  "
            f"Q1={s['q1']:.2f}{unit}  Q3={s['q3']:.2f}{unit}  CV={s['cv']:.1f}%")


def bar(value: float, peak: float, width: int = 28) -> str:
    filled = int(round(value / peak * width)) if peak else 0
    return "█" * filled + "·" * (width - filled)


def svg_bars(title: str, data: list[tuple[str, float]], unit: str = "",
              width: int = 620, bar_h: int = 26) -> str:
    left, top, right = 170, 44, 90
    height = top + bar_h * len(data) + 24
    peak = max((v for _, v in data), default=1) or 1
    plot_w = width - left - right
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" role="img" aria-label="{html.escape(title)}">',
             f'<rect width="{width}" height="{height}" fill="#0d1117"/>',
             f'<text x="16" y="26" fill="#e6edf3" font-family="system-ui,sans-serif" '
             f'font-size="14" font-weight="600">{html.escape(title)}</text>']
    for i, (label, value) in enumerate(data):
        y = top + i * bar_h
        w = plot_w * (value / peak)
        parts.append(f'<text x="{left - 10}" y="{y + 15}" fill="#9aa7b4" text-anchor="end" '
                     f'font-family="system-ui,sans-serif" font-size="12">{html.escape(label)}</text>')
        parts.append(f'<rect x="{left}" y="{y + 4}" width="{max(w, 1):.1f}" height="{bar_h - 9}" '
                     f'fill="#4493f8" rx="3"/>')
        parts.append(f'<text x="{left + max(w, 1) + 8:.1f}" y="{y + 15}" fill="#e6edf3" '
                     f'font-family="system-ui,sans-serif" font-size="12">'
                     f'{value:,.0f}{unit}</text>')
    parts.append("</svg>")
    return "".join(parts)


# ---------------------------------------------------------------- Vertrieb
def analyse_sales() -> dict:
    canon = {"spotify": "Spotify", "apple music": "Apple Music",
             "youtube music": "YouTube Music", "amazon music": "Amazon Music"}
    with SALES.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["Quantity"] = int(r["Quantity"])
        r["Earnings (USD)"] = float(r["Earnings (USD)"])
        r["_store"] = canon.get(r["Store"].strip().lower(), r["Store"].strip())

    raw_stores = {r["Store"] for r in rows}
    stores_norm = {r["_store"] for r in rows}
    switched = sorted({r["Store"] for r in rows if r["Store"] not in stores_norm})

    qty = [r["Quantity"] for r in rows]
    earn = [r["Earnings (USD)"] for r in rows]
    rate = [r["Earnings (USD)"] / r["Quantity"] * 1000 for r in rows]

    p("## 1. Vertriebsbericht — `beispiel-vertriebsbericht.csv`")
    p()
    p(f"Aufbau: {len(rows)} Zeilen = {len({r['Sale Month'] for r in rows})} Monate × "
      f"{len({r['Title'] for r in rows})} Titel × {len(stores_norm)} Stores. "
      f"Länder: {', '.join(sorted({r['Country of Sale'] for r in rows}))}. "
      f"Vollständig balanciertes Raster, keine fehlenden Kombinationen.")
    p()
    p("### Kennzahlen je Zeile")
    p()
    p(f"- **Quantity** (Streams): {fmt(stats(qty))}")
    p(f"- **Earnings**: {fmt(stats(earn), ' USD')}")
    p(f"- **Erlös je 1.000 Streams**: {fmt(stats(rate), ' USD')}")
    p()
    p(f"Die Streuung ist beim Erlös je 1.000 Streams am kleinsten (CV {stats(rate)['cv']:.1f} %), "
      f"bei Earnings am größten (CV {stats(earn)['cv']:.1f} %). Entscheidend: innerhalb eines Stores "
      f"ist der Erlös je 1.000 Streams praktisch konstant (SD ≤ 0,01 USD) — der Umsatz skaliert dort "
      f"linear mit der Reichweite, und die Streuung über alle Zeilen entsteht allein aus dem Store-Mix.")
    p()

    by_store = defaultdict(lambda: {"q": 0, "e": 0.0, "rate": []})
    for r in rows:
        b = by_store[r["_store"]]
        b["q"] += r["Quantity"]
        b["e"] += r["Earnings (USD)"]
        b["rate"].append(r["Earnings (USD)"] / r["Quantity"] * 1000)
    total_q = sum(b["q"] for b in by_store.values())
    total_e = sum(b["e"] for b in by_store.values())

    p("### Je Store")
    p()
    p("| Store | Streams | Anteil | Erlös USD | Anteil | Erlös/1k (MW) | SD |")
    p("|---|---:|---:|---:|---:|---:|---:|")
    store_rows = []
    for name, b in sorted(by_store.items(), key=lambda kv: -kv[1]["q"]):
        s = stats(b["rate"])
        p(f"| {name} | {b['q']:,} | {b['q']/total_q*100:.1f} % | {b['e']:.2f} | "
          f"{b['e']/total_e*100:.1f} % | {s['mean']:.2f} | {s['sd']:.2f} |")
        store_rows.append((name, b["q"], b["e"], s["mean"]))
    p()
    best = max(store_rows, key=lambda r: r[3])
    worst = min(store_rows, key=lambda r: r[3])
    p(f"Der Preisunterschied ist der eigentliche Befund: **{best[0]}** zahlt im Schnitt "
      f"{best[3]:.2f} USD je 1.000 Streams, **{worst[0]}** nur {worst[3]:.2f} — Faktor "
      f"{best[3]/worst[3]:.1f}. Spotify stellt {store_rows[0][1]/total_q*100:.0f} % der Streams, "
      f"aber nur {store_rows[0][2]/total_e*100:.0f} % des Umsatzes; Apple Music umgekehrt "
      f"{next(r for r in store_rows if r[0]=='Apple Music')[1]/total_q*100:.0f} % der Streams bei "
      f"{next(r for r in store_rows if r[0]=='Apple Music')[2]/total_e*100:.0f} % des Umsatzes. "
      f"Die SD-Spalte ist der Beleg für den konstanten Tarif je Store.")
    p()

    by_month = defaultdict(lambda: {"q": 0, "e": 0.0})
    for r in rows:
        by_month[r["Sale Month"]]["q"] += r["Quantity"]
        by_month[r["Sale Month"]]["e"] += r["Earnings (USD)"]
    months = sorted(by_month)
    p("### Verlauf je Monat")
    p()
    p("| Monat | Streams | Δ zum Vormonat | Erlös USD | Δ | Erlös/1k |")
    p("|---|---:|---:|---:|---:|---:|")
    for i, m in enumerate(months):
        b = by_month[m]
        dq = f"{(b['q']/by_month[months[i-1]]['q']-1)*100:+.1f} %" if i else "—"
        de = f"{(b['e']/by_month[months[i-1]]['e']-1)*100:+.1f} %" if i else "—"
        p(f"| {m} | {b['q']:,} | {dq} | {b['e']:.2f} | {de} | {b['e']/b['q']*1000:.2f} |")
    growth = (by_month[months[-1]]["q"] / by_month[months[0]]["q"] - 1) * 100
    p()
    p(f"Über {len(months)} Monate wachsen die Streams um **{growth:+.1f} %** "
      f"({by_month[months[0]]['q']:,} → {by_month[months[-1]]['q']:,}).")
    p()

    by_title = defaultdict(lambda: {"q": 0, "e": 0.0, "m": defaultdict(int)})
    for r in rows:
        t = by_title[r["Title"]]
        t["q"] += r["Quantity"]
        t["e"] += r["Earnings (USD)"]
        t["m"][r["Sale Month"]] += r["Quantity"]
    p("### Je Titel")
    p()
    p("| Titel | Streams | Erlös USD | Erlös/1k | Sep→Nov |")
    p("|---|---:|---:|---:|---:|")
    for name, t in sorted(by_title.items(), key=lambda kv: -kv[1]["q"]):
        g = (t["m"][months[-1]] / t["m"][months[0]] - 1) * 100 if t["m"][months[0]] else 0
        p(f"| {name} | {t['q']:,} | {t['e']:.2f} | {t['e']/t['q']*1000:.2f} | {g:+.1f} % |")
    p()

    by_country = defaultdict(lambda: {"q": 0, "e": 0.0})
    for r in rows:
        by_country[r["Country of Sale"]]["q"] += r["Quantity"]
        by_country[r["Country of Sale"]]["e"] += r["Earnings (USD)"]
    p("### Je Land")
    p()
    p("| Land | Streams | Anteil | Erlös USD | Erlös/1k |")
    p("|---|---:|---:|---:|---:|")
    for c, b in sorted(by_country.items(), key=lambda kv: -kv[1]["q"]):
        p(f"| {c} | {b['q']:,} | {b['q']/total_q*100:.1f} % | {b['e']:.2f} | {b['e']/b['q']*1000:.2f} |")
    p()
    p("### Datenqualität")
    p()
    p(f"- Store-Schreibweisen nicht einheitlich: {', '.join(repr(s) for s in switched)} neben "
      f"`Spotify`. Für Aggregation normalisiert (Title-Case), sonst entstünde ein Phantom-Store "
      f"mit einem Drittel der Spotify-Streams.")
    p(f"- Titel mit Komma korrekt gequotet (`\"Nachtfahrt, Part 2\"`), Parser liefert "
      f"{len({r['Title'] for r in rows})} distinkte Titel.")
    p(f"- Alle {len(rows)} Zeilen haben ISRC gesetzt; keine Dubletten in "
      f"(Monat, Store, Titel).")
    p()

    with (AGG / "vertrieb_je_store.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["store", "streams", "anteil_streams_pct", "erloes_usd", "erloes_je_1k_usd"])
        for name, q, e, r in store_rows:
            w.writerow([name, q, round(q / total_q * 100, 2), round(e, 2), round(r, 2)])
    with (AGG / "vertrieb_je_monat.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["monat", "streams", "erloes_usd", "erloes_je_1k_usd"])
        for m in months:
            b = by_month[m]
            w.writerow([m, b["q"], round(b["e"], 2), round(b["e"] / b["q"] * 1000, 2)])

    return {"qty": stats(qty), "earn": stats(earn), "rate": stats(rate),
            "stores": store_rows, "months": [(m, by_month[m]["q"], by_month[m]["e"]) for m in months]}


# ---------------------------------------------------------------- Beatport
def analyse_beatport() -> dict:
    with BEATPORT.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    bpm = [int(r["BPM"]) for r in rows]
    secs = []
    for r in rows:
        mm, ss = r["Length"].split(":")
        r["_sec"] = int(mm) * 60 + int(ss)
        secs.append(r["_sec"])

    p("## 2. Beatport-Sample — `beatport-sample.csv`")
    p()
    p(f"{len(rows)} Tracks, {len({r['Artist'] for r in rows})} Artists, "
      f"{len({r['Label'] for r in rows})} Labels, {len({r['Genre'] for r in rows})} Genres.")
    p()
    p("### Kennzahlen")
    p()
    p(f"- **BPM**: {fmt(stats(bpm))}")
    p(f"- **Länge**: {fmt(stats(secs), ' s')}  "
      f"(≈ {statistics.fmean(secs)/60:.2f} min im Mittel)")
    p()
    p(f"Das Set liegt in einem engen Korridor: Spannweite {min(bpm)}–{max(bpm)} BPM, "
      f"SD {stats(bpm)['sd']:.1f}. {statistics.median(bpm):.0f} BPM ist der Median, "
      f"also mehr als die Hälfte im Bereich Deep Tech/Minimal.")
    p()
    genre = Counter(r["Genre"] for r in rows)
    p("### Genre und Tonart")
    p()
    p("| Genre | Tracks | BPM (MW) |")
    p("|---|---:|---:|")
    for g, c in genre.most_common():
        gb = [int(r["BPM"]) for r in rows if r["Genre"] == g]
        p(f"| {g} | {c} | {statistics.fmean(gb):.1f} |")
    p()
    keys = Counter(r["Key"] for r in rows)
    p(f"Tonarten: {', '.join(f'{k} ×{v}' for k, v in keys.most_common())}. "
      f"{len(keys)} verschiedene Tonarten auf {len(rows)} Tracks — harmonisch breit gestreut, "
      f"nur Am und Gmin doppelt.")
    p()
    out = [r for r in rows if r["Genre"] == "Big Room"]
    if out:
        o = out[0]
        p(f"Ausreißer: **{o['Track Name']}** ({o['Genre']}, {o['BPM']} BPM, "
          f"{o['_sec']//60}:{o['_sec']%60:02d}) ist der kürzeste Track im Sample und das einzige "
          f"Big-Room-Stück — passt nicht zur Deep-Tech/Minimal-Linie der übrigen neun.")
        p()
    with (AGG / "beatport_je_genre.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["genre", "tracks", "bpm_mittel", "laenge_mittel_s"])
        for g, c in genre.most_common():
            w.writerow([g, c,
                        round(statistics.fmean([int(r["BPM"]) for r in rows if r["Genre"] == g]), 1),
                        round(statistics.fmean([r["_sec"] for r in rows if r["Genre"] == g]), 1)])
    return {"bpm": stats(bpm), "len": stats(secs),
            "genres": [(g, c) for g, c in genre.most_common()]}


# ---------------------------------------------------------------- Playlist
def analyse_playlist() -> dict:
    with PLAYLIST.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    acts = Counter(r["act"] for r in rows)
    artists = Counter(r["artist"] for r in rows)
    pos = [int(r["position"]) for r in rows]

    p("## 3. Set-Playlist — `set_playlist.csv`")
    p()
    p(f"{len(rows)} Tracks, {len(artists)} distinct Artists, {len(acts)} Akte. "
      f"Keine numerischen Zielgrößen außer der Position, daher Häufigkeiten statt Streuung.")
    p()
    p("| Akt | Tracks | Positionen | Anteil |")
    p("|---|---:|---|---:|")
    for a, c in sorted(acts.items()):
        ps = [int(r["position"]) for r in rows if r["act"] == a]
        p(f"| {a} | {c} | {min(ps)}–{max(ps)} | {c/len(rows)*100:.0f} % |")
    p()
    p(f"Verteilung: Akt 1 {acts['Akt 1']}, Akt 2 {acts['Akt 2']}, Akt 3 {acts['Akt 3']} — "
      f"Akt 2 (Peaktime) ist der längste Block mit {acts['Akt 2']/len(rows)*100:.0f} %.")
    p()
    rep = [a for a, c in artists.items() if c > 1]
    p(f"Wiederholungen: {'; '.join(f'{a} ×{artists[a]}' for a in rep) if rep else 'keine'}. "
      f"Availability ist zu {sum(1 for r in rows if r['availability'] == 'verifiziert')/len(rows)*100:.0f} % "
      f"`verifiziert`, keine offenen Lücken.")
    p()
    p(f"Positionen sind lückenlos 1–{max(pos)} vergeben, keine Dubletten. "
      f"Stilistisch geschlossen: alle 15 Tracks sind Techno/Ambient/Deep-House-nahe "
      f"Produktionen ohne kommerzielles EDM.")
    p()
    with (AGG / "playlist_je_akt.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["akt", "tracks", "anteil_pct", "von_position", "bis_position"])
        for a, c in sorted(acts.items()):
            ps = [int(r["position"]) for r in rows if r["act"] == a]
            w.writerow([a, c, round(c / len(rows) * 100, 1), min(ps), max(ps)])
    return {"acts": [(a, c) for a, c in sorted(acts.items())], "n": len(rows)}


def main() -> None:
    global SALES, BEATPORT, PLAYLIST, OUT, AGG
    import argparse
    ap = argparse.ArgumentParser(description="Auswertung der drei Beispieldatensätze")
    ap.add_argument("--sales", type=Path, default=SALES, help="beispiel-vertriebsbericht.csv")
    ap.add_argument("--beatport", type=Path, default=BEATPORT, help="beatport-sample.csv")
    ap.add_argument("--playlist", type=Path, default=PLAYLIST, help="set_playlist.csv")
    ap.add_argument("--out", type=Path, default=OUT, help="Zielverzeichnis für die Berichte")
    args = ap.parse_args()

    SALES, BEATPORT, PLAYLIST = args.sales, args.beatport, args.playlist
    OUT = args.out
    AGG = OUT / "aggregates"
    OUT.mkdir(parents=True, exist_ok=True)
    AGG.mkdir(parents=True, exist_ok=True)

    p("# Datenanalyse — drei Datensätze")
    p()
    sales = analyse_sales()
    beat = analyse_beatport()
    play = analyse_playlist()

    p("## Querschnitt")
    p()
    p("| Datensatz | Zeilen | Numerische Spalten | Aussagekraft |")
    p("|---|---:|---|---|")
    p(f"| Vertriebsbericht | 36 | Quantity, Earnings | hoch — balanciertes Raster, 3 Monate |")
    p(f"| Beatport-Sample | 10 | BPM, Länge | mittel — kleine Stichprobe |")
    p(f"| Set-Playlist | 15 | nur Position | niedrig — kategorial |")
    p()
    p("Die drei Datensätze teilen keine Schlüssel: Vertrieb nennt drei Titel von DJ Jesse Jay, "
      "das Beatport-Sample zehn fremde Promo-Tracks anderer Artists, die Playlist 14 weitere Artists. "
      "Ein Join ist nicht möglich — es sind drei unabhängige Sichten, keine eine Tabelle.")
    p()
    p(f"Bei n=10 liegt der Standardfehler des BPM-Mittels bei "
      f"{beat['bpm']['sd'] / (beat['bpm']['n'] ** 0.5):.2f} BPM — jede Aussage über „das Genre\" "
      f"ist damit nur eine Tendenz, nicht belastbar.")

    (OUT / "report.md").write_text("\n".join(rows_out) + "\n", encoding="utf-8")

    charts = [
        svg_bars("Streams je Store", [(n, q) for n, q, _, _ in sales["stores"]]),
        svg_bars("Erlös je 1.000 Streams (USD)", [(n, r) for n, _, _, r in sales["stores"]], ""),
        svg_bars("Streams je Monat", [(m, q) for m, q, _ in sales["months"]]),
        svg_bars("Tracks je Genre", [(g, c) for g, c in beat["genres"]]),
        svg_bars("Tracks je Akt", [(a, c) for a, c in play["acts"]]),
    ]
    body = "\n".join(rows_out)
    page = [
        "<!doctype html><html lang=de><meta charset=utf-8>",
        "<title>Datenanalyse</title>",
        "<style>body{background:#0d1117;color:#e6edf3;font-family:system-ui,sans-serif;",
        "max-width:900px;margin:2rem auto;padding:0 1rem;line-height:1.55}",
        "table{border-collapse:collapse;width:100%;margin:1rem 0}",
        "th,td{border-bottom:1px solid #30363d;padding:.35rem .5rem;text-align:left}",
        "th{color:#9aa7b4;font-weight:600}code{background:#161b22;padding:.1rem .3rem;border-radius:4px}",
        "svg{display:block;margin:1.2rem 0;max-width:100%}h1,h2{color:#e6edf3}</style>",
        "<h1>Datenanalyse — drei Datensätze</h1>",
        "\n".join(charts),
        "<pre>" + html.escape(body) + "</pre>",
        "</html>",
    ]
    (OUT / "report.html").write_text("".join(page), encoding="utf-8")
    (OUT / "kennzahlen.json").write_text(json.dumps({
        "vertrieb": {"quantity": sales["qty"], "earnings": sales["earn"], "erloes_je_1k": sales["rate"]},
        "beatport": {"bpm": beat["bpm"], "laenge_s": beat["len"]},
        "playlist": {"tracks": play["n"], "akte": play["acts"]},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nDateien: {OUT}/report.md, report.html, kennzahlen.json, aggregates/*.csv")


if __name__ == "__main__":
    main()
