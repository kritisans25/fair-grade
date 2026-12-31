"""Java 17 language runner."""
from __future__ import annotations

import os
import re

from .base import CompileError, Runner

_LINE_RE = re.compile(r"(?:^|[/\\])Main\.java:(\d+):\s*error:", re.MULTILINE)
_FALLBACK_LINE_RE = re.compile(r":(\d+):\s*error:")
_MAX_ERROR_LINES = 10


class JavaRunner(Runner):
    """Compiles Java submissions (class `Main`) with `javac` and runs on JDK 17."""

    id = "java"
    filename = "Main.java"
    noop_code = "public class Main { public static void main(String[] args) {} }\n"
    compile_timeout = 20.0
    needs_exec_tmp = True

    def compile_command(self, source_path: str, build_dir: str) -> list[str]:
        return [
            "javac",
            "-J-XX:+UseSerialGC",
            "-J-XX:ActiveProcessorCount=1",
            "-J-Xmx256m",
            "-J-Djava.io.tmpdir=/tmp",
            "-encoding", "UTF-8",
            "-d", build_dir,
            source_path,
        ]

    def run_command(self, source_path: str, build_dir: str) -> list[str]:
        return [
            "java",
            "-XX:+UseSerialGC",
            "-XX:ActiveProcessorCount=1",
            "-XX:ParallelGCThreads=1",
            "-XX:ConcGCThreads=1",
            "-Xmx256m",
            "-XX:MaxMetaspaceSize=128m",
            "-XX:ReservedCodeCacheSize=64m",
            "-Xss64m",
            "-Djava.io.tmpdir=/tmp",
            "-Dfile.encoding=UTF-8",
            "-cp", build_dir,
            "Main",
        ]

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
