"""Choosing which moments of a set to listen to."""

from .tracklist import same_track


def first_pass(duration, interval, clip):
    """One clip in the middle of every interval; at least one for short sets."""
    offset = max(0, (interval - clip) // 2)
    positions = list(range(offset, max(0, int(duration) - clip) + 1, interval))
    if not positions and duration >= clip:
        positions = [max(0, (int(duration) - clip) // 2)]
    return positions


def second_pass(first_samples, clip):
    """A clip midway between neighbours that are not the same matched track."""
    ordered = sorted(first_samples, key=lambda s: s.position)
    positions = []
    for a, b in zip(ordered, ordered[1:]):
        middle = (a.position + b.position) // 2
        if middle - a.position >= clip and not same_track(a.track, b.track):
            positions.append(middle)
    return positions
