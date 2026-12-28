"""Recognizing clips. Add a provider by subclassing Recognizer."""

import logging
import time
from abc import ABC, abstractmethod

import requests

from .tracklist import Track
from .urls import https_or_none

log = logging.getLogger(__name__)


class RecognitionError(Exception):
    """Stops the job. The message is shown to visitors, so it holds no secrets."""

    code = "recognition"


class TokenError(RecognitionError):
    code = "bad_token"


class LimitError(RecognitionError):
    code = "limit"


class Recognizer(ABC):
    name = ""

    @property
    def ready(self):
        """False when credentials are missing."""
        return True

    @abstractmethod
    def recognize(self, clip_path):
        """Return a Track, or None for a miss. Raise RecognitionError to stop."""


class AudD(Recognizer):
    name = "AudD"
    endpoint = "https://api.audd.io/"
    attempts = 4

    def __init__(self, token, session=None, sleep=time.sleep):
        self._token = token
        self._session = session or requests.Session()
        self._sleep = sleep

    @property
    def ready(self):
        return bool(self._token)

    def recognize(self, clip_path):
        for attempt in range(self.attempts):
            if attempt:
                self._sleep(2 ** attempt)
            payload = self._post(clip_path)
            if payload is not None:
                return self._read(payload)
        raise RecognitionError(
            "AudD could not be reached after several tries. Finished samples are saved."
        )

    def _post(self, clip_path):
        """Return the decoded answer, or None for a failure worth retrying."""
        try:
            with open(clip_path, "rb") as clip:
                response = self._session.post(
                    self.endpoint,
                    # ISRCs only come with the Apple Music and Spotify metadata.
                    data={"api_token": self._token, "return": "apple_music,spotify"},
                    files={"file": ("clip.mp3", clip, "audio/mpeg")},
                    timeout=(10, 60),
                )
        except requests.RequestException as error:
            log.warning("AudD request failed: %s", type(error).__name__)
            return None
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get("status") in ("success", "error"):
            return payload
        log.warning("AudD answered HTTP %s without a usable body", response.status_code)
        if response.status_code >= 500 or response.status_code in (200, 408, 429):
            return None
        raise RecognitionError(f"AudD refused the request (HTTP {response.status_code}).")

    @staticmethod
    def _read(payload):
        if payload["status"] == "error":
            error = payload.get("error")
            error = error if isinstance(error, dict) else {}
            code = str(error.get("error_code", "unknown"))[:20]
            if code == "300":  # no fingerprint could be made, e.g. from silence
                return None
            if code == "900":
                raise TokenError("AudD did not accept the API token. The site owner needs to check it.")
            if code == "901":
                raise LimitError("The AudD request limit is used up. The site owner needs to raise it or wait for it to reset.")
            log.error("AudD error %s: %s", code, error.get("error_message"))
            raise RecognitionError(f"AudD reported an error (code {code}).")

        result = payload.get("result")
        if not isinstance(result, dict) or not result.get("title"):
            return None

        def text(value):
            return value.strip() or None if isinstance(value, str) else None

        def child(parent, key):
            value = parent.get(key)
            return value if isinstance(value, dict) else {}

        return Track(
            artist=text(result.get("artist")) or "Unknown artist",
            title=text(result["title"]) or "Untitled",
            isrc=text(result.get("isrc"))
            or text(child(result, "apple_music").get("isrc"))
            or text(child(child(result, "spotify"), "external_ids").get("isrc")),
            album=text(result.get("album")),
            label=text(result.get("label")),
            song_link=https_or_none(result.get("song_link")),
        )
