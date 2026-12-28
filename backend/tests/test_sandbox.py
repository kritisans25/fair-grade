"""Hostile submissions, checkers, and start-up subtraction in the sandbox."""
import dataclasses
import subprocess

import pytest

from app.grader import sandbox as sandbox_mod
from app.grader.pipeline import build_job
from app.grader.sandbox import CONTAINER_LABEL, run_harness, sandbox_mode
from app.grader.spec import Criterion, QuestionSpec
from app.seed import SEED_QUESTIONS


def _seeded_spec(title: str) -> QuestionSpec:
    item = next(q for q in SEED_QUESTIONS if q["title"] == title)
    return QuestionSpec(
        id=title.lower().replace(" ", "-"),
        title=item["title"],
        difficulty=item["difficulty"],
        statement=item["statement"],
        input_format=item["input_format"],
        output_format=item["output_format"],
        constraints=item["constraints"],
        checker=item["checker_kind"],
        check_source=item["custom_checker"],
        gen_source=item["generator_source"],
        start_n=item["start_n"],
        max_n=item["max_n"],
        target_tier=item["target_tier"],
        rubric=tuple(Criterion(**c) for c in item["rubric"]),
        test_cases=tuple(
            {"name": f"test {i + 1}", "input": t["input_text"], "expected": t["expected_output"]}
            for i, t in enumerate(item["test_cases"])
        ),
        reference_solution=item.get("reference_solution", ""),
    )


JOB = build_job(_seeded_spec("Maximum Subarray Sum"))


def _run(code, job=JOB):
    return run_harness(code, job)


def _passed(r):
    return sum(t["passed"] for t in r["tests"])


def _mini_job(checker="tokens", check_source=None, tests=None, test_timeout=1.5):
    job = {
        "language": "python",
        "checker": checker,
        "tests": tests or [{"name": "t1", "input": "1\n", "expected": "1"},
                           {"name": "t2", "input": "2\n", "expected": "2"}],
        "test_timeout": test_timeout,
        "growth_min_pass_ratio": 2.0,  # skip growth unless overridden
        "growth": {
            "gen_source": "def gen(n, rng):\n    return f'{n}\\n'\n",
            "seed": 1, "start_n": 100, "max_n": 200,
            "repeats": 1, "startup_runs": 5,
            "run_timeout": 2.0, "stop_seconds": 0.1, "budget_seconds": 5.0,
        },
    }
    if check_source:
        job["check_source"] = check_source
    return job


def test_infinite_loop_times_out_and_recovers():
    code = (
        "import sys\n"
        "n = int(sys.stdin.read().split()[0])\n"
        "if n == 1:\n"
        "    while True:\n"
        "        pass\n"
        "print(n)\n"
    )
    r = _run(code, _mini_job(test_timeout=1.5))
    errors = [t["error"] or "" for t in r["tests"]]
    assert any("Time limit" in e for e in errors)
    assert r["tests"][-1]["error"] is None
    assert r["tests"][-1]["passed"]


def test_hard_exit_is_contained():
    code = "import os\nos._exit(3)\n"
    r = _run(code)
    assert r["fatal"] is None
    assert len(r["tests"]) == len(JOB["tests"])
    assert all("Crashed" in (t["error"] or "") for t in r["tests"])


def test_printing_50mb_hits_output_limit():
    code = (
        "import sys\n"
        "chunk = 'a' * (1024 * 1024)\n"
        "for _ in range(50):\n"
        "    sys.stdout.write(chunk)\n"
    )
    r = _run(code, _mini_job())
    assert r["fatal"] is None
    assert all("output limit exceeded" in (t["error"] or "").lower() for t in r["tests"])


def test_fork_loop_is_contained():
    code = (
        "import os, subprocess, sys\n"
        "n = int(sys.stdin.read().split()[0])\n"
        "if n == 1:\n"
        "    if hasattr(os, 'fork'):\n"
        "        while True:\n"
        "            try:\n"
        "                if os.fork() == 0:\n"
        "                    while True:\n"
        "                        pass\n"
        "            except OSError:\n"
        "                pass\n"
        "    else:\n"
        "        procs = []\n"
        "        while True:\n"
        "            try:\n"
        "                procs.append(subprocess.Popen([sys.executable, '-c', 'while True: pass']))\n"
        "            except OSError:\n"
        "                pass\n"
        "print(n)\n"
    )
    r = _run(code, _mini_job(test_timeout=1.5))
    assert r["fatal"] is None
    assert "Time limit" in (r["tests"][0]["error"] or ""), r["tests"][0]
    assert r["tests"][1]["passed"], r["tests"][1]


def test_read_etc_passwd_works_and_write_fails():
    if sandbox_mode() != "docker":
        pytest.skip("Read-only rootfs and /etc/passwd isolation require SANDBOX=docker")
    code = (
        "with open('/etc/passwd', 'r', encoding='utf-8') as fh:\n"
        "    passwd = fh.read()\n"
        "assert 'root:' in passwd\n"
        "for target in ('/work/evil.txt', '/evil.txt'):\n"
        "    try:\n"
        "        with open(target, 'w', encoding='utf-8') as out:\n"
        "            out.write('pwned')\n"
        "        raise AssertionError(f'write unexpectedly succeeded: {target}')\n"
        "    except OSError:\n"
        "        pass\n"
        "import sys\n"
        "print(sys.stdin.read().strip())\n"
    )
    r = _run(code, _mini_job())
    assert r["fatal"] is None
    assert _passed(r) == 2


def test_compile_error_reports_kind_and_line():
    code = "x = 1\nfor i in range(3)\n    print(i)\n"
    r = _run(code)
    assert r["fatal"]["kind"] == "compile"
    assert r["fatal"]["line"] == 2
    assert "2" in r["fatal"]["error"]


def test_checkers_tokens_float_custom():
    # tokens: extra whitespace and newlines are ignored
    r_tok = _run("print('  1   2 \\n')\n",
                 _mini_job("tokens", tests=[{"name": "t1", "input": "", "expected": "1 2"}]))
    assert r_tok["tests"][0]["passed"]

    # float: within 1e-6 passes, outside fails
    float_tests = [{"name": "ok", "input": "0.3000004\n", "expected": "0.3"},
                   {"name": "bad", "input": "0.3001\n", "expected": "0.3"}]
    r_flt = _run("import sys\nprint(sys.stdin.read().strip())\n",
                 _mini_job("float", tests=float_tests))
    assert r_flt["tests"][0]["passed"] and not r_flt["tests"][1]["passed"]

    # custom (Two Sum): any valid index pair passes, invalid fails
    two_sum_job = build_job(_seeded_spec("Two Sum"))
    reverse_pair = (
        "import sys\n"
        "data = sys.stdin.read().split()\n"
        "n, target = int(data[0]), int(data[1])\n"
        "nums = list(map(int, data[2:2 + n]))\n"
        "seen = {}\n"
        "for i, x in enumerate(nums):\n"
        "    if target - x in seen:\n"
        "        print(i, seen[target - x])\n"
        "        break\n"
        "    seen[x] = i\n"
    )
    r_custom = _run(reverse_pair, two_sum_job)
    assert _passed(r_custom) == len(two_sum_job["tests"])

    same_index = "print('0 0')\n"
    r_bad = _run(same_index, two_sum_job)
    assert _passed(r_bad) == 0


@pytest.mark.skipif(
    sandbox_mode() != "docker",
    reason="Timing-based start-up subtraction requires SANDBOX=docker (~250ms local start-up noise on Windows)",
)
def test_startup_subtraction_is_applied():
    job = _mini_job()
    job["growth_min_pass_ratio"] = 0.0
    code = (
        "import sys, time\n"
        "sys.stdin.read()\n"
        "t = time.process_time()\n"
        "while time.process_time() - t < 0.05:\n"
        "    pass\n"
        "print(1)\n"
    )
    r = _run(code, job)
    g = r["growth"]
    assert g["status"] == "ok"
    assert g["startup_ms"] > 0
    assert len(g["points"]) == 3
    assert all(p["ms"] >= 35.0 for p in g["points"])


@pytest.mark.skipif(
    sandbox_mode() != "docker",
    reason="Docker container leak check requires SANDBOX=docker",
)
def test_timeout_leaves_no_docker_container_behind(monkeypatch):
    monkeypatch.setattr(
        sandbox_mod,
        "settings",
        dataclasses.replace(sandbox_mod.settings, sandbox_timeout=2.0),
    )
    job = _mini_job(test_timeout=30.0)
    r = _run("while True:\n    pass\n", job)
    assert r["fatal"] is not None and r["fatal"]["kind"] == "timeout"

    ps = subprocess.run(
        ["docker", "ps", "--filter", f"label={CONTAINER_LABEL}", "-q"],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    assert ps.stdout.strip() == "", f"Leaked container(s): {ps.stdout.strip()}"
