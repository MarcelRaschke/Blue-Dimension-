import json
import math
import struct
import sys
import tempfile
import types
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/setprep"))

import cli
import keys
import analyze as analyze_module
import bench as bench_module
import calibrate as calibrate_module
import delta as delta_module
import fetch_index as fetch_index_module
import measure as measure_module
import plan as plan_module
import player_core
import pool as pool_module
import trackids as trackids_module
import waveform as waveform_module
import weekly as weekly_module

try:
    import numpy
except ImportError:
    numpy = None

BEATPORT_CSV = """Track Name,Artist,Label,Genre,BPM,Key,Length,ISRC
Aqua Drift,Test Artist,Fluid Rec,Organic House,116,Amin,6:12,CH001
Deep Currents,Test Artist,Fluid Rec,Deep Tech,123,Gmin,5:44,CH002
No Key Track,Test Artist,Fluid Rec,Minimal,124,,5:10,CH003
Big Room Bomb,Test Artist,Mainstage,Big Room,128,8A,4:30,CH004
Midnight Bloom,Test Artist,Fluid Rec,Progressive House,126,F#min,7:02,CH005
Broken BPM,Test Artist,Fluid Rec,Deep House,,8A,6:00,CH006
"""


def write_wav(path: Path, segments, rate=32000, amplitude=0.8):
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        frames = bytearray()
        for frequency, seconds in segments:
            for index in range(int(rate * seconds)):
                value = int(amplitude * 32767 * math.sin(2 * math.pi * frequency * index / rate))
                frames += struct.pack("<h", value)
        handle.writeframes(bytes(frames))


def synthetic_pool():
    camelot = ["8A", "9A", "9B", "10A", "11A", "12A", "1A", "2A", "3A", "4A"]
    tracks = []
    index = 0
    for phase_bpm in ((116, 118, 120), (122, 124, 126), (124, 126, 128)):
        for bpm in phase_bpm:
            for repeat in range(6):
                key = camelot[index % len(camelot)]
                artist = f"Kuenstler {index % 7}"
                title = f"Track {index}"
                tracks.append(
                    {
                        "id": pool_module.track_id(artist, title),
                        "artist": artist,
                        "title": title,
                        "mix": "",
                        "label": "Pool",
                        "genre": "Deep Tech",
                        "bpm": float(bpm),
                        "key_raw": key,
                        "key": key,
                        "duration_s": 360.0,
                        "isrc": "",
                        "released": "",
                        "flags": [],
                        "source": "proven" if index % 7 == 0 else "new",
                    }
                )
                index += 1
    return {"schema": pool_module.SCHEMA, "tracks": tracks}


class TestKeys(unittest.TestCase):
    def test_normalization(self):
        cases = {
            "Amin": "8A",
            "Am": "8A",
            "8A": "8A",
            "8a": "8A",
            "F#min": "11A",
            "Abmin": "1A",
            "Cmaj": "8B",
            "C": "8B",
            "Bbmin": "3A",
            "Ebmaj": "5B",
            "C#m": "12A",
            "Gbm": "11A",
        }
        for raw, expected in cases.items():
            self.assertEqual(keys.normalize_key(raw), expected, raw)
        for raw in ["", None, "0", "unknown", "-"]:
            self.assertIsNone(keys.normalize_key(raw))

    def test_harmonic_distance(self):
        self.assertEqual(keys.harmonic_distance("8A", "8A"), 0)
        self.assertEqual(keys.harmonic_distance("8A", "9A"), 1)
        self.assertEqual(keys.harmonic_distance("8A", "8B"), 1)
        self.assertEqual(keys.harmonic_distance("8A", "2A"), 6)
        self.assertIsNone(keys.harmonic_distance(None, "8A"))
        self.assertTrue(keys.compatible("8A", "9A"))
        self.assertFalse(keys.compatible("8A", "2A"))


class TestPool(unittest.TestCase):
    def test_duration_parsing(self):
        self.assertEqual(pool_module.parse_duration("6:12"), 372.0)
        self.assertEqual(pool_module.parse_duration("372"), 372.0)
        self.assertEqual(pool_module.parse_duration("PT6M12S"), 372.0)
        self.assertIsNone(pool_module.parse_duration("n/a"))

    def test_csv_import_and_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "beatport.csv"
            csv_path.write_text(BEATPORT_CSV, encoding="utf-8")
            payload = pool_module.build_pool(csv_path)
        tracks = payload["tracks"]
        self.assertEqual(len(tracks), 6)
        by_title = {track["title"]: track for track in tracks}
        self.assertEqual(by_title["Aqua Drift"]["key"], "8A")
        self.assertEqual(by_title["Aqua Drift"]["bpm"], 116.0)
        self.assertIn("MISSING_KEY", by_title["No Key Track"]["flags"])
        self.assertIn("MISSING_BPM", by_title["Broken BPM"]["flags"])
        self.assertIn("COMMERCIAL_EDM", by_title["Big Room Bomb"]["flags"])
        self.assertEqual(payload["summary"]["commercial_edm"], 1)

    def test_drop_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "beatport.csv"
            csv_path.write_text(BEATPORT_CSV, encoding="utf-8")
            payload = pool_module.build_pool(csv_path, drop_excluded=True)
        self.assertNotIn("Big Room Bomb", [track["title"] for track in payload["tracks"]])

    def test_semicolon_and_german_headers(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "rekordbox.csv"
            csv_path.write_text(
                "Titel;Interpret;Tonart;Tempo;Laenge\nWelle;Duo;8A;124;6:00\n", encoding="utf-8"
            )
            payload = pool_module.build_pool(csv_path)
        track = payload["tracks"][0]
        self.assertEqual(track["title"], "Welle")
        self.assertEqual(track["artist"], "Duo")
        self.assertEqual(track["key"], "8A")
        self.assertEqual(track["duration_s"], 360.0)

    def test_proven_marking(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "beatport.csv"
            csv_path.write_text(BEATPORT_CSV, encoding="utf-8")
            known = pool_module.track_id("Test Artist", "Aqua Drift")
            payload = pool_module.build_pool(csv_path, proven_ids=[known])
        self.assertEqual(payload["proven_hits"], 1)
        marked = [track for track in payload["tracks"] if track["source"] == "proven"]
        self.assertEqual(len(marked), 1)


class TestIndexImport(unittest.TestCase):
    def test_filename_parsing(self):
        cases = [
            ("Guy J - Fixation.wav", ("Guy J", "Fixation", "")),
            ("!!Oliver Schories - Bengalo (Original Mix).aiff", ("Oliver Schories", "Bengalo", "Original Mix")),
            ("!+! Tupel - The Matrix (Julius Jung Remix).aiff", ("Tupel", "The Matrix", "Julius Jung Remix")),
            ("Stephan Bodzin vs Marc Romboy - Luna (Original Mix).mp3", ("Stephan Bodzin vs Marc Romboy", "Luna", "Original Mix")),
            ("Oliver Schories_Bengalo_Dilby Remix.aiff", ("Unbekannt", "Oliver Schories Bengalo Dilby Remix", "")),
            ("(01) Madloch, Subnode - Bariloche (Fabian Balino Remix).aiff", ("Madloch, Subnode", "Bariloche", "Fabian Balino Remix")),
            ("02. Microtrauma - Rooftop (Original Mix).wav", ("Microtrauma", "Rooftop", "Original Mix")),
            ("07 - Guy J - Fixation.wav", ("Guy J", "Fixation", "")),
            ("!02 - Spiller, Sophie Ellis-Bextor -.wav", ("Spiller, Sophie Ellis-Bextor", "(Titel im Dateinamen abgeschnitten)", "")),
        ]
        for filename, expected in cases:
            self.assertEqual(pool_module.parse_index_filename(filename), expected, filename)

    def test_mojibake_repair(self):
        self.assertEqual(pool_module.repair_mojibake("S\u00c3\u00a9bastien"), "S\u00e9bastien")
        self.assertEqual(pool_module.repair_mojibake("Guy J"), "Guy J")
        self.assertEqual(pool_module.repair_mojibake("S\u00c3\u00c2\u00a9bastien"), "S\u00c3\u00c2\u00a9bastien")

    def test_index_pool_flags_everything(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "Musik.csv"
            rows = [
                ("Guy J - Fixation.wav", "Musik/Deep"),
                ("!!Oliver Schories - Bengalo (Original Mix).aiff", "Musik/Deep"),
                ("Big Room Bomb - Festival Drop.wav", "Musik/Big Room"),
                ("Guy J - Fixation.wav", "Musik/Deep"),
            ]
            content = "filename,folder_path\n" + "".join(f'"{name}","{folder}"\n' for name, folder in rows)
            index_path.write_text(content, encoding="utf-8")
            payload = pool_module.build_pool_from_index(index_path)
        titles = [track["title"] for track in payload["tracks"]]
        self.assertEqual(titles, ["Fixation", "Bengalo", "Festival Drop"])
        self.assertEqual(payload["source"]["kind"], "index")
        self.assertEqual(payload["summary"]["missing_bpm"], 3)
        self.assertEqual(payload["summary"]["missing_key"], 3)
        self.assertEqual(payload["summary"]["commercial_edm"], 1)

    def test_index_pool_keeps_plan_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "Musik.csv"
            index_path.write_text('filename,folder_path\n"Guy J - Fixation.wav","Musik"\n', encoding="utf-8")
            pool = pool_module.build_pool_from_index(index_path)
        built = plan_module.build_plan(pool, duration_min=360)
        self.assertEqual(built["ratio"]["slots_gesamt"], 0)
        self.assertEqual(len(built["excluded_from_plan"]), 1)
        self.assertTrue(built["warnings"])

    def test_cli_index_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "Musik.csv"
            index_path.write_text('filename,folder_path\n"Guy J - Fixation.wav","Musik"\n', encoding="utf-8")
            target = Path(directory) / "pool.json"
            self.assertEqual(cli.main(["pool", "--index", str(index_path), "--out", str(target)]), 0)
            payload = json.loads(target.read_text())
            self.assertEqual(payload["tracks"][0]["artist"], "Guy J")



def synthesize(path: Path, notes, bpm, seconds=20.0, rate=22050):
    """Erzeugt ein Testsignal: Akkord-/Tonfolge mit Huellkurve im Takt der BPM."""
    import numpy as np

    beat = 60.0 / bpm
    length = int(rate * seconds)
    signal = np.zeros(length, dtype=np.float32)
    position = 0.0
    index = 0
    while position < seconds:
        duration = beat
        start = int(position * rate)
        stop = min(length, start + int(duration * rate))
        if stop <= start:
            break
        segment = np.arange(stop - start) / rate
        envelope = np.exp(-segment * 4.0)
        for midi in notes[index % len(notes)]:
            frequency = 440.0 * 2 ** ((midi - 69) / 12.0)
            wave_data = (
                np.sin(2 * np.pi * frequency * segment)
                + 0.4 * np.sin(2 * np.pi * frequency * 2 * segment)
                + 0.2 * np.sin(2 * np.pi * frequency * 3 * segment)
            )
            signal[start:stop] += (wave_data * envelope).astype(np.float32)
        position += duration
        index += 1
    peak = float(np.max(np.abs(signal))) or 1.0
    signal = (signal / peak * 0.8).astype(np.float32)
    import soundfile
    soundfile.write(str(path), signal, rate)



class TestAnalyze(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import soundfile  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("numpy/soundfile nicht installiert")

    def test_bpm_from_beat_pulses(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "klick-128.wav"
            synthesize(target, [[60, 64, 67]], 128.0, seconds=24.0)
            result = analyze_module.analyze_file(target)
        self.assertAlmostEqual(result["bpm"], 128.0, delta=1.5)
        self.assertGreater(result["bpm_confidence"], 0.0)

    def test_bpm_octave_correction_into_dj_window(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "klick-75.wav"
            synthesize(target, [[60, 64, 67]], 75.0, seconds=24.0)
            result = analyze_module.analyze_file(target)
        self.assertLessEqual(result["bpm"], analyze_module.MAX_BPM)
        self.assertGreaterEqual(result["bpm"], analyze_module.MIN_BPM)
        self.assertAlmostEqual(result["bpm"], 150.0, delta=2.0)

    def test_key_c_major(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "c-dur.wav"
            synthesize(target, [[60, 64, 67]], 124.0, seconds=16.0)
            result = analyze_module.analyze_file(target)
        self.assertEqual(result["key"], "C major")
        self.assertEqual(result["key_camelot"], "8B")

    def test_key_a_minor(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "a-moll.wav"
            synthesize(target, [[57, 60, 64]], 124.0, seconds=16.0)
            result = analyze_module.analyze_file(target)
        self.assertEqual(result["key"], "A minor")
        self.assertEqual(result["key_camelot"], "8A")

    def test_report_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.wav"
            synthesize(target, [[60, 64, 67]], 120.0, seconds=10.0)
            result = analyze_module.analyze_file(target)
        for field in ("bpm", "bpm_confidence", "key", "key_camelot", "key_confidence", "chroma", "method"):
            self.assertIn(field, result)
        self.assertEqual(len(result["chroma"]), 12)
        self.assertIn("krumhansl", result["method"])

    def test_silence_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "still.wav"
            import soundfile
            soundfile.write(str(target), [0.0] * 2000, 22050)
            with self.assertRaises(ValueError):
                analyze_module.analyze_file(target)

    def test_enrich_pool_and_csv_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "audio"
            audio.mkdir()
            synthesize(audio / "Guy J - Fixation.wav", [[57, 60, 64]], 124.0, seconds=16.0)
            pool = {
                "tracks": [
                    {
                        "id": pool_module.track_id("Guy J", "Fixation"),
                        "artist": "Guy J",
                        "title": "Fixation",
                        "mix": "",
                        "filename": "Guy J - Fixation.wav",
                        "bpm": None,
                        "key": None,
                        "flags": ["MISSING_BPM", "MISSING_KEY"],
                    }
                ]
            }
            report = analyze_module.enrich_pool(pool, audio)
            self.assertEqual(report["matched"], 1)
            self.assertEqual(report["measured"], 1)
            csv_path = analyze_module.write_enriched_csv(pool, report, Path(directory) / "enriched.csv")
            rebuilt = pool_module.build_pool(csv_path)
        track = rebuilt["tracks"][0]
        self.assertEqual(track["key"], "8A")
        self.assertAlmostEqual(track["bpm"], 124.0, delta=1.5)
        self.assertNotIn("MISSING_KEY", track["flags"])

    def test_find_audio_matches_index_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "audio"
            audio.mkdir()
            (audio / "Test - Track.aiff").write_bytes(b"")
            pool = {
                "tracks": [
                    {"id": "x", "artist": "Test", "title": "Track", "mix": "", "filename": "Test - Track.aiff"}
                ]
            }
            pairs = analyze_module.find_audio(pool, audio)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0][0]["id"], "x")

class TestDeltaMeasurement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import soundfile  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("numpy/soundfile nicht installiert")

    def build(self, directory: Path, names, seconds=16.0):
        audio = Path(directory) / "audio"
        audio.mkdir(parents=True, exist_ok=True)
        tracks = []
        for index, name in enumerate(names):
            filename = f"{name}.wav"
            synthesize(audio / filename, [[57, 60, 64]], 124.0, seconds=seconds)
            tracks.append(
                {
                    "id": pool_module.track_id(name, "Track"),
                    "artist": name,
                    "title": "Track",
                    "mix": "",
                    "filename": filename,
                    "bpm": None,
                    "key": None,
                    "flags": ["MISSING_BPM", "MISSING_KEY"],
                }
            )
        return {"tracks": tracks}, audio

    def test_cache_roundtrip_and_truncated_line(self):
        with tempfile.TemporaryDirectory() as directory:
            cache_path = Path(directory) / "cache.jsonl"
            cache = delta_module.MeasurementCache(cache_path)
            cache.add({"track_id": "a", "fingerprint": "f1", "bpm": 124.0})
            cache.add({"track_id": "b", "fingerprint": "f2", "bpm": 120.0})
            with cache_path.open("a", encoding="utf-8") as handle:
                handle.write('{"track_id": "c", "fingerpri\n')
            reloaded = delta_module.MeasurementCache(cache_path).load()
            self.assertEqual(len(reloaded), 2)
            self.assertEqual(reloaded.get("a", "f1")["bpm"], 124.0)
            self.assertIsNone(reloaded.get("a", "other"))

    def test_second_run_uses_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            pool, audio = self.build(Path(directory), ["Alpha", "Beta"])
            cache = Path(directory) / "cache.jsonl"
            first = delta_module.run_delta(pool, audio, cache)
            second = delta_module.run_delta(pool, audio, cache)
        self.assertEqual(first["measured_now"], 2)
        self.assertEqual(first["skipped_cached"], 0)
        self.assertEqual(second["measured_now"], 0)
        self.assertEqual(second["skipped_cached"], 2)
        self.assertEqual(second["cache_entries"], 2)

    def test_limit_resumes_where_it_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            pool, audio = self.build(Path(directory), ["Alpha", "Beta", "Gamma"])
            cache = Path(directory) / "cache.jsonl"
            first = delta_module.run_delta(pool, audio, cache, limit=1)
            second = delta_module.run_delta(pool, audio, cache, limit=1)
            third = delta_module.run_delta(pool, audio, cache)
        self.assertEqual(first["measured_now"], 1)
        self.assertEqual(second["measured_now"], 1)
        self.assertEqual(second["skipped_cached"], 1)
        self.assertEqual(third["measured_now"], 1)
        self.assertEqual(third["cache_entries"], 3)

    def test_force_and_changed_file_remeasure(self):
        with tempfile.TemporaryDirectory() as directory:
            pool, audio = self.build(Path(directory), ["Alpha"])
            cache = Path(directory) / "cache.jsonl"
            delta_module.run_delta(pool, audio, cache)
            forced = delta_module.run_delta(pool, audio, cache, force=True)
            synthesize(audio / "Alpha.wav", [[60, 64, 67]], 128.0, seconds=20.0)
            changed = delta_module.run_delta(pool, audio, cache)
        self.assertEqual(forced["measured_now"], 1)
        self.assertEqual(changed["measured_now"], 1)

    def test_missing_audio_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            pool, audio = self.build(Path(directory), ["Alpha"])
            pool["tracks"].append(
                {"id": "ghost", "artist": "Ghost", "title": "None", "mix": "", "filename": "Ghost - None.wav",
                 "bpm": None, "key": None, "flags": ["MISSING_BPM"]}
            )
            cache = Path(directory) / "cache.jsonl"
            report = delta_module.run_delta(pool, audio, cache)
        self.assertEqual(report["with_audio_missing"], 1)
        self.assertEqual(report["missing_audio"][0]["track_id"], "ghost")

    def test_enriched_csv_from_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            pool, audio = self.build(Path(directory), ["Alpha"])
            cache = Path(directory) / "cache.jsonl"
            report = delta_module.run_delta(pool, audio, cache)
            csv_path = analyze_module.write_enriched_csv(pool, report, Path(directory) / "enriched.csv")
            rebuilt = pool_module.build_pool(csv_path)
        self.assertEqual(rebuilt["tracks"][0]["key"], "8A")
        self.assertAlmostEqual(rebuilt["tracks"][0]["bpm"], 124.0, delta=1.5)

    def test_cli_delta_end_to_end(self):
        with tempfile.TemporaryDirectory() as directory:
            pool, audio = self.build(Path(directory), ["Alpha"])
            pool_path = Path(directory) / "pool.json"
            pool_path.write_text(json.dumps(pool), encoding="utf-8")
            out = Path(directory) / "delta.json"
            csv_path = Path(directory) / "enriched.csv"
            self.assertEqual(
                cli.main(
                    [
                        "delta",
                        "--pool", str(pool_path),
                        "--audio-dir", str(audio),
                        "--cache", str(Path(directory) / "cache.jsonl"),
                        "--out", str(out),
                        "--csv", str(csv_path),
                    ]
                ),
                0,
            )
            report = json.loads(out.read_text())
            self.assertEqual(report["measured_now"], 1)
            self.assertTrue(csv_path.exists())

    def test_summary_line(self):
        with tempfile.TemporaryDirectory() as directory:
            pool, audio = self.build(Path(directory), ["Alpha"])
            report = delta_module.run_delta(pool, audio, Path(directory) / "cache.jsonl")
        line = delta_module.summary_line(report)
        self.assertIn("1 neu gemessen", line)
        self.assertIn("Cache 1 Einträge", line)


class TestMeasureList(unittest.TestCase):
    def pool(self):
        return {
            "schema": pool_module.SCHEMA,
            "source": {"kind": "index", "file": "Musik.csv", "sha256": "a" * 64},
            "summary": {"duplicates": 2, "rows": 5},
            "tracks": [
                {
                    "artist": "Guy J",
                    "title": "Fixation",
                    "mix": "",
                    "folder": "Musik",
                    "filename": "!!Guy J - Fixation.wav",
                    "flags": ["MISSING_BPM", "MISSING_KEY"],
                },
                {
                    "artist": "Unbekannt",
                    "title": "unknown take 1",
                    "mix": "",
                    "folder": "Musik/Unbekannt",
                    "filename": "unknown take 1.wav",
                    "flags": ["MISSING_BPM", "MISSING_KEY"],
                },
                {
                    "artist": "Oliver Schories",
                    "title": "Bengalo",
                    "mix": "Original Mix",
                    "folder": "Musik",
                    "filename": "!!Oliver Schories - Bengalo (Original Mix).aiff",
                    "flags": ["MISSING_BPM", "MISSING_KEY", "COMMERCIAL_EDM"],
                },
            ],
        }

    def test_counts_and_sorting(self):
        report = measure_module.build_measure_list(self.pool(), title="Test")
        self.assertEqual(report["total"], 3)
        self.assertEqual(report["actionable"], 2)
        self.assertEqual(report["unparsed"], 1)
        self.assertEqual([t["artist"] for t in report["tracks"]], ["Guy J", "Oliver Schories", "Unbekannt"])
        self.assertEqual([t["position"] for t in report["tracks"]], [1, 2, 3])
        self.assertEqual(report["reasons"]["EDM-Verdacht"], 1)
        self.assertEqual(report["folders"]["Musik"], 2)

    def test_markdown(self):
        markdown = measure_module.render_markdown(measure_module.build_measure_list(self.pool(), title="Test"))
        self.assertIn("# Messliste — Test", markdown)
        self.assertIn("Tracks gesamt: **3**", markdown)
        self.assertIn("Mehrfach gelistete Dateien zusammengefasst: 2 (aus 5 Index-Zeilen)", markdown)
        self.assertIn("| 1 | Guy J | Fixation | – | Musik | Key, BPM |", markdown)
        self.assertIn("EDM-Verdacht", markdown)
        self.assertIn("## Ablauf", markdown)

    def test_limit(self):
        report = measure_module.build_measure_list(self.pool(), title="Test")
        markdown = measure_module.render_markdown(report, limit=2)
        self.assertIn("## Tracks (2 von 3)", markdown)
        self.assertIn("1 weitere Tracks nicht gelistet", markdown)

    def test_cli_measure(self):
        with tempfile.TemporaryDirectory() as directory:
            pool_path = Path(directory) / "pool.json"
            pool_path.write_text(json.dumps(self.pool()), encoding="utf-8")
            target = Path(directory) / "messliste.md"
            self.assertEqual(cli.main(["measure", "--pool", str(pool_path), "--out", str(target)]), 0)
            text = target.read_text(encoding="utf-8")
            self.assertIn("Fixation", text)

    def test_reasons_helper(self):
        self.assertEqual(
            measure_module.track_reasons(
                {"artist": "Guy J", "key": None, "bpm": None, "flags": ["MISSING_BPM", "MISSING_KEY"]}
            ),
            ["Key", "BPM"],
        )
        self.assertEqual(
            measure_module.track_reasons({"artist": "Guy J", "key": "8A", "bpm": 124, "flags": []}), []
        )
        self.assertEqual(
            measure_module.track_reasons(
                {"artist": "Unbekannt", "key": "8A", "bpm": 124, "flags": []}
            ),
            ["Artist unklar"],
        )


class TestPlan(unittest.TestCase):
    def test_plan_structure_and_ratio(self):
        built = plan_module.build_plan(
            synthetic_pool(), duration_min=360, djs=("Jesse Jay", "Guest"), block_min=90
        )
        self.assertEqual(built["schema"], plan_module.SCHEMA)
        self.assertEqual(len(built["phases"]), 3)
        self.assertTrue(built["event"]["b2b"])
        self.assertEqual(built["phases"][0]["start"], "00:00")
        self.assertEqual(built["phases"][-1]["end"], "06:00")
        slots = [slot for phase in built["phases"] for slot in phase["slots"]]
        self.assertEqual(len(slots), built["ratio"]["slots_gesamt"])
        self.assertGreater(len(slots), 10)
        proven = [slot for slot in slots if slot["track"]["source"] == "proven"]
        self.assertLessEqual(len(proven) / len(slots), 0.34)
        self.assertEqual(len({slot["dj"] for slot in slots}), 2)
        djs = [slot["dj"] for slot in slots]
        switches = sum(1 for a, b in zip(djs, djs[1:]) if a != b)
        self.assertGreaterEqual(switches, 2)

    def test_plan_respects_bpm_windows(self):
        built = plan_module.build_plan(synthetic_pool(), duration_min=360)
        exceptions = 0
        for phase in built["phases"]:
            low, high = phase["bpm"]
            for slot in phase["slots"]:
                bpm = slot["track"]["bpm"]
                if low <= bpm <= high:
                    self.assertFalse(slot["window_exception"])
                else:
                    self.assertTrue(slot["window_exception"])
                    self.assertIn("Ausnahme", " ".join(slot["notes"]))
                    exceptions += 1
        if exceptions:
            phase_warnings = [warning for phase in built["phases"] for warning in phase["warnings"]]
            self.assertTrue(any("Ausnahme" in warning for warning in phase_warnings))

    def test_edm_and_incomplete_excluded(self):
        pool = synthetic_pool()
        pool["tracks"].append(
            {
                "id": "abc123",
                "artist": "Mainstage",
                "title": "Bomb",
                "mix": "",
                "label": "X",
                "genre": "Big Room",
                "bpm": 128.0,
                "key_raw": "8A",
                "key": "8A",
                "duration_s": 300.0,
                "isrc": "",
                "released": "",
                "flags": ["COMMERCIAL_EDM"],
                "source": "new",
            }
        )
        pool["tracks"].append(
            {
                "id": "def456",
                "artist": "Luecke",
                "title": "Ohne BPM",
                "mix": "",
                "label": "X",
                "genre": "Minimal",
                "bpm": None,
                "key_raw": "8A",
                "key": "8A",
                "duration_s": 300.0,
                "isrc": "",
                "released": "",
                "flags": ["MISSING_BPM"],
                "source": "new",
            }
        )
        built = plan_module.build_plan(pool, duration_min=360)
        planned_ids = {
            slot["track"]["id"] for phase in built["phases"] for slot in phase["slots"]
        }
        self.assertNotIn("abc123", planned_ids)
        self.assertNotIn("def456", planned_ids)
        excluded_ids = {item["id"] for item in built["excluded_from_plan"]}
        self.assertIn("abc123", excluded_ids)
        self.assertIn("def456", excluded_ids)

    def test_no_track_reused_across_phases(self):
        pool = {"tracks": []}
        for index in range(24):
            pool["tracks"].append(
                {
                    "id": f"t{index}",
                    "artist": "Pool",
                    "title": f"Track {index}",
                    "mix": "",
                    "label": "",
                    "genre": "Deep Tech",
                    "bpm": 116.0 + (index % 4),
                    "key_raw": "8A",
                    "key": "8A",
                    "duration_s": 360.0,
                    "flags": [],
                    "source": "new",
                }
            )
        built = plan_module.build_plan(pool, duration_min=360)
        ids = [slot["track"]["id"] for phase in built["phases"] for slot in phase["slots"]]
        self.assertEqual(len(ids), len(set(ids)))
        reserve_ids = [item["id"] for phase in built["phases"] for item in phase["reserve"]]
        self.assertFalse(set(ids) & set(reserve_ids))

    def test_markdown_output(self):
        built = plan_module.build_plan(synthetic_pool(), duration_min=360)
        markdown = plan_module.render_markdown(built)
        self.assertIn("# Set-Plan", markdown)
        self.assertIn("## Phase: Organic House", markdown)
        self.assertIn("Pool-Reserve", markdown)
        self.assertIn("## Offene To-dos", markdown)

    def test_small_pool_warns(self):
        built = plan_module.build_plan({"tracks": []}, duration_min=360)
        self.assertTrue(built["warnings"])
        self.assertEqual(built["ratio"]["slots_gesamt"], 0)


class TestWaveform(unittest.TestCase):
    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_band_separation(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "Test Artist - Test Track.wav"
            write_wav(target, [(80.0, 1.0), (1000.0, 1.0), (5000.0, 1.0)])
            payload = waveform_module.analyze(target, fps=10, db_floor=-80.0)
        self.assertEqual(payload["schema"], waveform_module.SCHEMA)
        self.assertEqual(payload["analysis"]["fps"], 10)
        frames = payload["frames"]
        self.assertGreater(frames, 20)
        bands = payload["bands"]
        for name in ("low", "mid", "high"):
            self.assertEqual(len(bands[name]), frames)
        low_peak = max(range(frames), key=lambda index: bands["low"][index])
        mid_peak = max(range(frames), key=lambda index: bands["mid"][index])
        high_peak = max(range(frames), key=lambda index: bands["high"][index])
        self.assertLess(low_peak, 10)
        self.assertTrue(10 <= mid_peak < 20)
        self.assertGreaterEqual(high_peak, 20)

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_export_directory_with_pool(self):
        with tempfile.TemporaryDirectory() as directory:
            wav_dir = Path(directory) / "audio"
            out_dir = Path(directory) / "bands"
            wav_dir.mkdir()
            write_wav(wav_dir / "Kuenstler 0 - Track 0.wav", [(200.0, 0.5)])
            pool = synthetic_pool()
            index = waveform_module.export_directory(wav_dir, out_dir, pool=pool)
            self.assertEqual(index["count"], 1)
            self.assertEqual(index["failures"], [])
            entry = index["entries"][0]
            self.assertTrue((out_dir / entry["bands_file"]).exists())
            self.assertIsNotNone(entry["track_id"])
            payload = json.loads((out_dir / entry["bands_file"]).read_text())
            self.assertEqual(len(payload["analysis"]["band_edges"]), 3)
            self.assertEqual(payload["analysis"]["fps"], waveform_module.DEFAULT_FPS)

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_missing_numpy_message(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "x.wav"
            write_wav(target, [(200.0, 0.2)])
            with self.assertRaises(ValueError):
                waveform_module.analyze(target, fps=0)


def write_noise_wav(path: Path, seconds: float = 3.0, rate: int = 44100, seed: int = 7) -> None:
    """Breitbandrauschen als PCM-WAV - damit muessen alle FFT-Baender Energie zeigen."""
    import wave

    import numpy as np

    generator = np.random.default_rng(seed)
    samples = (generator.standard_normal(int(rate * seconds)) * 3000).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(samples.tobytes())


class TestFineBands(unittest.TestCase):
    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_log_bands_250(self):
        bands = waveform_module.log_bands(250)
        self.assertEqual(len(bands), 250)
        self.assertEqual(bands[0][0], "b000")
        self.assertEqual(bands[-1][0], "b249")
        self.assertAlmostEqual(bands[0][1], 30.0, places=2)
        self.assertAlmostEqual(bands[-1][2], 18000.0, delta=1.0)
        for index in range(1, 250):
            self.assertAlmostEqual(bands[index][1], bands[index - 1][2], places=2)
            self.assertGreater(bands[index][2], bands[index][1])

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_log_bands_validation(self):
        with self.assertRaises(ValueError):
            waveform_module.log_bands(0)
        with self.assertRaises(ValueError):
            waveform_module.log_bands(10, fmin=200.0, fmax=100.0)

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_default_fps_switches_for_fine_bands(self):
        self.assertEqual(waveform_module.default_fps(3), waveform_module.DEFAULT_FPS)
        self.assertEqual(waveform_module.default_fps(250), waveform_module.FINE_BANDS_FPS)

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_analyze_250_bands_without_empty_series(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "breitband.wav"
            write_noise_wav(target)
            payload = waveform_module.analyze(
                target,
                fps=10,
                bands=waveform_module.log_bands(250),
                include_db=False,
                db_floor=-80.0,
            )
        self.assertEqual(len(payload["analysis"]["band_edges"]), 250)
        self.assertEqual(len(payload["bands"]), 250)
        self.assertNotIn("db", payload)
        frames = payload["frames"]
        for name, series in payload["bands"].items():
            self.assertEqual(len(series), frames, f"Band {name} unvollständig")
            self.assertGreater(max(series), 0.0, f"Band {name} dauerhaft leer")

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_low_band_reacts_to_bass_only(self):
        with tempfile.TemporaryDirectory() as directory:
            bass = Path(directory) / "bass.wav"
            treble = Path(directory) / "treble.wav"
            write_wav(bass, [(45.0, 1.0)])
            write_wav(treble, [(6000.0, 1.0)])
            bands = waveform_module.log_bands(250)
            low = waveform_module.analyze(bass, fps=10, bands=bands, include_db=False, db_floor=-80.0)
            high = waveform_module.analyze(treble, fps=10, bands=bands, include_db=False, db_floor=-80.0)
        low_series = [max(low["bands"][name]) for name, _, _ in bands]
        high_series = [max(high["bands"][name]) for name, _, _ in bands]
        self.assertEqual(max(range(250), key=lambda i: low_series[i]) < 40, True)
        self.assertGreater(max(range(250), key=lambda i: high_series[i]), 200)

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_player_and_channels_with_250_bands(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "fein.wav"
            write_wav(target, [(60.0, 0.8), (1500.0, 0.6)])
            payload = waveform_module.analyze(
                target, fps=10, bands=waveform_module.log_bands(250), include_db=False
            )
            path = Path(directory) / "fein.bands.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            loaded = player_core.load_bands(path)
            frame = player_core.sample_frame(loaded, 3)
            names = player_core.band_names(loaded)
        self.assertEqual(len(names), 250)
        self.assertEqual(len(player_core.channels(loaded)), 251)
        self.assertEqual(len(frame), 251)
        self.assertIn("rms", frame)
        self.assertTrue(all(0.0 <= frame[name] <= 1.0 for name in names))
        self.assertIn(player_core.ducking(loaded, 0.2), (0.0, 1.0))

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_three_band_payload_keeps_classic_channels(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "klassisch.wav"
            write_wav(target, [(200.0, 0.7)])
            payload = waveform_module.analyze(target, fps=10)
        self.assertEqual(player_core.band_names(payload), ("low", "mid", "high"))
        self.assertEqual(player_core.channels(payload), ("low", "mid", "high", "rms"))

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_cli_waveform_with_250_bands(self):
        with tempfile.TemporaryDirectory() as directory:
            wav_dir = Path(directory) / "audio"
            out_dir = Path(directory) / "bands"
            wav_dir.mkdir()
            write_wav(wav_dir / "Fine Track.wav", [(50.0, 0.9), (3000.0, 0.5)])
            code = cli.main(
                [
                    "waveform",
                    "--wav-dir", str(wav_dir),
                    "--out-dir", str(out_dir),
                    "--bands", "250",
                    "--no-db",
                    "--fps", "10",
                ]
            )
            self.assertEqual(code, 0)
            index = json.loads((out_dir / "index.json").read_text())
            self.assertEqual(len(index["band_edges"]), 250)
            payload = json.loads((out_dir / index["entries"][0]["bands_file"]).read_text())
        self.assertEqual(len(payload["bands"]), 250)
        self.assertNotIn("db", payload)


class TestAudioFormats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import soundfile  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("numpy/soundfile nicht installiert")

    def signal(self, seconds=4.0, rate=44100):
        import numpy as np

        t = np.arange(int(rate * seconds)) / rate
        tone = 0.5 * np.sin(2 * np.pi * 62.0 * t) + 0.3 * np.sin(2 * np.pi * 1200.0 * t)
        return (tone * 0.8).astype("float32"), rate

    def test_aiff_matches_wav(self):
        import soundfile
        with tempfile.TemporaryDirectory() as directory:
            data, rate = self.signal()
            wav_path = Path(directory) / "ton.wav"
            aiff_path = Path(directory) / "ton.aiff"
            soundfile.write(str(wav_path), data, rate, format="WAV", subtype="PCM_16")
            soundfile.write(str(aiff_path), data, rate, format="AIFF", subtype="PCM_16")
            from_wav = waveform_module.analyze(wav_path, fps=10, include_db=False)
            from_aiff = waveform_module.analyze(aiff_path, fps=10, include_db=False)
        self.assertEqual(from_aiff["source"]["sample_rate"], from_wav["source"]["sample_rate"])
        self.assertLessEqual(abs(from_aiff["frames"] - from_wav["frames"]), 2)
        for name in ("low", "mid", "high"):
            self.assertAlmostEqual(
                max(from_aiff["bands"][name]), max(from_wav["bands"][name]), delta=0.05
            )

    def test_mp3_is_decoded(self):
        import soundfile
        with tempfile.TemporaryDirectory() as directory:
            data, rate = self.signal(seconds=6.0)
            mp3_path = Path(directory) / "ton.mp3"
            soundfile.write(str(mp3_path), data, rate, format="MP3")
            payload = waveform_module.analyze(
                mp3_path, fps=10, bands=waveform_module.log_bands(250), include_db=False
            )
        self.assertEqual(payload["source"]["sample_rate"], rate)
        self.assertGreater(payload["frames"], 10)
        means = [
            sum(payload["bands"][name]) / len(payload["bands"][name])
            for name, _, _ in waveform_module.log_bands(250)
        ]
        peak = means.index(max(means))
        self.assertLess(peak, 40, "Bass-Anteil muss in den unteren Bändern liegen")

    def test_float_wav_falls_back_to_soundfile(self):
        import soundfile
        with tempfile.TemporaryDirectory() as directory:
            data, rate = self.signal()
            path = Path(directory) / "float.wav"
            soundfile.write(str(path), data, rate, subtype="FLOAT")
            samples, read_rate, channels = waveform_module.read_audio(path)
        self.assertEqual(read_rate, rate)
        self.assertEqual(channels, 1)
        self.assertGreater(samples.size, 1000)

    def test_unreadable_mp3_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "kaputt.mp3"
            path.write_bytes(b"kein audio")
            with self.assertRaises(ValueError) as context:
                waveform_module.analyze(path, fps=10)
        self.assertIn("nicht lesbar", str(context.exception))

    def test_collect_audio_multiple_patterns(self):
        import soundfile
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "audio"
            folder.mkdir()
            data, rate = self.signal(seconds=2.0)
            write_wav(folder / "a.wav", [(62.0, 0.5)])
            soundfile.write(str(folder / "b.aiff"), data, rate, format="AIFF")
            soundfile.write(str(folder / "c.mp3"), data, rate, format="MP3")
            (folder / "notiz.txt").write_text("kein audio")
            default = waveform_module.collect_audio(folder)
            only_mp3 = waveform_module.collect_audio(folder, "*.mp3")
        self.assertEqual(len(default), 3)
        self.assertEqual([path.name for path in only_mp3], ["c.mp3"])

    def test_export_directory_default_includes_all_formats(self):
        import soundfile
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "audio"
            out = Path(directory) / "bands"
            folder.mkdir()
            data, rate = self.signal(seconds=2.0)
            write_wav(folder / "a.wav", [(62.0, 0.5)])
            soundfile.write(str(folder / "b.aiff"), data, rate, format="AIFF")
            index = waveform_module.export_directory(folder, out, fps=10)
        self.assertEqual(index["count"], 2)
        self.assertEqual(index["failures"], [])
        self.assertIn("aiff", index["pattern"])


class TestQuantize(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import numpy  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("numpy nicht installiert")

    def build(self, directory, quantize=None):
        target = Path(directory) / "ton.wav"
        write_wav(target, [(62.0, 0.8), (1200.0, 0.4)])
        return waveform_module.analyze(
            target, fps=10, include_db=False, quantize=quantize
        )

    def test_quantized_series_are_integers(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = self.build(directory, quantize=1000)
        self.assertEqual(payload["analysis"]["quantize"], 1000)
        for series in payload["bands"].values():
            self.assertTrue(all(isinstance(value, int) for value in series[:50]))
            self.assertLessEqual(max(series), 1000)
            self.assertGreaterEqual(min(series), 0)

    def test_player_restores_scale(self):
        with tempfile.TemporaryDirectory() as directory:
            raw = self.build(directory)
            quantized = self.build(directory, quantize=1000)
            raw_path = Path(directory) / "raw.bands.json"
            quantized_path = Path(directory) / "q.bands.json"
            raw_path.write_text(json.dumps(raw), encoding="utf-8")
            quantized_path.write_text(json.dumps(quantized), encoding="utf-8")
            raw_loaded = player_core.load_bands(raw_path)
            quantized_loaded = player_core.load_bands(quantized_path)
            a = player_core.sample_frame(raw_loaded, 5)
            b = player_core.sample_frame(quantized_loaded, 5)
        self.assertEqual(player_core.scale(quantized_loaded), 1000.0)
        self.assertEqual(player_core.scale(raw_loaded), 1.0)
        for name in ("low", "mid", "high", "rms"):
            self.assertAlmostEqual(a[name], b[name], delta=0.001)

    def test_cli_quantize_passthrough(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "audio"
            out = Path(directory) / "bands"
            folder.mkdir()
            write_wav(folder / "Quant.wav", [(80.0, 0.7)])
            code = cli.main(
                [
                    "waveform",
                    "--audio-dir", str(folder),
                    "--out-dir", str(out),
                    "--quantize", "500",
                    "--fps", "10",
                ]
            )
            self.assertEqual(code, 0)
            index = json.loads((out / "index.json").read_text())
            payload = json.loads((out / index["entries"][0]["bands_file"]).read_text())
        self.assertEqual(payload["analysis"]["quantize"], 500)
        self.assertTrue(all(value <= 500 for value in payload["bands"]["low"]))


class TestTouchDesignerWrapper(unittest.TestCase):
    """Prueft den TD-Wrapper offline: Kanalaufbau und Werte gegen einen CHOP-Stub."""

    class FakeChop:
        def __init__(self):
            self.channels = {}
            self.par = types.SimpleNamespace(label="")

        def channel(self, name):
            return self.channels.get(name)

        def appendChan(self, name):
            self.channels[name] = 0.0

        def __setitem__(self, name, value):
            self.channels[name] = value

    def load_wrapper(self):
        self.chop = self.FakeChop()
        dat = Path(__file__).resolve().parents[2] / "tools/setprep/touchdesigner/band_player_dat.py"
        namespace = {
            "__name__": "band_player_dat",
            "op": lambda name: self.chop,
            "absTime": types.SimpleNamespace(seconds=0.0),
        }
        exec(compile(dat.read_text(encoding="utf-8"), str(dat), "exec"), namespace)
        return namespace

    def payload_file(self, directory, bands, quantize=None):
        target = Path(directory) / "ton.wav"
        write_wav(target, [(62.0, 0.8), (1200.0, 0.4)])
        payload = waveform_module.analyze(
            target, fps=10, bands=bands, include_db=False, quantize=quantize
        )
        path = Path(directory) / "ton.bands.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path, payload

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_250_band_channels_are_created(self):
        with tempfile.TemporaryDirectory() as directory:
            path, payload = self.payload_file(
                directory, waveform_module.log_bands(250), quantize=1000
            )
            module = self.load_wrapper()
            player = module["BandPlayer"](None)
            player.load(path)
        channels = set(self.chop.channels)
        self.assertEqual(len(channels), 252)
        self.assertIn("ch_b000", channels)
        self.assertIn("ch_b249", channels)
        self.assertIn("ch_rms", channels)
        self.assertIn("ch_playhead", channels)

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_frame_write_matches_player_core(self):
        with tempfile.TemporaryDirectory() as directory:
            path, payload = self.payload_file(
                directory, waveform_module.log_bands(250), quantize=1000
            )
            module = self.load_wrapper()
            player = module["BandPlayer"](None)
            player.load(path)
            player.play(0.0)
            module["absTime"].seconds = 3.0
            player.onFrameStart(0)
            expected = player_core.levels(payload, 3.0)
        for name in player_core.band_names(payload):
            self.assertAlmostEqual(self.chop.channels["ch_" + name], expected[name], places=4)
        self.assertAlmostEqual(self.chop.channels["ch_playhead"], 3.0, places=3)
        self.assertAlmostEqual(self.chop.channels["ch_rms"], expected["rms"], places=4)

    @unittest.skipIf(numpy is None, "numpy nicht installiert")
    def test_three_band_channels_stay_classic(self):
        with tempfile.TemporaryDirectory() as directory:
            path, payload = self.payload_file(directory, waveform_module.DEFAULT_BANDS)
            module = self.load_wrapper()
            player = module["BandPlayer"](None)
            player.load(path)
        self.assertEqual(
            set(self.chop.channels),
            {"ch_low", "ch_mid", "ch_high", "ch_rms", "ch_playhead"},
        )


class TestCalibrate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import soundfile  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("numpy/soundfile nicht installiert")

    def test_load_references_with_aliases(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "refs.csv"
            path.write_text(
                "Datei;Tonart;Tempo\nAlpha.wav;8B;124\nBeta.wav;A minor;120,5\n",
                encoding="utf-8",
            )
            rows = calibrate_module.load_references(path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["key_camelot"], "8B")
        self.assertEqual(rows[0]["bpm_value"], 124.0)
        self.assertEqual(rows[1]["key_camelot"], "8A")
        self.assertAlmostEqual(rows[1]["bpm_value"], 120.5)

    def test_score_key(self):
        self.assertTrue(calibrate_module.score_key("8A", "8A")["exact"])
        compatible = calibrate_module.score_key("9A", "8A")
        self.assertFalse(compatible["exact"])
        self.assertTrue(compatible["compatible"])
        confused = calibrate_module.score_key("8B", "8A")
        self.assertTrue(confused["mode_confused"])
        self.assertFalse(confused["exact"])
        self.assertIsNone(calibrate_module.score_key(None, "8A")["distance"])

    def test_score_bpm(self):
        self.assertEqual(calibrate_module.score_bpm(124.2, 124.0)["kind"], "genau")
        self.assertEqual(calibrate_module.score_bpm(126.0, 124.0)["kind"], "nah")
        self.assertEqual(calibrate_module.score_bpm(62.0, 124.0)["kind"], "oktav")
        self.assertEqual(calibrate_module.score_bpm(140.0, 124.0)["kind"], "daneben")
        self.assertEqual(calibrate_module.score_bpm(None, 124.0)["kind"], "unbekannt")

    def test_run_calibration_end_to_end(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "audio"
            audio.mkdir()
            synthesize(audio / "Alpha - C Dur.wav", [[60, 64, 67]], 124.0, seconds=16.0)
            synthesize(audio / "Beta - A Moll.wav", [[57, 60, 64]], 120.0, seconds=16.0)
            reference = Path(directory) / "refs.csv"
            reference.write_text(
                "file,key,bpm\n"
                "Alpha - C Dur.wav,C major,124\n"
                "Beta - A Moll.wav,A minor,120\n"
                "Gamma - Fehlt.wav,F major,128\n",
                encoding="utf-8",
            )
            rows = calibrate_module.load_references(reference)
            report = calibrate_module.run_calibration(rows, audio_dir=audio)
            markdown = calibrate_module.render_markdown(report)
            json_path = calibrate_module.write(
                report, Path(directory) / "report.json", Path(directory) / "report.md"
            )
            self.assertTrue(json_path.exists())
            self.assertTrue((Path(directory) / "report.md").exists())
        self.assertEqual(report["references"], 3)
        self.assertEqual(report["matched"], 2)
        self.assertEqual(len(report["unmatched"]), 1)
        self.assertIn(report["recommended_variant"], analyze_module.KEY_VARIANTS)
        for variant in analyze_module.KEY_VARIANTS:
            self.assertEqual(report["summary"][variant]["tracks"], 2)
        self.assertIn("| Variante |", markdown)
        self.assertIn("Gamma - Fehlt.wav", markdown)

    def test_cli_calibrate(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "audio"
            audio.mkdir()
            synthesize(audio / "Alpha - C Dur.wav", [[60, 64, 67]], 124.0, seconds=12.0)
            reference = Path(directory) / "refs.csv"
            reference.write_text("file,key,bpm\nAlpha - C Dur.wav,C major,124\n", encoding="utf-8")
            out = Path(directory) / "cal.json"
            code = cli.main(
                ["calibrate", "--reference", str(reference), "--audio-dir", str(audio),
                 "--out", str(out), "--variants", "krumhansl,temperley"]
            )
            self.assertEqual(code, 0)
            report = json.loads(out.read_text())
        self.assertEqual(report["matched"], 1)
        self.assertEqual(len(report["summary"]), 2)


class TestBenchAndWeekly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import soundfile  # noqa: F401
            import numpy  # noqa: F401
        except ImportError:
            raise unittest.SkipTest("numpy/soundfile nicht installiert")

    def bands_file(self, directory, name="ton.wav", bands=None):
        target = Path(directory) / name
        synthesize(target, [[57, 60, 64]], 124.0, seconds=12.0)
        payload = waveform_module.analyze(
            target, fps=10, bands=bands or waveform_module.DEFAULT_BANDS, include_db=False
        )
        path = Path(directory) / (Path(name).stem + ".bands.json")
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_bench_reports_costs(self):
        with tempfile.TemporaryDirectory() as directory:
            coarse = self.bands_file(directory)
            fine = self.bands_file(directory, "fein.wav", waveform_module.log_bands(250))
            results = bench_module.bench({"coarse": coarse, "fine": fine})
            markdown = bench_module.render_markdown(results)
        self.assertEqual(results["tracks"]["coarse"]["bands"], 3)
        self.assertEqual(results["tracks"]["fine"]["bands"], 250)
        for data in results["tracks"].values():
            self.assertGreater(data["sampling"]["mean_us"], 0.0)
            self.assertLess(data["budget_60fps_percent"], 100.0)
        self.assertIn("Rig-Check", markdown)

    def test_weekly_end_to_end_and_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "audio"
            audio.mkdir()
            synthesize(audio / "Alpha - C Dur.wav", [[60, 64, 67]], 124.0, seconds=14.0)
            synthesize(audio / "Beta - A Moll.wav", [[57, 60, 64]], 120.0, seconds=14.0)
            index_csv = Path(directory) / "index.csv"
            index_csv.write_text(
                "drive_id,filename,folder_path\n"
                "id_alpha,Alpha - C Dur.wav,Musik\n"
                "id_beta,Beta - A Moll.wav,Musik\n",
                encoding="utf-8",
            )
            pool_path = Path(directory) / "pool.json"
            pool_module.write_json(pool_module.build_pool_from_index(index_csv), pool_path)
            out = Path(directory) / "out"
            first = weekly_module.run_week(
                pool_path, Path(directory) / "cache.jsonl", out, audio, duration_min=60
            )
            second = weekly_module.run_week(
                pool_path, Path(directory) / "cache.jsonl", out, audio, duration_min=60
            )
            for name in ("delta.json", "enriched.csv", "pool.json", "setplan.md", "week.json", "week.md"):
                self.assertTrue((out / name).exists(), name)
        self.assertEqual(first["delta"]["measured_now"], 2)
        self.assertEqual(second["delta"]["measured_now"], 0)
        self.assertEqual(second["delta"]["skipped_cached"], 2)
        self.assertEqual(first["pool"]["tracks"], 2)
        self.assertEqual(weekly_module.exit_code(first), 0)
        self.assertIn("Wochenlauf", weekly_module.render_summary(first))

    def test_weekly_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = Path(directory) / "audio"
            audio.mkdir()
            synthesize(audio / "Alpha - C Dur.wav", [[60, 64, 67]], 124.0, seconds=12.0)
            index_csv = Path(directory) / "index.csv"
            index_csv.write_text(
                "drive_id,filename,folder_path\nid_alpha,Alpha - C Dur.wav,Musik\n",
                encoding="utf-8",
            )
            pool_path = Path(directory) / "pool.json"
            pool_module.write_json(pool_module.build_pool_from_index(index_csv), pool_path)
            code = cli.main(
                ["weekly", "--pool", str(pool_path), "--cache", str(Path(directory) / "cache.jsonl"),
                 "--audio-dir", str(audio), "--out-dir", str(Path(directory) / "out"), "--duration", "60"]
            )
        self.assertEqual(code, 0)


class TestPlayerCore(unittest.TestCase):
    def payload(self):
        return {
            "schema": player_core.SCHEMA,
            "analysis": {"fps": 10, "band_edges": [
                {"name": "low", "low_hz": 20, "high_hz": 200},
                {"name": "mid", "low_hz": 200, "high_hz": 2000},
                {"name": "high", "low_hz": 2000, "high_hz": 16000},
            ]},
            "frames": 3,
            "duration_s": 0.3,
            "source": {"file": "demo.wav"},
            "bands": {"low": [0.1, 0.5, 0.9], "mid": [0.2, 0.4, 0.6], "high": [0.3, 0.3, 0.3]},
            "rms": [0.15, 0.35, 0.55],
        }

    def test_load_and_validate(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "demo.bands.json"
            target.write_text(json.dumps(self.payload()))
            payload = player_core.load_bands(target)
            self.assertEqual(payload["frames"], 3)
            broken = self.payload()
            broken["schema"] = "other"
            target.write_text(json.dumps(broken))
            with self.assertRaises(ValueError):
                player_core.load_bands(target)
            short = self.payload()
            short["bands"]["high"] = [0.3]
            target.write_text(json.dumps(short))
            with self.assertRaises(ValueError):
                player_core.load_bands(target)

    def test_interpolation_and_clamp(self):
        payload = self.payload()
        self.assertAlmostEqual(player_core.levels(payload, 0.0)["low"], 0.1)
        self.assertAlmostEqual(player_core.levels(payload, 0.1)["low"], 0.5)
        self.assertAlmostEqual(player_core.levels(payload, 0.15)["low"], 0.7, places=4)
        self.assertAlmostEqual(player_core.levels(payload, 10.0)["low"], 0.9)
        self.assertAlmostEqual(player_core.levels(payload, -5.0)["low"], 0.1)
        self.assertEqual(player_core.frame_index(payload, 0.25), 2)
        for name, value in player_core.levels(payload, 0.05).items():
            self.assertTrue(0.0 <= value <= 1.0, name)

    def test_ducking_and_describe(self):
        payload = self.payload()
        self.assertEqual(player_core.ducking(payload, 0.2, threshold=0.5), 0.0)
        self.assertEqual(player_core.ducking(payload, 0.0, threshold=0.5), 1.0)
        self.assertIn("demo.wav", player_core.describe(payload))


class TestTrackids(unittest.TestCase):
    XML = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8"/>
  <COLLECTION Entries="3">
    <TRACK TrackID="1" Name="Aqua Drift" Artist="Test Artist" AverageBpm="116.00" Tonality="Am" TotalTime="372"/>
    <TRACK TrackID="2" Name="Unbekannt" Artist="Fremd" AverageBpm="124.00" Tonality="8B" TotalTime="300"/>
    <TRACK TrackID="3" Name="Deep Currents" Artist="Test Artist" AverageBpm="123.00" Tonality="Gmin" TotalTime="344"/>
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="1">
      <NODE Name="HISTORY" Type="0" Count="1">
        <NODE Name="2026-12-17" Type="1" KeyType="0" Entries="3">
          <TRACK Key="1"/>
          <TRACK Key="2"/>
          <TRACK Key="3"/>
        </NODE>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
"""

    def test_rekordbox_history_parse(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "history.xml"
            target.write_text(self.XML, encoding="utf-8")
            plays = trackids_module.parse_rekordbox(target)
        self.assertEqual(len(plays), 3)
        self.assertEqual(plays[0]["title"], "Aqua Drift")
        self.assertEqual(plays[0]["key"], "8A")
        self.assertEqual(plays[0]["session"], "2026-12-17")
        self.assertEqual(plays[1]["artist"], "Fremd")

    def test_session_filter(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "history.xml"
            target.write_text(self.XML, encoding="utf-8")
            plays = trackids_module.parse_rekordbox(target, session="2026-12-18")
        self.assertEqual(plays, [])

    def test_report_matching(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "history.xml"
            target.write_text(self.XML, encoding="utf-8")
            plays = trackids_module.parse_rekordbox(target)
        pool = {"tracks": [
            {
                "id": pool_module.track_id("Test Artist", "Aqua Drift"),
                "artist": "Test Artist",
                "title": "Aqua Drift",
                "mix": "",
                "source": "proven",
            },
            {
                "id": pool_module.track_id("Test Artist", "Deep Currents"),
                "artist": "Test Artist",
                "title": "Deep Currents",
                "mix": "",
                "source": "new",
            },
        ]}
        report = trackids_module.build_report(plays, pool=pool)
        self.assertEqual(report["stats"]["plays"], 3)
        self.assertEqual(report["stats"]["matched"], 2)
        self.assertEqual(len(report["unknown"]), 1)
        self.assertEqual(report["unknown"][0]["title"], "Unbekannt")
        markdown = trackids_module.render_markdown(report)
        self.assertIn("## Unbekannte TrackIDs", markdown)

    def test_plan_deviation(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "history.xml"
            target.write_text(self.XML, encoding="utf-8")
            plays = trackids_module.parse_rekordbox(target)
        built = plan_module.build_plan(synthetic_pool(), duration_min=360)
        report = trackids_module.build_report(plays, pool=synthetic_pool(), plan=built)
        deviation = report["plan_deviation"]
        self.assertGreater(deviation["planned"], 0)
        self.assertEqual(deviation["played"], 3)
        self.assertEqual(len(deviation["played_not_planned"]), 3)

    def test_text_tracklist(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "tracklist.txt"
            target.write_text("1. Test Artist - Aqua Drift\nTest Artist - Deep Currents\n", encoding="utf-8")
            plays = trackids_module.parse_text_tracklist(target)
        self.assertEqual(len(plays), 2)
        self.assertEqual(plays[0]["artist"], "Test Artist")
        self.assertEqual(plays[1]["title"], "Deep Currents")


class TestCli(unittest.TestCase):
    def test_pool_plan_pipeline(self):
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "beatport.csv"
            csv_path.write_text(BEATPORT_CSV, encoding="utf-8")
            pool_path = Path(directory) / "pool.json"
            self.assertEqual(
                cli.main(["pool", "--csv", str(csv_path), "--out", str(pool_path)]), 0
            )
            self.assertTrue(pool_path.exists())
            plan_base = Path(directory) / "setplan"
            self.assertEqual(
                cli.main(
                    [
                        "plan",
                        "--pool",
                        str(pool_path),
                        "--out",
                        str(plan_base),
                        "--duration",
                        "120",
                        "--djs",
                        "Jesse Jay",
                        "Guest",
                    ]
                ),
                0,
            )
            self.assertTrue(plan_base.with_suffix(".md").exists())
            built = json.loads(plan_base.with_suffix(".json").read_text())
            self.assertEqual(built["event"]["djs"], ["Jesse Jay", "Guest"])

    def test_trackids_command(self):
        with tempfile.TemporaryDirectory() as directory:
            xml_path = Path(directory) / "history.xml"
            xml_path.write_text(TestTrackids.XML, encoding="utf-8")
            out = Path(directory) / "trackids"
            self.assertEqual(cli.main(["trackids", "--history", str(xml_path), "--out", str(out)]), 0)
            report = json.loads(out.with_suffix(".json").read_text())
            self.assertEqual(report["stats"]["plays"], 3)
            self.assertTrue(out.with_suffix(".md").exists())


class TestFetchFallback(unittest.TestCase):
    def fake_curl(self, payload):
        def runner(command, capture_output=False, check=False):
            output = Path(command[command.index("-o") + 1])
            output.write_bytes(payload)

            class Result:
                returncode = 0
                stderr = b""

            return Result()

        return runner

    def test_urllib_error_falls_back_to_curl(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            payload = b"a" * 4096
            with mock.patch.object(
                fetch_index_module, "_download_urllib", side_effect=urllib.error.URLError("proxy")
            ), mock.patch("shutil.which", return_value="/usr/bin/curl"), mock.patch(
                "subprocess.run", side_effect=self.fake_curl(payload)
            ):
                result = fetch_index_module.download("abc123", target)
            self.assertEqual(result, target)
            self.assertEqual(target.read_bytes(), payload)
            self.assertFalse((Path(directory) / "track.mp3.part").exists())

    def test_curl_failure_reports_stderr(self):
        class Result:
            returncode = 6
            stderr = b"could not resolve host"

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            with mock.patch.object(
                fetch_index_module, "_download_urllib", side_effect=urllib.error.URLError("proxy")
            ), mock.patch("shutil.which", return_value="/usr/bin/curl"), mock.patch(
                "subprocess.run", return_value=Result()
            ):
                with self.assertRaises(RuntimeError) as context:
                    fetch_index_module.download("abc123", target)
            self.assertIn("curl-Fehler 6", str(context.exception))
            self.assertFalse(target.exists())

    def test_html_payload_is_not_retried_with_curl(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            with mock.patch.object(
                fetch_index_module, "_download_urllib", return_value=b"<!DOCTYPE html><html>x</html>"
            ), mock.patch.object(
                fetch_index_module, "_download_curl", side_effect=AssertionError("kein Fallback erwartet")
            ):
                with self.assertRaises(RuntimeError) as context:
                    fetch_index_module.download("abc123", target)
            self.assertIn("HTML", str(context.exception))

    def test_existing_file_is_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            target.write_bytes(b"b" * 2048)
            with mock.patch.object(
                fetch_index_module, "_download_urllib", side_effect=AssertionError("kein Netzwerkzugriff")
            ):
                result = fetch_index_module.download("abc123", target)
            self.assertEqual(result.read_bytes(), b"b" * 2048)

    def test_successful_fallback_is_recorded(self):
        fetch_index_module.FALLBACKS.clear()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            with mock.patch.object(
                fetch_index_module, "_download_urllib", side_effect=urllib.error.URLError("proxy down")
            ), mock.patch("shutil.which", return_value="/usr/bin/curl"), mock.patch(
                "subprocess.run", side_effect=self.fake_curl(b"c" * 2048)
            ):
                fetch_index_module.download("abc123", target)
        self.assertEqual(len(fetch_index_module.FALLBACKS), 1)
        self.assertIn("URLError", fetch_index_module.FALLBACKS[0]["urllib"])
        self.assertIn("proxy down", fetch_index_module.FALLBACKS[0]["urllib"])

    def test_curl_failure_mentions_urllib_cause(self):
        class Result:
            returncode = 6
            stderr = b"could not resolve host"

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            with mock.patch.object(
                fetch_index_module, "_download_urllib", side_effect=urllib.error.URLError("proxy down")
            ), mock.patch("shutil.which", return_value="/usr/bin/curl"), mock.patch(
                "subprocess.run", return_value=Result()
            ):
                with self.assertRaises(RuntimeError) as context:
                    fetch_index_module.download("abc123", target)
        message = str(context.exception)
        self.assertIn("curl-Fehler 6", message)
        self.assertIn("urllib: URLError", message)
        self.assertIn("proxy down", message)

    def test_missing_curl_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            with mock.patch.object(
                fetch_index_module, "_download_urllib", side_effect=urllib.error.URLError("proxy")
            ), mock.patch("shutil.which", return_value=None):
                with self.assertRaises(RuntimeError) as context:
                    fetch_index_module.download("abc123", target)
            self.assertIn("curl nicht vorhanden", str(context.exception))


class TestHardening(unittest.TestCase):
    def test_drive_id_with_url_characters_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "track.mp3"
            for bad in ("abc&export=view", "abc/../x", "abc?x=1", "abc#x", "ab c", ""):
                with mock.patch.object(
                    fetch_index_module, "_https_only_opener", side_effect=AssertionError("kein Netzwerkzugriff")
                ):
                    with self.assertRaises(ValueError, msg=bad):
                        fetch_index_module.download(bad, target)

    def test_drive_id_pattern_accepts_real_ids(self):
        for good in ("1aBcD_eF-0123456789xyzABCDEFGHIJKLM", "abc", "A-_9"):
            self.assertTrue(fetch_index_module.DRIVE_ID_PATTERN.fullmatch(good), good)

    def test_opener_accepts_https_only(self):
        opener = fetch_index_module._https_only_opener()
        for url in ("file:///etc/hostname", "http://127.0.0.1:9/", "ftp://example.invalid/x"):
            with self.assertRaises(urllib.error.URLError, msg=url):
                opener.open(url)

    def test_xml_with_entity_declaration_is_rejected(self):
        from defusedxml.common import DefusedXmlException

        xml = b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x "boom">]><DJ_PLAYLISTS>&x;</DJ_PLAYLISTS>'
        with self.assertRaises(DefusedXmlException):
            trackids_module._parse_xml(xml)

    def test_missing_defusedxml_is_an_error_not_a_fallback(self):
        with mock.patch.object(trackids_module, "_safe_fromstring", None):
            with self.assertRaises(RuntimeError) as context:
                trackids_module._parse_xml(b"<a/>")
        self.assertIn("defusedxml", str(context.exception))


if __name__ == "__main__":
    unittest.main()
