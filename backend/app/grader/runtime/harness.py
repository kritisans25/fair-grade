"""Trusted side of the sandbox.

Reads a job (JSON on stdin), drives the untrusted child process, checks
answers, measures running time as input size grows, and prints one JSON
report on stdout. Stdlib only; must run on the sandbox image's Python (3.10+).
"""
import json
import math
import os
import queue
import random
import secrets
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))


class ChildDied(Exception):
    pass


class ChildTimeout(Exception):
    pass


class Child:
    """One running copy of the student's solution."""

    def __init__(self, solution_path, entry):
        self.solution_path = solution_path
        self.entry = entry
        self.proc = None
        self.lines = None
        self.fatal = None

    def start(self, timeout=10.0):
        self.close()
        self.proc = subprocess.Popen(
            [sys.executable, "-I", os.path.join(HERE, "child.py"), self.solution_path, self.entry],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1,
        )
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, args=(self.proc, self.lines), daemon=True).start()
        first = self._read(timeout)
        if first.get("type") == "fatal":
            self.fatal = first
            self.close()
            return False
        if first.get("type") != "ready":
            raise ChildDied("unexpected first message")
        return True

    @staticmethod
    def _pump(proc, lines):
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    def _read(self, timeout):
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            raise ChildTimeout()
        if line is None:
            raise ChildDied("solution process exited")
        try:
            return json.loads(line)
        except ValueError:
            raise ChildDied("garbled reply")

    def request(self, op, timeout, **payload):
        """Send one request; return (reply, seconds) with the harness's own clock."""
        if self.proc is None or self.proc.poll() is not None:
            raise ChildDied("solution process is not running")
        nonce = secrets.token_hex(8)
        msg = dict(payload, op=op, nonce=nonce)
        data = json.dumps(msg) + "\n"
        try:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError):
            raise ChildDied("solution process closed its input")
        t0 = time.perf_counter()
        deadline = t0 + timeout
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                raise ChildTimeout()
            reply = self._read(remaining)
            if reply.get("nonce") == nonce:  # anything else is forged or stale
                return reply, time.perf_counter() - t0

    def close(self):
        if self.proc is not None:
            try:
                self.proc.kill()
            except OSError:
                pass
            self.proc = None


# --- answer checking (trusted) -------------------------------------------------

def check(kind, args, expected, got):
    if kind == "two_sum":
        nums, target = args
        if not isinstance(got, list) or len(got) != 2:
            return False
        i, j = got
        if not all(isinstance(x, int) and not isinstance(x, bool) for x in (i, j)):
            return False
        n = len(nums)
        return i != j and 0 <= i < n and 0 <= j < n and nums[i] + nums[j] == target
    if kind == "bool":
        return isinstance(got, bool) and got == expected
    if isinstance(expected, float) or isinstance(got, float):
        try:
            return math.isclose(float(got), float(expected), rel_tol=1e-6, abs_tol=1e-6)
        except (TypeError, ValueError):
            return False
    if isinstance(expected, bool) != isinstance(got, bool):
        return False
    return got == expected


def preview(value, limit=120):
    text = json.dumps(value, default=repr)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def run_tests(child, job):
    results = []
    for idx, test in enumerate(job["tests"]):
        rec = {"name": test.get("name", "test %d" % (idx + 1)),
               "input": preview(test["args"]), "expected": preview(test["expected"]),
               "passed": False, "got": None, "error": None, "ms": None}
        try:
            if child.proc is None:
                if not child.start():
                    rec["error"] = child.fatal["error"]
                    results.append(rec)
                    continue
            child.request("load", 10, args=test["args"])
            child.request("prep", 10)
            reply, secs = child.request("run", job["test_timeout"])
            rec["ms"] = round(secs * 1000, 3)
            if reply.get("ok"):
                rec["got"] = preview(reply.get("result"))
                rec["passed"] = check(job["checker"], test["args"], test["expected"], reply.get("result"))
            else:
                rec["error"] = reply.get("error")
        except ChildTimeout:
            rec["error"] = "Time limit exceeded (%.1fs)" % job["test_timeout"]
            child.close()
        except ChildDied as e:
            rec["error"] = "Crashed: %s" % e
            child.close()
        results.append(rec)
    return results


# --- growth-rate measurement --------------------------------------------------

def measure_growth(child, job):
    cfg = job["growth"]
    ns = {}
    exec(cfg["gen_source"], ns)
    gen = ns["gen"]
    rng = random.Random(cfg.get("seed", 1234))
    if child.proc is None and not child.start():
        return {"status": "error", "error": child.fatal["error"], "points": []}

    pings = []
    for _ in range(25):
        _, secs = child.request("ping", 5)
        pings.append(secs)
    overhead = min(pings)

    points, timed_out_at = [], None
    t_begin = time.monotonic()
    n = cfg["start_n"]
    while n <= cfg["max_n"]:
        args = gen(n, rng)
        try:
            child.request("load", 30, args=args)
            best = None
            for _ in range(cfg["repeats"]):
                child.request("prep", 30)
                reply, secs = child.request("run", cfg["run_timeout"])
                if not reply.get("ok"):
                    return {"status": "error", "error": reply.get("error"), "points": points}
                best = secs if best is None else min(best, secs)
        except ChildTimeout:
            timed_out_at = n
            child.close()
            break
        except ChildDied as e:
            return {"status": "error", "error": "Crashed at n=%d: %s" % (n, e), "points": points}
        points.append({"n": n, "ms": round(max(best - overhead, 1e-6) * 1000, 4)})
        if best >= cfg["stop_seconds"] or time.monotonic() - t_begin > cfg["budget_seconds"]:
            break
        n *= 2
    return {"status": "ok", "points": points, "overhead_ms": round(overhead * 1000, 4),
            "timed_out_at": timed_out_at}


def main():
    job = json.loads(sys.stdin.read())
    sol_path = os.path.join(HERE, "solution.py")
    child = Child(sol_path, job["entry"])
    report = {"fatal": None, "tests": [], "growth": None}
    try:
        if not child.start():
            report["fatal"] = child.fatal
        else:
            report["tests"] = run_tests(child, job)
            passed = sum(1 for t in report["tests"] if t["passed"])
            total = len(report["tests"]) or 1
            if passed / total >= job["growth_min_pass_ratio"]:
                report["growth"] = measure_growth(child, job)
    except ChildTimeout:
        report["fatal"] = {"type": "fatal", "kind": "timeout",
                           "error": "Solution took too long to load"}
    except ChildDied as e:
        report["fatal"] = {"type": "fatal", "kind": "crash", "error": str(e)}
    finally:
        child.close()
    sys.stdout.write(json.dumps(report) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
