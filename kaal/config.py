"""Settings, read from the environment (and an optional .env file)."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

CLIP_SECONDS = 12


@dataclass(frozen=True)
class Config:
    audd_token: str = ""
    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = Path("data")
    sample_interval: int = 60
    clip_seconds: int = CLIP_SECONDS
    max_duration: int = 240 * 60
    ffmpeg: tuple = ("ffmpeg",)
    yt_dlp: tuple = (sys.executable, "-m", "yt_dlp")


def load_env_file(path=".env"):
    """Load KEY=VALUE lines. Variables that are already set win."""
    path = Path(path)
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _number(env, name, default, minimum):
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a whole number, got {raw!r}")
    if value < minimum:
        raise SystemExit(f"{name} must be at least {minimum}, got {value}")
    return value


def from_env(env=None):
    env = os.environ if env is None else env
    base = Config()
    return Config(
        audd_token=env.get("AUDD_API_TOKEN", "").strip(),
        host=env.get("KAAL_HOST", "").strip() or base.host,
        port=_number(env, "KAAL_PORT", base.port, 1),
        data_dir=Path(env.get("KAAL_DATA_DIR", "").strip() or base.data_dir),
        # Clips must not overlap their neighbours.
        sample_interval=_number(
            env, "KAAL_SAMPLE_INTERVAL", base.sample_interval, CLIP_SECONDS
        ),
        max_duration=_number(env, "KAAL_MAX_DURATION_MINUTES", 240, 1) * 60,
        ffmpeg=(env.get("KAAL_FFMPEG", "").strip() or "ffmpeg",),
        yt_dlp=(env["KAAL_YT_DLP"].strip(),)
        if env.get("KAAL_YT_DLP", "").strip()
        else base.yt_dlp,
    )
