import pytest

from kaal.sampling import first_pass, second_pass
from kaal.tracklist import Sample, Track, build_tracklist, same_track

A, B, C = Track("Ana", "One"), Track("Ben", "Two"), Track("Cy", "Three")


def samples(*tracks, step=60, start=24):
    return [Sample(start + i * step, t) for i, t in enumerate(tracks)]


def outline(result):
    return [(r.track.title if r.track else None, r.start, r.end, r.hits) for r in result.rows]


@pytest.mark.parametrize("a, b", [
    (("Ana", "One (Original Mix)"), ("ana", "One")),
    (("Ana", "One (Extended Mix)"), ("Ana", "One - Radio Edit")),
    (("Ana", "One [Original]"), ("Ana", "One Extended Mix")),
    (("Ana", "One (2011 Remaster)"), ("Ana", "One - Remastered 2011")),
    (("Ana", "One (Ben Remix)"), ("Ana", "One - Ben Extended Remix")),
    (("Ana", "One (feat. Cy) [Ben Remix]"), ("Ana feat. Cy", "One (Ben Remix)")),
    (("Ana", "One ft. Cy (Ben Remix)"), ("Ana", "One (Ben Remix)")),
    (("Ana, Ben", "One"), ("Ben & Ana", "One")),
    (("Ana", "One"), ("Ana x Ben", "One")),
    (("Beyoncé", "Déjà Vu"), ("Beyonce", "Deja Vu")),
    (("Ana", "Don’t"), ("Ana", "Dont")),
    (("Ａｎａ", "Ｏｎｅ"), ("Ana", "One")),
    (("東京", "夜（Original Mix）"), ("東京", "夜")),
    (("Ana", "???"), ("Ana", "???")),
])
def test_same(a, b):
    assert same_track(Track(*a), Track(*b))


@pytest.mark.parametrize("a, b", [
    (("Ana", "One (Ben Remix)"), ("Ana", "One")),
    (("Ana", "One (Ben Remix)"), ("Ana", "One (Cy Remix)")),
    (("Ana", "One (Dub Mix)"), ("Ana", "One (Original Mix)")),
    (("Ana", "One"), ("Ben", "One")),
    (("東京", "夜"), ("東京", "朝")),
    (("सारा", "काली रात"), ("सारा", "काला रात")),  # differ only by a vowel sign
    (("歌手", "はは"), ("歌手", "ばば")),  # differ only by voicing marks
    (("Ana", "???"), ("Ana", "!!!")),
    (("Ana", "Extended"), ("Ana", "Original")),
])
def test_different(a, b):
    assert not same_track(Track(*a), Track(*b))


def test_isrc_decides_even_when_names_differ():
    assert same_track(Track("Ana", "One", "US-ABC-12-34567"), Track("アナ", "ワン", "USABC1234567"))
    assert same_track(Track("Ana", "One", "USABC1234567"), Track("Ana", "One", "GBXYZ1234567"))
    assert not same_track(None, None)


def test_merges_consecutive_hits_and_tolerates_a_short_gap():
    result = build_tracklist(samples(A, A, None, A, B, B), 384)
    assert outline(result) == [("One", 24, 264, 3), ("Two", 264, 384, 2)]
    assert [(s.start, s.end, s.row.number) for s in result.segments] == [(0, 264, 1), (264, 384, 2)]


def test_a_track_played_again_later_is_a_new_row():
    result = build_tracklist(samples(A, A, B, B, B, B, A, A), 504)
    assert [r.track.title for r in result.rows] == ["One", "Two", "One"]
    result = build_tracklist(samples(A, None, None, None, A), 324)
    assert [r.kind for r in result.rows] == ["track", "unidentified", "track"]


def test_blend_does_not_split_tracks():
    result = build_tracklist(samples(A, B, A, B, B), 324)
    assert [(r.track.title, r.hits) for r in result.rows] == [("One", 2), ("Two", 3)]
    assert [s.row.number for s in result.segments] == [1, 2, 1, 2]


def test_single_hits_are_possible():
    result = build_tracklist(samples(A, A, B, C, C), 324)
    assert [r.possible for r in result.rows] == [False, True, False]


def test_long_unmatched_stretches_become_rows_and_short_ones_do_not():
    result = build_tracklist(samples(None, None, A, A, None, B, B, None, None, None), 624)
    assert [(r.kind, r.start, r.end) for r in result.rows] == [
        ("unidentified", 0, 144), ("track", 144, 264), ("track", 324, 444), ("unidentified", 444, 624)]
    assert [r.number for r in result.rows] == [None, 1, 2, None]
    assert [s.row for s in result.segments if s.start == 264] == [None]


def test_unfinished_set_stops_where_listening_stopped():
    result = build_tracklist(samples(None, None), 7200)
    assert outline(result) == [(None, 0, 144, 0)]
    assert build_tracklist([], 7200).rows == []


def test_segments_cover_the_whole_set_without_overlap():
    result = build_tracklist(samples(A, None, B, A, None, None, C), 440)
    assert result.segments[0].start == 0 and result.segments[-1].end == 440
    assert all(a.end == b.start for a, b in zip(result.segments, result.segments[1:]))


def test_row_uses_the_most_common_name_and_fills_in_details():
    result = build_tracklist(samples(
        Track("Ana", "One (Original Mix)", "X1", song_link="https://s"), Track("Ana", "One"),
        Track("Ana", "One", label="L")), 204)
    assert result.rows[0].track == Track("Ana", "One", "X1", None, "L", "https://s")


def test_first_pass():
    assert first_pass(240, 60, 12) == [24, 84, 144, 204]
    assert first_pass(230, 60, 12) == [24, 84, 144, 204]
    assert first_pass(20, 60, 12) == [4]
    assert first_pass(12, 60, 12) == [0]
    assert first_pass(5, 60, 12) == []
    assert len(first_pass(7200, 60, 12)) == 120


def test_second_pass_skips_only_matching_neighbours():
    assert second_pass(samples(A, A, B, None, None, A), 12) == [114, 174, 234, 294]
    assert second_pass(samples(*[None] * 120), 12)[-1] < 7200
    assert len(second_pass(samples(*[None] * 120), 12)) == 119
    assert second_pass(samples(A, B, step=20), 12) == []
