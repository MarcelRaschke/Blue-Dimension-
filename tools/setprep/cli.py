"""CLI der Set-Pipeline: pool -> plan -> waveform -> trackids."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

import analyze as analyze_module
import bench as bench_module
import calibrate as calibrate_module
import delta as delta_module
import measure as measure_module
import plan as plan_module
import pool as pool_module
import trackids as trackids_module
import waveform as waveform_module
import weekly as weekly_module


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path: Path, content: str) -> Path:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(content, encoding="utf-8")
    return Path(path)


def command_pool(args: argparse.Namespace) -> int:
    proven = pool_module.proven_ids_from([Path(item) for item in args.proven])
    if args.index:
        payload = pool_module.build_pool_from_index(
            Path(args.index),
            excluded_genres=args.exclude_genre,
            proven_ids=proven,
        )
    else:
        payload = pool_module.build_pool(
            Path(args.csv),
            excluded_genres=args.exclude_genre,
            proven_ids=proven,
            drop_excluded=args.drop_excluded,
        )
    target = Path(args.out)
    pool_module.write_json(payload, target)
    summary = payload["summary"]
    print(
        f"Pool: {summary['tracks']} Tracks (neu/bewaehrt erkannt: {summary['proven']}), "
        f"BPM {summary['bpm_min']}-{summary['bpm_max']}, "
        f"fehlende Key/BPM: {summary['missing_key']}/{summary['missing_bpm']}, "
        f"EDM-Ausschluss: {summary['commercial_edm']} -> {target}"
    )
    return 0


def command_plan(args: argparse.Namespace) -> int:
    pool = _load_json(Path(args.pool))
    built = plan_module.build_plan(
        pool,
        duration_min=args.duration,
        djs=args.djs,
        block_min=args.block,
        session_start=args.start,
        avg_track_min=args.avg_track,
        new_ratio=args.new_ratio,
        bpm_tolerance=args.bpm_tolerance,
        event=args.event,
        run_date=args.date,
    )
    base = Path(args.out)
    json_path = base.with_suffix(".json")
    md_path = base.with_suffix(".md")
    pool_module.write_json(built, json_path)
    _write(md_path, plan_module.render_markdown(built))
    print(
        f"Set-Plan: {built['ratio']['slots_gesamt']} Slots, "
        f"Neu-Anteil {built['ratio']['ist_neu']:.0%}, "
        f"Warnungen {len(built['warnings'])} -> {md_path}"
    )
    return 0


def command_analyze(args: argparse.Namespace) -> int:
    pool = _load_json(Path(args.pool))
    report = analyze_module.enrich_pool(
        pool,
        Path(args.audio_dir),
        limit=args.limit,
        min_bpm=args.min_bpm,
        max_bpm=args.max_bpm,
    )
    pool_module.write_json(report, Path(args.out))
    csv_path = analyze_module.write_enriched_csv(pool, report, Path(args.csv))
    print(
        f"Analyse: {report['measured']}/{report['matched']} gemessen, "
        f"{len(report['failures'])} Fehler -> {args.out} + {csv_path}"
    )
    for failure in report["failures"]:
        print(f"  ! {failure['file']}: {failure['error']}", file=sys.stderr)
    for item in report["measurements"][: args.show]:
        print(
            f"  {item['artist']} - {item['title']}: {item['bpm']:.0f} BPM "
            f"({item['bpm_confidence']:.2f}), {item['key']} ({item['key_camelot']})"
        )
    return 0


def command_delta(args: argparse.Namespace) -> int:
    pool = _load_json(Path(args.pool))
    if args.index:
        fetched = delta_module.fetch_missing(
            pool, Path(args.index), Path(args.audio_dir), batch=args.fetch_batch, pattern=args.pattern
        )
        print(
            f"Fetch: {fetched['downloaded']} geladen, {fetched['failed']} Fehler, "
            f"{fetched['skipped']} übersprungen"
        )

    def progress(record: Dict[str, Any]) -> None:
        print(
            f"  + {record['artist']} - {record['title']}: {record['bpm']:.0f} BPM "
            f"({record['bpm_confidence']:.2f}), {record['key_camelot']}"
            + ("  [review]" if record.get("needs_review") else "")
        )

    report = delta_module.run_delta(
        pool,
        Path(args.audio_dir),
        Path(args.cache),
        limit=args.limit,
        force=args.force,
        min_bpm=args.min_bpm,
        max_bpm=args.max_bpm,
        progress=progress,
    )
    pool_module.write_json(report, Path(args.out))
    csv_path = analyze_module.write_enriched_csv(pool, report, Path(args.csv))
    print(delta_module.summary_line(report))
    print(f"-> {args.out} + {csv_path}")
    for failure in report["failures"]:
        print(f"  ! {failure['file']}: {failure['error']}", file=sys.stderr)
    return 0


def command_measure(args: argparse.Namespace) -> int:
    pool = _load_json(Path(args.pool))
    report = measure_module.build_measure_list(pool, title=args.title)
    target = measure_module.write(report, Path(args.out), limit=args.limit)
    print(
        f"Messliste: {report['total']} Tracks, {report['actionable']} direkt messbar, "
        f"{report['unparsed']} mit unklarem Artist -> {target}"
    )
    return 0


def command_waveform(args: argparse.Namespace) -> int:
    pool = _load_json(Path(args.pool)) if args.pool else None
    if args.bands:
        bands = waveform_module.log_bands(
            args.bands, fmin=args.band_fmin, fmax=args.band_fmax
        )
    else:
        bands = waveform_module.DEFAULT_BANDS
    fps = args.fps if args.fps is not None else waveform_module.default_fps(len(bands))
    include_db = not args.no_db
    index = waveform_module.export_directory(
        Path(args.audio_dir),
        Path(args.out_dir),
        pool=pool,
        fps=fps,
        pattern=args.pattern,
        db_floor=args.db_floor,
        bands=bands,
        include_db=include_db,
        quantize=args.quantize,
    )
    print(
        f"Waveform: {index['count']} Track(s) exportiert, {len(bands)} Bänder "
        f"@ {fps} fps, db={'ja' if include_db else 'nein'}, "
        f"{len(index['failures'])} Fehler -> {Path(args.out_dir) / 'index.json'}"
    )
    for failure in index["failures"]:
        print(f"  ! {failure['file']}: {failure['error']}", file=sys.stderr)
    return 0


def command_calibrate(args: argparse.Namespace) -> int:
    references = calibrate_module.load_references(Path(args.reference))

    def progress(entry: Dict[str, Any]) -> None:
        reference = entry["reference"]
        cells = ", ".join(
            f"{name} {value['key_camelot']}" for name, value in entry["estimates"].items()
        )
        print(f"  {reference['file']}: Referenz {reference['key_camelot']} -> {cells}")

    report = calibrate_module.run_calibration(
        references,
        audio_dir=Path(args.audio_dir) if args.audio_dir else None,
        variants=tuple(args.variants.split(",")) if args.variants else tuple(analyze_module.KEY_VARIANTS),
        min_bpm=args.min_bpm,
        max_bpm=args.max_bpm,
        progress=progress,
    )
    calibrate_module.write(report, Path(args.out), Path(args.out).with_suffix(".md"))
    print(
        f"Kalibrierung: {report['matched']}/{report['references']} Tracks, "
        f"Empfehlung {report['recommended_variant']} -> {Path(args.out).with_suffix('.md')}"
    )
    for variant, data in report["summary"].items():
        print(
            f"  {variant}: Key exakt {data['key_exact']}/{data['tracks']} "
            f"({data['key_exact_rate']:.0%}), kompatibel {data['key_compatible']}, "
            f"BPM genau {data['bpm_exact']}, Oktavfehler {data['bpm_octave']}"
        )
    return 0


def command_bench(args: argparse.Namespace) -> int:
    paths: Dict[str, Path] = {}
    for index, raw in enumerate(args.bands):
        paths[f"track {index + 1}"] = Path(raw)
    results = bench_module.bench(paths)
    print(bench_module.render_markdown(results))
    return 0


def command_weekly(args: argparse.Namespace) -> int:
    summary = weekly_module.run_week(
        Path(args.pool),
        Path(args.cache),
        Path(args.out_dir),
        Path(args.audio_dir),
        index_path=Path(args.index) if args.index else None,
        limit=args.limit,
        fetch_batch=args.fetch_batch,
        pattern=args.pattern,
        duration_min=args.duration,
        djs=args.djs,
        block_min=args.block,
        event=args.event,
    )
    print(weekly_module.render_summary(summary))
    return weekly_module.exit_code(summary)


def command_trackids(args: argparse.Namespace) -> int:
    plays = trackids_module.load_plays(Path(args.history), session=args.session)
    pool = _load_json(Path(args.pool)) if args.pool else None
    plan = _load_json(Path(args.plan)) if args.plan else None
    report = trackids_module.build_report(plays, pool=pool, plan=plan, threshold=args.threshold)
    base = Path(args.out)
    trackids_module.write_report(
        report,
        base.with_suffix(".json"),
        markdown_path=base.with_suffix(".md"),
        title=args.title,
    )
    stats = report["stats"]
    print(
        f"TrackIDs: {stats['plays']} Plays, erkannt {stats['matched']} "
        f"({stats['match_rate']:.0%}), unbekannt {stats['unmatched']} -> {base.with_suffix('.md')}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="setprep", description="Blue Dimension Set-Pipeline")
    subparsers = parser.add_subparsers(dest="command", required=True)

    pool_parser = subparsers.add_parser("pool", help="Beatport-CSV in normalisierten Pool wandeln")
    source = pool_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv", help="Beatport-/Rekordbox-CSV mit BPM/Key")
    source.add_argument("--index", help="Drive-/Library-Index (Dateiname, Ordner) ohne BPM/Key")
    pool_parser.add_argument("--out", required=True)
    pool_parser.add_argument("--proven", nargs="*", default=[], help="Pool-JSONs oder ID-Listen bewaehrter Tracks")
    pool_parser.add_argument("--exclude-genre", nargs="*", default=list(pool_module.DEFAULT_EXCLUDED_GENRES))
    pool_parser.add_argument("--drop-excluded", action="store_true")
    pool_parser.set_defaults(func=command_pool)

    plan_parser = subparsers.add_parser("plan", help="Set-Plan mit Phasen, 70/30 und Key/BPM-Checks bauen")
    plan_parser.add_argument("--pool", required=True)
    plan_parser.add_argument("--out", required=True, help="Basisname ohne Endung fuer .json/.md")
    plan_parser.add_argument("--duration", type=float, default=360.0)
    plan_parser.add_argument("--djs", nargs="+", default=["Jesse Jay", "B2B Guest"])
    plan_parser.add_argument("--block", type=float, default=90.0)
    plan_parser.add_argument("--start", default="00:00")
    plan_parser.add_argument("--avg-track", type=float, default=6.0)
    plan_parser.add_argument("--new-ratio", type=float, default=0.7)
    plan_parser.add_argument("--bpm-tolerance", type=float, default=0.0)
    plan_parser.add_argument("--event", default="Blue Dimension")
    plan_parser.add_argument("--date", default=None)
    plan_parser.set_defaults(func=command_plan)

    analyze_parser = subparsers.add_parser(
        "analyze", help="Key/BPM aus Audiodateien schaetzen und CSV anreichern"
    )
    analyze_parser.add_argument("--pool", required=True)
    analyze_parser.add_argument("--audio-dir", required=True)
    analyze_parser.add_argument("--out", required=True, help="JSON-Report der Messungen")
    analyze_parser.add_argument("--csv", required=True, help="angereicherte CSV fuer pool --csv")
    analyze_parser.add_argument("--limit", type=int, default=None)
    analyze_parser.add_argument("--min-bpm", type=float, default=analyze_module.MIN_BPM)
    analyze_parser.add_argument("--max-bpm", type=float, default=analyze_module.MAX_BPM)
    analyze_parser.add_argument("--show", type=int, default=10)
    analyze_parser.set_defaults(func=command_analyze)

    delta_parser = subparsers.add_parser(
        "delta", help="nur ungemessene Tracks messen, mit Cache und Fortsetzung"
    )
    delta_parser.add_argument("--pool", required=True)
    delta_parser.add_argument("--audio-dir", required=True)
    delta_parser.add_argument("--cache", required=True, help="JSONL-Cache der Messungen")
    delta_parser.add_argument("--out", required=True, help="JSON-Report dieses Laufs")
    delta_parser.add_argument("--csv", required=True, help="angereicherte CSV für pool --csv")
    delta_parser.add_argument("--limit", type=int, default=None, help="max. neue Messungen in diesem Lauf")
    delta_parser.add_argument("--force", action="store_true", help="Cache ignorieren und neu messen")
    delta_parser.add_argument("--min-bpm", type=float, default=analyze_module.MIN_BPM)
    delta_parser.add_argument("--max-bpm", type=float, default=analyze_module.MAX_BPM)
    delta_parser.add_argument("--index", default=None, help="optional: fehlendes Audio vorher laden")
    delta_parser.add_argument("--fetch-batch", type=int, default=None)
    delta_parser.add_argument("--pattern", default=None, help="Regex für den Audio-Download")
    delta_parser.set_defaults(func=command_delta)

    measure_parser = subparsers.add_parser(
        "measure", help="Messliste der Tracks ohne Key/BPM als Markdown erzeugen"
    )
    measure_parser.add_argument("--pool", required=True)
    measure_parser.add_argument("--out", required=True, help="Zielpfad der Markdown-Datei")
    measure_parser.add_argument("--title", default="Musik")
    measure_parser.add_argument("--limit", type=int, default=None)
    measure_parser.set_defaults(func=command_measure)

    waveform_parser = subparsers.add_parser("waveform", help="Band-Envelopes als JSON exportieren")
    waveform_parser.add_argument(
        "--audio-dir", "--wav-dir", dest="audio_dir", required=True,
        help="Ordner mit WAV/AIFF/MP3/FLAC (--wav-dir bleibt als Alias)",
    )
    waveform_parser.add_argument("--out-dir", required=True)
    waveform_parser.add_argument("--pool", default=None)
    waveform_parser.add_argument(
        "--fps", type=int, default=None, help="Standard: 30, ab 33 Bändern 20"
    )
    waveform_parser.add_argument(
        "--pattern",
        default=waveform_module.AUDIO_PATTERNS,
        help="Glob-Muster, mehrere per Komma: *.wav,*.mp3,*.aiff",
    )
    waveform_parser.add_argument("--db-floor", type=float, default=waveform_module.DEFAULT_DB_FLOOR)
    waveform_parser.add_argument(
        "--bands", type=int, default=None, help="Anzahl log-verteilter Bänder, z. B. 250"
    )
    waveform_parser.add_argument("--band-fmin", type=float, default=30.0)
    waveform_parser.add_argument("--band-fmax", type=float, default=18000.0)
    waveform_parser.add_argument(
        "--no-db", action="store_true", help="dB-Block weglassen (halbiert die Dateigröße)"
    )
    waveform_parser.add_argument(
        "--quantize", type=int, default=None,
        help="Serien als ganze Zahlen 0..N speichern (z. B. 1000) - rund ein Drittel der Dateigröße",
    )
    waveform_parser.set_defaults(func=command_waveform)

    calibrate_parser = subparsers.add_parser(
        "calibrate", help="Key/BPM gegen Referenz-CSV prüfen und Key-Variante wählen"
    )
    calibrate_parser.add_argument("--reference", required=True, help="CSV mit file/artist/title/key/bpm")
    calibrate_parser.add_argument("--audio-dir", default=None)
    calibrate_parser.add_argument("--out", required=True, help="JSON-Ziel; .md daneben")
    calibrate_parser.add_argument("--variants", default=None, help="Komma-Liste, Standard: alle")
    calibrate_parser.add_argument("--min-bpm", type=float, default=analyze_module.MIN_BPM)
    calibrate_parser.add_argument("--max-bpm", type=float, default=analyze_module.MAX_BPM)
    calibrate_parser.set_defaults(func=command_calibrate)

    bench_parser = subparsers.add_parser("bench", help="Per-Frame-Kosten des Band-Players messen")
    bench_parser.add_argument("--bands", nargs="+", required=True, help="eine oder mehrere *.bands.json")
    bench_parser.set_defaults(func=command_bench)

    weekly_parser = subparsers.add_parser(
        "weekly", help="Wochenroutine: Delta messen, Pool und Set-Plan neu bauen"
    )
    weekly_parser.add_argument("--pool", required=True)
    weekly_parser.add_argument("--cache", required=True)
    weekly_parser.add_argument("--audio-dir", required=True)
    weekly_parser.add_argument("--out-dir", required=True)
    weekly_parser.add_argument("--index", default=None, help="optional: fehlendes Audio nachladen")
    weekly_parser.add_argument("--fetch-batch", type=int, default=None)
    weekly_parser.add_argument("--pattern", default=None)
    weekly_parser.add_argument("--limit", type=int, default=None, help="max. neue Messungen")
    weekly_parser.add_argument("--duration", type=int, default=360)
    weekly_parser.add_argument("--djs", nargs="+", default=None)
    weekly_parser.add_argument("--block", type=int, default=90)
    weekly_parser.add_argument("--event", default=None)
    weekly_parser.set_defaults(func=command_weekly)

    trackids_parser = subparsers.add_parser("trackids", help="Rekordbox-History gegen Pool/Plan auswerten")
    trackids_parser.add_argument("--history", required=True)
    trackids_parser.add_argument("--out", required=True)
    trackids_parser.add_argument("--pool", default=None)
    trackids_parser.add_argument("--plan", default=None)
    trackids_parser.add_argument("--session", default=None)
    trackids_parser.add_argument("--threshold", type=float, default=0.86)
    trackids_parser.add_argument("--title", default="Tracklist")
    trackids_parser.set_defaults(func=command_trackids)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
