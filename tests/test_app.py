"""End to end: submit a link, process generated audio, read the page."""

import os
import re
import time

import pytest

from kaal.config import Config
from kaal.media import MediaError
from kaal.recognizer import LimitError, RecognitionError
from kaal.web import create_app, length_in_words, ticks

from .fakes import FakeMedia, ToneRecognizer

URL = "https://soundcloud.com/dj/set"
PARTS = [(180, 300), (180, None), (110, 700), (50, 1100), (140, 900)]
SETS = {URL: ("Set <img src=x onerror=alert(1)>", "DJ & Co", PARTS),
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ": ("Tube", "DJ", [(120, 500)]),
        "https://www.mixcloud.com/dj/show/": ("Cloud", "DJ", [(120, 500)])}


class Setup:
    def __init__(self, path):
        self.config = Config(data_dir=path)
        self.media = FakeMedia(self.config, dict(SETS))
        self.recognizer = ToneRecognizer()
        self.restart()

    def restart(self, start_worker=False):
        app = create_app(self.config, self.media, self.recognizer, start_worker)
        self.db, self.worker = app.extensions["kaal"]["db"], app.extensions["kaal"]["worker"]
        self.client = app.test_client()

    def submit(self, url=URL):
        return self.client.post("/sets", data={"url": url})

    def row(self):
        return self.db.recent_sets()[0]

    def temp_files(self):
        path = self.config.data_dir / "tmp"
        return list(path.iterdir()) if path.exists() else []


@pytest.fixture
def kaal(tmp_path):
    return Setup(tmp_path / "data")


def test_whole_set(kaal):
    response = kaal.submit()
    assert response.status_code == 303
    page = kaal.client.get(response.location).text
    assert "In the queue" in page and "data-active" in page

    assert kaal.worker.run_next()
    assert kaal.row()["status"] == "done"
    # 11 clips in the first pass. The second adds one per neighbouring pair that differs.
    assert len(kaal.db.samples(1, 1)) == 11
    assert kaal.recognizer.calls == len(kaal.db.samples(1)) == 17
    assert kaal.temp_files() == [] and not os.path.exists(kaal.media.directories[0])

    page = kaal.client.get(response.location).text
    assert "data-active" not in page
    names = re.findall(r'<strong dir="auto">(.*?)</strong>', page)
    assert names[0] == "Low Tide (Original Mix)" and names[-1] == "Low Tide (Kofi Lane Remix)"
    assert "काली रात" in names
    assert "Unidentified" in page and "until 6:" in page
    assert 'href="https://soundcloud.com/dj/set#t=0:24"' in page
    assert "https://bandcamp.com/search?q=Mira%20Sol%20Low%20Tide" in page
    assert 'href="https://lis.tn/low-tide"' in page
    # Titles from outside are text, never markup.
    assert "<script>alert" not in page and "<img src=x" not in page and "<b>Dub" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page

    home = kaal.client.get("/").text
    assert "4 tracks" in home and "<img src=x" not in home


def test_background_worker(kaal):
    kaal.restart(start_worker=True)
    try:
        page = kaal.submit().location
        deadline = time.time() + 60
        while "data-active" in kaal.client.get(page + "/live").text:
            assert time.time() < deadline
            time.sleep(0.1)
        assert kaal.row()["status"] == "done"
    finally:
        kaal.worker.stop()


def test_same_set_is_not_processed_twice(kaal):
    first = kaal.submit().location
    kaal.worker.run_next()
    assert kaal.submit(URL + "?utm_source=share").location == first
    # A short link is only known to be the same set after its details are read.
    kaal.media.sets["https://on.soundcloud.com/AbC"] = SETS[URL]
    real = kaal.media.probe
    kaal.media.probe = lambda url: real(URL)
    assert kaal.submit("https://on.soundcloud.com/AbC").location == first
    assert not kaal.worker.run_next()


@pytest.mark.parametrize("stop_at", [4, 14])  # during the first and the second pass
def test_resume_does_not_pay_twice(kaal, stop_at):
    def limit(call):
        if call == stop_at:
            raise LimitError("Limit used up.")

    kaal.recognizer.before = limit
    page = kaal.submit().location
    kaal.worker.run_next()
    assert kaal.row()["status"] == "failed"
    assert kaal.temp_files() == []
    saved = len(kaal.db.samples(1))
    assert saved == stop_at - 1
    text = kaal.client.get(page).text
    assert "Limit used up." in text and "Try again" in text and "Low Tide" in text

    kaal.recognizer.before = lambda call: None
    kaal.recognizer.calls = 0
    assert kaal.client.post(page + "/retry").status_code == 303
    kaal.worker.run_next()
    assert kaal.row()["status"] == "done"
    assert kaal.recognizer.calls == 17 - saved
    # Retrying a finished set does nothing.
    kaal.client.post(page + "/retry")
    assert not kaal.worker.run_next()


def test_restart_requeues_a_set_that_was_cut_off(kaal):
    class PowerCut(BaseException):
        pass

    def cut(call):
        if call == 5:
            raise PowerCut

    kaal.recognizer.before = cut
    kaal.submit()
    with pytest.raises(PowerCut):
        kaal.worker.run_next()
    assert kaal.row()["status"] == "listening"
    leftover = kaal.config.data_dir / "tmp" / "set-old"
    leftover.mkdir()
    (leftover / "audio.wav").write_bytes(b"x")

    kaal.recognizer.before = lambda call: None
    kaal.recognizer.calls = 0
    kaal.restart(start_worker=True)
    try:
        deadline = time.time() + 60
        while kaal.row()["status"] != "done":
            assert time.time() < deadline
            time.sleep(0.1)
    finally:
        kaal.worker.stop()
    assert kaal.recognizer.calls == 17 - 4
    assert kaal.temp_files() == []


def test_shutdown_keeps_the_set_queued(kaal):
    kaal.recognizer.before = lambda call: kaal.worker.stop() if call == 3 else None
    kaal.submit()
    kaal.worker.run_next()
    assert kaal.row()["status"] == "queued"
    assert len(kaal.db.samples(1)) == 3


@pytest.mark.parametrize("problem, message", [
    (MediaError("Site said no."), "Site said no."),
    (RecognitionError("AudD said no."), "AudD said no."),
    (KeyError("internal detail"), "Something went wrong"),
])
def test_failures_are_reported_and_cleaned_up(kaal, problem, message):
    def fail(call):
        raise problem

    kaal.recognizer.before = fail
    page = kaal.submit().location
    kaal.worker.run_next()
    text = kaal.client.get(page).text
    assert message in text and "internal detail" not in text
    assert kaal.temp_files() == []


def test_preview_audio_is_refused(kaal):
    page = kaal.submit().location
    kaal.media.sets[URL] = ("Set", "DJ", [(30, 300)])
    kaal.worker.run_next()
    assert "only provided 0:30 of this 11:00 set" in kaal.client.get(page).text
    assert kaal.recognizer.calls == 0


def test_without_token(tmp_path):
    config = Config(data_dir=tmp_path)
    media = FakeMedia(config, SETS)
    app = create_app(config, media, start_worker=False)  # real AudD client, no token
    client, worker = app.test_client(), app.extensions["kaal"]["worker"]
    assert "AUDD_API_TOKEN" in client.get("/").text
    page = client.post("/sets", data={"url": URL}).location
    worker.run_next()
    assert "Waiting for track recognition" in client.get(page).text
    assert media.fetches == 0

    app = create_app(config, media, ToneRecognizer(), start_worker=True)
    worker = app.extensions["kaal"]["worker"]
    try:
        deadline = time.time() + 60
        while "data-active" in app.test_client().get(page).text or media.fetches == 0:
            assert time.time() < deadline
            time.sleep(0.1)
        assert app.extensions["kaal"]["db"].recent_sets()[0]["status"] == "done"
    finally:
        worker.stop()


def test_bad_links_are_explained_on_the_form(kaal):
    response = kaal.submit('https://example.com/"><script>')
    assert response.status_code == 400
    assert 'role="alert"' in response.text and '"><script>' not in response.text

    def fail(url):
        raise MediaError("That is a live stream.")

    kaal.media.probe = fail
    response = kaal.submit()
    assert response.status_code == 422 and "live stream" in response.text
    assert "No sets yet" in kaal.client.get("/").text


def test_timestamps_per_platform(kaal):
    tube = kaal.submit("https://www.youtube.com/watch?v=dQw4w9WgXcQ").location
    cloud = kaal.submit("https://www.mixcloud.com/dj/show/").location
    while kaal.worker.run_next():
        pass
    assert "watch?v=dQw4w9WgXcQ&amp;t=24s" in kaal.client.get(tube).text
    assert '<span class="time">0:24</span>' in kaal.client.get(cloud).text


def test_http_basics(kaal):
    assert kaal.client.get("/sets/nope").status_code == 404
    assert kaal.client.post("/sets/nope/retry").status_code == 404
    refused = kaal.client.post("/sets", data={"url": URL}, headers={"Sec-Fetch-Site": "cross-site"})
    assert refused.status_code == 403
    assert "script-src 'self'" in kaal.client.get("/").headers["Content-Security-Policy"]


def test_ticks():
    assert ticks(7200) == [0, 1800, 3600, 5400]
    assert all(len(ticks(d)) <= 7 for d in range(12, 40000, 97))


def test_length_in_words():
    assert [length_in_words(s) for s in (3600, 14400, 5400, 60)] == [
        "1 hour", "4 hours", "90 minutes", "1 minute"]
