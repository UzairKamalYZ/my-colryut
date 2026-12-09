"""Settings from the environment (and the repo-root .env). Every setting has a default."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def _default_data_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "colruyt-intel"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "colruyt-intel"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_file: Path
    place_id: int
    run_at: tuple[str, ...]
    timezone: str
    snapshot_retention_days: int
    port: int
    log_dir: Path
    lang: str
    host: str = "127.0.0.1"

    @property
    def receipts_dir(self) -> Path:
        return self.data_dir / "receipts"

    @classmethod
    def from_env(cls, load_env_file: bool = True) -> Settings:
        if load_env_file:
            load_dotenv(ROOT / ".env")
        env = os.environ.get
        data_dir = Path(env("COLRUYT_DATA_DIR") or _default_data_dir()).expanduser()
        db_file = Path(env("COLRUYT_DB_FILE") or data_dir / "colruyt.db").expanduser()
        run_at = tuple(t.strip() for t in (env("COLRUYT_RUN_AT") or "03:00").split(",") if t.strip())
        return cls(
            data_dir=data_dir,
            db_file=db_file,
            place_id=int(env("COLRUYT_PLACE_ID") or 474),
            run_at=run_at,
            timezone=env("COLRUYT_TIMEZONE") or "Europe/Brussels",
            snapshot_retention_days=int(env("COLRUYT_SNAPSHOT_RETENTION_DAYS") or 21),
            port=int(env("COLRUYT_PORT") or 8097),
            log_dir=Path(env("COLRUYT_LOG_DIR") or ROOT / "logs"),
            lang=env("COLRUYT_LANG") or "fr",
            host=env("COLRUYT_HOST") or "127.0.0.1",
        )
