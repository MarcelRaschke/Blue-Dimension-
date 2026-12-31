"""Woechentliche Routine: Delta messen, Pool neu bauen, Set-Plan erzeugen."""

from __future__ import annotations

import json

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import analyze
import delta
import plan as plan_module
import pool as pool_module


def run_week(
    pool_path: Path,
    cache_path: Path,
    out_dir: Path,
    audio_dir: Path,
    index_path: Optional[Path] = None,
    limit: Optional[int] = None,
    fetch_batch: Optional[int] = None,
    pattern: Optional[str] = None,
    duration_min: int = 360,
    djs: Optional[List[str]] = None,
    block_min: int = 90,
    event: Optional[str] = None,
) -> Dict[str, Any]:
    output = Path(out_dir)
    output.mkdir(parents=True, exist_ok=True)
    pool = json.loads(Path(pool_path).read_text(encoding="utf-8"))

    fetched: Optional[Dict[str, int]] = None
    if index_path is not None:
        fetched = delta.fetch_missing(
            pool, Path(index_path), Path(audio_dir), batch=fetch_batch, pattern=pattern
        )

    report = delta.run_delta(
        pool,
        Path(audio_dir),
        Path(cache_path),
        limit=limit,
    )
    pool_module.write_json(report, output / "delta.json")
    enriched = analyze.write_enriched_csv(pool, report, output / "enriched.csv")

    rebuilt = pool_module.build_pool(enriched)
    pool_module.write_json(rebuilt, output / "pool.json")

    built = plan_module.build_plan(
        rebuilt,
        duration_min=duration_min,
        djs=djs or ["Jesse Jay"],
        block_min=block_min,
        event=event or "Blue Dimension",
    )
    pool_module.write_json(built, output / "setplan.json")
    (output / "setplan.md").write_text(plan_module.render_markdown(built), encoding="utf-8")

    summary = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "fetched": fetched,
        "delta": {
            "measured_now": report["measured_now"],
            "skipped_cached": report["skipped_cached"],
            "with_audio_missing": report["with_audio_missing"],
            "failures": len(report["failures"]),
            "cache_entries": report["cache_entries"],
            "review": report["review"],
        },
        "pool": {
            "tracks": rebuilt["summary"]["tracks"],
            "missing_key": rebuilt["summary"].get("missing_key"),
            "missing_bpm": rebuilt["summary"].get("missing_bpm"),
        },
        "plan": {
            "slots": built["ratio"]["slots_gesamt"],
            "warnings": len(built["warnings"]),
        },
        "outputs": {
            "delta": str(output / "delta.json"),
            "enriched": str(enriched),
            "pool": str(output / "pool.json"),
            "plan": str(output / "setplan.md"),
        },
    }
    pool_module.write_json(summary, output / "week.json")
    (output / "week.md").write_text(render_summary(summary), encoding="utf-8")
    return summary


def render_summary(summary: Dict[str, Any]) -> str:
    lines = [
        "# Wochenlauf",
        "",
        f"- Erzeugt: {summary['generated_at']}",
    ]
    fetched = summary.get("fetched")
    if fetched:
        lines.append(
            f"- Nachgeladen: {fetched['downloaded']} Dateien, {fetched['failed']} Fehler, "
            f"{fetched['skipped']} übersprungen"
        )
    delta_info = summary["delta"]
    lines += [
        f"- Messungen: {delta_info['measured_now']} neu, {delta_info['skipped_cached']} aus Cache, "
        f"{delta_info['with_audio_missing']} ohne Audio, {delta_info['failures']} Fehler",
        f"- Cache-Stand: {delta_info['cache_entries']} Messungen ({delta_info['review']} zu prüfen)",
        f"- Pool: {summary['pool']['tracks']} Tracks, "
        f"{summary['pool']['missing_key']} ohne Key, {summary['pool']['missing_bpm']} ohne BPM",
        f"- Plan: {summary['plan']['slots']} Slots, {summary['plan']['warnings']} Warnungen",
        "",
        "## Dateien",
        "",
    ]
    for name, path in summary["outputs"].items():
        lines.append(f"- {name}: `{path}`")
    lines.append("")
    return "\n".join(lines)


def exit_code(summary: Dict[str, Any]) -> int:
    delta_info = summary["delta"]
    if delta_info["failures"]:
        return 1
    if summary.get("fetched") and summary["fetched"]["failed"]:
        return 1
    return 0
