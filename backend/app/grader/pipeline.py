"""Full grading pipeline: run -> (repair) -> measure -> review -> score."""
from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor

from ..config import settings
from . import llm as llm_mod
from .complexity import MAX_FIT_POINTS, NOISE_FLOOR_MS, classify, contiguous_tail
from .diffing import edit_stats, unified
from .sandbox import run_harness
from .sanitize import sanitize
from .spec import TIERS, QuestionSpec

GROWTH_MIN_PASS_RATIO = 0.5


def build_job(problem: QuestionSpec, language: str | None = None) -> dict:
    job = {
        "language": language or problem.language,
        "reference_language": getattr(problem, "reference_language", "python") or "python",
        "checker": problem.checker,
        "tests": problem.tests(),
        "test_timeout": 5.0,
        "growth_min_pass_ratio": GROWTH_MIN_PASS_RATIO,
        "growth": {
            "gen_source": problem.gen_source, "seed": 1234,
            "start_n": problem.start_n, "max_n": problem.max_n,
            "repeats": 3, "startup_runs": 10,
            "run_timeout": 10.0, "stop_seconds": 0.50, "budget_seconds": 24.0,
        },
    }
    if problem.check_source:
        job["check_source"] = problem.check_source
    if problem.reference_solution:
        job["reference_code"] = problem.reference_solution
    return job


def _pass_ratio(report: dict) -> float:
    tests = report.get("tests") or []
    if report.get("fatal") or not tests:
        return 0.0
    return sum(t["passed"] for t in tests) / len(tests)


def _failure_text(report: dict) -> str:
    if report.get("fatal"):
        return report["fatal"]["error"]
    failed = [t for t in report["tests"] if not t["passed"]][:3]
    return "\n".join(
        f"- input {t['input']}: expected {t['expected']}, got {t['got'] if t['error'] is None else t['error']}"
        for t in failed)


def _pick_cross_language_n_small(
    stu_by_n: dict[int, float],
    ref_by_n: dict[int, float],
    n_ref: int,
) -> int | None:
    common = sorted(n for n in (set(stu_by_n) & set(ref_by_n)) if n < n_ref)
    if not common:
        return None
    reliable = [
        n for n in common
        if stu_by_n[n] >= NOISE_FLOOR_MS and ref_by_n[n] >= NOISE_FLOOR_MS
    ]
    pool = reliable or common
    target_small = n_ref / 16.0
    return min(pool, key=lambda n: (abs(n - target_small), n))


def _efficiency_from_reference(growth: dict | None, weight: float) -> tuple[float, str, float | None]:
    if not growth or growth.get("status") != "ok":
        return 0.0, "Could not measure efficiency (solution did not run correctly on enough tests).", None
    n_ref = growth["n_ref"]
    n_stu = growth.get("n_stu") or 0
    ref_net = growth.get("ref_net_ms")
    stu_net = growth.get("stu_net_ms")
    if n_stu >= n_ref and ref_net is not None and stu_net is not None:
        ratio = stu_net / max(ref_net, 1e-6)
        if growth.get("cross_language"):
            stu_by_n = {p["n"]: p["ms"] for p in growth.get("points") or []}
            ref_by_n = {p["n"]: p["ms"] for p in growth.get("ref_points") or []}
            n_small = _pick_cross_language_n_small(stu_by_n, ref_by_n, n_ref)
            if n_small is None:
                return 0.0, "Could not compare relative growth across input sizes.", None
            ratio_small = stu_by_n[n_small] / max(ref_by_n[n_small], 1e-6)
            growth_ratio = ratio / max(ratio_small, 1e-6)
            if growth_ratio <= 4.0:
                pts = weight
            elif growth_ratio <= 8.0:
                pts = round(weight * 2 / 3, 2)
            else:
                pts = round(weight / 3, 2)
            detail = (
                f"Between n={n_small:,} and n={n_ref:,}, your time relative to the reference "
                f"grew {growth_ratio:.1f}x."
            )
            return pts, detail, round(growth_ratio, 2)
        if ratio <= 4.0:
            pts = weight
        elif ratio <= 20.0:
            pts = round(weight * 2 / 3, 2)
        else:
            pts = round(weight / 3, 2)
        detail = f"At n={n_ref:,} your code took {ratio:.1f}x the reference's time."
        return pts, detail, round(ratio, 2)
    pts = round(weight / 3, 2) if n_stu >= math.sqrt(n_ref) else 0.0
    detail = f"Your code handled up to n={n_stu:,} within 2 s; the reference handled n={n_ref:,}."
    return pts, detail, None


def _efficiency_points(complexity: dict | None, target: int, weight: float) -> tuple[float, str]:
    if not complexity or complexity.get("tier") is None:
        return 0.0, "Could not measure growth (solution did not run correctly on enough tests)."
    tier, label = complexity["tier"], complexity["label"]
    if tier <= target:
        return weight, f"Measured {label}, which meets the target of {TIERS[target]} or better."
    if tier == target + 1:
        return round(weight / 3, 2), f"Measured {label}: brute-force speed (target {TIERS[target]} or better)."
    return 0.0, f"Measured {label}: much slower than the target {TIERS[target]}."


def _repair_penalty(ratio: float) -> float:
    limit = settings.minor_repair_max_ratio
    if ratio <= limit / 3:
        return 1.0
    if ratio <= 2 * limit / 3:
        return 2.0
    return 3.0


def _review(model, problem: QuestionSpec, code: str, language: str = "python") -> dict:
    sanitized, parsed = sanitize(code, language=language)
    raw = model.complete_json(
        llm_mod.RUBRIC_SYSTEM,
        llm_mod.rubric_prompt(problem, sanitized, language=language),
    )
    by_id = {c.get("id"): c for c in raw.get("criteria", []) if isinstance(c, dict)}
    criteria, got, possible = [], 0.0, 0
    for c in problem.rubric:
        item = by_id.get(c.id, {})
        try:
            score = float(item.get("score", 0))
        except (TypeError, ValueError):
            score = 0.0
        score = max(0.0, min(float(c.points), score))  # never trust the model's arithmetic
        criteria.append({"id": c.id, "description": c.description, "max": c.points,
                         "score": score, "reason": str(item.get("reason", ""))})
        got += score
        possible += c.points
    return {"criteria": criteria, "fraction": got / possible if possible else 0.0,
            "approach": str(raw.get("approach", "")), "summary": str(raw.get("summary", "")),
            "sanitized_code": sanitized, "parsed": parsed}


def grade(problem: QuestionSpec, code: str, model=None, use_default_model: bool = True,
          language: str | None = None) -> dict:
    t0 = time.perf_counter()
    if model is None and use_default_model:
        model = llm_mod.default_model()
    weights = settings.weights
    lang = (language or problem.language or "python").strip().lower()
    job = build_job(problem, language=lang)

    original = run_harness(code, job)
    original_ratio = _pass_ratio(original)
    notes: list[str] = []

    pool = ThreadPoolExecutor(max_workers=2)
    review_future = None
    # The review can start at once unless the code does not even parse (then we review the fix).
    if model is not None and not original.get("fatal"):
        review_future = pool.submit(_review, model, problem, code, lang)

    repair = {"needed": original_ratio < 1.0, "attempted": False}
    effective, effective_code = original, code
    if repair["needed"] and model is not None:
        repair["attempted"] = True
        try:
            out = model.complete_json(
                llm_mod.REPAIR_SYSTEM,
                llm_mod.repair_prompt(problem, code, _failure_text(original), language=lang),
            )
            fixed = str(out.get("fixed_code", "")).strip("\n") + "\n"
            stats = edit_stats(code, fixed, language=lang)
            rerun = run_harness(fixed, job)
            rerun_ratio = _pass_ratio(rerun)
            minor = stats["ratio"] <= settings.minor_repair_max_ratio and rerun_ratio > original_ratio
            repair.update({
                "fixed_code": fixed, "changes": str(out.get("changes", "")), "diff": unified(code, fixed),
                **stats, "fixed_pass_ratio": rerun_ratio, "minor": minor,
                "penalty": _repair_penalty(stats["ratio"]) if minor else 0.0,
            })
            if minor:
                effective, effective_code = rerun, fixed
            elif rerun_ratio > original_ratio:
                notes.append(f"Making it pass needed changes to {stats['ratio']:.0%} of the code, "
                             "so this counts as a logic error, not a slip.")
        except llm_mod.LLMError as e:
            repair["error"] = str(e)

    if model is not None and review_future is None:
        review_future = pool.submit(_review, model, problem, effective_code, lang)

    # --- correctness and efficiency come from measurement, not opinion ---------------
    eff_ratio = _pass_ratio(effective)
    correctness = round(weights.correctness * eff_ratio, 2)
    growth = effective.get("growth")
    complexity = None
    if growth and growth.get("status") == "ok":
        startup_ms = growth.get("startup_ms") or 0.0
        min_ms = 2.0 * startup_ms
        complexity = classify(
            growth["points"],
            growth.get("timed_out_at"),
            min_ms=min_ms,
            max_n=problem.max_n,
        )
        complexity["points"] = growth["points"]
        complexity["startup_ms"] = startup_ms
        floor = max(NOISE_FLOOR_MS, min_ms)
        reliable = contiguous_tail(growth["points"], floor, MAX_FIT_POINTS)
        complexity["reliable_points"] = len(reliable)
        complexity["span"] = round(reliable[-1][0] / reliable[0][0], 1) if len(reliable) >= 2 else None
        complexity["n_ref"] = growth.get("n_ref")
        complexity["n_stu"] = growth.get("n_stu")
        complexity["ref_net_ms"] = growth.get("ref_net_ms")
        complexity["stu_net_ms"] = growth.get("stu_net_ms")
        if growth.get("cross_language"):
            complexity["cross_language"] = True
            complexity["ref_startup_ms"] = growth.get("ref_startup_ms")
            complexity["ref_points"] = growth.get("ref_points")
    elif growth:
        complexity = {"tier": None, "label": "error", "note": growth.get("error"), "points": growth.get("points", [])}

    if growth and growth.get("status") == "ok" and growth.get("n_ref") is not None:
        efficiency, eff_detail, ratio = _efficiency_from_reference(growth, weights.efficiency)
        if complexity is not None:
            complexity["ratio"] = ratio
            if growth.get("cross_language") and growth.get("n_stu", 0) >= growth["n_ref"] and growth.get("ref_net_ms") is not None and growth.get("stu_net_ms") is not None:
                stu_by_n = {p["n"]: p["ms"] for p in growth.get("points") or []}
                ref_by_n = {p["n"]: p["ms"] for p in growth.get("ref_points") or []}
                n_small = _pick_cross_language_n_small(stu_by_n, ref_by_n, growth["n_ref"])
                if n_small is not None:
                    ratio_small = stu_by_n[n_small] / max(ref_by_n[n_small], 1e-6)
                    ratio_ref = growth["stu_net_ms"] / max(growth["ref_net_ms"], 1e-6)
                    complexity["n_small"] = n_small
                    complexity["ratio_small"] = round(ratio_small, 4)
                    complexity["ratio_ref"] = round(ratio_ref, 4)
                    complexity["growth_ratio"] = ratio
    else:
        efficiency, eff_detail = _efficiency_points(complexity, problem.target_tier, weights.efficiency)
    if eff_ratio < GROWTH_MIN_PASS_RATIO:
        efficiency, eff_detail = 0.0, "Not measured: fewer than half the tests pass."
    if complexity is not None and "tier" in complexity:
        complexity["estimated_growth"] = _estimated_growth_text(complexity, efficiency)

    # --- logic comes from the rubric review of sanitized code -----------------------
    logic_block = {"available": False}
    logic = 0.0
    if review_future is not None:
        try:
            review = review_future.result()
            logic = round(weights.logic * review["fraction"], 2)
            logic_block = {"available": True, **review}
        except llm_mod.LLMError as e:
            logic_block = {"available": False, "error": str(e)}
    pool.shutdown(wait=False)

    penalty = repair.get("penalty", 0.0)
    max_score = weights.total
    if logic_block["available"]:
        raw_total = correctness + efficiency + logic - penalty
    else:
        # Without the reviewer, rescale the measured parts to the full mark.
        measured_max = weights.correctness + weights.efficiency
        raw_total = (correctness + efficiency) * max_score / measured_max - penalty
        notes.append("Logic review skipped (no OpenAI key or the request failed); "
                     "score rescaled from correctness and efficiency only.")
    score = round(max(0.0, min(max_score, raw_total)), 1)

    verdict = _verdict(score, max_score, original_ratio, repair, efficiency, weights.efficiency)
    return {
        "problem_id": problem.id,
        "score": score, "max_score": max_score, "verdict": verdict,
        "breakdown": {
            "correctness": {"score": correctness, "max": weights.correctness,
                            "detail": f"{eff_ratio:.0%} of tests pass"
                                      + (" after the minimal fix" if effective is not original else "") + "."},
            "efficiency": {"score": efficiency, "max": weights.efficiency, "detail": eff_detail},
            "logic": {"score": logic if logic_block["available"] else None, "max": weights.logic,
                      "detail": logic_block.get("approach") or logic_block.get("error") or "Not reviewed."},
            "penalty": {"score": -penalty, "detail": (
                f"Small slip: the fix changed {repair.get('changed_tokens', 0)} of "
                f"{repair.get('total_tokens', 0)} tokens." if penalty else "No deduction.")},
        },
        "tests": original.get("tests", []),
        "fatal": original.get("fatal"),
        "fixed_tests": effective.get("tests") if effective is not original else None,
        "complexity": complexity,
        "target": TIERS[problem.target_tier],
        "repair": repair,
        "logic": logic_block,
        "notes": notes,
        "sandbox": original.get("sandbox"),
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }


def _estimated_growth_text(complexity: dict, efficiency: float) -> str | None:
    """Only surface the fitted growth label when confidence isn't low and it agrees with reference scoring."""
    tier = complexity.get("tier")
    if tier is None or complexity.get("confidence") == "low":
        return None
    agrees = (efficiency == 3 and tier <= 2) or (efficiency < 3 and tier >= 3)
    if not agrees or not complexity.get("label"):
        return None
    return f"estimated growth: {complexity['label']}"


def _verdict(score, max_score, original_ratio, repair, efficiency, max_efficiency) -> str:
    if original_ratio == 1.0:
        if efficiency < max_efficiency:
            return "Correct, but brute force"
        return "Correct and efficient"
    if repair.get("minor"):
        return "Right idea, small slip"
    if score >= 0.5 * max_score:
        return "Partially correct"
    return "Needs work"
