"""Turning sample results into a tracklist. Pure functions, no I/O."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Track:
    artist: str
    title: str
    isrc: str | None = None
    album: str | None = None
    label: str | None = None
    song_link: str | None = None


@dataclass(frozen=True)
class Sample:
    position: int
    track: Track | None = None  # None: listened to, nothing recognized


@dataclass
class Row:
    kind: str  # "track" or "unidentified"
    start: int
    end: int
    track: Track | None = None
    hits: int = 0
    number: int | None = None  # counts identified tracks only

    @property
    def possible(self):
        return self.kind == "track" and self.hits < 2


@dataclass
class Segment:
    """A stretch of the timeline. row is None where nothing was recognized
    for too short a time to deserve a row of its own."""

    start: int
    end: int
    row: Row | None = None


@dataclass
class Tracklist:
    rows: list = field(default_factory=list)
    segments: list = field(default_factory=list)

    @property
    def track_count(self):
        return sum(r.kind == "track" for r in self.rows)


# --- Track identity ---------------------------------------------------------

_GENERIC = (
    r"(?:(?:original|extended)(?:\s+(?:mix|version|edit))?"
    r"|(?:radio|album|full\s+length)\s+(?:mix|version|edit)"
    r"|(?:\d{4}\s+)?(?:digital\s+)?remaster(?:ed)?(?:\s+\d{4})?(?:\s+version)?)"
)
_GENERIC_BRACKETED = re.compile(rf"\s*[(\[]\s*{_GENERIC}\s*[)\]]")
_GENERIC_DASHED = re.compile(rf"\s+[-–—]\s+{_GENERIC}\s*$")
_GENERIC_BARE = re.compile(r"\s+(?:original|extended)\s+(?:mix|version)\s*$")
_EXTENDED_REMIX = re.compile(r"\bextended\s+(?=(?:re)?mix\b|edit\b|version\b)")
_FEAT_BRACKETED = re.compile(r"\s*[(\[]\s*(?:feat|ft|featuring)\b[^)\]]*[)\]]")
_FEAT_BARE = re.compile(r"\s(?:feat|ft|featuring)\b.*?(?=\s*[(\[]|\s+[-–—]\s|$)")
_ARTIST_SPLIT = re.compile(
    r"\s*[,;/&+×]\s*|\s+(?:x|vs\.?|and|feat\.?|ft\.?|featuring)\s+"
)


def _fold(text):
    """Casefold and drop accents on Latin letters. Marks in other scripts carry
    meaning (Devanagari vowels, Japanese voicing), so they stay."""
    out = []
    base_is_latin = False
    for char in unicodedata.normalize("NFKD", text or "").casefold():
        if unicodedata.combining(char):
            if not base_is_latin:
                out.append(char)
            continue
        base_is_latin = "LATIN" in unicodedata.name(char, "")
        out.append(char)
    return unicodedata.normalize("NFC", "".join(out))


def _words(text):
    """Keep letters, digits and marks of any script; the rest separates words."""
    text = re.sub(r"['’`]", "", text)
    kept = "".join(c if unicodedata.category(c)[0] in "LNM" else " " for c in text)
    return " ".join(kept.split()) or " ".join(text.split())


def title_key(title):
    text = _fold(title)
    for pattern in (_FEAT_BRACKETED, _FEAT_BARE, _GENERIC_BRACKETED, _GENERIC_DASHED,
                    _GENERIC_BARE):
        text = pattern.sub("", text).strip() or text
    return _words(_EXTENDED_REMIX.sub("", text))


def artist_keys(artist):
    names = (_words(part) for part in _ARTIST_SPLIT.split(_fold(artist)))
    return frozenset(re.sub(r"^the ", "", n) for n in names if n)


def _isrc(track):
    return re.sub(r"[^A-Z0-9]", "", (track.isrc or "").upper())


def same_track(a, b):
    if a is None or b is None:
        return False
    if _isrc(a) and _isrc(a) == _isrc(b):
        return True
    # Providers list collaborators differently, so one shared artist is enough
    # when the title, including any remix name, is the same.
    if title_key(a.title) != title_key(b.title):
        return False
    first, second = artist_keys(a.artist), artist_keys(b.artist)
    return bool(first & second) or first == second


# --- Tracklist --------------------------------------------------------------


@dataclass
class _Group:
    hits: list

    @property
    def first(self):
        return self.hits[0].position

    @property
    def last(self):
        return self.hits[-1].position

    def matches(self, track):
        return any(same_track(hit.track, track) for hit in self.hits)

    def representative(self):
        names = Counter((h.track.artist, h.track.title) for h in self.hits)
        best = names.most_common(1)[0][0]
        chosen = [h.track for h in self.hits if (h.track.artist, h.track.title) == best]
        everyone = chosen + [h.track for h in self.hits]

        def first_value(name):
            return next((getattr(t, name) for t in everyone if getattr(t, name)), None)

        return Track(*best, *(first_value(n) for n in ("isrc", "album", "label", "song_link")))


def build_tracklist(samples, duration, interval=60, max_gap=None, min_unidentified=None):
    """Build rows and timeline segments from the samples heard so far.

    max_gap: longest time between two hits of a track that still counts as one play.
    min_unidentified: shortest unmatched stretch that gets an "Unidentified" row.
    """
    max_gap = 2.5 * interval if max_gap is None else max_gap
    min_unidentified = 1.5 * interval if min_unidentified is None else min_unidentified
    samples = sorted(samples, key=lambda s: s.position)
    if not samples:
        return Tracklist()

    # Tracks overlap in a blend, so a hit may continue any recent track,
    # not only the one heard immediately before it.
    groups = []
    owner = {}
    for sample in samples:
        if sample.track is None:
            continue
        group = next(
            (g for g in sorted(groups, key=lambda g: -g.last)
             if sample.position - g.last <= max_gap and g.matches(sample.track)),
            None,
        )
        if group is None:
            group = _Group([])
            groups.append(group)
        group.hits.append(sample)
        owner[sample.position] = group

    # A miss between two hits of a track belongs to that track.
    for sample in samples:
        if sample.track is None:
            around = [g for g in groups if g.first < sample.position < g.last]
            if around:
                owner[sample.position] = max(
                    around,
                    key=lambda g: max(h.position for h in g.hits if h.position < sample.position),
                )

    listened_to = samples[-1].position + interval
    if duration - listened_to < interval / 2:  # the last clip stops short of the end
        listened_to = duration
    rows = {
        id(g): Row("track", g.first, g.last, g.representative(), len(g.hits)) for g in groups
    }
    result = Tracklist(rows=list(rows.values()))

    index = 0
    while index < len(samples):
        group = owner.get(samples[index].position)
        after = index + 1
        while after < len(samples) and owner.get(samples[after].position) is group:
            after += 1
        start = 0 if index == 0 else samples[index].position
        end = samples[after].position if after < len(samples) else listened_to
        row = rows[id(group)] if group else None
        if row:
            row.end = max(row.end, end)
        elif end - start >= min_unidentified:
            row = Row("unidentified", start, end)
            result.rows.append(row)
        result.segments.append(Segment(start, end, row))
        index = after

    result.rows.sort(key=lambda r: r.start)
    tracks = (r for r in result.rows if r.kind == "track")
    for number, row in enumerate(tracks, 1):
        row.number = number
    return result
