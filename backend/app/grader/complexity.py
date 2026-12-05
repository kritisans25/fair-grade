"""Turn (n, time) measurements into a growth-rate class."""
from __future__ import annotations

import math

from ..problems import TIERS

NOISE_FLOOR_MS = 2.0  # points faster than this are mostly timer and IPC noise
MIN_POINTS = 3
FIT_POINTS = 5
NEAR_LINEAR = "O(n) – O(n log n)"


def _fit_slope(xs: list[float], ys: list[float]) -> float:
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0


def _residual(points: list[tuple[int, float]], model) -> float:
    """Spread of log(t / model(n)); a perfect model gives a constant ratio."""
    logs = [math.log(t) - math.log(model(n)) for n, t in points]
    mean = sum(logs) / len(logs)
    return sum((v - mean) ** 2 for v in logs)


def classify(raw_points: list[dict], timed_out_at: int | None = None) -> dict:
    points = [(p["n"], p["ms"]) for p in raw_points if p["ms"] >= NOISE_FLOOR_MS]
    points = points[-FIT_POINTS:]
    if len(points) < MIN_POINTS:
        # Fast at every size we tried, up to a large n: treat as linear or better.
        if raw_points and raw_points[-1]["n"] >= 1 << 18:
            return {"tier": 1, "label": NEAR_LINEAR, "slope": None, "confidence": "low",
                    "note": "Too fast to time precisely even at large n"}
        return {"tier": None, "label": "unknown", "slope": None, "confidence": "none",
                "note": "Not enough timing data"}

    slope = _fit_slope([math.log(n) for n, _ in points], [math.log(t) for _, t in points])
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
    # A run that hit the time limit while the previous size was still quick is super-linear.
    if timed_out_at is not None and tier < 3:
        tier = 3
    # How close the slope sits to a clean exponent (n log n looks like ~1.1 over these ranges).
    spread = min(abs(slope - c) for c in (0, 1, 1.15, 2, 3))
    confidence = "high" if spread < 0.2 else "medium" if spread < 0.35 else "low"
    label = NEAR_LINEAR if tier in (1, 2) else TIERS[tier]
    return {"tier": tier, "label": label, "slope": round(slope, 2), "confidence": confidence,
            "note": None}
