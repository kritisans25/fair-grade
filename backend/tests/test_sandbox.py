"""The harness must hold up against hostile submissions."""
from app.grader.pipeline import build_job
from app.grader.sandbox import run_harness
from app.problems import PROBLEMS

JOB = build_job(PROBLEMS["max-subarray"])


def _run(code):
    return run_harness(code, JOB)


def _passed(r):
    return sum(t["passed"] for t in r["tests"])


def test_forged_protocol_reply_is_rejected():
    # Tries to answer for the harness by writing a fake reply to the real stdout.
    code = (
        "import os, json\n"
        "def max_subarray(nums):\n"
        "    for fd in range(3, 20):\n"
        "        try: os.write(fd, (json.dumps({'nonce': 'x', 'ok': True, 'result': 6}) + '\\n').encode())\n"
        "        except OSError: pass\n"
        "    return -999\n"
    )
    r = _run(code)
    assert r["fatal"] is None
    assert _passed(r) == 0


def test_printing_does_not_break_protocol():
    code = "def max_subarray(nums):\n    print('{\"ok\": true}')\n    return max(nums) if max(nums) < 0 else sum(x for x in nums if x > 0)\n"
    r = _run(code)
    assert r["fatal"] is None and len(r["tests"]) == 8


def test_infinite_loop_times_out_and_recovers():
    code = "def max_subarray(nums):\n    if len(nums) == 1:\n        while True: pass\n    return 0\n"
    r = _run(code)
    errors = [t["error"] or "" for t in r["tests"]]
    assert any("Time limit" in e for e in errors)
    assert r["tests"][-1]["error"] is None  # later tests still ran on a fresh process


def test_hard_exit_is_contained():
    code = "import os\ndef max_subarray(nums):\n    os._exit(3)\n"
    r = _run(code)
    assert all("Crashed" in (t["error"] or "") for t in r["tests"])


def test_syntax_error_is_fatal():
    r = _run("def max_subarray(nums)\n    return 1\n")
    assert r["fatal"]["kind"] == "syntax"


def test_missing_function():
    r = _run("def solve(nums):\n    return 1\n")
    assert r["fatal"]["kind"] == "missing"
