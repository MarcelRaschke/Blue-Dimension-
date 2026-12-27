"""
TouchDesigner side of the integration test (not run by Python directly).

Not tested inside TouchDesigner yet: verify with the checklist in README.md.

Setup in the .toe:

1. Text DAT named `djjj_probe`: paste the "MODULE" section below.
2. OSC Out DAT named `oscout_probe`: Network Address 127.0.0.1, Port 9001
   (the orchestrator's --listen-port).
3. Execute DAT with "Frame Start" on: paste the "EXECUTE DAT" section.
4. In the existing OSC In DAT callbacks (port 9000, the Phase 4A receiver; two
   OSC In DATs cannot share a port): add the "OSC IN DAT" lines at the top.

OSC contract with test_orchestrator.py:
  orchestrator -> TD (port 9000)  /djjj/test/ping <int seq>
  TD -> orchestrator (port 9001)  /djjj/test/pong <int seq>
                                  /djjj/perf/frame_ms <float>   interval since previous frame
                                  /djjj/perf/stage <str name> <float ms>   optional
  stage names: particles, density, raymarch, composite
"""

# ---------------------------------------------------------------- MODULE (Text DAT `djjj_probe`)

OSC_OUT = "oscout_probe"
_last_frame_s = None


def on_frame_start():
    global _last_frame_s
    now = absTime.seconds
    if _last_frame_s is not None:
        op(OSC_OUT).sendOSC("/djjj/perf/frame_ms", [float((now - _last_frame_s) * 1000.0)])
    _last_frame_s = now


def on_ping(seq):
    op(OSC_OUT).sendOSC("/djjj/test/pong", [int(seq)])


def stage(name, ms):
    """Optional: call with GPU timer results, e.g. stage('raymarch', 1.4)."""
    op(OSC_OUT).sendOSC("/djjj/perf/stage", [str(name), float(ms)])


# ---------------------------------------------------------------- EXECUTE DAT (Frame Start)
#
# def onFrameStart(frame):
#     mod.djjj_probe.on_frame_start()
#     return
#
# ---------------------------------------------------------------- OSC IN DAT (existing callbacks)
#
# def onReceiveOSC(dat, rowIndex, message, byteData, timeStamp, address, args, peer):
#     if address == "/djjj/test/ping":
#         mod.djjj_probe.on_ping(args[0])
#         return
#     ...existing Phase 4A handling...
