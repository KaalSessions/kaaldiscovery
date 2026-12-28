"""Pages and the small amount of HTTP around them."""

import threading
from collections import Counter

from flask import Flask, abort, redirect, render_template, request, url_for

from . import urls
from .config import Config
from .db import ACTIVE, Database
from .media import Media, MediaError
from .recognizer import AudD
from .sampling import first_pass, second_pass
from .tracklist import build_tracklist
from .worker import Worker

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; "
    "font-src 'self'; img-src 'self' https:; connect-src 'self'; form-action 'self'; "
    "base-uri 'none'; frame-ancestors 'self'"
)


def create_app(config=None, media=None, recognizer=None, start_worker=True):
    config = config or Config()
    media = media or Media(config)
    recognizer = recognizer or AudD(config.audd_token)
    db = Database(config.data_dir / "kaal.db")
    worker = Worker(db, media, recognizer, config.data_dir / "tmp")
    # Each check runs yt-dlp, so only a few may run at once.
    checks = threading.BoundedSemaphore(3)

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    app.extensions["kaal"] = {"db": db, "worker": worker}
    app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True
    app.jinja_env.filters["clock"] = urls.clock
    app.jinja_env.globals.update(
        store_links=urls.store_links, moment_url=urls.moment_url, recognizer=recognizer,
        max_length=length_in_words(config.max_duration),
    )

    def tracklist_for(row):
        return build_tracklist(db.samples(row["id"]), row["duration"], row["interval"])

    def set_view(row):
        first = first_pass(row["duration"], row["interval"], row["clip"])
        counts = Counter(first=len(db.samples(row["id"], 1)), second=len(db.samples(row["id"], 2)))
        refining = counts["first"] >= len(first)
        return {
            "set": row,
            "active": row["status"] in ACTIVE,
            "tracklist": tracklist_for(row),
            "ticks": ticks(row["duration"]),
            "ahead": db.queued_ahead(row["id"]) if row["status"] == "queued" else 0,
            "refining": refining,
            "finished": counts["second"] if refining else counts["first"],
            "planned": len(second_pass(db.samples(row["id"], 1), row["clip"]))
            if refining else len(first),
        }

    def home(error=None, value="", status=200):
        sets = [(row, tracklist_for(row)) for row in db.recent_sets()]
        return render_template("home.html", sets=sets, error=error, value=value,
                               active_states=ACTIVE), status

    @app.before_request
    def refuse_other_sites():
        # A form on another site must not be able to spend recognition requests.
        if request.method == "POST" and request.headers.get("Sec-Fetch-Site") == "cross-site":
            abort(403)

    @app.after_request
    def headers(response):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    @app.get("/")
    def index():
        return home()

    @app.post("/sets")
    def submit():
        raw = request.form.get("url", "")[:2000]
        try:
            _, url = urls.parse_set_url(raw)
        except urls.InvalidURL as error:
            return home(str(error), raw, 400)
        row = db.find_url(url)
        if row is None:
            if not checks.acquire(blocking=False):
                return home("Several links are being checked right now. Try again in a moment.",
                            raw, 503)
            try:
                info = media.probe(url)
            except MediaError as error:
                return home(str(error), raw, 422)
            finally:
                checks.release()
            row = db.add_set(info, config.sample_interval, config.clip_seconds)
            worker.wake()
        return redirect(url_for("show", slug=row["slug"]), 303)

    def find(slug):
        return db.get_set(slug) or abort(404)

    @app.get("/sets/<slug>")
    def show(slug):
        return render_template("set.html", **set_view(find(slug)))

    @app.get("/sets/<slug>/live")
    def live(slug):
        """The changing part of the set page, polled while a set is processed."""
        response = app.make_response(render_template("_live.html", **set_view(find(slug))))
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/sets/<slug>/retry")
    def retry(slug):
        row = find(slug)
        if db.retry(row["id"]):
            worker.wake()
        return redirect(url_for("show", slug=slug), 303)

    @app.errorhandler(404)
    def missing(_):
        return render_template("missing.html"), 404

    if start_worker:
        worker.start()
    return app


def length_in_words(seconds):
    hours, minutes = seconds / 3600, seconds // 60
    if hours >= 1 and hours.is_integer():
        return f"{int(hours)} hour{'' if hours == 1 else 's'}"
    return f"{minutes} minute{'' if minutes == 1 else 's'}"


def ticks(duration):
    """Times to print along the timeline: at most seven, evenly spaced."""
    step = next((m * 60 for m in (1, 2, 5, 10, 15, 30, 60, 120) if duration / (m * 60) <= 7),
                240 * 60)
    # Leave room at the end for the total length.
    return [t for t in range(0, int(duration), step) if duration - t > step * 0.6 or t == 0]
