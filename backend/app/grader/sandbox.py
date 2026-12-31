"""Runs the harness on a submission, inside Docker when it is available."""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from ..config import settings
from .runners import get_runner

RUNTIME_DIR = Path(__file__).parent / "runtime"
RUNNERS_DIR = Path(__file__).parent / "runners"
CONTAINER_LABEL = "fairgrade=1"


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


def _remove_container(name: str) -> None:
    """Force-remove a named Docker container; ignore errors if it already exited."""
    if not shutil.which("docker"):
        return
    try:
        subprocess.run(
            ["docker", "rm", "-f", name],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (subprocess.SubprocessError, OSError):
        pass


def cleanup_leftover_containers() -> int:
    """Remove any leftover containers carrying the FairGrade label."""
    if not shutil.which("docker"):
        return 0
    try:
        listed = subprocess.run(
            ["docker", "ps", "-aq", "--filter", f"label={CONTAINER_LABEL}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if listed.returncode != 0:
            return 0
        ids = [cid.strip() for cid in listed.stdout.splitlines() if cid.strip()]
        if not ids:
            return 0
        subprocess.run(
            ["docker", "rm", "-f", *ids],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return len(ids)
    except (subprocess.SubprocessError, OSError):
        return 0


def _run_in_sandbox(
    workdir: Path,
    entrypoint: str,
    job: dict,
    timeout: float,
    mode: str,
    needs_exec_tmp: bool = False,
) -> dict:
    os.chmod(workdir, 0o755)
    for path in workdir.rglob("*"):
        os.chmod(path, 0o755 if path.is_dir() else 0o644)

    tmpfs_spec = "/tmp:rw,exec,size=64m" if needs_exec_tmp else "/tmp:rw,size=16m"
    container_name: str | None = None
    if mode == "docker":
        container_name = f"fairgrade-{uuid.uuid4().hex}"
        cmd = [
            "docker", "run", "--rm", "-i",
            "--name", container_name,
            "--label", CONTAINER_LABEL,
            "--network", "none",
            "--memory", "768m", "--memory-swap", "768m",
            "--cpus", "1", "--pids-limit", "64",
            "--read-only", "--tmpfs", tmpfs_spec,
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "65534:65534",
            "-v", f"{workdir}:/work:ro",
            settings.sandbox_image, "python", "-I", f"/work/{entrypoint}",
        ]
        kwargs = {}
    else:
        cmd = [sys.executable, "-I", str(workdir / entrypoint)]
        kwargs = {"cwd": str(workdir)}
        if os.name == "posix":
            kwargs["preexec_fn"] = _local_limits
    try:
        proc = subprocess.run(cmd, input=json.dumps(job), capture_output=True, text=True,
                              timeout=timeout, **kwargs)
    except subprocess.TimeoutExpired:
        if container_name is not None:
            _remove_container(container_name)
        return {"fatal": {"kind": "timeout", "error": "Sandbox run exceeded the overall time limit"},
                "tests": [], "growth": None, "sandbox": mode}
    except Exception:
        if container_name is not None:
            _remove_container(container_name)
        raise
    if container_name is not None and proc.returncode != 0:
        _remove_container(container_name)
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    if not lines:
        if container_name is not None:
            _remove_container(container_name)
        raise SandboxError(f"Harness produced no report (exit {proc.returncode}): "
                           f"{proc.stderr.strip()[-500:]}")
    report = json.loads(lines[-1])
    report["sandbox"] = mode
    return report


def run_harness(code: str, job: dict) -> dict:
    mode = sandbox_mode()
    if mode == "unavailable":
        raise SandboxError(
            f"SANDBOX=docker but the image '{settings.sandbox_image}' is not available. "
            f"Run: docker build -t {settings.sandbox_image} sandbox")

    runner = get_runner(job.get("language", "python"))
    workdir = Path(tempfile.mkdtemp(prefix="fairgrade-"))
    try:
        shutil.copy(RUNTIME_DIR / "harness.py", workdir / "harness.py")
        shutil.copytree(RUNNERS_DIR, workdir / "runners",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (workdir / runner.filename).write_text(code, encoding="utf-8")
        return _run_in_sandbox(
            workdir, "harness.py", job, settings.sandbox_timeout, mode,
            needs_exec_tmp=runner.needs_exec_tmp,
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def verify_timeout_for_mode(mode: str) -> float:
    if settings.verify_timeout is not None:
        return settings.verify_timeout
    return 180.0 if mode == "docker" else 300.0


def run_verify(reference_code: str, brute_code: str, job: dict) -> dict:
    """Run G1-G6 verification gates inside the sandbox."""
    mode = sandbox_mode()
    if mode == "unavailable":
        raise SandboxError(
            f"SANDBOX=docker but the image '{settings.sandbox_image}' is not available. "
            f"Run: docker build -t {settings.sandbox_image} sandbox")

    workdir = Path(tempfile.mkdtemp(prefix="fairgrade-verify-"))
    try:
        shutil.copy(RUNTIME_DIR / "harness.py", workdir / "harness.py")
        shutil.copy(RUNTIME_DIR / "verify_harness.py", workdir / "verify_harness.py")
        shutil.copytree(RUNNERS_DIR, workdir / "runners",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (workdir / "reference.py").write_text(reference_code or "", encoding="utf-8")
        (workdir / "brute.py").write_text(brute_code or "", encoding="utf-8")
        timeout = verify_timeout_for_mode(mode)
        return _run_in_sandbox(workdir, "verify_harness.py", job, timeout, mode)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
