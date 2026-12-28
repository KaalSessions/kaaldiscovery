import pytest

from kaal import urls


@pytest.mark.parametrize("raw, expected", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1&t=5", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
    ("https://youtu.be/dQw4w9WgXcQ?si=x", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
    ("https://m.youtube.com/live/dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
    (" https://SoundCloud.com/dj/set-1?utm_source=x#t=1 ", "https://soundcloud.com/dj/set-1"),
    ("https://m.soundcloud.com/dj/set-1/s-AbC", "https://soundcloud.com/dj/set-1/s-AbC"),
    ("https://on.soundcloud.com/AbC123", "https://on.soundcloud.com/AbC123"),
    ("https://www.mixcloud.com/dj/show", "https://www.mixcloud.com/dj/show/"),
])
def test_accepts_and_cleans(raw, expected):
    assert urls.parse_set_url(raw)[1] == expected


@pytest.mark.parametrize("raw", [
    "", None, "hello", "http://soundcloud.com/a/b", "ftp://soundcloud.com/a/b",
    "https://example.com/a/b", "https://soundcloud.com.evil.com/a/b",
    "https://evil.com/https://soundcloud.com/a/b", "https://soundcloud.com@evil.com/a/b",
    "https://user:pw@soundcloud.com/a/b", "https://soundcloud.com:8080/a/b",
    "https://soundcloud.com:x/a/b", "https://soundcloud.com/a/b;rm -rf", "https://[::1",
    "https://soundcloud.com/a/../b", "https://soundcloud.com/a/$(id)", "--exec=id",
    "https://www.youtube.com/watch?v=short", "https://www.youtube.com/", "https://youtu.be/",
    "https://soundcloud.com/a/b/c", "https://soundcloud.com/a\n/b",
])
def test_rejects(raw):
    with pytest.raises(urls.InvalidURL):
        urls.parse_set_url(raw)


@pytest.mark.parametrize("raw", [
    "https://www.youtube.com/playlist?list=PL1", "https://www.youtube.com/@dj",
    "https://soundcloud.com/dj/sets/best", "https://soundcloud.com/dj",
    "https://www.mixcloud.com/dj/playlists/best/", "https://www.mixcloud.com/dj/",
])
def test_playlists_get_their_own_message(raw):
    with pytest.raises(urls.InvalidURL, match="playlist"):
        urls.parse_set_url(raw)


def test_moment_links():
    assert urls.moment_url("youtube", "https://www.youtube.com/watch?v=x", 3723).endswith("v=x&t=3723s")
    assert urls.moment_url("soundcloud", "https://soundcloud.com/a/b", 3723).endswith("/b#t=1:02:03")
    assert urls.moment_url("mixcloud", "https://www.mixcloud.com/a/b/", 5) is None


def test_store_links_are_encoded():
    links = dict(urls.store_links("A & B", "Ça/va? #1"))
    query = "A%20%26%20B%20%C3%87a%2Fva%3F%20%231"
    assert links == {
        "Beatport": f"https://www.beatport.com/search?q={query}",
        "Bandcamp": f"https://bandcamp.com/search?q={query}&item_type=t",
        "Traxsource": f"https://www.traxsource.com/search?term={query}",
    }


def test_only_https_links_from_metadata():
    assert urls.https_or_none("https://lis.tn/x") == "https://lis.tn/x"
    for bad in ("javascript:alert(1)", "http://lis.tn/x", "https://", None, 5, "https://[x"):
        assert urls.https_or_none(bad) is None
