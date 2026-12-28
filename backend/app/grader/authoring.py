"""LLM question drafting, verification gates (G1-G7), and one-shot repair loop."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from ..config import settings
from . import llm as llm_mod
from .sandbox import run_verify
from .spec import TIERS

REQUIRED_GATES = ("G1", "G2", "G3", "G4", "G5", "G7", "G8")
REPAIRABLE_GATES = ("G1", "G2", "G3", "G8")

RUBRIC_MIN_CRITERIA = 3
RUBRIC_MAX_CRITERIA = 5
RUBRIC_MIN_TOTAL = 6
RUBRIC_MAX_TOTAL = 20

_SYNTAX_PATTERN = re.compile(
    r"\b("
    r"syntax|syntactic|indent|indentation|whitespace|formatting|format style|"
    r"semicolon|semicolons|colon|colons|typo|typos|spelling|pep\s*8|"
    r"comment|comments|docstring|docstrings|variable\s+name|variable\s+names|"
    r"naming\s+convention|naming|code\s+style|style\s+guide"
    r")\b",
    re.IGNORECASE,
)


class AuthoringError(RuntimeError):
    """Raised when drafting fails even after the allowed JSON/schema retry."""

    def __init__(self, message: str, usage: list[dict] | None = None):
        super().__init__(message)
        self.usage = usage or []


class SampleTestDraft(BaseModel):
    input_text: str
    expected_output: str


class RubricCriterionDraft(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1)
    points: int = Field(ge=1, le=20)


class QuestionDraft(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    difficulty: str = Field(default="Medium", max_length=30)
    statement: str = Field(min_length=1)
    input_format: str = Field(min_length=1)
    output_format: str = Field(min_length=1)
    constraints: str = Field(min_length=1)
    starter: str = ""
    sample_tests: list[SampleTestDraft] = Field(min_length=1)
    edge_case_inputs: list[str] = Field(min_length=10, max_length=20)
    reference_solution: str = Field(min_length=1)
    brute_force_solution: str = Field(min_length=1)
    gen_small_source: str = Field(min_length=1)
    gen_source: str = Field(min_length=1)
    validate_source: str = Field(min_length=1)
    checker_kind: Literal["tokens", "float", "custom"] = "tokens"
    custom_checker: str | None = None
    start_n: int = Field(default=128, ge=1)
    max_n: int = Field(default=100_000, ge=10_000)
    target_tier: int = Field(default=2, ge=0, le=4)
    rubric: list[RubricCriterionDraft] = Field(min_length=3, max_length=5)

    @model_validator(mode="after")
    def _validate_custom_checker(self) -> "QuestionDraft":
        if self.checker_kind == "custom" and not (self.custom_checker or "").strip():
            raise ValueError("custom_checker is required when checker_kind is 'custom'")
        if self.start_n > self.max_n:
            raise ValueError("start_n must be <= max_n")
        return self


DRAFT_SYSTEM = (
    "You convert a raw coding interview question pasted by a recruiter into a complete, "
    "machine-verifiable Python stdin/stdout assessment spec.\n"
    "Return ONE valid JSON object with EXACTLY these keys:\n"
    "- title: short string\n"
    "- difficulty: 'Easy', 'Medium', or 'Hard'\n"
    "- statement: clean problem statement (no embedded sample I/O expected values)\n"
    "- input_format: exact stdin format\n"
    "- output_format: exact stdout format\n"
    "- constraints: exact bounds on n and values\n"
    "- starter: short Python starter snippet that reads stdin\n"
    "- sample_tests: list of {input_text, expected_output} matching the recruiter's samples verbatim\n"
    "- edge_case_inputs: list of 10 to 20 raw stdin strings covering edge cases (NO expected outputs)\n"
    "- reference_solution: optimal Python 3 program reading stdin and printing stdout (must handle n >= 10,000 in <= 0.25s CPU and max_n under 5s)\n"
    "- brute_force_solution: deliberately simple, slower Python 3 solution for small inputs (correct on small inputs, strictly slower asymptotically than reference)\n"
    "- gen_small_source: Python defining `def gen_small(rng) -> str:` generating small valid inputs where brute_force_solution finishes fast (< 0.1s)\n"
    "- gen_source: Python defining `def gen(n, rng) -> str:` generating worst-case valid inputs of size n (must satisfy validate() for all n in [start_n, max_n])\n"
    "- validate_source: Python defining `def validate(input_text) -> bool:` strictly enforcing input format and all constraints\n"
    "- checker_kind: 'tokens', 'float', or 'custom' (use 'custom' ONLY if multiple outputs are valid for the same input)\n"
    "- custom_checker: Python defining `def check(input_text, expected_text, output_text) -> bool:` when checker_kind=='custom', else null (must strictly validate output_text against input_text and reject empty output, '-1' when a solution exists, garbage, and wrong values)\n"
    "- start_n: integer (typically 128 or 256)\n"
    "- max_n: integer (>= 10000; choose a size where the optimal reference still finishes well under 5s and brute force is clearly slower)\n"
    "- target_tier: integer 0..4 where 0='O(1)/O(log n)', 1='O(n)', 2='O(n log n)', 3='O(n^2)', 4='O(n^3) or worse'\n"
    "- rubric: list of 3 to 5 objects {id, description, points} with distinct ids and descriptions, points summing to 6..20 (typically 10). "
    "Rubric criteria MUST judge problem-solving logic only and MUST NEVER mention syntax, indentation, whitespace, formatting, comments, docstrings, typos, style, or variable naming.\n"
    "All Python code must use stdlib only. Make sure every sample, edge case, gen_small(rng), and gen(n, rng) output passes validate(input_text)!\n"
    "For gen_small, generate genuinely varied small inputs (including boundary values) so cross-checking catches edge-case bugs."
)

REPAIR_DRAFT_SYSTEM = (
    "You are fixing a drafted FairGrade coding question after automated sandbox verification failed.\n"
    "Inspect the failing gate(s), details, and counterexample(s), fix the root cause (reference_solution, "
    "brute_force_solution, gen_small_source, gen_source, validate_source, edge_case_inputs, custom_checker, etc.), "
    "and return the FULL corrected JSON draft using the exact same schema.\n"
    "Never weaken validate() to accept invalid inputs that violate the problem constraints, and never alter "
    "recruiter-supplied sample tests. Return valid JSON only."
)


def _format_samples(samples: list[dict] | None) -> str:
    if not samples:
        return "None provided separately; extract them verbatim from the question text."
    blocks = []
    for idx, s in enumerate(samples, 1):
        blocks.append(f"Sample {idx} input:\n{s['input_text']}\nSample {idx} expected:\n{s['expected_output']}")
    return "\n\n".join(blocks)


def draft_prompt(raw_text: str, recruiter_samples: list[dict] | None = None) -> str:
    return (
        "Recruiter's pasted question:\n"
        f"{raw_text.strip()}\n\n"
        "Recruiter-supplied sample tests (must be preserved verbatim in sample_tests):\n"
        f"{_format_samples(recruiter_samples)}"
    )


def repair_draft_prompt(
    raw_text: str,
    draft: QuestionDraft,
    failing_gates: list[dict],
    recruiter_samples: list[dict] | None = None,
) -> str:
    gate_summary = json.dumps(failing_gates, indent=2)
    return (
        "Original recruiter question:\n"
        f"{raw_text.strip()}\n\n"
        "Recruiter-supplied sample tests (must NOT be changed):\n"
        f"{_format_samples(recruiter_samples)}\n\n"
        "Failing verification gates and counterexamples:\n"
        f"{gate_summary}\n\n"
        "Current draft JSON to repair:\n"
        f"{draft.model_dump_json(indent=2)}"
    )


def _call_and_validate(
    model: llm_mod.JSONModel,
    system: str,
    user: str,
    purpose: str,
    recruiter_samples: list[dict] | None = None,
) -> tuple[QuestionDraft, list[dict]]:
    usage: list[dict] = []
    last_err = ""
    for attempt in range(2):
        step_purpose = purpose if attempt == 0 else f"{purpose}_retry"
        prompt = user if attempt == 0 else (
            f"{user}\n\nYour previous reply was invalid:\n{last_err}\n"
            "Fix the JSON structure/fields and return a single valid JSON object only."
        )
        try:
            data, rec = llm_mod.call_json_with_usage(model, system, prompt, purpose=step_purpose)
            usage.append(rec.to_dict())
        except llm_mod.LLMJSONError as e:
            if e.record is not None:
                usage.append(e.record.to_dict())
            last_err = str(e)
            continue
        except llm_mod.LLMError as e:
            raise AuthoringError(str(e), usage=usage) from e

        try:
            draft = QuestionDraft.model_validate(data)
        except ValidationError as e:
            last_err = str(e)
            continue

        # Never let the LLM alter recruiter-supplied sample tests.
        if recruiter_samples:
            draft = draft.model_copy(update={
                "sample_tests": [
                    SampleTestDraft(
                        input_text=s["input_text"],
                        expected_output=s["expected_output"],
                    )
                    for s in recruiter_samples
                ]
            })
        return draft, usage

    raise AuthoringError(f"LLM did not return a valid question draft after retry: {last_err}", usage=usage)


def draft_question(
    raw_text: str,
    model: llm_mod.JSONModel,
    recruiter_samples: list[dict] | None = None,
) -> tuple[QuestionDraft, list[dict]]:
    """Run one structured JSON draft call (plus 1 retry on invalid JSON or schema)."""
    return _call_and_validate(
        model,
        DRAFT_SYSTEM,
        draft_prompt(raw_text, recruiter_samples),
        purpose="draft",
        recruiter_samples=recruiter_samples,
    )


def repair_question_draft(
    raw_text: str,
    draft: QuestionDraft,
    failing_gates: list[dict],
    model: llm_mod.JSONModel,
    recruiter_samples: list[dict] | None = None,
) -> tuple[QuestionDraft, list[dict]]:
    """Send failing G1/G2/G3 gates and counterexamples back to the LLM once for repair."""
    return _call_and_validate(
        model,
        REPAIR_DRAFT_SYSTEM,
        repair_draft_prompt(raw_text, draft, failing_gates, recruiter_samples),
        purpose="repair",
        recruiter_samples=recruiter_samples,
    )


def check_g7_rubric(rubric: list[dict]) -> dict:
    """Validate G7: 3-5 distinct criteria, sensible total points (6-20), no syntax terms."""
    issues: list[str] = []
    count = len(rubric)
    if count < RUBRIC_MIN_CRITERIA or count > RUBRIC_MAX_CRITERIA:
        issues.append(f"Rubric must have {RUBRIC_MIN_CRITERIA}-{RUBRIC_MAX_CRITERIA} criteria (got {count}).")

    seen_ids: set[str] = set()
    seen_descs: set[str] = set()
    total = 0
    for idx, c in enumerate(rubric, 1):
        cid = str(c.get("id", "")).strip()
        desc = str(c.get("description", "")).strip()
        try:
            pts = int(c.get("points", 0))
        except (TypeError, ValueError):
            pts = 0
        if not cid:
            issues.append(f"Criterion {idx} has an empty id.")
        elif cid.lower() in seen_ids:
            issues.append(f"Duplicate criterion id '{cid}'.")
        else:
            seen_ids.add(cid.lower())

        norm_desc = " ".join(desc.lower().split())
        if not norm_desc:
            issues.append(f"Criterion '{cid or idx}' has an empty description.")
        elif norm_desc in seen_descs:
            issues.append(f"Duplicate criterion description for '{cid or idx}'.")
        else:
            seen_descs.add(norm_desc)

        if pts < 1:
            issues.append(f"Criterion '{cid or idx}' must have at least 1 point (got {pts}).")
        total += max(0, pts)

        match = _SYNTAX_PATTERN.search(desc) or _SYNTAX_PATTERN.search(cid)
        if match:
            issues.append(
                f"Criterion '{cid or idx}' mentions '{match.group(0)}' (rubric must judge logic, not syntax/style)."
            )

    if total < RUBRIC_MIN_TOTAL or total > RUBRIC_MAX_TOTAL:
        issues.append(
            f"Rubric points must total between {RUBRIC_MIN_TOTAL} and {RUBRIC_MAX_TOTAL} (got {total})."
        )

    passed = len(issues) == 0
    detail = (
        f"{count} distinct logic criteria totaling {total} points."
        if passed
        else " ".join(issues)
    )
    return {
        "id": "G7",
        "name": "Rubric",
        "passed": passed,
        "warning": False,
        "detail": detail,
        "counterexample": None,
        "count": count,
        "total_points": total,
        "issues": issues,
    }


def _failed_sandbox_gates(reason: str) -> dict[str, dict]:
    names = {
        "G1": "Reference runs",
        "G2": "Constraints",
        "G3": "Cross-check",
        "G4": "Expected outputs",
        "G5": "Speed",
        "G6": "Separation",
        "G8": "Checker strictness",
    }
    return {
        gid: {
            "id": gid,
            "name": name,
            "passed": False,
            "warning": gid == "G6",
            "detail": reason,
            "counterexample": {"error": reason},
        }
        for gid, name in names.items()
    }


def is_verified(gates: dict[str, dict]) -> bool:
    """Status reaches verified iff G1-G5 and G7 pass (G6 is a warning gate)."""
    return all(bool(gates.get(gid, {}).get("passed")) for gid in REQUIRED_GATES)


def run_all_gates(
    *,
    reference_solution: str,
    brute_force_solution: str,
    gen_small_source: str,
    gen_source: str,
    validate_source: str,
    checker_kind: str,
    custom_checker: str | None,
    samples: list[dict],
    edge_cases: list[str],
    extra_tests: list[dict] | None,
    start_n: int,
    max_n: int,
    rubric: list[dict],
    language: str = "python",
) -> dict:
    """Run G1-G6 inside the sandbox and G7 in Python; return gates, computed_tests, verified."""
    job = {
        "language": language,
        "checker": checker_kind,
        "check_source": custom_checker,
        "gen_small_source": gen_small_source,
        "gen_source": gen_source,
        "validate_source": validate_source,
        "samples": [{"input": s["input_text"], "expected": s["expected_output"]} for s in samples],
        "edge_cases": list(edge_cases),
        "extra_tests": [
            {
                "input": t["input_text"],
                "expected": t.get("expected_output", ""),
                "is_sample": bool(t.get("is_sample", False)),
                "origin": t.get("origin", "author"),
            }
            for t in (extra_tests or [])
        ],
        "start_n": start_n,
        "max_n": max_n,
        "test_timeout": 5.0,
        "cross_check_count": settings.cross_check_count,
        "cross_check_timeout": 2.0,
        "checker_strictness_count": settings.checker_strictness_count,
        "seed": 1234,
        "efficiency_weight": settings.weights.efficiency,
    }
    report = run_verify(reference_solution, brute_force_solution, job)
    sandbox = report.get("sandbox", "local")
    if report.get("fatal"):
        gates = _failed_sandbox_gates(report["fatal"].get("error", "Verification timed out"))
        computed_tests: list[dict] = []
    else:
        gates = dict(report.get("gates") or {})
        computed_tests = list(report.get("computed_tests") or [])
    gates["G7"] = check_g7_rubric(rubric)
    verified = is_verified(gates)
    return {
        "gates": gates,
        "computed_tests": computed_tests,
        "verified": verified,
        "sandbox": sandbox,
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }


def draft_to_verify_result(
    draft: QuestionDraft,
    extra_tests: list[dict] | None = None,
) -> dict:
    return run_all_gates(
        reference_solution=draft.reference_solution,
        brute_force_solution=draft.brute_force_solution,
        gen_small_source=draft.gen_small_source,
        gen_source=draft.gen_source,
        validate_source=draft.validate_source,
        checker_kind=draft.checker_kind,
        custom_checker=draft.custom_checker,
        samples=[s.model_dump() for s in draft.sample_tests],
        edge_cases=draft.edge_case_inputs,
        extra_tests=extra_tests,
        start_n=draft.start_n,
        max_n=draft.max_n,
        rubric=[c.model_dump() for c in draft.rubric],
    )


def _progress(cb: Callable[[str, int], None] | None, step: str, pct: int) -> None:
    if cb is not None:
        cb(step, pct)


def generate_and_verify(
    raw_text: str,
    model: llm_mod.JSONModel,
    recruiter_samples: list[dict] | None = None,
    on_progress: Callable[[str, int], None] | None = None,
) -> dict:
    """Draft a question from raw text, run G1-G7, and do at most one repair loop on G1/G2/G3 failure."""
    _progress(on_progress, "Drafting question specification with LLM…", 10)
    draft, usage = draft_question(raw_text, model, recruiter_samples=recruiter_samples)

    _progress(on_progress, "Running verification gates G1–G8 in sandbox…", 35)
    result = draft_to_verify_result(draft)
    gates = result["gates"]

    failing_repairable = [
        gates[gid]
        for gid in REPAIRABLE_GATES
        if gid in gates and not gates[gid].get("passed")
    ]
    repair_attempted = False
    repaired_from_gates: list[str] = []
    if failing_repairable:
        repair_attempted = True
        repaired_from_gates = [g["id"] for g in failing_repairable]
        _progress(
            on_progress,
            f"Gate(s) {', '.join(repaired_from_gates)} failed; requesting one LLM repair…",
            60,
        )
        try:
            repaired_draft, repair_usage = repair_question_draft(
                raw_text, draft, failing_repairable, model, recruiter_samples=recruiter_samples
            )
            usage.extend(repair_usage)
            draft = repaired_draft
            _progress(on_progress, "Re-running all verification gates G1–G8…", 80)
            result = draft_to_verify_result(draft)
        except AuthoringError as e:
            usage.extend(e.usage)
            result["repair_error"] = str(e)

    _progress(on_progress, "Saving verified draft and gate results…", 95)
    return {
        "draft": draft,
        "gates": result["gates"],
        "computed_tests": result["computed_tests"],
        "verified": result["verified"],
        "sandbox": result["sandbox"],
        "verified_at": result["verified_at"],
        "repair_attempted": repair_attempted,
        "repaired_from_gates": repaired_from_gates,
        "repair_error": result.get("repair_error"),
        "llm_usage": usage,
        "target": TIERS[draft.target_tier],
    }


def summarize_llm_usage(records: list[dict]) -> dict:
    prompt_tokens = sum(int(r.get("prompt_tokens", 0) or 0) for r in records)
    completion_tokens = sum(int(r.get("completion_tokens", 0) or 0) for r in records)
    total_tokens = sum(int(r.get("total_tokens", 0) or 0) for r in records)
    elapsed_s = round(sum(float(r.get("elapsed_s", 0.0) or 0.0) for r in records), 3)
    models = sorted({str(r.get("model", "")) for r in records if r.get("model")})
    return {
        "calls": len(records),
        "models": models,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "elapsed_s": elapsed_s,
    }
