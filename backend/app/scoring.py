"""Shared marks allocation and override resolution helpers."""
from __future__ import annotations

from collections.abc import Iterable

from .models import AssessmentQuestion, AuditLog, Grade


def allocate_question_marks(
    total_marks: float,
    aq_rows: list[AssessmentQuestion],
) -> dict[int, float]:
    """Split `total_marks` across questions proportionally to `points_weight`.

    Assigns any tiny rounding residual to the last question so the shares sum
    to `round(total_marks, 2)` exactly.
    """
    if not aq_rows:
        return {}
    target_total = round(float(total_marks), 2)
    weight_sum = sum(max(0.0, float(r.points_weight)) for r in aq_rows)
    out: dict[int, float] = {}
    if weight_sum <= 0:
        equal = round(target_total / len(aq_rows), 2)
        for i, r in enumerate(aq_rows):
            if i == len(aq_rows) - 1:
                out[r.question_id] = round(target_total - sum(out.values()), 2)
            else:
                out[r.question_id] = equal
        return out

    running = 0.0
    for i, r in enumerate(aq_rows):
        if i == len(aq_rows) - 1:
            out[r.question_id] = round(max(0.0, target_total - running), 2)
        else:
            share = round(target_total * max(0.0, float(r.points_weight)) / weight_sum, 2)
            out[r.question_id] = share
            running += share
    return out


def grade_marks(grade: Grade | None, q_max_marks: float) -> float | None:
    """Convert a Grade row's raw score into the question's allocated marks."""
    if grade is None:
        return None
    raw_max = 10.0
    if isinstance(grade.result_json, dict) and grade.result_json.get("max_score") is not None:
        raw_max = float(grade.result_json["max_score"])
    if raw_max <= 0:
        return 0.0
    return round(max(0.0, min(q_max_marks, (float(grade.score) / raw_max) * q_max_marks)), 2)


def active_override(audit_rows: Iterable[AuditLog]) -> AuditLog | None:
    """Return the active override entry, or None if never overridden or later removed."""
    latest: AuditLog | None = None
    for row in audit_rows:
        if row.action not in ("override", "override_removed"):
            continue
        if latest is None or (row.created_at, row.id or 0) >= (latest.created_at, latest.id or 0):
            latest = row
    if latest is not None and latest.action == "override":
        return latest
    return None


def resolve_effective_score(
    latest_grade: Grade | None,
    audit_rows: Iterable[AuditLog],
    q_max_marks: float,
) -> tuple[float | None, float | None, AuditLog | None]:
    """Return `(effective_score, auto_grade_score, active_override_entry)`.

    An override remains effective until explicitly removed by an
    `override_removed` audit entry, even if a regrade adds a newer Grade row.
    """
    auto_score = grade_marks(latest_grade, q_max_marks)
    ov = active_override(audit_rows)
    if ov is None or ov.new_score is None:
        return auto_score, auto_score, None
    if ov.max_score and ov.max_score > 0 and abs(ov.max_score - q_max_marks) > 1e-6:
        eff = round(max(0.0, min(q_max_marks, (float(ov.new_score) / float(ov.max_score)) * q_max_marks)), 2)
    else:
        eff = round(max(0.0, min(q_max_marks, float(ov.new_score))), 2)
    return eff, auto_score, ov


def fmt_mark(value: float | None) -> str:
    """Format marks cleanly without trailing `.0` or `.00`."""
    if value is None:
        return "—"
    rounded = round(float(value), 2)
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")
