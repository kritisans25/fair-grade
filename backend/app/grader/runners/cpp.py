"""C++17 language runner."""
from __future__ import annotations

import os
import re

from .base import CompileError, Runner

_LINE_RE = re.compile(r"(?:^|[/\\])solution\.cpp:(\d+)(?::\d+)?:\s*(?:fatal )?error:", re.MULTILINE)
_FALLBACK_LINE_RE = re.compile(r":(\d+)(?::\d+)?:\s*(?:fatal )?error:")
_MAX_ERROR_LINES = 10


class CppRunner(Runner):
    """Compiles C++17 submissions with `g++ -O2 -std=c++17` and runs the binary."""

    id = "cpp"
    filename = "solution.cpp"
    noop_code = "int main() { return 0; }\n"
    compile_timeout = 15.0
    needs_exec_tmp = True

    def compile_command(self, source_path: str, build_dir: str) -> list[str]:
        binary_path = os.path.join(build_dir, "solution")
        return ["g++", "-O2", "-std=c++17", source_path, "-o", binary_path]

    def run_command(self, source_path: str, build_dir: str) -> list[str]:
        return [os.path.join(build_dir, "solution")]

    def detect_compile_error(self, returncode: int, stdout: str, stderr: str) -> CompileError | None:
        if returncode == 0:
            return None
        text = (stderr or stdout).strip()
        if not text:
            return CompileError(message=f"Compilation failed (exit {returncode})")
        lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
        snippet = "\n".join(lines[:_MAX_ERROR_LINES])
        match = _LINE_RE.search(text) or _FALLBACK_LINE_RE.search(text)
        line_no = int(match.group(1)) if match else None
        return CompileError(message=snippet, line=line_no)
