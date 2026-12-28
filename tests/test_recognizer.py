import pytest
import requests

from kaal.recognizer import AudD, LimitError, RecognitionError, TokenError


class Answer:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status

    def json(self):
        if self.body is None:
            raise ValueError
        return self.body


class Session:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def post(self, url, data, files, timeout):
        self.calls.append((url, data, files["file"][1].read()))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def ask(tmp_path):
    clip = tmp_path / "clip.mp3"
    clip.write_bytes(b"audio")

    def ask(*answers):
        ask.session = Session(*answers)
        ask.sleeps = []
        return AudD("secret-token", ask.session, ask.sleeps.append).recognize(str(clip))
    return ask


def error(code):
    return Answer({"status": "error", "error": {"error_code": code, "error_message": "secret"}})


MISS = Answer({"status": "success", "result": None})


def test_hit(ask):
    track = ask(Answer({"status": "success", "result": {
        "artist": "Ana", "title": "One", "album": "Al", "label": "La", "song_link": "https://lis.tn/x",
        "spotify": {"external_ids": {"isrc": "X1"}}}}))
    assert (track.artist, track.title, track.isrc, track.song_link) == ("Ana", "One", "X1", "https://lis.tn/x")
    url, data, body = ask.session.calls[0]
    assert (url, data["api_token"], body) == ("https://api.audd.io/", "secret-token", b"audio")


def test_unsafe_song_link_is_dropped(ask):
    track = ask(Answer({"status": "success", "result": {"title": "One", "song_link": "javascript:x"}}))
    assert track.song_link is None


@pytest.mark.parametrize("answer", [MISS, Answer({"status": "success", "result": []}), error(300)])
def test_misses(ask, answer):
    assert ask(answer) is None
    assert len(ask.session.calls) == 1


@pytest.mark.parametrize("code, kind", [(900, TokenError), (901, LimitError), (500, RecognitionError)])
def test_errors_stop_without_retry(ask, code, kind):
    with pytest.raises(kind) as caught:
        ask(error(code))
    assert len(ask.session.calls) == 1
    assert "secret" not in str(caught.value)


def test_transient_failures_are_retried(ask):
    assert ask(requests.ConnectionError(), Answer(None, 502), MISS) is None
    assert len(ask.session.calls) == 3
    assert ask.session.calls[2][2] == b"audio"  # the file is sent again in full
    assert ask.sleeps == [2, 4]


def test_gives_up_eventually(ask):
    with pytest.raises(RecognitionError, match="could not be reached"):
        ask(*[requests.Timeout()] * 4)


def test_not_ready_without_token():
    assert not AudD("").ready
    assert AudD("x").ready
