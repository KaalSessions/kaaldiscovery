"""python -m tests.demo: the app with generated sets, to look at the pages without
a token or network access. Nothing here contacts a site or AudD."""

import dataclasses
import tempfile
import time
from pathlib import Path

import waitress

from kaal.config import from_env
from kaal.recognizer import LimitError
from kaal.web import create_app

from .fakes import FakeMedia, ToneRecognizer

SETS = {
    "https://soundcloud.com/demo/long-set": ("Demo: a long set with gaps", "Demo DJ", [
        (260, 300), (190, 500), (420, None), (250, 700), (40, 1100), (300, 900), (200, 300)]),
    "https://www.youtube.com/watch?v=demodemo123": ("Demo: two tracks", "Demo DJ", [
        (200, 500), (200, 900)]),
    "https://www.mixcloud.com/demo/nothing/": ("Demo: nothing recognized", "Demo DJ", [
        (400, None)]),
    "https://soundcloud.com/demo/stopped": ("Demo: a set that stopped early", "Demo DJ", [
        (300, 700), (600, 300)]),
}


def main():
    with tempfile.TemporaryDirectory() as directory:
        config = dataclasses.replace(from_env(), data_dir=Path(directory))
        media, recognizer = FakeMedia(config, SETS), ToneRecognizer(config.ffmpeg)
        app = create_app(config, media, recognizer, start_worker=False)
        db, worker = app.extensions["kaal"]["db"], app.extensions["kaal"]["worker"]
        *finished, stopped = SETS
        for url in finished:
            db.add_set(media.probe(url), 60, 12)
            worker.run_next()

        def limit(call, last=recognizer.calls + 8):
            if call > last:
                raise LimitError("The AudD request limit is used up. The site owner needs to "
                                 "raise it or wait for it to reset.")

        recognizer.before = limit
        db.add_set(media.probe(stopped), 60, 12)
        worker.run_next()
        # "Try again" on the stopped set then shows live progress.
        recognizer.before = lambda call: time.sleep(2)
        worker.start()
        print(f"Demo on http://{config.host}:{config.port}")
        waitress.serve(app, host=config.host, port=config.port)


if __name__ == "__main__":
    main()
