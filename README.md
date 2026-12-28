# Kaal Discovery

Paste a SoundCloud, Mixcloud or YouTube link to a DJ set. The app listens through the whole set, recognizes the tracks, and publishes a timestamped tracklist with links to find each one on Beatport, Bandcamp and Traxsource.

This is a first version. It has no user accounts, likes or file uploads.

## Run it

### In the browser, with nothing installed

1. On GitHub, open **Code > Codespaces** for this branch and create a codespace. It installs what the app needs.
2. Copy `.env.example` to `.env` and add your AudD token (see below).
3. Run `python -m kaal` in the codespace terminal and open the forwarded port 8000.

YouTube in particular often refuses requests from cloud servers. When that happens the app says so and does not try to get around it.

### On a computer or server

You need Python 3.11 or newer and [ffmpeg](https://ffmpeg.org/).

```bash
pip install -r requirements.txt
```

```bash
cp .env.example .env
```

```bash
python -m kaal
```

Then open http://127.0.0.1:8000. Set `KAAL_HOST=0.0.0.0` to accept connections from other machines.

`yt-dlp` comes with the requirements. Update it when a site stops working: `pip install -U "yt-dlp[default,deno,curl-cffi]"`.

### Demo without a token

This shows the pages with generated audio. It contacts no outside service.

```bash
pip install -r requirements-dev.txt
```

```bash
python -m tests.demo
```

## The AudD token

Tracks are recognized by [AudD](https://audd.io/). Create a token at https://dashboard.audd.io/ and put it in `.env`:

```
AUDD_API_TOKEN=your-token
```

`.env` is ignored by git. This repository is public, so never commit a token.

Without a token the app still starts. Links can be added, and they wait until you set the token and restart.

AudD's docs also describe a public token, `test`, limited to 10 requests a day. That is enough to try a set of about 5 minutes.

## Cost per set

AudD counts one request per clip. The app takes one 12-second clip per minute, then one more between neighbouring clips that are not the same track.

| Set length | Requests |
| --- | --- |
| 1 hour | 60 to 119 |
| 2 hours | 120 to 239 |
| 4 hours | 240 to 479 |

AudD plans start at $5 a month with 1,000 requests, and the first 300 requests are free within 14 days of signup. Check [AudD's site](https://audd.io/) for current prices. The free requests cover at least one 2-hour set, and 1,000 requests cover about 4 to 8. AudD's docs say requests beyond a plan's allowance are normally billed on top, not blocked, so watch your usage.

Every result is saved as it arrives. A set that stops, or a restart of the app, continues without paying again for finished clips. The one exception is a clip that was being recognized at that moment.

**Anyone who can open the app can spend your requests.** There are no accounts or rate limits yet, so put it behind a login before you share its address.

## Settings

Set these in `.env` or the environment.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AUDD_API_TOKEN` | none | AudD token |
| `KAAL_SAMPLE_INTERVAL` | `60` | Seconds between clips in the first pass, at least 12. Lower finds more and costs more |
| `KAAL_MAX_DURATION_MINUTES` | `240` | Longest set accepted |
| `KAAL_DATA_DIR` | `data` | Database, and audio while a set is processed |
| `KAAL_HOST`, `KAAL_PORT` | `127.0.0.1`, `8000` | Where the app listens |
| `KAAL_FFMPEG`, `KAAL_YT_DLP` | `ffmpeg`, the installed module | Programs to use |

## Known limits

- **Terms of the sites.** YouTube, SoundCloud and Mixcloud terms generally restrict downloading audio. The app deletes the audio after each set, but that does not settle the question. Resolve it before a public launch.
- **Missing tracks.** Unreleased tracks, bootlegs, and heavily pitched or layered sections may not match. Longer stretches without a match are shown as "Unidentified".
- **Uncertain tracks.** A track heard in only one clip is marked "Possible match". It may be wrong.
- **Times are approximate.** They show where a track was first heard, which can be up to a minute after it comes in.
- **Store links are searches.** The track may not be sold in every store.
- **No jump links for Mixcloud.** Times there are plain text.
- **One process.** Sets are processed one at a time. Do not run two copies on the same data directory, or they will pay for the same clips twice.

## Tests

```bash
python -m pytest
```

The tests cut generated audio with the real ffmpeg and use a fake recognizer. They never contact AudD or the music sites.

## How it is put together

| File | Job |
| --- | --- |
| `kaal/urls.py` | Checks set links, builds store and timestamp links |
| `kaal/media.py` | Runs yt-dlp and ffmpeg |
| `kaal/sampling.py` | Chooses which moments to listen to |
| `kaal/recognizer.py` | `Recognizer` interface and the AudD provider |
| `kaal/tracklist.py` | Turns clip results into a tracklist (pure functions) |
| `kaal/worker.py` | Background worker, resume |
| `kaal/db.py` | SQLite storage |
| `kaal/web.py` | Pages |

The bundled Anton and Archivo fonts are under the SIL Open Font License, see the license files in `kaal/static/`. The eclipse in `kaal/static/eclipse.svg` is a drawing inspired by the Kaal logo, not the logo itself. Replace that file to change it everywhere.
