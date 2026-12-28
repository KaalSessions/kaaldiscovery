"""Reading and fetching sets with yt-dlp, cutting clips with ffmpeg."""

import json
import logging
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass

from . import urls

log = logging.getLogger(__name__)


class MediaError(Exception):
    """The message is safe to show to visitors."""

    code = "media"


class Cancelled(Exception):
    """The app is shutting down."""


@dataclass(frozen=True)
class SetInfo:
    platform: str
    url: str  # canonical
    title: str
    uploader: str
    duration: int
    thumbnail: str | None


def run(args, timeout, cancel=None):
    """Run a program without a shell. Returns (exit code, stdout, stderr)."""
    try:
        process = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,  # so helpers it starts can be stopped too
        )
    except OSError:
        log.exception("cannot start %s", args[0])
        raise MediaError(f"{os.path.basename(args[0])} is not installed on the server.") from None
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                out, err = process.communicate(timeout=0.5)
                return process.returncode, out, err
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    raise Cancelled from None
                if time.monotonic() > deadline:
                    raise MediaError("The site took too long to answer. Try again later.") from None
    finally:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()


def _explain(stderr):
    """Turn yt-dlp's error into something a visitor can use."""
    text = stderr.lower()
    for needles, message in (
        (("not a bot", "captcha", "429"),
         "The site is refusing automated access from this server, so the set cannot be read."),
        (("drm",), "This set is copy-protected, so it cannot be read."),
        (("private", "log in", "login", "sign in", "members-only", "premium"),
         "This set is private or needs a login."),
        (("not available in your country", "geo restrict", "geo-restrict"),
         "This set is not available in the server's region."),
        (("404", "not found", "unavailable", "removed", "does not exist", "no longer"),
         "This set was not found. It may have been removed."),
        (("live event will begin", "premieres in"), "This set has not aired yet."),
        (("no module named",), "yt-dlp is not installed on the server."),
    ):
        if any(needle in text for needle in needles):
            return message
    return "The set could not be read from the site. Try again later."


def info_from_metadata(data, max_duration, min_duration):
    """Check yt-dlp's metadata and reduce it to what the app needs."""
    if not isinstance(data, dict):
        raise MediaError("The site did not return any details for this link.")
    if data.get("_type") in ("playlist", "multi_video") or "entries" in data:
        raise MediaError(urls.PLAYLIST)
    if data.get("is_live") or data.get("live_status") in ("is_live", "is_upcoming"):
        raise MediaError("That is a live stream. Come back when the recording is up.")
    try:
        # Short links redirect, so the final address is checked again.
        platform, url = urls.parse_set_url(data.get("webpage_url"))
    except urls.InvalidURL as error:
        raise MediaError(str(error)) from None
    duration = data.get("duration")
    if not isinstance(duration, (int, float)) or duration <= 0:
        raise MediaError("The site does not say how long this set is, so it cannot be sampled.")
    if duration > max_duration:
        raise MediaError(
            f"This set is {urls.clock(duration)} long. "
            f"The limit here is {urls.clock(max_duration)}."
        )
    if duration < min_duration:
        raise MediaError("This recording is too short to sample.")
    return SetInfo(
        platform=platform,
        url=url,
        title=str(data.get("title") or "Untitled set")[:300],
        uploader=str(data.get("uploader") or data.get("channel") or "")[:200],
        duration=int(duration),
        thumbnail=urls.https_or_none(data.get("thumbnail")),
    )


class Media:
    def __init__(self, config):
        self._config = config
        self._yt_dlp = [*config.yt_dlp, "--ignore-config", "--no-playlist", "--no-progress",
                        "--socket-timeout", "20"]

    def probe(self, url):
        """Read a set's details without downloading it."""
        code, out, err = run(
            [*self._yt_dlp, "--flat-playlist", "--playlist-items", "1",
             "--dump-single-json", "--", url],
            timeout=90,
        )
        if code != 0:
            log.warning("yt-dlp metadata failed: %s", err.strip()[-1000:])
            raise MediaError(_explain(err))
        try:
            data = json.loads(out)
        except ValueError:
            data = None
        return info_from_metadata(data, self._config.max_duration, self._config.clip_seconds)

    def fetch(self, url, directory, cancel=None):
        """Download the audio into directory and return its path."""
        code, _, err = run(
            [*self._yt_dlp, "--format", "bestaudio/best", "--max-filesize", "2G",
             "--output", os.path.join(directory, "audio.%(ext)s"), "--", url],
            timeout=3600,
            cancel=cancel,
        )
        if code != 0:
            log.warning("yt-dlp download failed: %s", err.strip()[-1000:])
            raise MediaError(_explain(err))
        files = [f for f in os.listdir(directory) if not f.endswith((".part", ".ytdl"))]
        if len(files) != 1:
            raise MediaError("The site did not provide any usable audio for this set.")
        return os.path.join(directory, files[0])

    def duration(self, audio):
        """Length of an audio file in seconds, or None if ffmpeg cannot tell."""
        _, _, err = run([*self._config.ffmpeg, "-nostdin", "-hide_banner", "-i", audio], timeout=60)
        match = re.search(r"Duration: (\d+):(\d+):(\d+)", err)
        return sum(int(n) * f for n, f in zip(match.groups(), (3600, 60, 1))) if match else None

    def cut(self, audio, position, seconds, target, cancel=None):
        """Write a mono clip."""
        code, _, err = run(
            [*self._config.ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
             "-protocol_whitelist", "file", "-ss", str(position), "-i", audio,
             "-t", str(seconds), "-vn", "-ac", "1", "-ar", "44100", "-b:a", "128k",
             "-f", "mp3", target],
            timeout=120,
            cancel=cancel,
        )
        if code != 0 or not os.path.exists(target) or os.path.getsize(target) < 1000:
            log.warning("ffmpeg failed at %ss: %s", position, err.strip()[-500:])
            raise MediaError(f"The audio could not be read at {urls.clock(position)}.")
