"""SQLite storage. Every call uses its own short-lived connection, so the web
threads and the worker never share one."""

import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .tracklist import Sample, Track

SCHEMA = """
CREATE TABLE IF NOT EXISTS sets (
    id INTEGER PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    uploader TEXT NOT NULL,
    duration INTEGER NOT NULL,
    thumbnail TEXT,
    -- Kept per set, so changing the settings does not re-sample old sets.
    interval INTEGER NOT NULL,
    clip INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    error TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS samples (
    set_id INTEGER NOT NULL REFERENCES sets(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    pass INTEGER NOT NULL,
    hit INTEGER NOT NULL,
    artist TEXT, title TEXT, isrc TEXT, album TEXT, label TEXT, song_link TEXT,
    PRIMARY KEY (set_id, position)
);
"""

# queued -> fetching -> listening -> done | failed.
# waiting: no recognizer credentials yet; picked up once they are configured.
ACTIVE = ("queued", "fetching", "listening")


class Database:
    def __init__(self, path):
        self._path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self._path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    def add_set(self, info, interval, clip):
        """Store a set, or return the existing one with the same URL."""
        with self._connect() as db:
            db.execute(
                "INSERT INTO sets (slug, platform, url, title, uploader, duration, thumbnail,"
                " interval, clip) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (url) DO NOTHING",
                (secrets.token_hex(5), info.platform, info.url, info.title, info.uploader,
                 info.duration, info.thumbnail, interval, clip),
            )
            return db.execute("SELECT * FROM sets WHERE url = ?", (info.url,)).fetchone()

    def find_url(self, url):
        with self._connect() as db:
            return db.execute("SELECT * FROM sets WHERE url = ?", (url,)).fetchone()

    def get_set(self, slug):
        with self._connect() as db:
            return db.execute("SELECT * FROM sets WHERE slug = ?", (slug,)).fetchone()

    def recent_sets(self, limit=50):
        with self._connect() as db:
            return db.execute("SELECT * FROM sets ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def set_status(self, set_id, status, error=None):
        with self._connect() as db:
            db.execute("UPDATE sets SET status = ?, error = ? WHERE id = ?",
                       (status, error, set_id))

    def next_queued(self):
        with self._connect() as db:
            return db.execute(
                "SELECT * FROM sets WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()

    def queued_ahead(self, set_id):
        with self._connect() as db:
            return db.execute(
                "SELECT COUNT(*) FROM sets WHERE id != ? AND (status IN ('fetching', 'listening')"
                " OR (status = 'queued' AND id < ?))", (set_id, set_id)).fetchone()[0]

    def retry(self, set_id):
        """Queue a failed set again. True if it was failed."""
        with self._connect() as db:
            return db.execute(
                "UPDATE sets SET status = 'queued', error = NULL"
                " WHERE id = ? AND status = 'failed'", (set_id,)).rowcount == 1

    def requeue_unfinished(self, recognizer_ready):
        states = ["fetching", "listening"] + (["waiting"] if recognizer_ready else [])
        marks = ",".join("?" * len(states))
        with self._connect() as db:
            db.execute(f"UPDATE sets SET status = 'queued' WHERE status IN ({marks})", states)

    def save_sample(self, set_id, position, number, track):
        values = (
            (track.artist, track.title, track.isrc, track.album, track.label, track.song_link)
            if track else (None,) * 6
        )
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO samples (set_id, position, pass, hit, artist, title, isrc,"
                " album, label, song_link) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (set_id, position, number, int(track is not None), *values),
            )

    def samples(self, set_id, number=None):
        """Samples in order, optionally of one pass."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM samples WHERE set_id = ? AND (? IS NULL OR pass = ?)"
                " ORDER BY position", (set_id, number, number)).fetchall()
        return [
            Sample(r["position"], Track(r["artist"], r["title"], r["isrc"], r["album"],
                                        r["label"], r["song_link"]) if r["hit"] else None)
            for r in rows
        ]
