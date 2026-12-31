"""TouchDesigner Text DAT: Band-JSON auf CHOP-Kanaele mappen.

Einsatz: Text DAT im TOX `audio_analysis`, Execute DAT mit `onFrameStart` ruft
`op('band_player').module.BandPlayer.me.onFrameStart(frame)`.

Kanaele (kompatibel zum bestehenden ch_ai_*-Schema):
  3-Band-Datei:   ch_low, ch_mid, ch_high, ch_rms, ch_playhead
  250-Band-Datei: ch_b000 ... ch_b249, ch_rms, ch_playhead
  Namen kommen aus `analysis.band_edges` des JSON, nicht aus einer festen Liste.

OSC (optional, Adressen analog zu /djjj/ai/*):
  /djjj/bands/load   s      Pfad zur *.bands.json
  /djjj/bands/play   f      Startzeit in Sekunden (0 = Anfang)
  /djjj/bands/stop
  /djjj/bands/seek   f      Offset innerhalb des Tracks
"""

import sys

SETPREP_PATH = ""

if SETPREP_PATH and SETPREP_PATH not in sys.path:
    sys.path.append(SETPREP_PATH)

import player_core

CHOP_NAME = "chop_bands"
CHANNEL_PREFIX = "ch_"
OSC_PREFIX = "/djjj/bands"


class BandPlayer:
    def __init__(self, ownerComp):
        self.ownerComp = ownerComp
        self.payload = None
        self.track_name = ""
        self.playing = False
        self.started_at = 0.0
        self.offset = 0.0

    def chop(self):
        return op(CHOP_NAME)

    def channel_names(self):
        if self.payload is None:
            return player_core.CHANNELS
        return player_core.channels(self.payload)

    def ensure_channels(self, chop):
        for name in self.channel_names() + ("playhead",):
            channel = CHANNEL_PREFIX + name
            if chop.channel(channel) is None:
                chop.appendChan(channel)

    def load(self, path):
        self.payload = player_core.load_bands(path)
        self.track_name = self.payload["source"]["file"]
        self.offset = 0.0
        self.playing = False
        chop = self.chop()
        if chop is not None:
            self.ensure_channels(chop)
            chop.par.label = self.track_name
        return player_core.describe(self.payload)

    def clear(self):
        self.payload = None
        self.playing = False
        self.started_at = 0.0
        self.offset = 0.0

    def play(self, start_seconds=0.0):
        if self.payload is None:
            return 0.0
        self.offset = float(start_seconds)
        self.started_at = absTime.seconds
        self.playing = True
        return self.offset

    def stop(self):
        self.playing = False

    def seek(self, seconds):
        self.offset = float(seconds)
        self.started_at = absTime.seconds
        return self.offset

    def playhead(self):
        if not self.playing:
            return self.offset
        return self.offset + (absTime.seconds - self.started_at)

    def write_channels(self, values, playhead):
        chop = self.chop()
        if chop is None:
            return
        self.ensure_channels(chop)
        for name in self.channel_names():
            chop[CHANNEL_PREFIX + name] = values[name]
        chop[CHANNEL_PREFIX + "playhead"] = playhead

    def onFrameStart(self, frame):
        if self.payload is None:
            return
        playhead = self.playhead()
        values = player_core.levels(self.payload, playhead)
        self.write_channels(values, playhead)

    def handle_osc(self, address, *args):
        if address == OSC_PREFIX + "/load" and args:
            return self.load(args[0])
        if address == OSC_PREFIX + "/play":
            return self.play(args[0] if args else 0.0)
        if address == OSC_PREFIX + "/stop":
            self.stop()
            return None
        if address == OSC_PREFIX + "/seek" and args:
            return self.seek(args[0])
        return None
