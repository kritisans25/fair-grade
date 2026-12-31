"""Language runner interface for compiling and executing student submissions.

Must remain stdlib-only so it can run inside the sandbox container alongside harness.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class CompileError:
    """Structured compilation / syntax error reported by a Runner."""

    message: str
    line: int | None = None


class Runner(ABC):
    """Describes how to compile and execute programs for one language."""

    id: str
    filename: str
    noop_code: str
    compile_timeout: float = 15.0
    needs_exec_tmp: bool = False

    def compile_command(self, source_path: str, build_dir: str) -> list[str] | None:
        """Return the compile command, or None if the language has no compile step."""
        return None

    @abstractmethod
    def run_command(self, source_path: str, build_dir: str) -> list[str]:
        """Return the command to run one execution of the program."""

    def detect_compile_error(self, returncode: int, stdout: str, stderr: str) -> CompileError | None:
        """Return a CompileError when compilation fails, or None on success."""
        if returncode == 0:
            return None
        text = (stderr or stdout).strip() or f"Compilation failed (exit {returncode})"
        return CompileError(message=text)

