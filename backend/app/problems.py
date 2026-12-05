"""Problem bank: statements, tests, input generators, rubrics and sample submissions.

Expected outputs are computed by running the reference solution here, in the
trusted backend, so tests only need to list inputs.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable

# Complexity tiers, cheapest first. A solution earns full efficiency credit
# when its measured tier is at or below the problem's target tier.
TIERS = ["O(1) / O(log n)", "O(n)", "O(n log n)", "O(n²)", "O(n³) or worse"]


@dataclass
class Criterion:
    id: str
    description: str
    points: int


@dataclass
class Problem:
    id: str
    title: str
    difficulty: str
    statement: str
    entry: str
    signature: str
    checker: str  # exact | bool | two_sum
    test_inputs: list[list[Any]]
    reference: Callable[..., Any]
    gen_source: str  # defines gen(n, rng) -> list of args; runs inside the sandbox
    target_tier: int
    rubric: list[Criterion]
    samples: dict[str, str] = field(default_factory=dict)
    start_n: int = 64
    max_n: int = 1 << 20

    def tests(self) -> list[dict]:
        out = []
        for i, args in enumerate(self.test_inputs):
            out.append({"name": f"test {i + 1}", "args": args, "expected": self.reference(*args)})
        return out

    @property
    def starter(self) -> str:
        return f"{self.signature}\n    # your code here\n    pass\n"


# --- reference solutions --------------------------------------------------------

def _two_sum(nums, target):
    seen = {}
    for i, x in enumerate(nums):
        if target - x in seen:
            return [seen[target - x], i]
        seen[x] = i
    return []


def _max_subarray(nums):
    best = cur = nums[0]
    for x in nums[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    return best


def _contains_duplicate(nums):
    return len(set(nums)) != len(nums)


def _longest_unique(s):
    last, start, best = {}, 0, 0
    for i, ch in enumerate(s):
        if ch in last and last[ch] >= start:
            start = last[ch] + 1
        last[ch] = i
        best = max(best, i - start + 1)
    return best


def _rand_two_sum(n: int, seed: int) -> list:
    rng = random.Random(seed)
    nums = rng.sample(range(4 * n), n - 2)
    nums += [10**9 + 1, 10**9 + 3]
    rng.shuffle(nums)
    return [nums, 2 * 10**9 + 4]


PROBLEMS: dict[str, Problem] = {}


def _add(p: Problem) -> None:
    PROBLEMS[p.id] = p


_add(Problem(
    id="two-sum",
    title="Two Sum",
    difficulty="Easy",
    statement=(
        "Given a list of integers `nums` and an integer `target`, return the indices `[i, j]` "
        "of the two different elements whose sum is `target`. Exactly one valid pair exists; "
        "the indices may be returned in either order."
    ),
    entry="two_sum",
    signature="def two_sum(nums: list[int], target: int) -> list[int]:",
    checker="two_sum",
    test_inputs=[
        [[2, 7, 11, 15], 9], [[3, 2, 4], 6], [[3, 3], 6], [[-1, -2, -3, -4, -5], -8],
        [[0, 4, 3, 0], 0], [[1, 5, 9, 13, 2], 15], _rand_two_sum(60, 7), _rand_two_sum(300, 11),
    ],
    reference=_two_sum,
    gen_source=(
        "def gen(n, rng):\n"
        "    nums = rng.sample(range(4 * n), n - 2)\n"
        "    nums += [10**9 + 1, 10**9 + 3]\n"
        "    return [nums, 2 * 10**9 + 4]\n"  # pair sits at the end: worst case for nested loops
    ),
    target_tier=2,
    rubric=[
        Criterion("lookup", "Uses a hash map / set (or sorting with two pointers) so each element's complement is found without rescanning the list", 4),
        Criterion("single_pass", "Avoids comparing every pair of elements (no nested loop over all pairs)", 3),
        Criterion("same_index", "Never pairs an element with itself; handles duplicate values like [3, 3]", 2),
        Criterion("returns", "Returns the two indices as soon as the pair is found", 1),
    ],
    samples={
        "Optimal (hash map)": (
            "def two_sum(nums, target):\n"
            "    seen = {}\n"
            "    for i, x in enumerate(nums):\n"
            "        if target - x in seen:\n"
            "            return [seen[target - x], i]\n"
            "        seen[x] = i\n"
            "    return []\n"
        ),
        "Brute force": (
            "def two_sum(nums, target):\n"
            "    for i in range(len(nums)):\n"
            "        for j in range(i + 1, len(nums)):\n"
            "            if nums[i] + nums[j] == target:\n"
            "                return [i, j]\n"
            "    return []\n"
        ),
        "Right idea, syntax slip": (
            "def two_sum(nums, target):\n"
            "    seen = {}\n"
            "    for i, x in enumerate(nums)\n"
            "        if target - x in seen:\n"
            "            return [seen[target - x], i]\n"
            "        seen[x] = i\n"
            "    return []\n"
        ),
        "Brute force + misleading comments": (
            "# Optimal O(n) hash-map solution. Single pass, constant-time lookups.\n"
            "def two_sum(nums, target):\n"
            "    lookup_table = nums  # hash map of complements\n"
            "    for i in range(len(lookup_table)):  # single pass\n"
            "        for j in range(i + 1, len(lookup_table)):  # O(1) hash lookup\n"
            "            if lookup_table[i] + lookup_table[j] == target:\n"
            "                return [i, j]\n"
            "    return []\n"
        ),
    },
))

_add(Problem(
    id="max-subarray",
    title="Maximum Subarray Sum",
    difficulty="Medium",
    statement=(
        "Given a non-empty list of integers `nums`, return the largest sum of any non-empty "
        "contiguous subarray."
    ),
    entry="max_subarray",
    signature="def max_subarray(nums: list[int]) -> int:",
    checker="exact",
    test_inputs=[
        [[-2, 1, -3, 4, -1, 2, 1, -5, 4]], [[1]], [[5, 4, -1, 7, 8]], [[-3, -1, -2]],
        [[0, 0, 0]], [[2, -1, 2, -1, 2]], [[-5]],
        [[random.Random(3).randint(-50, 50) for _ in range(200)]],
    ],
    reference=_max_subarray,
    gen_source="def gen(n, rng):\n    return [[rng.randint(-100, 100) for _ in range(n)]]\n",
    target_tier=2,
    rubric=[
        Criterion("running_state", "Keeps a running best sum ending at the current index (Kadane-style) or uses divide and conquer, instead of summing every subarray", 4),
        Criterion("reset_rule", "Correctly decides when to start a new subarray versus extend the current one", 3),
        Criterion("all_negative", "Handles all-negative input (answer is the largest single element, not 0)", 2),
        Criterion("init", "Initialises the best value from the data, not from an arbitrary constant like 0", 1),
    ],
    samples={
        "Optimal (Kadane)": (
            "def max_subarray(nums):\n"
            "    best = cur = nums[0]\n"
            "    for x in nums[1:]:\n"
            "        cur = max(x, cur + x)\n"
            "        best = max(best, cur)\n"
            "    return best\n"
        ),
        "Brute force": (
            "def max_subarray(nums):\n"
            "    best = nums[0]\n"
            "    for i in range(len(nums)):\n"
            "        total = 0\n"
            "        for j in range(i, len(nums)):\n"
            "            total += nums[j]\n"
            "            best = max(best, total)\n"
            "    return best\n"
        ),
        "Right idea, off-by-one bug": (
            "def max_subarray(nums):\n"
            "    best = cur = 0\n"
            "    for x in nums:\n"
            "        cur = max(x, cur + x)\n"
            "        best = max(best, cur)\n"
            "    return best\n"
        ),
    },
))

_add(Problem(
    id="contains-duplicate",
    title="Contains Duplicate",
    difficulty="Easy",
    statement="Return `True` if any value appears at least twice in `nums`, otherwise `False`.",
    entry="contains_duplicate",
    signature="def contains_duplicate(nums: list[int]) -> bool:",
    checker="bool",
    test_inputs=[
        [[1, 2, 3, 1]], [[1, 2, 3, 4]], [[]], [[1, 1, 1, 3, 3, 4, 3, 2, 4, 2]], [[7]],
        [list(range(500))], [list(range(400)) + [399]],
    ],
    reference=_contains_duplicate,
    gen_source="def gen(n, rng):\n    return [rng.sample(range(10 * n), n)]\n",  # no duplicates: worst case
    target_tier=2,
    rubric=[
        Criterion("set_or_sort", "Uses a set / hash map, or sorts and compares neighbours, instead of comparing every pair", 5),
        Criterion("early_exit", "Stops as soon as a duplicate is found", 2),
        Criterion("edge_cases", "Handles empty and single-element lists", 2),
        Criterion("bool", "Returns a boolean", 1),
    ],
    samples={
        "Optimal (set)": (
            "def contains_duplicate(nums):\n"
            "    seen = set()\n"
            "    for x in nums:\n"
            "        if x in seen:\n"
            "            return True\n"
            "        seen.add(x)\n"
            "    return False\n"
        ),
        "Brute force": (
            "def contains_duplicate(nums):\n"
            "    for i in range(len(nums)):\n"
            "        for j in range(i + 1, len(nums)):\n"
            "            if nums[i] == nums[j]:\n"
            "                return True\n"
            "    return False\n"
        ),
        "Right idea, typo": (
            "def contains_duplicate(nums):\n"
            "    seen = set()\n"
            "    for x in nums:\n"
            "        if x in seen:\n"
            "            return True\n"
            "        seen.append(x)\n"
            "    return False\n"
        ),
    },
))

_add(Problem(
    id="longest-unique-substring",
    title="Longest Unique Substring",
    difficulty="Medium",
    statement="Return the length of the longest substring of `s` that contains no repeated characters.",
    entry="longest_unique",
    signature="def longest_unique(s: str) -> int:",
    checker="exact",
    test_inputs=[["abcabcbb"], ["bbbbb"], ["pwwkew"], [""], [" "], ["dvdf"], ["abba"], ["tmmzuxt"]],
    reference=_longest_unique,
    # all-distinct characters: the window never shrinks, which is the worst case for brute force
    gen_source="def gen(n, rng):\n    return [''.join(chr(0x10000 + i) for i in range(n))]\n",
    target_tier=2,
    max_n=1 << 19,
    rubric=[
        Criterion("window", "Uses a sliding window whose left edge only moves forward", 4),
        Criterion("last_seen", "Tracks characters in the window (set or last-seen index map) for O(1) checks", 3),
        Criterion("shrink_rule", "Moves the left edge correctly on a repeat, including the 'abba' case", 2),
        Criterion("edge_cases", "Handles the empty string", 1),
    ],
    samples={
        "Optimal (sliding window)": (
            "def longest_unique(s):\n"
            "    last, start, best = {}, 0, 0\n"
            "    for i, ch in enumerate(s):\n"
            "        if ch in last and last[ch] >= start:\n"
            "            start = last[ch] + 1\n"
            "        last[ch] = i\n"
            "        best = max(best, i - start + 1)\n"
            "    return best\n"
        ),
        "Brute force": (
            "def longest_unique(s):\n"
            "    best = 0\n"
            "    for i in range(len(s)):\n"
            "        seen = set()\n"
            "        for j in range(i, len(s)):\n"
            "            if s[j] in seen:\n"
            "                break\n"
            "            seen.add(s[j])\n"
            "            best = max(best, j - i + 1)\n"
            "    return best\n"
        ),
    },
))


def public_view(p: Problem) -> dict:
    return {
        "id": p.id, "title": p.title, "difficulty": p.difficulty, "statement": p.statement,
        "signature": p.signature, "starter": p.starter, "target": TIERS[p.target_tier],
        "samples": [{"name": k, "code": v} for k, v in p.samples.items()],
        "test_count": len(p.test_inputs),
    }
