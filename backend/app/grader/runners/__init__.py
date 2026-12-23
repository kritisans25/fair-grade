"""Language runner registry."""
from __future__ import annotations

from .base import CompileError, Runner
from .python import PythonRunner

RUNNERS: dict[str, Runner] = {
    "python": PythonRunner(),
}


def get_runner(language: str = "python") -> Runner:
    """Return the Runner for `language` or raise KeyError if unsupported."""
    if language not in RUNNERS:
        raise KeyError(f"Unsupported language: {language}")
    return RUNNERS[language]


__all__ = ["CompileError", "Runner", "PythonRunner", "RUNNERS", "get_runner"]

