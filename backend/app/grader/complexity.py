"""Turn (n, time) measurements into a growth-rate class."""
from __future__ import annotations

import math
import statistics

from .spec import TIERS

NOISE_FLOOR_MS = 2.0  # points faster than this are mostly timer and IPC noise
MIN_POINTS = 3
MAX_FIT_POINTS = 12
MIN_SPAN = 16
NEAR_LINEAR = "O(n) – O(n log n)"


def _fit_slope(points: list[tuple[int, float]]) -> float:
    """Theil-Sen median of pairwise slopes on (log n, log ms)."""
    slopes = []
    for i in range(len(points)):
        n1, t1 = points[i]
        x1, y1 = math.log(n1), math.log(t1)
        for j in range(i + 1, len(points)):
            n2, t2 = points[j]
            if n2 > n1:
                slopes.append((math.log(t2) - y1) / (math.log(n2) - x1))
    return statistics.median(slopes) if slopes else 0.0


def _residual(points: list[tuple[int, float]], model) -> float:
    """Spread of log(t / model(n)); a perfect model gives a constant ratio."""
    logs = [math.log(t) - math.log(model(n)) for n, t in points]
    mean = sum(logs) / len(logs)
    return sum((v - mean) ** 2 for v in logs)


def _slope_tier(points: list[tuple[int, float]]) -> tuple[float, int]:
    slope = _fit_slope(points)
    if slope < 0.5:
        tier = 0
    elif slope < 1.4:
        # Cache and allocator effects make O(n) and O(n log n) hard to tell apart by timing,
        # so both are reported as near-linear; the fit only picks the closer of the two.
        lin = _residual(points, lambda n: n)
        nlogn = _residual(points, lambda n: n * math.log(n))
        tier = 1 if lin <= nlogn else 2
    elif slope < 2.5:
        tier = 3
    else:
        tier = 4
    return slope, tier


def _build_result(points: list[tuple[int, float]], slope: float, tier: int) -> dict:
    span = points[-1][0] / points[0][0]
    spread = min(abs(slope - c) for c in (0, 1, 1.15, 2, 3))
    confidence = "high" if spread < 0.2 else "medium" if spread < 0.35 else "low"
    note = None
    if span < MIN_SPAN:
        confidence = "low"
        note = f"Narrow n span ({span:.1f}x < {MIN_SPAN}x)"
    label = NEAR_LINEAR if tier in (1, 2) else TIERS[tier]
    return {"tier": tier, "label": label, "slope": round(slope, 2),
            "confidence": confidence, "note": note}


def contiguous_tail(raw_points: list[dict], floor: float,
                    limit: int = MAX_FIT_POINTS) -> list[tuple[int, float]]:
    """Keep the largest contiguous suffix with ms >= floor, stopping at the first point below."""
    tail: list[tuple[int, float]] = []
    for p in reversed(raw_points):
        if p["ms"] < floor:
            break
        tail.append((p["n"], p["ms"]))
    tail.reverse()
    return tail[-limit:]


def classify(raw_points: list[dict], timed_out_at: int | None = None,
             min_ms: float | None = None, max_n: int | None = None) -> dict:
    floor = max(NOISE_FLOOR_MS, min_ms or 0.0)
    points = contiguous_tail(raw_points, floor, MAX_FIT_POINTS)

    if timed_out_at is not None:
        if len(points) >= 2:
            slope, tier = _slope_tier(points)
            return _build_result(points, slope, max(tier, 3))
        if max_n is not None and timed_out_at <= max_n / 64:
            return {"tier": 3, "label": TIERS[3], "slope": None,
                    "confidence": "low", "note": "timed out on small inputs"}

    if len(points) < MIN_POINTS:
        # Fast at every size we tried, up to a large n: treat as linear or better.
        if raw_points and raw_points[-1]["n"] >= 1 << 18:
            return {"tier": 1, "label": NEAR_LINEAR, "slope": None, "confidence": "low",
                    "note": "Too fast to time precisely even at large n"}
        return {"tier": None, "label": "unknown", "slope": None, "confidence": "none",
                "note": "Not enough timing data"}

    slope, tier = _slope_tier(points)
    return _build_result(points, slope, tier)
