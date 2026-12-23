"""Python 3 language runner."""
from __future__ import annotations

import os
import re
import shutil
import sys

from .base import CompileError, Runner

_LINE_RE = re.compile(r"\bline\s+(\d+)\b")
_COMPILE_SNIPPET = (
    "import py_compile, sys\n"
    "try:\n"
    "    py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)\n"
    "except py_compile.PyCompileError as e:\n"
    "    sys.stderr.write(e.msg + '\\n')\n"
    "    sys.exit(1)\n"
)


def _python_exe() -> str:
    # On POSIX (including Docker), prefer `python3`; on Windows `python3` may be a Store stub.
    if os.name != "nt" and shutil.which("python3"):
        return "python3"
    return sys.executable


class PythonRunner(Runner):
    """Runs Python submissions with `python3 -I` after a `py_compile` check."""

    id = "python"
    filename = "solution.py"
    noop_code = "pass\n"

    def compile_command(self, source_path: str, build_dir: str) -> list[str]:
        pyc_path = os.path.join(build_dir, "solution.pyc")
        return [_python_exe(), "-I", "-c", _COMPILE_SNIPPET, source_path, pyc_path]

    def run_command(self, source_path: str, build_dir: str) -> list[str]:
        exe = _python_exe()
        if os.name == "nt":
            # Ensure UTF-8 stdin/stdout on Windows even with -I (which ignores PYTHONUTF8).
            return [exe, "-I", "-X", "utf8", source_path]
        return [exe, "-I", source_path]

    def detect_compile_error(self, returncode: int, stdout: str, stderr: str) -> CompileError | None:
        if returncode == 0:
            return None
        text = (stderr or stdout).strip()
        if not text:
            return CompileError(message=f"Syntax check failed (exit {returncode})")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        headline = lines[-1] if lines else text
        match = _LINE_RE.search(text)
        line_no = int(match.group(1)) if match else None
        if line_no is not None and f"line {line_no}" not in headline:
            message = f"{headline} (line {line_no})"
        else:
            message = headline
        return CompileError(message=message, line=line_no)
