"""Settings read from environment variables (or a .env file in backend/)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv() -> None:
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Weights:
    correctness: float = 4.0
    efficiency: float = 3.0
    logic: float = 3.0

    @property
    def total(self) -> float:
        return self.correctness + self.efficiency + self.logic


@dataclass(frozen=True)
class Settings:
    openai_api_key: str = field(default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""))
    openai_model: str = field(default_factory=lambda: os.environ.get("OPENAI_MODEL", "gpt-5-mini"))
    openai_temperature: str = field(default_factory=lambda: os.environ.get("OPENAI_TEMPERATURE", ""))
    # auto: Docker if the image is present, else local subprocess. docker: require Docker. local: never Docker.
    sandbox: str = field(default_factory=lambda: os.environ.get("SANDBOX", "auto").lower())
    sandbox_image: str = field(default_factory=lambda: os.environ.get("SANDBOX_IMAGE", "python:3.12-slim"))
    sandbox_timeout: float = field(default_factory=lambda: _float("SANDBOX_TIMEOUT", 60))
    # A repair counts as a "small slip" only if it changes at most this share of tokens.
    minor_repair_max_ratio: float = field(default_factory=lambda: _float("MINOR_REPAIR_MAX_RATIO", 0.12))
    weights: Weights = field(default_factory=lambda: Weights(
        correctness=_float("WEIGHT_CORRECTNESS", 4.0),
        efficiency=_float("WEIGHT_EFFICIENCY", 3.0),
        logic=_float("WEIGHT_LOGIC", 3.0),
    ))
    cors_origins: tuple[str, ...] = field(default_factory=lambda: tuple(
        o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()))


settings = Settings()
