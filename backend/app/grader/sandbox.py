"""Runs the harness on a submission, inside Docker when it is available."""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ..config import settings
from .runners import get_runner

RUNTIME_DIR = Path(__file__).parent / "runtime"
RUNNERS_DIR = Path(__file__).parent / "runners"


class SandboxError(RuntimeError):
    pass


@functools.lru_cache(maxsize=1)
def docker_available() -> bool:
    if settings.sandbox == "local":
        return False
    if not shutil.which("docker"):
        return False
    try:
        subprocess.run(["docker", "image", "inspect", settings.sandbox_image],
                       capture_output=True, timeout=15, check=True)
        return True
    except (subprocess.SubprocessError, OSError):
        return False


def sandbox_mode() -> str:
    if settings.sandbox == "docker" and not docker_available():
        return "unavailable"
    return "docker" if docker_available() else "local"


def _local_limits():  # pragma: no cover - runs in the child process
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024**2, 1024**2))


def run_harness(code: str, job: dict) -> dict:
    mode = sandbox_mode()
    if mode == "unavailable":
        raise SandboxError(
            f"SANDBOX=docker but the image '{settings.sandbox_image}' is not available. "
            f"Run: docker pull {settings.sandbox_image}")

    runner = get_runner(job.get("language", "python"))
    workdir = Path(tempfile.mkdtemp(prefix="fairgrade-"))
    try:
        shutil.copy(RUNTIME_DIR / "harness.py", workdir / "harness.py")
        shutil.copytree(RUNNERS_DIR, workdir / "runners",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (workdir / runner.filename).write_text(code, encoding="utf-8")
        os.chmod(workdir, 0o755)
        for path in workdir.rglob("*"):
            os.chmod(path, 0o755 if path.is_dir() else 0o644)

        if mode == "docker":
            cmd = [
                "docker", "run", "--rm", "-i",
                "--network", "none",
                "--memory", "768m", "--memory-swap", "768m",
                "--cpus", "1", "--pids-limit", "64",
                "--read-only", "--tmpfs", "/tmp:rw,size=16m",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--user", "65534:65534",
                "-v", f"{workdir}:/work:ro",
                settings.sandbox_image, "python", "-I", "/work/harness.py",
            ]
            kwargs = {}
        else:
            cmd = [sys.executable, "-I", str(workdir / "harness.py")]
            kwargs = {"cwd": str(workdir)}
            if os.name == "posix":
                kwargs["preexec_fn"] = _local_limits
        try:
            proc = subprocess.run(cmd, input=json.dumps(job), capture_output=True, text=True,
                                  timeout=settings.sandbox_timeout, **kwargs)
        except subprocess.TimeoutExpired:
            return {"fatal": {"kind": "timeout", "error": "Grading run exceeded the overall time limit"},
                    "tests": [], "growth": None, "sandbox": mode}
        lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        if not lines:
            raise SandboxError(f"Harness produced no report (exit {proc.returncode}): "
                               f"{proc.stderr.strip()[-500:]}")
        report = json.loads(lines[-1])
        report["sandbox"] = mode
        return report
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
