"""Settings read from environment variables (or a .env file in backend/)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_file = BACKEND_DIR / ".env"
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


def _optional_float(name: str) -> float | None:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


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
    openai_model: str = field(default_factory=lambda: os.environ.get("OPENAI_MODEL", "gpt-6.1-terra"))
    openai_temperature: str = field(default_factory=lambda: os.environ.get("OPENAI_TEMPERATURE", ""))
    # Database URL: SQLite file in backend/ by default; set postgresql+... for Postgres.
    database_url: str = field(
        default_factory=lambda: os.environ.get("DATABASE_URL")
        or f"sqlite:///{(BACKEND_DIR / 'fairgrade.db').as_posix()}"
    )
    # Signing secret for session cookies; required outside tests.
    session_secret: str = field(default_factory=lambda: os.environ.get("SESSION_SECRET", ""))
    cookie_secure: bool = field(default_factory=lambda: _bool("COOKIE_SECURE", False))
    demo_email: str = field(default_factory=lambda: os.environ.get("DEMO_EMAIL", "demo@fairgrade.local"))
    demo_password: str = field(default_factory=lambda: os.environ.get("DEMO_PASSWORD", "demo-recruiter-pass"))
    demo_name: str = field(default_factory=lambda: os.environ.get("DEMO_NAME", "Demo Recruiter"))
    # Background grading workers and expired-attempt sweep interval.
    grading_workers: int = field(default_factory=lambda: max(1, _int("GRADING_WORKERS", 2)))
    sweep_interval_seconds: float = field(default_factory=lambda: max(1.0, _float("SWEEP_INTERVAL_SECONDS", 30.0)))
    # auto: Docker if the image is present, else local subprocess. docker: require Docker. local: never Docker.
    sandbox: str = field(default_factory=lambda: os.environ.get("SANDBOX", "auto").lower())
    sandbox_image: str = field(default_factory=lambda: os.environ.get("SANDBOX_IMAGE", "fairgrade-sandbox"))
    sandbox_timeout: float = field(default_factory=lambda: _float("SANDBOX_TIMEOUT", 60))
    # Default in sandbox.py: 180s in Docker, 300s in local mode.
    verify_timeout: float | None = field(default_factory=lambda: _optional_float("VERIFY_TIMEOUT"))
    cross_check_count: int = field(default_factory=lambda: _int("CROSS_CHECK_COUNT", 300))
    checker_strictness_count: int = field(default_factory=lambda: _int("CHECKER_STRICTNESS_COUNT", 20))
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
