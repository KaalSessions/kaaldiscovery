"""The background worker: one thread that works through queued sets."""

import logging
import shutil
import tempfile
import threading
from pathlib import Path

from .media import Cancelled, MediaError
from .recognizer import RecognitionError
from .sampling import first_pass, second_pass
from .urls import clock

log = logging.getLogger(__name__)


class Worker:
    def __init__(self, db, media, recognizer, temp_dir):
        self._db = db
        self._media = media
        self._recognizer = recognizer
        self._temp_dir = Path(temp_dir)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        # A crash can leave audio behind; nothing in here outlives a run.
        shutil.rmtree(self._temp_dir, ignore_errors=True)
        self._db.requeue_unfinished(self._recognizer.ready)
        self._thread = threading.Thread(target=self._loop, name="kaal-worker", daemon=True)
        self._thread.start()

    def wake(self):
        self._wake.set()

    def stop(self, timeout=10):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            try:
                busy = self.run_next()
            except Exception:
                log.exception("worker error")
                busy = False
            if not busy:
                self._wake.wait(30)

    def run_next(self):
        """Process the oldest queued set. False if there was none."""
        row = self._db.next_queued()
        if row is None:
            return False
        status, error = "done", None
        try:
            if self._recognizer.ready:
                self._process(row)
            else:
                status = "waiting"
        except Cancelled:
            status = "queued"
        except (MediaError, RecognitionError) as problem:
            status, error = "failed", str(problem)
        except Exception:
            log.exception("set %s failed", row["slug"])
            status, error = "failed", "Something went wrong on the server. Finished samples are saved."
        self._db.set_status(row["id"], status, error)
        return True

    def _process(self, row):
        first = first_pass(row["duration"], row["interval"], row["clip"])
        self._temp_dir.mkdir(parents=True, exist_ok=True)
        directory = tempfile.mkdtemp(prefix="set-", dir=self._temp_dir)
        try:
            audio = None
            for number in (1, 2):
                planned = first if number == 1 else second_pass(
                    self._db.samples(row["id"], 1), row["clip"])
                finished = {s.position for s in self._db.samples(row["id"])}
                missing = [p for p in planned if p not in finished]
                if missing and audio is None:
                    audio = self._fetch(row, directory)
                for position in missing:
                    self._sample(row, audio, directory, position, number)
        finally:
            shutil.rmtree(directory, ignore_errors=True)

    def _fetch(self, row, directory):
        self._db.set_status(row["id"], "fetching")
        audio = self._media.fetch(row["url"], directory, self._stop)
        # Some sites hand out a short preview instead of the full recording.
        length = self._media.duration(audio)
        if length is not None and length < row["duration"] - row["interval"]:
            raise MediaError(
                f"The site only provided {clock(length)} of this {clock(row['duration'])} set.")
        self._db.set_status(row["id"], "listening")
        return audio

    def _sample(self, row, audio, directory, position, number):
        if self._stop.is_set():
            raise Cancelled
        clip = Path(directory) / "clip.mp3"
        try:
            self._media.cut(audio, position, row["clip"], str(clip), self._stop)
            track = self._recognizer.recognize(str(clip))
        finally:
            clip.unlink(missing_ok=True)
        self._db.save_sample(row["id"], position, number, track)
