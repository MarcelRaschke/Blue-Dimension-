# Integration Test: Phase 3D + 4A + 4B + 4C @ 60Hz

End-to-end measurement of the DJJJ Signature Bridge audio-reactive visual pipeline against the
running system: llama.cpp, the OSC bridge and TouchDesigner. Nothing is simulated; if a part of
the chain is missing, the run aborts or reports `INCOMPLETE` instead of passing.

---

## Quick Start

### 1. Generate Test Audio
```bash
cd /home/user/Blue-Dimension-/integration-test

# Synthetic 120 BPM test track (offline, no equipment needed)
python3 << 'EOF'
import numpy as np
from scipy.io import wavfile

sr = 48000
duration = 300  # 5 minutes
t = np.linspace(0, duration, sr * duration, endpoint=False)
bpm = 120
beat_freq = bpm / 60

# Kick
kick = 0.3 * np.sin(2 * np.pi * 60 * t) * np.exp(-5 * (t % (60/beat_freq)) / (60/beat_freq))

# Hi-hat (noise on 8th note)
hat_pattern = np.zeros_like(t)
for i in range(int(duration * beat_freq * 4)):
    start = int(i * sr / (beat_freq * 4))
    end = min(start + sr // 50, len(t))
    hat_pattern[start:end] = 1
hat = 0.2 * np.random.randn(len(t)) * hat_pattern

# Mid tone (mood)
mood = 0.1 * np.sin(2 * np.pi * 440 * t)

# Compose and normalize
audio = (kick + hat + mood) / np.max(np.abs(kick + hat + mood))
wavfile.write('test_track_120bpm.wav', sr, (audio * 32767).astype(np.int16))
print("✓ Generated test_track_120bpm.wav (5 min, 48kHz)")
EOF
```

### 2. Start llama.cpp (Terminal 1)
Phase 4A talks to llama.cpp's HTTP server on port 8001 (see AI-Track-Analyse-v1.md):
```bash
./llama-server -m models/mistral-7b-instruct-q5.gguf --port 8001 -ngl 40

# Ready once this returns {"status":"ok"}:
curl http://127.0.0.1:8001/health
```
`ollama serve` is not a substitute: different API and port 11434.

### 3. Start the OSC bridge (Terminal 2)
```bash
python3 phase-4-tox/osc_bridge.py   # listens on 8000, forwards /td/* to TouchDesigner on 9000
```
Needs `pip install python-osc`. The test streams synthetic `/djjj/ai/*` features into it
(disable with `--no-stimulus`).

### 4. Prepare TouchDesigner
1. Open your `.toe` with the Phase 3D/4B/4C network (the repo contains no `.toe` file).
2. Install the probe: follow the header of `touchdesigner_probe.py` (Text DAT, OSC Out DAT to
   127.0.0.1:9001, Execute DAT, ping reply in the OSC In DAT on port 9000).
3. Start the audio: play `test_track_120bpm.wav` or the live Rekordbox feed into the Phase 3D input.
   Check that the FFT spectrum moves.

The probe is not tested inside TouchDesigner yet. The orchestrator aborts within 10 seconds if it
does not see the probe, so a wrong setup cannot produce a green report.

### 5. Check the harness itself (no hardware needed)
```bash
cd integration-test
python3 test_orchestrator_selftest.py   # 16 tests against a fake llama.cpp and a fake TouchDesigner, ~20 s
```

### 6. Run the integration test (Terminal 3)
```bash
cd integration-test
python3 test_orchestrator.py                 # 300 s
python3 test_orchestrator.py --duration 60   # quick smoke run
python3 test_orchestrator.py --help          # ports, thresholds, --skip-thermal, --allow-offline-llm
```
The output ends with one line per check and a verdict. The numbers are measurements of your
system, not fixed values:
```
Integration test test_<unix-time>: PASS | FAIL | INCOMPLETE
[PASS] frame_rate_fps: <fps>  (limit >= 59.5)
[PASS] frame_drop_pct: <pct>  (limit <= 1.0)
[PASS] frame_stream_alive ...
[PASS] llm_fallback_pct ...
[PASS] osc_loss_pct ...
[PASS] osc_rtt_p95_ms ...
[PASS] gpu_thermal_c ...
```
Exit codes: `0` all required checks passed, `1` a required check failed, `2` incomplete
(setup problem, or a required check could not be measured, e.g. no GPU sensor; use `--skip-thermal`
on machines without nvidia-smi / rocm-smi).

### What is measured, and what is not
Measured: frame intervals reported by TouchDesigner (fps, dropped frames, stalls), OSC round trip
and loss (orchestrator to TouchDesigner and back), llama.cpp `/completion` latency with the 500 ms
timeout and the fallback rate, GPU temperature and memory, optional per-stage GPU times
(`particles`, `density`, `raymarch`, `composite`, informational).

Not measured: Phase 4A feature accuracy (needs labeled reference tracks), particle behavior,
visual quality of the ray-marching, the hop through `osc_bridge.py`. Judge those with the manual
items in `validation_checklist.md`. The OSC round trip includes the wait for TouchDesigner's next
frame boundary, so its limit defaults to two frame times, not the 2 ms one-way design target.

---

## Detailed Validation Checklist

Follow **validation_checklist.md** for comprehensive pre/during/post-test verification:

```bash
cat validation_checklist.md
```

**Key sections:**
- [ ] Pre-test hardware setup (GPU, audio interface, cooling)
- [ ] Phase 3D: Audio input (FFT, amplitude, spectral analysis)
- [ ] Phase 4A: AI feature extraction (key, BPM, energy, mood, spectral centroid)
- [ ] Phase 4B: Particle system (spawn rate, physics, lifetime)
- [ ] Phase 4C: Ray-marching (density field, adaptive stepping, thermal throttle)
- [ ] OSC bindings: Parameter latency (target < 2ms)
- [ ] Frame timing: 60Hz compliance (target 59.5+ FPS)
- [ ] GPU thermal: No throttle (target < 85°C, warning > 80°C)

---

## Audio Source Options

See **test_audio_sources.md** for three approaches:

### Option 1: Synthetic (Recommended for initial testing)
- No hardware needed
- Generates 120 BPM test track with variable energy/spectral content
- Simulates typical 5-minute techno progression (intro → build → peak → drop → outro)
- Script included above

### Option 2: Live Rekordbox Feed (For realistic testing)
- Hardware: Pioneer CDJ / Traktor, audio interface (48kHz)
- Load 5–10 minute track in Rekordbox, play at steady BPM
- TouchDesigner FFT CHOP reads USB audio input
- **Pros:** Real DJ workflow, natural audio dynamics
- **Cons:** Requires equipment setup

### Option 3: Real-Time Synthesis (For automated testing)
- librosa-based signal generation
- Dynamically sweeps energy and spectral content
- See test_audio_sources.md for Python code

---

## Targets and Budgets

These are design targets and estimates from the phase documents, not measurements. Only the
checks listed under "What is measured" are enforced by the orchestrator.

### Frame Timing
- **Target:** 60 FPS @ 16.67ms per frame
- **Budget (design estimate):** 6.5ms total (Phase 3D 2ms + 4A 0.5ms + 4B 2ms + 4C 2ms)
- **Headroom (design estimate):** 10.2ms (allows for OS jitter, thermal throttle)
- **Pass threshold:** ≥ 59.5 FPS

### GPU Thermal
- **Idle:** 35–45°C
- **Sustained 60Hz:** 60–75°C (green)
- **Warning:** 75–80°C (yellow, monitor closely)
- **Throttle risk:** > 80°C (red, reduce ray steps)
- **Pass threshold:** < 85°C

### LLM Inference
- **Model:** Mistral 7B Q5 (~5GB VRAM)
- **Latency (design estimate):** 45–150ms per inference (depends on GPU)
- **Timeout:** 500ms (fallback to heuristic if exceeded)
- **Fallback rate:** < 5% (acceptable)
- **Heuristic path latency:** < 50ms (always meets deadline)

### OSC Parameter Binding
- **End-to-end latency:** Phase 4A OSC send → Phase 4C shader uniform update
- **Design target (one way):** < 2ms
- **Enforced by the test:** round trip p95 ≤ 2 frame times (33.3 ms at 60 FPS), loss ≤ 1 %.
  TouchDesigner handles OSC at frame boundaries, so a round trip cannot meet the 2 ms figure.

### Particle System
- **Max particles:** 256 (frequency-driven)
- **Spawn rate:** ~50–100 particles/sec (music-dependent)
- **Lifetime:** 1–3 seconds (configurable)
- **Memory:** SSBO < 2MB (stable)
- **Visibility:** Consistent 256 particles onscreen

### Volumetric Ray-Marching
- **Density texture:** 64³ voxels (~1MB)
- **Generation time:** < 0.5ms per frame
- **Ray-march steps:** 64 (target) → 32 (fallback) → 16 (minimal)
- **Ray-march time:** < 2ms per frame (64 steps @ 1024×1024)
- **Adaptive stepping:** Reduces steps if frame time > 16.67ms

---

## Test Report Output

After each test run, JSON report saved to:
```
/home/user/Blue-Dimension-/integration-test/reports/test_TIMESTAMP_report.json
```

Structure (values are filled in by the run):
```json
{
  "run_id": "test_<unix-time>",
  "verdict": "PASS | FAIL | INCOMPLETE",
  "validated": true,
  "duration_sec": 300.0,
  "total_frames": 0,
  "dropped_frames": 0,
  "frame_rate": 0.0,
  "frame_drop_pct": 0.0,
  "max_thermal_c": null,
  "llm_fallback_count": 0,
  "osc_p50_latency_ms": 0.0,
  "osc_max_latency_ms": 0.0,
  "checks": [{"name": "frame_rate_fps", "status": "pass", "value": 0.0, "threshold": ">= 59.5", "required": true, "detail": ""}],
  "frame_interval_ms": {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0},
  "osc_rtt_ms": {}, "llm_latency_ms": {}, "stage_ms": {},
  "not_covered": ["Phase 4A feature accuracy", "Phase 4B particle behavior", "Phase 4C visual quality"]
}
```
`validated` is only `true` when every required check passed.

---

## Troubleshooting

### "llama.cpp not healthy at http://127.0.0.1:8001/health"
- Ensure `llama-server ... --port 8001` is running and the model has finished loading
- Check: `curl http://127.0.0.1:8001/health`
- To measure the heuristic path only: `--allow-offline-llm` (the LLM check is then not required)

### "TouchDesigner probe not detected"
- The orchestrator saw no `/djjj/test/pong` and/or no `/djjj/perf/frame_ms`
- Check the probe setup in `touchdesigner_probe.py` (OSC Out DAT to port 9001, ping reply in the
  OSC In DAT on port 9000) and that nothing else uses port 9001

### "Frame rate below 59.5 FPS"
- **Causes:** GPU thermal throttle, llama.cpp blocking, insufficient cooling
- **Fix:** Reduce ray-step count in Phase 4C (64 → 32 → 16)
- **Check:** `nvidia-smi` or `rocm-smi` for GPU temp / throttle status

### "GPU thermal > 80°C"
- **Cause:** Ambient temp high, GPU fan blocked, sustained 100% load
- **Fix:** Lower ambient temp, improve airflow, reduce ray steps
- **Monitor:** `watch nvidia-smi` during test

### "osc_rtt_p95_ms or osc_loss_pct failed"
- **Cause:** TouchDesigner frame drops (OSC is handled per frame), CPU contention, OS scheduling jitter
- **Fix:** Close background apps, increase process priority (nice/sched), fix the frame drops first
- **Note:** Compare with `frame_drop_pct`; both usually fail together

### "LLM fallback rate > 5%"
- **Cause:** llama.cpp inference latency > 500ms (insufficient GPU)
- **Options:**
  1. Use smaller model (Phi-3 Mini Q4, ~3GB)
  2. Reduce inference resolution / context length
  3. Pre-cache common features in SQLite

---

## Pre-Show Checklist (Before Radio LoRa Performance)

1. **Run full integration test (5 min):** Confirm all systems green
2. **Check hardware:**
   - [ ] GPU: Power, cooling, drivers up-to-date
   - [ ] Audio interface: 48kHz, all channels working
   - [ ] DJ controller: Rekordbox synced, MIDI clock stable
3. **Verify network:** OSC loopback (127.0.0.1:9000) responding
4. **Load TouchDesigner TOX:** Pre-warm GPU (first render may lag)
5. **Run 1-minute smoke test:** Confirm visual response to audio
6. **Review thermal:** Idle + 1min sustained < 75°C
7. **Archive logs:** Save integration test report for post-show analysis

---

## Next Steps After Passing Integration Test

1. ✅ **Integration test passed** → Ready for pre-show deployment
2. **TouchDesigner TOX export:** Save .toe file with all nodes locked (see DJJJ-TOX-Prototype-Build-Guide.md)
3. **Pre-show deployment checklist:** Final 15-minute validation before going live
4. **Radio LoRa performance:** Run 6-hour set with real-time monitoring (Phase 3D + 4A + 4B + 4C)
5. **Post-set analysis:** Review logs, feature extraction accuracy, thermal profile

---

## Files

- **test_orchestrator.py** — Main test runner (measures llama.cpp, OSC and TouchDesigner frame timing)
- **osc_min.py** — Minimal OSC codec used by the runner (stdlib only)
- **touchdesigner_probe.py** — TouchDesigner side: frame times, ping reply, optional stage timings
- **test_orchestrator_selftest.py** — Tests the runner against fakes (`python3 test_orchestrator_selftest.py`)
- **validation_checklist.md** — Comprehensive pre/during/post-test verification
- **test_audio_sources.md** — Three audio source options + routing
- **reports/** — Generated JSON test reports (one per run)

