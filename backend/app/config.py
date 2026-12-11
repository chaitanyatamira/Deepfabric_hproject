"""Settings from environment variables, with defaults matching docker-compose.yml."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.engine import EngineConfig


@dataclass(frozen=True)
class Settings:
    database_url: str
    default_tz: str
    atp_horizon_days: int
    ai_provider: str = "anthropic"  # "anthropic" or "nvidia"
    ai_model: str = "claude-opus-5-5"
    ai_effort: str = "medium"  # Claude only
    nvidia_api_key: str | None = None
    replan_interval_minutes: int = 60  # background replan while the API runs; 0 = off

    @property
    def engine_config(self) -> EngineConfig:
        return EngineConfig(horizon_days=self.atp_horizon_days, default_tz=self.default_tz)


ENV_FILE = Path(__file__).resolve().parents[1] / ".env"  # backend/.env, ignored by git


def load_env_file(path: Path = ENV_FILE) -> None:
    """Read KEY=VALUE lines from backend/.env into the environment. Real environment variables win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


DEFAULT_MODEL = {"anthropic": "claude-opus-5-5", "nvidia": "nvidia/nemotron-3.5-super-vl-120b-a12b"}


@lru_cache
def get_settings() -> Settings:
    load_env_file()
    # AI_PROVIDER wins; otherwise an NVIDIA key in the environment selects NVIDIA.
    provider = (os.environ.get("AI_PROVIDER") or ("nvidia" if os.environ.get("NVIDIA_API_KEY") else "anthropic")).lower()
    if provider not in DEFAULT_MODEL:
        raise ValueError(f"AI_PROVIDER must be one of {sorted(DEFAULT_MODEL)}, not {provider!r}")
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "mysql+pymysql://tower:tower@127.0.0.1:3306/control_tower"
        ),
        default_tz=os.environ.get("DEFAULT_TZ", "UTC"),
        atp_horizon_days=int(os.environ.get("ATP_HORIZON_DAYS", "90")),
        ai_provider=provider,
        ai_model=os.environ.get("AI_MODEL") or DEFAULT_MODEL[provider],
        ai_effort=os.environ.get("AI_EFFORT", "medium"),
        nvidia_api_key=os.environ.get("NVIDIA_API_KEY") or None,
        replan_interval_minutes=int(os.environ.get("REPLAN_INTERVAL_MINUTES", "60")),
    )
