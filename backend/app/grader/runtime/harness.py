"""Trusted side of the sandbox.

Reads a job (JSON on stdin), compiles/checks syntax via the language runner,
runs the student's program on stdin for each test, checks stdout, measures
running time (minus process start-up cost) as input size grows, and prints one
JSON report on stdout. Stdlib only; must run on the sandbox image's Python (3.10+).
"""
from __future__ import annotations

import json
import math
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

if os.name == "nt":
    import ctypes

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    from runners import get_runner
except ImportError:
    from ..runners import get_runner

MAX_OUTPUT_BYTES = 1024 * 1024  # 1 MiB stdout cap per run
MAX_STDERR_BYTES = 64 * 1024    # 64 KiB stderr cap for error diagnostics
USE_WAIT4 = os.name == "posix" and hasattr(os, "wait4")
REF_STOP_SECONDS = 0.25
STU_MAX_SECONDS = 2.0


def _create_win_job():
    if os.name != "nt":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.AssignProcessToJobObject.restype = ctypes.c_int
    k32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    k32.TerminateJobObject.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int
    return k32, k32.CreateJobObjectW(None, None)


def _kill_tree(proc: subprocess.Popen, win_job=None) -> None:
    """Terminate the student process and any children it spawned."""
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    elif win_job is not None:
        k32, handle = win_job
        if handle:
            k32.TerminateJobObject(handle, 1)
    try:
        proc.kill()
    except OSError:
        pass


def _run_process(cmd: list[str], input_text: str, timeout: float,
                 max_output: int = MAX_OUTPUT_BYTES) -> dict:
    """Run one fresh process with stdin, capped stdout/stderr, and a wall-clock timeout."""
    popen_kwargs: dict = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True
    else:
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

    input_bytes = input_text.encode("utf-8")
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    output_exceeded = threading.Event()
    win_job = _create_win_job()

    t0 = time.perf_counter()
    deadline = t0 + timeout
    proc = subprocess.Popen(cmd, **popen_kwargs)
    if win_job is not None and win_job[1]:
        win_job[0].AssignProcessToJobObject(win_job[1], int(proc._handle))

    def _write_stdin() -> None:
        assert proc.stdin is not None
        try:
            if input_bytes:
                proc.stdin.write(input_bytes)
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    def _read_stdout() -> None:
        assert proc.stdout is not None
        total = 0
        try:
            while True:
                chunk = proc.stdout.read1(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_output:
                    output_exceeded.set()
                    _kill_tree(proc, win_job)
                    break
                out_chunks.append(chunk)
        except (OSError, ValueError):
            pass

    def _read_stderr() -> None:
        assert proc.stderr is not None
        total = 0
        try:
            while True:
                chunk = proc.stderr.read1(8192)
                if not chunk:
                    break
                if total < MAX_STDERR_BYTES:
                    keep = chunk[: MAX_STDERR_BYTES - total]
                    err_chunks.append(keep)
                    total += len(keep)
        except (OSError, ValueError):
            pass

    in_thread = threading.Thread(target=_write_stdin, daemon=True)
    out_thread = threading.Thread(target=_read_stdout, daemon=True)
    err_thread = threading.Thread(target=_read_stderr, daemon=True)
    in_thread.start()
    out_thread.start()
    err_thread.start()

    timed_out = threading.Event()
    finished = threading.Event()

    def _on_timeout() -> None:
        if not finished.is_set():
            timed_out.set()
            _kill_tree(proc, win_job)

    timer = threading.Timer(max(0.0, deadline - time.perf_counter()), _on_timeout)
    timer.daemon = True
    timer.start()
    rusage = None
    try:
        try:
            if USE_WAIT4:
                # Measure child CPU time (user + sys) directly via rusage; wall clock only enforces timeouts.
                _, wait_status, rusage = os.wait4(proc.pid, 0)
                proc.returncode = os.waitstatus_to_exitcode(wait_status)
            else:
                proc.wait()
        finally:
            finished.set()
            timer.cancel()

        if not timed_out.is_set() and not output_exceeded.is_set():
            rem = max(0.05, deadline - time.perf_counter())
            out_thread.join(timeout=rem)
            if out_thread.is_alive():
                # A descendant kept stdout open after the main process exited.
                timed_out.set()
                _kill_tree(proc, win_job)

        if rusage is not None:
            elapsed = rusage.ru_utime + rusage.ru_stime
        else:
            elapsed = time.perf_counter() - t0
        out_thread.join(timeout=0.5)
        err_thread.join(timeout=0.5)
        in_thread.join(timeout=0.5)
    finally:
        if win_job is not None and win_job[1]:
            win_job[0].TerminateJobObject(win_job[1], 1)
            win_job[0].CloseHandle(win_job[1])
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass

    stdout_text = b"".join(out_chunks).decode("utf-8", errors="replace")
    stderr_text = b"".join(err_chunks).decode("utf-8", errors="replace")

    if output_exceeded.is_set():
        return {"status": "output_limit", "elapsed": elapsed, "stdout": stdout_text,
                "stderr": stderr_text, "returncode": proc.returncode}
    if timed_out.is_set():
        return {"status": "timeout", "elapsed": elapsed, "stdout": stdout_text,
                "stderr": stderr_text, "returncode": proc.returncode}
    if proc.returncode != 0:
        return {"status": "error", "elapsed": elapsed, "stdout": stdout_text,
                "stderr": stderr_text, "returncode": proc.returncode}
    return {"status": "ok", "elapsed": elapsed, "stdout": stdout_text,
            "stderr": stderr_text, "returncode": 0}


# --- answer checking (trusted) -------------------------------------------------

def _compile_custom_checker(job: dict):
    source = job.get("check_source")
    if not source:
        raise ValueError("Custom checker requested without check_source")
    ns: dict = {}
    exec(source, ns)
    return ns["check"]


def check_output(kind: str, input_text: str, expected_text: str, output_text: str,
                 custom_fn=None) -> bool:
    if kind == "tokens":
        return expected_text.split() == output_text.split()
    if kind == "float":
        exp_toks = expected_text.split()
        got_toks = output_text.split()
        if len(exp_toks) != len(got_toks):
            return False
        for exp, got in zip(exp_toks, got_toks):
            try:
                fa, fb = float(exp), float(got)
            except ValueError:
                if exp != got:
                    return False
                continue
            if not math.isclose(fa, fb, rel_tol=1e-6, abs_tol=1e-6):
                return False
        return True
    if kind == "custom":
        if custom_fn is None:
            return False
        try:
            return bool(custom_fn(input_text, expected_text, output_text))
        except Exception:
            return False
    raise ValueError(f"Unknown checker kind: {kind}")


def preview(text: str, limit: int = 120) -> str:
    clean = text.rstrip("\n")
    return clean if len(clean) <= limit else clean[: limit - 3] + "..."


def _crash_message(res: dict, prefix: str = "Crashed") -> str:
    lines = [ln.strip() for ln in res["stderr"].splitlines() if ln.strip()]
    tail = lines[-1] if lines else ""
    code = res.get("returncode")
    if tail:
        return f"{prefix} (exit {code}): {tail}"
    return f"{prefix} (exit {code})"


def run_tests(runner, source_path: str, build_dir: str, job: dict) -> list[dict]:
    run_cmd = runner.run_command(source_path, build_dir)
    kind = job.get("checker", "tokens")
    custom_fn = _compile_custom_checker(job) if kind == "custom" else None
    results = []
    for idx, test in enumerate(job["tests"]):
        rec = {
            "name": test.get("name", f"test {idx + 1}"),
            "input": preview(test["input"]),
            "expected": preview(test["expected"]),
            "passed": False,
            "got": None,
            "error": None,
            "ms": None,
        }
        res = _run_process(run_cmd, test["input"], timeout=job["test_timeout"])
        rec["ms"] = round(res["elapsed"] * 1000, 3)
        if res["status"] == "timeout":
            rec["error"] = "Time limit exceeded (%.1fs)" % job["test_timeout"]
        elif res["status"] == "output_limit":
            rec["error"] = "Output limit exceeded (limit 1 MB)"
        elif res["status"] == "error":
            rec["error"] = _crash_message(res)
        else:
            rec["got"] = preview(res["stdout"])
            rec["passed"] = check_output(kind, test["input"], test["expected"], res["stdout"], custom_fn)
        results.append(rec)
    return results


# --- growth-rate measurement --------------------------------------------------

def _measure_startup(runner, tmp_root: str, runs: int) -> float:
    noop_dir = tempfile.mkdtemp(prefix="fg-noop-", dir=tmp_root)
    try:
        noop_src = os.path.join(noop_dir, runner.filename)
        with open(noop_src, "w", encoding="utf-8") as fh:
            fh.write(runner.noop_code)
        compile_cmd = runner.compile_command(noop_src, noop_dir)
        if compile_cmd is not None:
            _run_process(compile_cmd, "", timeout=15.0)
        run_cmd = runner.run_command(noop_src, noop_dir)
        for _ in range(2):
            _run_process(run_cmd, "", timeout=5.0)
        samples = []
        for _ in range(max(1, runs)):
            res = _run_process(run_cmd, "", timeout=5.0)
            if res["status"] == "ok":
                samples.append(res["elapsed"])
        return min(samples) if samples else 0.0
    finally:
        shutil.rmtree(noop_dir, ignore_errors=True)


def measure_growth(runner, source_path: str, build_dir: str, tmp_root: str, job: dict) -> dict:
    cfg = job["growth"]
    ns: dict = {}
    exec(cfg["gen_source"], ns)
    gen = ns["gen"]
    rng = random.Random(cfg.get("seed", 1234))

    startup = _measure_startup(runner, tmp_root, cfg.get("startup_runs", 10))
    run_cmd = runner.run_command(source_path, build_dir)

    ref_code = job.get("reference_code") or ""
    ref_dir = None
    ref_cmd = None
    if ref_code:
        ref_dir = tempfile.mkdtemp(prefix="fg-ref-", dir=tmp_root)
        ref_src = os.path.join(ref_dir, runner.filename)
        with open(ref_src, "w", encoding="utf-8") as fh:
            fh.write(ref_code)
        comp = runner.compile_command(ref_src, ref_dir)
        if comp is not None:
            cres = _run_process(comp, "", timeout=15.0)
            if cres["status"] != "ok" or runner.detect_compile_error(
                cres["returncode"], cres["stdout"], cres["stderr"]
            ) is not None:
                ref_cmd = None
            else:
                ref_cmd = runner.run_command(ref_src, ref_dir)
        else:
            ref_cmd = runner.run_command(ref_src, ref_dir)

    try:
        ref_bests: list[tuple[int, float]] = []
        stu_bests: list[tuple[int, float]] = []
        timed_out_at = None
        ref_done = ref_cmd is None
        stu_done = False
        t_begin = time.monotonic()
        n = cfg["start_n"]

        while n <= cfg["max_n"]:
            if ref_done and (stu_done or ref_cmd is not None):
                # Once reference stopped (and n_ref is set), student does not need sizes past n_ref.
                break
            input_text = gen(n, rng)
            ref_best = None
            stu_best = None
            ref_max_rep = cfg["repeats"]
            stu_max_rep = cfg["repeats"]
            ref_runs = 0
            stu_runs = 0
            stu_stopped_here = False

            for _ in range(cfg["repeats"]):
                if not ref_done and ref_runs < ref_max_rep:
                    assert ref_cmd is not None
                    rres = _run_process(ref_cmd, input_text, timeout=cfg["run_timeout"])
                    if rres["status"] != "ok":
                        ref_done = True
                    else:
                        ref_runs += 1
                        rsecs = rres["elapsed"]
                        ref_best = rsecs if ref_best is None else min(ref_best, rsecs)
                        if rsecs > 1.0:
                            ref_max_rep = ref_runs

                if not stu_done and not stu_stopped_here and stu_runs < stu_max_rep:
                    sres = _run_process(run_cmd, input_text, timeout=cfg["run_timeout"])
                    if sres["status"] == "timeout":
                        timed_out_at = n
                        stu_stopped_here = True
                        stu_done = True
                    elif sres["status"] == "output_limit":
                        partial = [{"n": sn, "ms": round(max(sb - startup, 1e-6) * 1000, 4)} for sn, sb in stu_bests]
                        return {"status": "error", "error": "Output limit exceeded (limit 1 MB)", "points": partial}
                    elif sres["status"] == "error":
                        partial = [{"n": sn, "ms": round(max(sb - startup, 1e-6) * 1000, 4)} for sn, sb in stu_bests]
                        return {"status": "error", "error": _crash_message(sres, f"Crashed at n={n}"), "points": partial}
                    elif sres["elapsed"] > STU_MAX_SECONDS:
                        stu_stopped_here = True
                        stu_done = True
                    else:
                        stu_runs += 1
                        ssecs = sres["elapsed"]
                        stu_best = ssecs if stu_best is None else min(stu_best, ssecs)
                        if ssecs > 1.0:
                            stu_max_rep = stu_runs

                if (ref_done or ref_runs >= ref_max_rep) and (
                    stu_done or stu_stopped_here or stu_runs >= stu_max_rep
                ):
                    break

            if not ref_done and ref_best is not None:
                ref_bests.append((n, ref_best))
            if not stu_stopped_here and stu_best is not None:
                stu_bests.append((n, stu_best))

            est_startup = min([startup] + [rb for _, rb in ref_bests] + [sb for _, sb in stu_bests])
            if ref_cmd is not None:
                if not ref_done and ref_best is not None and max(ref_best - est_startup, 1e-6) > REF_STOP_SECONDS:
                    ref_done = True
                    break
            else:
                if stu_stopped_here or stu_best is None:
                    break
                est_net = max(stu_best - est_startup, 1e-6)
                reliable_floor_ms = max(2.0, 2.0 * est_startup * 1000.0)
                reliable_ns: list[int] = []
                for rn, rb in reversed(stu_bests):
                    if max(rb - est_startup, 1e-6) * 1000 < reliable_floor_ms:
                        break
                    reliable_ns.append(rn)
                reliable_span = (reliable_ns[0] / reliable_ns[-1]) if len(reliable_ns) >= 2 else 0.0
                if est_net >= cfg["stop_seconds"] and reliable_span >= 16:
                    break

            if time.monotonic() - t_begin > cfg["budget_seconds"]:
                break
            n = max(n + 1, round(n * math.sqrt(2)))

        effective_startup = min([startup] + [rb for _, rb in ref_bests] + [sb for _, sb in stu_bests])
        points = [
            {"n": rn, "ms": round(max(rb - effective_startup, 1e-6) * 1000, 4)}
            for rn, rb in stu_bests
        ]

        n_ref = None
        ref_net_ms = None
        stu_net_ms = None
        if ref_bests:
            ref_within = [
                (rn, max(rb - effective_startup, 1e-6))
                for rn, rb in ref_bests
                if max(rb - effective_startup, 1e-6) <= REF_STOP_SECONDS
            ]
            chosen_ref = ref_within[-1] if ref_within else (ref_bests[0][0], max(ref_bests[0][1] - effective_startup, 1e-6))
            n_ref = chosen_ref[0]
            ref_net_ms = round(chosen_ref[1] * 1000, 4)
            for sn, sb in stu_bests:
                if sn == n_ref:
                    stu_net_ms = round(max(sb - effective_startup, 1e-6) * 1000, 4)
                    break

        n_stu = stu_bests[-1][0] if stu_bests else 0
        return {
            "status": "ok",
            "points": points,
            "startup_ms": round(effective_startup * 1000, 4),
            "timed_out_at": timed_out_at,
            "n_ref": n_ref,
            "n_stu": n_stu,
            "ref_net_ms": ref_net_ms,
            "stu_net_ms": stu_net_ms,
        }
    finally:
        if ref_dir is not None:
            shutil.rmtree(ref_dir, ignore_errors=True)


def main() -> None:
    job = json.loads(sys.stdin.read())
    runner = get_runner(job.get("language", "python"))
    source_path = os.path.join(HERE, runner.filename)
    tmp_root = "/tmp" if os.name == "posix" and os.path.isdir("/tmp") else None
    build_dir = tempfile.mkdtemp(prefix="fg-build-", dir=tmp_root)
    report: dict = {"fatal": None, "tests": [], "growth": None}
    try:
        compile_cmd = runner.compile_command(source_path, build_dir)
        if compile_cmd is not None:
            comp = _run_process(compile_cmd, "", timeout=15.0)
            if comp["status"] == "timeout":
                report["fatal"] = {"type": "fatal", "kind": "compile",
                                   "error": "Compilation timed out", "line": None}
            else:
                cerr = runner.detect_compile_error(comp["returncode"], comp["stdout"], comp["stderr"])
                if cerr is not None:
                    report["fatal"] = {"type": "fatal", "kind": "compile",
                                       "error": cerr.message, "line": cerr.line}
        if report["fatal"] is None:
            report["tests"] = run_tests(runner, source_path, build_dir, job)
            passed = sum(1 for t in report["tests"] if t["passed"])
            total = len(report["tests"]) or 1
            if passed / total >= job["growth_min_pass_ratio"]:
                report["growth"] = measure_growth(runner, source_path, build_dir, tmp_root, job)
    finally:
        shutil.rmtree(build_dir, ignore_errors=True)
    sys.stdout.write(json.dumps(report) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
