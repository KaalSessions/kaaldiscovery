import functools
import http.server
import importlib.util
import json
import sys
import threading

import pytest

from kaal.config import Config, from_env, load_env_file
from kaal.media import Cancelled, Media, MediaError, info_from_metadata, run

from .fakes import write_tones

GOOD = {"webpage_url": "https://soundcloud.com/dj/set?x=1", "title": "Set", "uploader": "DJ",
        "duration": 3600.4, "thumbnail": "https://i.example/x.jpg"}


def check(**changes):
    return info_from_metadata({**GOOD, **changes}, 4 * 3600, 12)


def test_metadata():
    info = check()
    assert (info.platform, info.url, info.duration) == ("soundcloud", "https://soundcloud.com/dj/set", 3600)
    assert check(thumbnail="http://x/y.jpg").thumbnail is None


@pytest.mark.parametrize("changes, message", [
    ({"_type": "playlist", "entries": []}, "playlist"),
    ({"is_live": True}, "live stream"),
    ({"live_status": "is_upcoming"}, "live stream"),
    ({"duration": None}, "how long"),
    ({"duration": 5 * 3600}, "limit here is 4:00:00"),
    ({"duration": 5}, "too short"),
    ({"webpage_url": "https://evil.example/a/b"}, "SoundCloud, Mixcloud or YouTube"),
])
def test_metadata_rejections(changes, message):
    with pytest.raises(MediaError, match=message):
        check(**changes)


def stub(tmp_path, body):
    """A program standing in for yt-dlp that records its arguments."""
    script = tmp_path / "stub.py"
    script.write_text(f"import sys, json\nopen({str(tmp_path / 'args')!r}, 'w').write(json.dumps(sys.argv[1:]))\n{body}")
    return Media(Config(yt_dlp=(sys.executable, str(script))))


def test_probe_passes_url_as_one_argument(tmp_path):
    media = stub(tmp_path, f"print({json.dumps(GOOD)!r})")
    url = "https://soundcloud.com/a/b; touch pwned"
    assert media.probe(url).title == "Set"
    assert json.loads((tmp_path / "args").read_text())[-2:] == ["--", url]


@pytest.mark.parametrize("stderr, message", [
    ("ERROR: Sign in to confirm you're not a bot", "refusing automated access"),
    ("ERROR: Private video. Sign in if you've been granted access", "private"),
    ("ERROR: Unable to download JSON metadata: HTTP Error 404: Not Found", "not found"),
    ("ERROR: something odd", "could not be read"),
])
def test_yt_dlp_errors_are_explained(tmp_path, stderr, message):
    media = stub(tmp_path, f"sys.exit({stderr!r})")
    with pytest.raises(MediaError, match=message):
        media.probe("https://soundcloud.com/a/b")
    with pytest.raises(MediaError, match=message):
        media.fetch("https://soundcloud.com/a/b", str(tmp_path))


def test_missing_program():
    with pytest.raises(MediaError, match="nope is not installed"):
        run(["/nope"], 5)


def test_run_can_time_out_and_be_cancelled():
    sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
    with pytest.raises(MediaError, match="too long"):
        run(sleeper, 0.1)
    stop = threading.Event()
    stop.set()
    with pytest.raises(Cancelled):
        run(sleeper, 60, stop)


def test_cut_and_duration(tmp_path):
    media, audio, clip = Media(Config()), tmp_path / "a.wav", tmp_path / "c.mp3"
    write_tones(audio, [(70, 440)])
    assert media.duration(str(audio)) == 70
    media.cut(str(audio), 30, 12, str(clip))
    assert media.duration(str(clip)) == 12
    with pytest.raises(MediaError, match="could not be read at 5:00"):
        media.cut(str(audio), 300, 12, str(tmp_path / "d.mp3"))


@pytest.mark.skipif(importlib.util.find_spec("yt_dlp") is None, reason="yt-dlp is not installed")
def test_real_yt_dlp_accepts_our_options(tmp_path, monkeypatch):
    """Downloads generated audio from a local server, not from a real site."""
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    served, target = tmp_path / "served", tmp_path / "target"
    served.mkdir(), target.mkdir()
    write_tones(served / "set.wav", [(20, 440)])

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Handler, directory=str(served)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        media, url = Media(Config()), f"http://127.0.0.1:{server.server_port}/set.wav"
        assert media.duration(media.fetch(url, str(target))) == 20
        with pytest.raises(MediaError, match="SoundCloud, Mixcloud or YouTube|how long"):
            media.probe(url)  # metadata is read, then refused: not a supported site
    finally:
        server.shutdown()


def test_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("AUDD_API_TOKEN", raising=False)
    monkeypatch.setenv("KAAL_PORT", "9000")
    (tmp_path / ".env").write_text("# note\nAUDD_API_TOKEN='abc'\nKAAL_PORT=1\n")
    load_env_file(tmp_path / ".env")
    config = from_env()
    monkeypatch.delenv("AUDD_API_TOKEN")
    assert (config.audd_token, config.port, config.sample_interval) == ("abc", 9000, 60)
    for bad in ("5", "x"):
        with pytest.raises(SystemExit, match="KAAL_SAMPLE_INTERVAL"):
            from_env({"KAAL_SAMPLE_INTERVAL": bad})
