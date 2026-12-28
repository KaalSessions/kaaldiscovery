"""Checking set links, and building the links shown on set pages."""

import re
from urllib.parse import parse_qs, quote, urlencode, urlsplit

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
SOUNDCLOUD_HOSTS = {"soundcloud.com", "www.soundcloud.com", "m.soundcloud.com"}
MIXCLOUD_HOSTS = {"mixcloud.com", "www.mixcloud.com", "m.mixcloud.com"}

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
PATH_PART = re.compile(r"[@\w.~%-]+")
SOUNDCLOUD_LISTS = {
    "sets", "tracks", "albums", "likes", "reposts", "popular-tracks",
    "followers", "following", "comments",
}
MIXCLOUD_LISTS = {
    "playlists", "uploads", "favorites", "listens", "stream", "followers", "following",
}

NOT_SUPPORTED = "Paste an https link to a set on SoundCloud, Mixcloud or YouTube."
PLAYLIST = "That link is a playlist or a profile. Paste the link to one set."


class InvalidURL(ValueError):
    """The message is safe to show to visitors."""


def parse_set_url(raw):
    """Return (platform, clean URL), or raise InvalidURL.

    The clean URL is rebuilt from validated parts, so tracking parameters,
    fragments and playlist context never reach yt-dlp.
    """
    raw = (raw or "").strip()
    if not raw:
        raise InvalidURL("Paste a link to a set first.")
    if len(raw) > 2000 or re.search(r"[\s\x00-\x1f\\]", raw):
        raise InvalidURL(NOT_SUPPORTED)
    try:
        url = urlsplit(raw)
        port = url.port
    except ValueError:
        raise InvalidURL(NOT_SUPPORTED) from None
    host = (url.hostname or "").lower()
    if url.scheme != "https" or port not in (None, 443) or "@" in url.netloc:
        raise InvalidURL(NOT_SUPPORTED)
    parts = [p for p in url.path.split("/") if p]
    if not all(PATH_PART.fullmatch(p) and p not in (".", "..") for p in parts):
        raise InvalidURL(NOT_SUPPORTED)

    if host in YOUTUBE_HOSTS or host == "youtu.be":
        return "youtube", _youtube(host, parts, parse_qs(url.query))
    if host == "on.soundcloud.com":
        if len(parts) != 1:
            raise InvalidURL(NOT_SUPPORTED)
        return "soundcloud", f"https://on.soundcloud.com/{parts[0]}"
    if host in SOUNDCLOUD_HOSTS:
        return "soundcloud", _soundcloud(parts)
    if host in MIXCLOUD_HOSTS:
        return "mixcloud", _mixcloud(parts)
    raise InvalidURL(NOT_SUPPORTED)


def _youtube(host, parts, query):
    video = ""
    if host == "youtu.be":
        video = parts[0] if len(parts) == 1 else ""
    elif parts == ["watch"]:
        video = query.get("v", [""])[0]
    elif len(parts) == 2 and parts[0] in ("live", "shorts", "embed", "v"):
        video = parts[1]
    if VIDEO_ID.fullmatch(video):
        return f"https://www.youtube.com/watch?v={video}"
    if parts and (parts[0] in ("playlist", "channel", "c", "user") or parts[0][0] == "@"):
        raise InvalidURL(PLAYLIST)
    raise InvalidURL("That YouTube link does not point to a video.")


def _soundcloud(parts):
    if len(parts) < 2 or parts[1] in SOUNDCLOUD_LISTS:
        raise InvalidURL(PLAYLIST)
    # A third part is only valid as the secret of a privately shared track.
    if len(parts) > 3 or (len(parts) == 3 and not parts[2].startswith("s-")):
        raise InvalidURL("That SoundCloud link does not point to a track.")
    return "https://soundcloud.com/" + "/".join(parts)


def _mixcloud(parts):
    if len(parts) < 2 or parts[1] in MIXCLOUD_LISTS:
        raise InvalidURL(PLAYLIST)
    if len(parts) != 2:
        raise InvalidURL("That Mixcloud link does not point to a show.")
    return "https://www.mixcloud.com/" + "/".join(parts) + "/"


def https_or_none(url):
    """External links from metadata are only used when they are plain https."""
    if not isinstance(url, str) or len(url) > 2000 or re.search(r"[\s\x00-\x1f]", url):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme == "https" and parts.hostname else None


def moment_url(platform, url, seconds):
    """Link that opens the set at a moment, or None if the site has no such link."""
    seconds = max(0, int(seconds))
    if platform == "youtube":
        return f"{url}&t={seconds}s"
    if platform == "soundcloud":
        return f"{url}#t={clock(seconds)}"
    return None


def store_links(artist, title):
    query = " ".join(f"{artist} {title}".split())
    return [
        ("Beatport", "https://www.beatport.com/search?" + urlencode({"q": query}, quote_via=quote)),
        ("Bandcamp", "https://bandcamp.com/search?"
         + urlencode({"q": query, "item_type": "t"}, quote_via=quote)),
        ("Traxsource", "https://www.traxsource.com/search?"
         + urlencode({"term": query}, quote_via=quote)),
    ]


def clock(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"
