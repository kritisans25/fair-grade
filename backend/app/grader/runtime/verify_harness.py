"""Trusted verification harness executed inside the sandbox for gates G1-G6.

Reads a JSON verification job on stdin, executes `reference.py` and `brute.py`
only as isolated child processes (never in this process), evaluates gates G1-G6,
and prints one JSON report on stdout. Stdlib only (Python 3.10+).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import random
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import harness  # noqa: E402

try:
    from runners import get_runner
except ImportError:
    from ..runners import get_runner

MIN_N_REF = 10_000


def _compile_source_fn(source: str, fn_name: str, label: str):
    if not (source or "").strip():
        return None, f"{label} source is empty"
    ns: dict = {}
    try:
        exec(source, ns)
    except Exception as e:
        return None, f"{label} failed to load: {type(e).__name__}: {e}"
    fn = ns.get(fn_name)
    if not callable(fn):
        return None, f"{label} must define a callable `{fn_name}`"
    return fn, None


def _compile_program(runner, source_path: str, tmp_root: str | None) -> tuple[list[str] | None, str | None, str]:
    build_dir = tempfile.mkdtemp(prefix="fg-vbuild-", dir=tmp_root)
    compile_cmd = runner.compile_command(source_path, build_dir)
    if compile_cmd is not None:
        comp = harness._run_process(compile_cmd, "", timeout=15.0)
        if comp["status"] == "timeout":
            return None, "Compilation timed out", build_dir
        cerr = runner.detect_compile_error(comp["returncode"], comp["stdout"], comp["stderr"])
        if cerr is not None:
            return None, cerr.message, build_dir
    return runner.run_command(source_path, build_dir), None, build_dir


def _preview(text: str, limit: int = 400) -> str:
    clean = text.replace("\r\n", "\n").rstrip("\r\n")
    return clean if len(clean) <= limit else clean[: limit - 3] + "..."


def _run_error_text(res: dict) -> str:
    if res["status"] == "timeout":
        return "Time limit exceeded"
    if res["status"] == "output_limit":
        return "Output limit exceeded (limit 1 MB)"
    if res["status"] == "error":
        return harness._crash_message(res)
    return ""


def _efficiency_from_reference(growth: dict | None, weight: float) -> tuple[float, str, float | None]:
    """Mirrors pipeline._efficiency_from_reference without importing backend package."""
    if not growth or growth.get("status") != "ok":
        return 0.0, "Could not measure efficiency against reference.", None
    n_ref = growth.get("n_ref")
    if n_ref is None:
        return 0.0, "Reference did not produce a valid timing point.", None
    n_stu = growth.get("n_stu") or 0
    ref_net = growth.get("ref_net_ms")
    stu_net = growth.get("stu_net_ms")
    if n_stu >= n_ref and ref_net is not None and stu_net is not None:
        ratio = stu_net / max(ref_net, 1e-6)
        if ratio <= 4.0:
            pts = weight
        elif ratio <= 20.0:
            pts = round(weight * 2 / 3, 2)
        else:
            pts = round(weight / 3, 2)
        detail = f"At n={n_ref:,} brute force took {ratio:.1f}x the reference's time."
        return pts, detail, round(ratio, 2)
    pts = round(weight / 3, 2) if n_stu >= math.sqrt(n_ref) else 0.0
    detail = f"Brute force handled up to n={n_stu:,} within 2 s; reference handled n={n_ref:,}."
    return pts, detail, None


def _run_g1(ref_cmd: list[str] | None, ref_err: str | None, job: dict, custom_fn) -> dict:
    samples = job.get("samples") or []
    if not samples:
        return {
            "id": "G1",
            "name": "Reference runs",
            "passed": False,
            "warning": False,
            "detail": "No sample tests provided to check the reference solution against.",
            "counterexample": None,
        }
    if ref_cmd is None:
        return {
            "id": "G1",
            "name": "Reference runs",
            "passed": False,
            "warning": False,
            "detail": f"Reference solution failed to compile: {ref_err}",
            "counterexample": {"error": ref_err},
        }
    kind = job.get("checker", "tokens")
    timeout = float(job.get("test_timeout", 5.0))
    passed_count = 0
    first_failure = None
    for idx, sample in enumerate(samples):
        inp = sample["input"]
        exp = sample["expected"]
        res = harness._run_process(ref_cmd, inp, timeout=timeout)
        if res["status"] != "ok":
            err = _run_error_text(res)
            if first_failure is None:
                first_failure = {
                    "sample": idx + 1,
                    "input": _preview(inp, 400),
                    "expected": _preview(exp, 400),
                    "reference_output": None,
                    "error": err,
                }
            continue
        ok = harness.check_output(kind, inp, exp, res["stdout"], custom_fn)
        if ok:
            passed_count += 1
        elif first_failure is None:
            first_failure = {
                "sample": idx + 1,
                "input": _preview(inp, 400),
                "expected": _preview(exp, 400),
                "reference_output": _preview(res["stdout"], 400),
                "error": "Reference output did not match sample expected output.",
            }
    all_ok = passed_count == len(samples)
    detail = (
        f"Reference passed all {len(samples)} sample test(s)."
        if all_ok
        else f"Reference passed {passed_count} of {len(samples)} sample test(s)."
    )
    return {
        "id": "G1",
        "name": "Reference runs",
        "passed": all_ok,
        "warning": False,
        "detail": detail,
        "counterexample": first_failure,
        "passed_count": passed_count,
        "total": len(samples),
    }


def _generate_inputs(gen_small_fn, gen_fn, job: dict) -> tuple[list[str], list[tuple[int, str]], list[str]]:
    seed = int(job.get("seed", 1234))
    rng = random.Random(seed)
    count = int(job.get("cross_check_count", 300))
    errors: list[str] = []
    small_inputs: list[str] = []
    if gen_small_fn is not None:
        for i in range(count):
            try:
                val = gen_small_fn(rng)
                if not isinstance(val, str):
                    errors.append(f"gen_small call {i + 1} returned {type(val).__name__}, expected str")
                    break
                small_inputs.append(val)
            except Exception as e:
                errors.append(f"gen_small call {i + 1} raised {type(e).__name__}: {e}")
                break

    gen_inputs: list[tuple[int, str]] = []
    if gen_fn is not None:
        start_n = max(1, int(job.get("start_n", 128)))
        max_n = max(start_n, int(job.get("max_n", 100_000)))
        sizes = sorted({start_n, min(MIN_N_REF, max_n), max_n})
        gen_rng = random.Random(seed + 1)
        for sz in sizes:
            try:
                val = gen_fn(sz, gen_rng)
                if not isinstance(val, str):
                    errors.append(f"gen({sz}) returned {type(val).__name__}, expected str")
                    break
                gen_inputs.append((sz, val))
            except Exception as e:
                errors.append(f"gen({sz}) raised {type(e).__name__}: {e}")
                break
    return small_inputs, gen_inputs, errors


def _run_g2(validate_fn, validate_err: str | None, small_inputs: list[str],
            gen_inputs: list[tuple[int, str]], gen_errors: list[str], job: dict) -> dict:
    if validate_fn is None:
        return {
            "id": "G2",
            "name": "Constraints",
            "passed": False,
            "warning": False,
            "detail": f"Validator error: {validate_err}",
            "counterexample": {"error": validate_err},
        }
    items: list[tuple[str, str]] = []
    for idx, s in enumerate(job.get("samples") or []):
        items.append((f"sample #{idx + 1}", s["input"]))
    for idx, inp in enumerate(job.get("edge_cases") or []):
        items.append((f"edge #{idx + 1}", inp))
    for idx, t in enumerate(job.get("extra_tests") or []):
        items.append((f"extra #{idx + 1}", t["input"]))
    for idx, inp in enumerate(small_inputs):
        items.append((f"gen_small #{idx + 1}", inp))
    for sz, inp in gen_inputs:
        items.append((f"gen(n={sz})", inp))

    failures: list[dict] = []
    for label, inp in items:
        try:
            ok = bool(validate_fn(inp))
        except Exception as e:
            failures.append({
                "source": label,
                "input": _preview(inp, 400),
                "error": f"validate() raised {type(e).__name__}: {e}",
            })
            continue
        if not ok:
            failures.append({
                "source": label,
                "input": _preview(inp, 400),
                "error": "validate() returned False",
            })

    for err in gen_errors:
        failures.append({"source": "generator", "input": "", "error": err})

    passed = len(failures) == 0 and len(items) > 0
    if not items and not failures:
        detail = "No inputs available to validate."
    elif passed:
        detail = f"validate() accepted all {len(items)} input(s) (samples, edge cases, gen_small, gen)."
    else:
        detail = f"{len(failures)} of {len(items)} input(s) failed constraint validation."
    return {
        "id": "G2",
        "name": "Constraints",
        "passed": passed,
        "warning": False,
        "detail": detail,
        "counterexample": failures[0] if failures else None,
        "failures": failures[:5],
        "checked": len(items),
        "failed_count": len(failures),
    }


def _run_g3(ref_cmd: list[str] | None, ref_err: str | None,
            brute_cmd: list[str] | None, brute_err: str | None,
            small_inputs: list[str], gen_small_err: str | None,
            job: dict, custom_fn) -> tuple[dict, list[tuple[str, str, str]]]:
    if gen_small_err:
        return {
            "id": "G3",
            "name": "Cross-check",
            "passed": False,
            "warning": False,
            "detail": f"gen_small error: {gen_small_err}",
            "counterexample": {"error": gen_small_err},
        }, []
    if ref_cmd is None:
        return {
            "id": "G3",
            "name": "Cross-check",
            "passed": False,
            "warning": False,
            "detail": f"Reference solution failed to compile: {ref_err}",
            "counterexample": {"error": ref_err},
        }, []
    if brute_cmd is None:
        return {
            "id": "G3",
            "name": "Cross-check",
            "passed": False,
            "warning": False,
            "detail": f"Brute-force solution failed to compile: {brute_err}",
            "counterexample": {"error": brute_err},
        }, []
    if not small_inputs:
        return {
            "id": "G3",
            "name": "Cross-check",
            "passed": False,
            "warning": False,
            "detail": "gen_small produced no inputs.",
            "counterexample": None,
        }, []

    kind = job.get("checker", "tokens")
    timeout = float(job.get("cross_check_timeout", 2.0))
    budget = float(job.get("cross_check_budget", 200.0))
    t_begin = time.monotonic()
    checked = 0
    mismatches = 0
    smallest: tuple[tuple[int, int], dict] | None = None
    truncated = False
    sample_pairs: list[tuple[str, str, str]] = []
    g8_count = int(job.get("checker_strictness_count", 20))

    def _check_one(idx: int, inp: str) -> tuple[int, str, str | None, str | None, str | None]:
        rres = harness._run_process(ref_cmd, inp, timeout=timeout)
        bres = harness._run_process(brute_cmd, inp, timeout=timeout)
        if rres["status"] != "ok":
            return (idx, inp, None, bres["stdout"] if bres["status"] == "ok" else None,
                    f"Reference: {_run_error_text(rres)}")
        if bres["status"] != "ok":
            return (idx, inp, rres["stdout"], None, f"Brute force: {_run_error_text(bres)}")
        if kind == "custom" and not harness.check_output(kind, inp, rres["stdout"], rres["stdout"], custom_fn):
            return (idx, inp, rres["stdout"], bres["stdout"],
                    "Custom checker rejected the reference output itself.")
        if not harness.check_output(kind, inp, rres["stdout"], bres["stdout"], custom_fn):
            return (idx, inp, rres["stdout"], bres["stdout"],
                    "Reference and brute-force outputs disagreed.")
        return (idx, inp, rres["stdout"], bres["stdout"], None)

    def _record_fail(idx: int, inp: str, ref_out: str | None, brute_out: str | None, err: str) -> None:
        nonlocal mismatches, smallest
        mismatches += 1
        entry = {
            "input": _preview(inp, 1000),
            "reference_output": _preview(ref_out, 500) if ref_out is not None else None,
            "brute_output": _preview(brute_out, 500) if brute_out is not None else None,
            "error": err,
        }
        key = (len(inp), idx)
        if smallest is None or key < smallest[0]:
            smallest = (key, entry)

    if os.name == "nt":
        # Windows local mode has slow process start-up; run independent fresh spawns concurrently.
        # Keep POSIX/Docker sequential (single vCPU, fast fork/exec).
        pool = ThreadPoolExecutor(max_workers=4)
        try:
            futures = [pool.submit(_check_one, i, inp) for i, inp in enumerate(small_inputs)]
            for fut in futures:
                if time.monotonic() - t_begin > budget:
                    truncated = True
                    break
                checked += 1
                idx, inp, ref_out, brute_out, err = fut.result()
                if len(sample_pairs) < g8_count and ref_out is not None and brute_out is not None:
                    sample_pairs.append((inp, ref_out, brute_out))
                if err is not None:
                    _record_fail(idx, inp, ref_out, brute_out, err)
        finally:
            pool.shutdown(wait=not truncated, cancel_futures=truncated)
    else:
        for i, inp in enumerate(small_inputs):
            if time.monotonic() - t_begin > budget:
                truncated = True
                break
            checked += 1
            idx, inp, ref_out, brute_out, err = _check_one(i, inp)
            if len(sample_pairs) < g8_count and ref_out is not None and brute_out is not None:
                sample_pairs.append((inp, ref_out, brute_out))
            if err is not None:
                _record_fail(idx, inp, ref_out, brute_out, err)

    passed = mismatches == 0 and not truncated and checked == len(small_inputs)
    if passed:
        detail = f"Reference and brute force agreed on all {checked} gen_small inputs."
    elif truncated:
        detail = (
            f"Cross-check hit time budget after {checked}/{len(small_inputs)} inputs "
            f"({mismatches} mismatch(es))."
        )
    else:
        detail = (
            f"Found {mismatches} mismatch(es) across {checked} gen_small inputs; "
            f"showing the smallest counterexample."
        )
    gate = {
        "id": "G3",
        "name": "Cross-check",
        "passed": passed,
        "warning": False,
        "detail": detail,
        "counterexample": smallest[1] if smallest is not None else None,
        "checked": checked,
        "total": len(small_inputs),
        "mismatches": mismatches,
    }
    return gate, sample_pairs


def _run_g4(ref_cmd: list[str] | None, ref_err: str | None, job: dict, custom_fn) -> tuple[dict, list[dict]]:
    if ref_cmd is None:
        return {
            "id": "G4",
            "name": "Expected outputs",
            "passed": False,
            "warning": False,
            "detail": f"Reference solution failed to compile: {ref_err}",
            "counterexample": {"error": ref_err},
        }, []

    all_inputs: list[dict] = []
    order = 0
    for s in job.get("samples") or []:
        all_inputs.append({"input_text": s["input"], "is_sample": True, "origin": "author", "order": order})
        order += 1
    for inp in job.get("edge_cases") or []:
        all_inputs.append({"input_text": inp, "is_sample": False, "origin": "generated", "order": order})
        order += 1
    for t in job.get("extra_tests") or []:
        all_inputs.append({"input_text": t["input"], "is_sample": bool(t.get("is_sample", False)),
                           "origin": t.get("origin", "author"), "order": order})
        order += 1

    if not all_inputs:
        return {
            "id": "G4",
            "name": "Expected outputs",
            "passed": False,
            "warning": False,
            "detail": "No test inputs provided.",
            "counterexample": None,
        }, []

    timeout = float(job.get("test_timeout", 5.0))
    kind = job.get("checker", "tokens")
    computed: list[dict] = []
    first_error = None
    for item in all_inputs:
        inp = item["input_text"]
        res = harness._run_process(ref_cmd, inp, timeout=timeout)
        if res["status"] != "ok":
            err = _run_error_text(res)
            if first_error is None:
                first_error = {"input": _preview(inp, 400), "error": err}
            continue
        out = res["stdout"].replace("\r\n", "\n").rstrip("\r\n")
        if kind == "custom" and not harness.check_output(kind, inp, out, res["stdout"], custom_fn):
            if first_error is None:
                first_error = {
                    "input": _preview(inp, 400),
                    "reference_output": _preview(out, 400),
                    "error": "Custom checker rejected the reference output.",
                }
            continue
        computed.append({
            "input_text": inp,
            "expected_output": out,
            "is_sample": item["is_sample"],
            "origin": item["origin"],
            "order": item["order"],
        })

    passed = len(computed) == len(all_inputs) and first_error is None
    detail = (
        f"Computed expected outputs from the reference for all {len(computed)} test case(s)."
        if passed
        else f"Reference produced outputs for {len(computed)} of {len(all_inputs)} test case(s)."
    )
    gate = {
        "id": "G4",
        "name": "Expected outputs",
        "passed": passed,
        "warning": False,
        "detail": detail,
        "counterexample": first_error,
        "computed_count": len(computed),
        "total": len(all_inputs),
    }
    return gate, computed


def _run_g5(runner, ref_cmd: list[str] | None, ref_err: str | None,
            gen_fn, gen_err: str | None, tmp_root: str | None, job: dict) -> tuple[dict, dict | None]:
    if ref_cmd is None:
        return {
            "id": "G5",
            "name": "Speed",
            "passed": False,
            "warning": False,
            "detail": f"Reference solution failed to compile: {ref_err}",
            "counterexample": {"error": ref_err},
        }, None
    if gen_fn is None:
        return {
            "id": "G5",
            "name": "Speed",
            "passed": False,
            "warning": False,
            "detail": f"Generator error: {gen_err}",
            "counterexample": {"error": gen_err},
        }, None

    start_n = max(1, int(job.get("start_n", 128)))
    max_n = max(start_n, int(job.get("max_n", 100_000)))
    test_timeout = float(job.get("test_timeout", 5.0))
    seed = int(job.get("seed", 1234))
    rng = random.Random(seed)
    startup = harness._measure_startup(runner, tmp_root, int(job.get("startup_runs", 10)))

    ref_bests: list[tuple[int, float]] = []
    t_begin = time.monotonic()
    budget = float(job.get("growth_budget", 30.0))
    run_timeout = float(job.get("growth_run_timeout", 10.0))
    repeats = int(job.get("repeats", 3))
    n = start_n
    ref_error = None
    last_n_ok = 0

    while n <= max_n:
        try:
            inp = gen_fn(n, rng)
        except Exception as e:
            ref_error = f"gen({n}) raised {type(e).__name__}: {e}"
            break
        best = None
        max_rep = repeats
        runs = 0
        for _ in range(repeats):
            if runs >= max_rep:
                break
            rres = harness._run_process(ref_cmd, inp, timeout=run_timeout)
            if rres["status"] != "ok":
                ref_error = f"Reference failed at n={n}: {_run_error_text(rres)}"
                break
            runs += 1
            secs = rres["elapsed"]
            best = secs if best is None else min(best, secs)
            if secs > 1.0:
                max_rep = runs
        if ref_error is not None:
            break
        if best is not None:
            ref_bests.append((n, best))
            last_n_ok = n
        est_startup = min([startup] + [b for _, b in ref_bests])
        if best is not None and max(best - est_startup, 1e-6) > harness.REF_STOP_SECONDS:
            break
        if time.monotonic() - t_begin > budget:
            break
        n = max(n + 1, round(n * math.sqrt(2)))

    effective_startup = min([startup] + [b for _, b in ref_bests])
    n_ref = None
    ref_net_ms = None
    if ref_bests:
        within = [
            (rn, max(rb - effective_startup, 1e-6))
            for rn, rb in ref_bests
            if max(rb - effective_startup, 1e-6) <= harness.REF_STOP_SECONDS
        ]
        if within:
            n_ref, ref_net_s = within[-1]
            ref_net_ms = round(ref_net_s * 1000, 4)

    # Check reference at max_n against the per-test time limit.
    max_n_ms = None
    max_n_ok = False
    max_n_err = None
    try:
        # Reuse the last measurement if we already ran max_n.
        already = [rb for rn, rb in ref_bests if rn == max_n]
        if already:
            net_s = max(already[-1] - effective_startup, 1e-6)
            max_n_ms = round(net_s * 1000, 4)
            max_n_ok = already[-1] <= test_timeout
            if not max_n_ok:
                max_n_err = f"Reference took {already[-1]:.2f}s at max_n={max_n:,} (limit {test_timeout:.1f}s)."
        else:
            max_inp = gen_fn(max_n, random.Random(seed + 99))
            mres = harness._run_process(ref_cmd, max_inp, timeout=test_timeout)
            if mres["status"] == "ok":
                max_n_ms = round(max(mres["elapsed"] - effective_startup, 1e-6) * 1000, 4)
                max_n_ok = mres["elapsed"] <= test_timeout
                if not max_n_ok:
                    max_n_err = f"Reference took {mres['elapsed']:.2f}s at max_n={max_n:,} (limit {test_timeout:.1f}s)."
            else:
                max_n_err = f"Reference at max_n={max_n:,}: {_run_error_text(mres)}"
    except Exception as e:
        max_n_err = f"gen(max_n={max_n:,}) raised {type(e).__name__}: {e}"

    n_ref_ok = n_ref is not None and n_ref >= MIN_N_REF
    passed = n_ref_ok and max_n_ok and ref_error is None
    parts = []
    if n_ref is not None:
        parts.append(f"n_ref={n_ref:,} ({ref_net_ms:.1f} ms net, limit 250 ms)")
    else:
        parts.append(f"reference exceeded 250 ms even at start_n={start_n:,}" if ref_bests else "no timing points")
    if max_n_ok and max_n_ms is not None:
        parts.append(f"max_n={max_n:,} ok ({max_n_ms:.1f} ms net, limit {test_timeout:.1f} s)")
    elif max_n_err:
        parts.append(max_n_err)
    if ref_error:
        parts.append(ref_error)
    if not n_ref_ok:
        parts.append(f"target n_ref >= {MIN_N_REF:,} not reached (last ok n={last_n_ok:,})")

    points = [{"n": rn, "ms": round(max(rb - effective_startup, 1e-6) * 1000, 4)} for rn, rb in ref_bests]
    gate = {
        "id": "G5",
        "name": "Speed",
        "passed": passed,
        "warning": False,
        "detail": "; ".join(parts) + ".",
        "counterexample": {"error": ref_error or max_n_err} if not passed and (ref_error or max_n_err) else None,
        "n_ref": n_ref,
        "ref_net_ms": ref_net_ms,
        "max_n": max_n,
        "max_n_ms": max_n_ms,
        "startup_ms": round(effective_startup * 1000, 4),
        "points": points,
    }
    return gate, {"startup_ms": round(effective_startup * 1000, 4), "n_ref": n_ref, "ref_net_ms": ref_net_ms}


def _run_g6(runner, brute_path: str, brute_build_dir: str, brute_err: str | None,
            ref_code: str, gen_source: str, tmp_root: str | None, job: dict) -> dict:
    if brute_err is not None:
        return {
            "id": "G6",
            "name": "Separation",
            "passed": False,
            "warning": True,
            "detail": (
                f"Brute-force solution failed to compile ({brute_err}). "
                "Efficiency marks will not tell good from bad answers for this question."
            ),
            "counterexample": {"error": brute_err},
        }
    eff_weight = float(job.get("efficiency_weight", 3.0))
    growth_job = {
        "reference_code": ref_code,
        "growth": {
            "gen_source": gen_source,
            "seed": int(job.get("seed", 1234)),
            "start_n": max(1, int(job.get("start_n", 128))),
            "max_n": max(1, int(job.get("max_n", 100_000))),
            "repeats": int(job.get("repeats", 3)),
            "startup_runs": int(job.get("startup_runs", 10)),
            "run_timeout": float(job.get("growth_run_timeout", 10.0)),
            "stop_seconds": 0.50,
            "budget_seconds": float(job.get("growth_budget", 30.0)),
        },
    }
    try:
        growth = harness.measure_growth(runner, brute_path, brute_build_dir, tmp_root, growth_job)
    except Exception as e:
        return {
            "id": "G6",
            "name": "Separation",
            "passed": False,
            "warning": True,
            "detail": (
                f"Could not measure brute-force separation ({type(e).__name__}: {e}). "
                "Efficiency marks will not tell good from bad answers for this question."
            ),
            "counterexample": {"error": f"{type(e).__name__}: {e}"},
        }
    if growth.get("status") != "ok":
        err = growth.get("error") or "growth measurement failed"
        return {
            "id": "G6",
            "name": "Separation",
            "passed": False,
            "warning": True,
            "detail": (
                f"Brute force did not complete timing ({err}). "
                "Efficiency marks will not tell good from bad answers for this question."
            ),
            "counterexample": {"error": err},
        }
    brute_pts, eff_detail, ratio = _efficiency_from_reference(growth, eff_weight)
    separated = brute_pts < eff_weight
    if separated:
        detail = f"Brute force scored {brute_pts}/{eff_weight:g} efficiency. {eff_detail}"
    else:
        detail = (
            f"Warning: efficiency marks will not tell good from bad answers for this question. "
            f"Brute force scored full efficiency ({brute_pts}/{eff_weight:g}). {eff_detail}"
        )
    return {
        "id": "G6",
        "name": "Separation",
        "passed": separated,
        "warning": not separated,
        "detail": detail,
        "counterexample": None,
        "brute_efficiency": brute_pts,
        "max_efficiency": eff_weight,
        "ratio": ratio,
        "n_ref": growth.get("n_ref"),
        "n_stu": growth.get("n_stu"),
        "ref_net_ms": growth.get("ref_net_ms"),
        "stu_net_ms": growth.get("stu_net_ms"),
    }


def _mutate_token(tok: str, delta: int) -> str:
    try:
        iv = int(tok)
        return str(iv + delta)
    except ValueError:
        pass
    try:
        fv = float(tok)
        return str(fv + float(delta))
    except ValueError:
        pass
    low = tok.lower()
    if low == "true":
        return "false" if delta % 2 else "false_mut"
    if low == "false":
        return "true" if delta % 2 else "true_mut"
    if low == "yes":
        return "no" if delta % 2 else "no_mut"
    if low == "no":
        return "yes" if delta % 2 else "yes_mut"
    return f"{tok}_mut{delta}"


def _make_mutations(ref_out: str) -> list[str]:
    """Build 3 distinct single-token mutated copies of the reference output."""
    toks = ref_out.split()
    if not toks:
        return ["0", "1", "2"]
    m1 = list(toks)
    m1[0] = _mutate_token(m1[0], 1)

    m2 = list(toks)
    if len(m2) >= 2:
        m2[-1] = _mutate_token(m2[-1], 1)
    else:
        m2[0] = _mutate_token(m2[0], -1)

    m3 = list(toks)
    m3[0] = _mutate_token(m3[0], 2)
    return [" ".join(m1), " ".join(m2), " ".join(m3)]


def _run_g8(
    sample_pairs: list[tuple[str, str, str]],
    job: dict,
    custom_fn,
    custom_err: str | None,
) -> dict:
    kind = job.get("checker", "tokens")
    if kind == "custom" and custom_err:
        return {
            "id": "G8",
            "name": "Checker strictness",
            "passed": False,
            "warning": False,
            "detail": f"Custom checker error: {custom_err}",
            "counterexample": {"error": custom_err},
        }
    if not sample_pairs:
        return {
            "id": "G8",
            "name": "Checker strictness",
            "passed": False,
            "warning": False,
            "detail": "No gen_small reference/brute output pairs available to test checker strictness.",
            "counterexample": None,
        }

    garbage = "__FAIRGRADE_GARBAGE_OUTPUT_987654__"
    failures: list[dict] = []
    mutation_checks = 0
    total_mutations_rejected = 0

    for idx, (inp, ref_out, brute_out) in enumerate(sample_pairs, 1):
        def _fail(reason: str, candidate: str) -> None:
            failures.append({
                "source": f"gen_small #{idx}",
                "input": _preview(inp, 400),
                "reference_output": _preview(ref_out, 300),
                "brute_output": _preview(candidate, 300),
                "error": reason,
            })

        if not harness.check_output(kind, inp, ref_out, ref_out, custom_fn):
            _fail("Checker rejected the reference output.", ref_out)
        if not harness.check_output(kind, inp, ref_out, brute_out, custom_fn):
            _fail("Checker rejected the brute-force output.", brute_out)
        if harness.check_output(kind, inp, ref_out, "", custom_fn):
            _fail("Checker accepted empty output.", "")
        if ref_out.split() != ["-1"] and harness.check_output(kind, inp, ref_out, "-1", custom_fn):
            _fail("Checker accepted literal '-1' when reference output is not '-1'.", "-1")
        if harness.check_output(kind, inp, ref_out, garbage, custom_fn):
            _fail("Checker accepted garbage output.", garbage)

        mutations = _make_mutations(ref_out)
        rejected = 0
        accepted_muts: list[str] = []
        for mut in mutations:
            mutation_checks += 1
            if not harness.check_output(kind, inp, ref_out, mut, custom_fn):
                rejected += 1
                total_mutations_rejected += 1
            else:
                accepted_muts.append(mut)
        if rejected < 2:
            _fail(
                f"Checker rejected only {rejected}/3 mutated copies of the reference output "
                f"(accepted: {', '.join(accepted_muts)}).",
                accepted_muts[0] if accepted_muts else "",
            )

    passed = len(failures) == 0
    if passed:
        detail = (
            f"Checker ({kind}) accepted reference & brute force and rejected empty, '-1', garbage, "
            f"and {total_mutations_rejected}/{mutation_checks} mutations across {len(sample_pairs)} gen_small input(s)."
        )
    else:
        detail = (
            f"Checker ({kind}) failed {len(failures)} strictness check(s) across "
            f"{len(sample_pairs)} gen_small input(s)."
        )
    return {
        "id": "G8",
        "name": "Checker strictness",
        "passed": passed,
        "warning": False,
        "detail": detail,
        "counterexample": failures[0] if failures else None,
        "checked": len(sample_pairs),
        "failed_count": len(failures),
        "mutations_rejected": total_mutations_rejected,
        "mutations_total": mutation_checks,
    }


def main() -> None:
    job = json.loads(sys.stdin.read())
    runner = get_runner(job.get("language", "python"))
    tmp_root = "/tmp" if os.name == "posix" and os.path.isdir("/tmp") else None

    ref_path = os.path.join(HERE, "reference.py")
    brute_path = os.path.join(HERE, "brute.py")
    ref_code = ""
    if os.path.exists(ref_path):
        with open(ref_path, "r", encoding="utf-8") as fh:
            ref_code = fh.read()

    build_dirs: list[str] = []
    try:
        ref_cmd, ref_err, ref_bdir = _compile_program(runner, ref_path, tmp_root)
        build_dirs.append(ref_bdir)
        brute_cmd, brute_err, brute_bdir = _compile_program(runner, brute_path, tmp_root)
        build_dirs.append(brute_bdir)

        custom_fn = None
        custom_err = None
        if job.get("checker", "tokens") == "custom":
            custom_fn, custom_err = _compile_source_fn(job.get("check_source") or "", "check", "Custom checker")

        validate_fn, validate_err = _compile_source_fn(job.get("validate_source") or "", "validate", "Validator")
        gen_small_fn, gen_small_err = _compile_source_fn(job.get("gen_small_source") or "", "gen_small", "gen_small")
        gen_fn, gen_err = _compile_source_fn(job.get("gen_source") or "", "gen", "gen")

        if custom_err and job.get("checker") == "custom":
            g1 = {
                "id": "G1", "name": "Reference runs", "passed": False, "warning": False,
                "detail": f"Custom checker error: {custom_err}", "counterexample": {"error": custom_err},
            }
        else:
            g1 = _run_g1(ref_cmd, ref_err, job, custom_fn)

        small_inputs, gen_inputs, gen_errors = _generate_inputs(gen_small_fn, gen_fn, job)
        g2 = _run_g2(validate_fn, validate_err, small_inputs, gen_inputs, gen_errors, job)
        g3, sample_pairs = _run_g3(ref_cmd, ref_err, brute_cmd, brute_err, small_inputs, gen_small_err, job, custom_fn)
        g4, computed_tests = _run_g4(ref_cmd, ref_err, job, custom_fn)
        g5, _ = _run_g5(runner, ref_cmd, ref_err, gen_fn, gen_err, tmp_root, job)
        g6 = _run_g6(runner, brute_path, brute_bdir, brute_err, ref_code, job.get("gen_source") or "", tmp_root, job)
        g8 = _run_g8(sample_pairs, job, custom_fn, custom_err)

        report = {
            "gates": {"G1": g1, "G2": g2, "G3": g3, "G4": g4, "G5": g5, "G6": g6, "G8": g8},
            "computed_tests": computed_tests,
        }
    finally:
        for d in build_dirs:
            shutil.rmtree(d, ignore_errors=True)
    sys.stdout.write(json.dumps(report) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
