"""Stand-ins for the sites and for AudD. Clips are still cut by the real ffmpeg:
each "track" is a tone, and the recognizer tells tones apart by frequency."""

import array
import math
import os
import subprocess
import wave

from kaal.media import Media, SetInfo
from kaal.recognizer import Recognizer
from kaal.tracklist import Track

RATE = 8000

TRACKS = {
    300: Track("Mira Sol", "Low Tide (Original Mix)", "XX0000000001", "Tides", "Harbour",
               "https://lis.tn/low-tide"),
    500: Track("Kofi Lane & Ada Reyes", "Night Bus", "XX0000000002"),
    700: Track("सारा", "काली रात"),
    900: Track("Mira Sol", "Low Tide (Kofi Lane Remix)", "XX0000000003"),
    1100: Track("<script>alert(1)</script>", "Tom & \"Jerry\" <b>Dub</b>", song_link="https://lis.tn/x"),
}


def write_tones(path, parts):
    """parts: (seconds, frequency) pairs; frequency None is silence."""
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        for seconds, frequency in parts:
            second = array.array("h", (
                int(12000 * math.sin(2 * math.pi * frequency * n / RATE)) if frequency else 0
                for n in range(RATE)))
            out.writeframes(second.tobytes() * seconds)


class FakeMedia(Media):
    """Serves generated audio in place of yt-dlp downloads."""

    def __init__(self, config, sets):
        super().__init__(config)
        self.sets = sets  # url -> (title, uploader, parts)
        self.fetches = 0
        self.directories = []

    def probe(self, url):
        title, uploader, parts = self.sets[url]
        platform = next(p for p in ("youtube", "soundcloud", "mixcloud") if p in url)
        return SetInfo(platform, url, title, uploader, sum(s for s, _ in parts), None)

    def fetch(self, url, directory, cancel=None):
        self.fetches += 1
        self.directories.append(directory)
        path = os.path.join(directory, "audio.wav")
        write_tones(path, self.sets[url][2])
        return path


class ToneRecognizer(Recognizer):
    name = "Tones"

    def __init__(self, ffmpeg=("ffmpeg",)):
        self._ffmpeg = ffmpeg
        self.calls = 0
        self.before = lambda call: None  # hook for raising errors or slowing down

    def recognize(self, clip_path):
        self.calls += 1
        self.before(self.calls)
        raw = subprocess.run(
            [*self._ffmpeg, "-loglevel", "error", "-i", clip_path, "-f", "s16le", "-ac", "1",
             "-ar", str(RATE), "-"], capture_output=True, check=True).stdout
        samples = array.array("h", raw)
        crossings = sum((a < 0) != (b < 0) for a, b in zip(samples, samples[1:]))
        frequency = crossings / 2 / (len(samples) / RATE)
        return next((t for f, t in TRACKS.items() if abs(f - frequency) < 25), None)
