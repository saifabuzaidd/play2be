"""Runtime configuration for the Play2Be backend.

Secrets (GEMINI_API_KEY) are read from the process environment or from
``services/backend-api/.env``. They are never sent to the browser.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

try:  # python-dotenv is optional at import time so tests never need a .env file.
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None  # type: ignore[assignment]

SERVICE_DIR = Path(__file__).resolve().parents[2]  # services/backend-api
APP_DIR = SERVICE_DIR / "app"
REPO_ROOT = SERVICE_DIR.parents[1]


def _path_from_env(name: str, default: Path) -> Path:
    raw = os.getenv(name, "").strip()
    return Path(raw).expanduser().resolve() if raw else default


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_sec: float = 90.0
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    data_dir: Path = field(default=SERVICE_DIR / "data")
    contracts_dir: Path = field(default=REPO_ROOT / "packages" / "contracts")
    dashboard_dir: Path = field(default=REPO_ROOT / "apps" / "teacher-dashboard")
    prompt_path: Path = field(default=APP_DIR / "prompts" / "quest_master_prompt.txt")
    sample_quest_path: Path = field(default=APP_DIR / "data" / "sample_quest.json")
    cors_origins: tuple[str, ...] = ("*",)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "play2be.db"

    @property
    def archive_dir(self) -> Path:
        return self.data_dir / "tasks_archive"

    @property
    def gemini_enabled(self) -> bool:
        return bool(self.gemini_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    if load_dotenv is not None:
        load_dotenv(SERVICE_DIR / ".env", override=False)
    origins = tuple(o.strip() for o in os.getenv("PLAY2BE_CORS_ORIGINS", "*").split(",") if o.strip())
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash",
        gemini_timeout_sec=float(os.getenv("GEMINI_TIMEOUT_SEC", "90")),
        data_dir=_path_from_env("PLAY2BE_DATA_DIR", SERVICE_DIR / "data"),
        contracts_dir=_path_from_env("PLAY2BE_CONTRACTS_DIR", REPO_ROOT / "packages" / "contracts"),
        dashboard_dir=_path_from_env("PLAY2BE_DASHBOARD_DIR", REPO_ROOT / "apps" / "teacher-dashboard"),
        cors_origins=origins or ("*",),
    )
