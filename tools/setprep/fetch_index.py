"""Audio-Dateien eines Drive-/Library-Index herunterladen (nur link-freigegebene Dateien).

Primaer ueber urllib; blockiert die Umgebung urllib (Proxy, der die Verbindung schliesst,
waehrend curl funktioniert), wird transparent auf `curl` ausgewichen.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

USER_AGENT = "Mozilla/5.0 (compatible; setprep-fetch/1.0)"
FALLBACKS: List[Dict[str, str]] = []
BASE = "https://drive.google.com/uc?export=download&id="
DRIVE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")


def _https_only_opener() -> urllib.request.OpenerDirector:
    """Opener nur mit HTTPS: file://, ftp:// und http:// (auch als Weiterleitung) scheitern."""
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler(),
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
        # Ohne UnknownHandler liefert open() für fremde Schemata None statt eines Fehlers.
        urllib.request.UnknownHandler(),
    ):
        opener.add_handler(handler)
    return opener


def slugify_filename(name: str) -> str:
    stem = re.sub(r"[\\\\/:*?\"<>|]+", "_", name).strip()
    return stem[:180] or "track"


def _confirm_token(html: bytes) -> Optional[str]:
    match = re.search(rb"confirm=([0-9A-Za-z_\-]+)", html)
    return match.group(1).decode() if match else None


def download(drive_id: str, target: Path, timeout: float = 120.0) -> Path:
    if not DRIVE_ID_PATTERN.fullmatch(drive_id):
        raise ValueError(f"ungültige Drive-ID: {drive_id!r}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size > 0:
        return target
    try:
        payload = _download_urllib(drive_id, timeout)
    except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
        result = _download_curl(drive_id, target, timeout, cause=error)
        FALLBACKS.append(
            {"file": target.name, "urllib": f"{type(error).__name__}: {error}"}
        )
        return result
    _validate(payload, target.name)
    temporary = target.with_suffix(target.suffix + ".part")
    temporary.write_bytes(payload)
    temporary.replace(target)
    return target


def _validate(payload: bytes, name: str) -> None:
    if payload[:15].lstrip().lower().startswith(b"<!doctype html"):
        raise RuntimeError(f"{name}: Drive liefert HTML statt Audio (nicht freigegeben?)")
    if len(payload) < 1024:
        raise RuntimeError(f"{name}: nur {len(payload)} Bytes - Shortcut oder Platzhalter")


def _download_urllib(drive_id: str, timeout: float) -> bytes:
    opener = _https_only_opener()
    request = urllib.request.Request(BASE + drive_id, headers={"User-Agent": USER_AGENT})
    with opener.open(request, timeout=timeout) as response:
        payload = response.read()
    token = _confirm_token(payload)
    if token is not None:
        confirm_url = f"https://drive.google.com/uc?export=download&confirm={token}&id={drive_id}"
        request = urllib.request.Request(confirm_url, headers={"User-Agent": USER_AGENT})
        with opener.open(request, timeout=timeout) as response:
            payload = response.read()
    return payload


def _download_curl(
    drive_id: str,
    target: Path,
    timeout: float,
    cause: Optional[BaseException] = None,
) -> Path:
    reason = f" (urllib: {type(cause).__name__}: {cause})" if cause is not None else ""
    curl = shutil.which("curl")
    if curl is None:
        raise RuntimeError(
            f"{target.name}: urllib-Download fehlgeschlagen{reason} und curl nicht vorhanden"
        )
    temporary = target.with_suffix(target.suffix + ".part")
    result = subprocess.run(
        [
            curl, "-sSL", "--retry", "2", "--max-time", str(int(timeout)),
            "-o", str(temporary), BASE + drive_id,
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        temporary.unlink(missing_ok=True)
        detail = result.stderr.decode("utf-8", "replace").strip()[:200]
        raise RuntimeError(
            f"{target.name}: curl-Fehler {result.returncode}{reason}: {detail}"
        )
    payload = temporary.read_bytes() if temporary.exists() else b""
    _validate(payload, target.name)
    temporary.replace(target)
    return target


def read_index(path: Path) -> List[Dict[str, str]]:
    import csv

    rows: List[Dict[str, str]] = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            identifier = (row.get("drive_id") or row.get("id") or "").strip()
            name = (row.get("filename") or row.get("name") or "").strip()
            if identifier and name:
                rows.append({"id": identifier, "filename": name, "folder": (row.get("folder_path") or "").strip()})
    return rows


def select(rows: List[Dict[str, str]], pattern: Optional[str], limit: Optional[int], max_bytes: Optional[int], sizes: Dict[str, int]) -> List[Dict[str, str]]:
    regex = re.compile(pattern, re.IGNORECASE) if pattern else None
    chosen: List[Dict[str, str]] = []
    for row in rows:
        if regex and not regex.search(row["filename"]):
            continue
        size = sizes.get(row["id"])
        if max_bytes is not None and size is not None and size > max_bytes:
            continue
        chosen.append(row)
        if limit is not None and len(chosen) >= limit:
            break
    return chosen


def read_sizes(path: Path) -> Dict[str, int]:
    import csv

    sizes: Dict[str, int] = {}
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            identifier = (row.get("drive_id") or row.get("id") or "").strip()
            raw = (row.get("size_bytes") or "").strip()
            if identifier and raw.isdigit():
                sizes[identifier] = int(raw)
    return sizes


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Audio aus einem Drive-Index laden")
    parser.add_argument("--index", required=True, help="CSV mit drive_id + filename")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--pattern", default=None, help="Regex auf den Dateinamen")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-mb", type=float, default=None)
    args = parser.parse_args(argv)

    rows = read_index(Path(args.index))
    sizes = read_sizes(Path(args.index))
    max_bytes = int(args.max_mb * 1024 * 1024) if args.max_mb else None
    chosen = select(rows, args.pattern, args.limit, max_bytes, sizes)
    failures = 0
    for row in chosen:
        target = Path(args.out_dir) / slugify_filename(row["filename"])
        try:
            download(row["id"], target)
            print(f"ok   {target.name} ({target.stat().st_size / 1_048_576:.1f} MB)")
        except Exception as error:  # noqa: BLE001
            failures += 1
            print(f"fail {row['filename']}: {error}", file=sys.stderr)
    print(f"{len(chosen) - failures}/{len(chosen)} Dateien in {args.out_dir}")
    if FALLBACKS:
        reasons = sorted({item["urllib"] for item in FALLBACKS})
        print(
            f"Hinweis: {len(FALLBACKS)} Download(s) über curl-Fallback; urllib meldete: "
            + "; ".join(reasons),
            file=sys.stderr,
        )
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
