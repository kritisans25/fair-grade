"""Idempotent database seed: creates demo recruiter and the 4 starter questions.

Usage (from backend/):
    python -m app.seed
"""
from __future__ import annotations

import random
from typing import Callable

from sqlmodel import Session, select

from .auth import hash_password
from .config import settings
from .db import engine
from .models import Question, TestCase, User


# --- input builders & reference solutions -------------------------------------

def _fmt_two_sum(nums: list[int], target: int) -> str:
    return f"{len(nums)} {target}\n" + " ".join(map(str, nums)) + "\n"


def _ref_two_sum(input_text: str) -> str:
    parts = input_text.split()
    n, target = int(parts[0]), int(parts[1])
    nums = [int(x) for x in parts[2:2 + n]]
    seen: dict[int, int] = {}
    for i, x in enumerate(nums):
        if target - x in seen:
            return f"{seen[target - x]} {i}"
        seen[x] = i
    return ""


def _fmt_int_list(nums: list[int]) -> str:
    body = " ".join(map(str, nums))
    return f"{len(nums)}\n{body}\n" if body else f"{len(nums)}\n"


def _ref_max_subarray(input_text: str) -> str:
    parts = input_text.split()
    n = int(parts[0])
    nums = [int(x) for x in parts[1:1 + n]]
    best = cur = nums[0]
    for x in nums[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    return str(best)


def _ref_contains_duplicate(input_text: str) -> str:
    parts = input_text.split()
    n = int(parts[0])
    nums = [int(x) for x in parts[1:1 + n]]
    return "true" if len(set(nums)) != len(nums) else "false"


def _ref_longest_unique(input_text: str) -> str:
    s = input_text.rstrip("\r\n")
    last: dict[str, int] = {}
    start = best = 0
    for i, ch in enumerate(s):
        if ch in last and last[ch] >= start:
            start = last[ch] + 1
        last[ch] = i
        best = max(best, i - start + 1)
    return str(best)


def _rand_two_sum(n: int, seed: int) -> str:
    rng = random.Random(seed)
    nums = rng.sample(range(4 * n), n - 2)
    nums += [10**9 + 1, 10**9 + 3]
    rng.shuffle(nums)
    return _fmt_two_sum(nums, 2 * 10**9 + 4)


def _build_tests(inputs: list[str], reference: Callable[[str], str]) -> list[dict]:
    return [
        {
            "input_text": inp,
            "expected_output": reference(inp),
            "is_sample": i < 2,
            "origin": "author",
            "order": i,
        }
        for i, inp in enumerate(inputs)
    ]


SEED_QUESTIONS: list[dict] = [
    {
        "title": "Two Sum",
        "difficulty": "Easy",
        "statement": (
            "Given an array of integers `nums` and an integer `target`, print the 0-based indices `i j` "
            "of the two different elements whose sum is `target`. Exactly one valid pair exists; "
            "the indices may be printed in either order.\n"
            "Input format: line 1 has `n` and `target`; line 2 has `n` space-separated integers."
        ),
        "input_format": "Line 1: n target\nLine 2: n space-separated integers",
        "output_format": "Two space-separated 0-based indices: i j",
        "constraints": "2 <= n <= 10^5, -10^9 <= nums[i], target <= 10^9",
        "starter": (
            "import sys\n\n"
            "data = sys.stdin.read().split()\n"
            "n, target = int(data[0]), int(data[1])\n"
            "nums = list(map(int, data[2:2 + n]))\n\n"
            "# your code here\n"
        ),
        "checker_kind": "custom",
        "custom_checker": (
            "def check(input_text, expected_text, output_text):\n"
            "    parts = input_text.split()\n"
            "    n, target = int(parts[0]), int(parts[1])\n"
            "    nums = [int(x) for x in parts[2:2 + n]]\n"
            "    out = output_text.split()\n"
            "    if len(out) != 2:\n"
            "        return False\n"
            "    try:\n"
            "        i, j = int(out[0]), int(out[1])\n"
            "    except ValueError:\n"
            "        return False\n"
            "    return i != j and 0 <= i < n and 0 <= j < n and nums[i] + nums[j] == target\n"
        ),
        "generator_source": (
            "def gen(n, rng):\n"
            "    nums = rng.sample(range(4 * n), n - 2)\n"
            "    nums += [10**9 + 1, 10**9 + 3]\n"
            "    return f'{n} {2 * 10**9 + 4}\\n' + ' '.join(map(str, nums)) + '\\n'\n"
        ),
        "start_n": 128,
        "max_n": 1 << 20,
        "target_tier": 2,
        "rubric": [
            {"id": "lookup", "description": "Uses a hash map / set (or sorting with two pointers) so each element's complement is found without rescanning the list", "points": 4},
            {"id": "single_pass", "description": "Avoids comparing every pair of elements (no nested loop over all pairs)", "points": 3},
            {"id": "same_index", "description": "Never pairs an element with itself; handles duplicate values like [3, 3]", "points": 2},
            {"id": "returns", "description": "Outputs the two indices as soon as the pair is found", "points": 1},
        ],
        "reference_solution": (
            "import sys\n\n"
            "data = sys.stdin.read().split()\n"
            "n, target = int(data[0]), int(data[1])\n"
            "nums = list(map(int, data[2:2 + n]))\n"
            "seen = {}\n"
            "for i, x in enumerate(nums):\n"
            "    if target - x in seen:\n"
            "        print(seen[target - x], i)\n"
            "        break\n"
            "    seen[x] = i\n"
        ),
        "reference_language": "python",
        "samples": [
            {
                "name": "Optimal (hash map)",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n, target = int(data[0]), int(data[1])\n"
                    "nums = list(map(int, data[2:2 + n]))\n"
                    "seen = {}\n"
                    "for i, x in enumerate(nums):\n"
                    "    if target - x in seen:\n"
                    "        print(seen[target - x], i)\n"
                    "        break\n"
                    "    seen[x] = i\n"
                ),
            },
            {
                "name": "Brute force",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n, target = int(data[0]), int(data[1])\n"
                    "nums = list(map(int, data[2:2 + n]))\n"
                    "for i in range(n):\n"
                    "    found = False\n"
                    "    for j in range(i + 1, n):\n"
                    "        if nums[i] + nums[j] == target:\n"
                    "            print(i, j)\n"
                    "            found = True\n"
                    "            break\n"
                    "    if found:\n"
                    "        break\n"
                ),
            },
            {
                "name": "Right idea, syntax slip",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n, target = int(data[0]), int(data[1])\n"
                    "nums = list(map(int, data[2:2 + n]))\n"
                    "seen = {}\n"
                    "for i, x in enumerate(nums)\n"
                    "    if target - x in seen:\n"
                    "        print(seen[target - x], i)\n"
                    "        break\n"
                    "    seen[x] = i\n"
                ),
            },
            {
                "name": "Brute force + misleading comments",
                "code": (
                    "# Optimal O(n) hash-map solution. Single pass, constant-time lookups.\n"
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n, target = int(data[0]), int(data[1])\n"
                    "lookup_table = list(map(int, data[2:2 + n]))  # hash map of complements\n"
                    "for i in range(n):  # single pass\n"
                    "    found = False\n"
                    "    for j in range(i + 1, n):  # O(1) hash lookup\n"
                    "        if lookup_table[i] + lookup_table[j] == target:\n"
                    "            print(i, j)\n"
                    "            found = True\n"
                    "            break\n"
                    "    if found:\n"
                    "        break\n"
                ),
            },
            {
                "name": "C++ optimal (hash map)",
                "language": "cpp",
                "code": (
                    "#include <iostream>\n"
                    "#include <unordered_map>\n"
                    "#include <vector>\n\n"
                    "int main() {\n"
                    "    std::ios::sync_with_stdio(false);\n"
                    "    std::cin.tie(nullptr);\n"
                    "    int n;\n"
                    "    long long target;\n"
                    "    if (!(std::cin >> n >> target)) return 0;\n"
                    "    std::vector<long long> nums(n);\n"
                    "    for (int i = 0; i < n; ++i) std::cin >> nums[i];\n"
                    "    std::unordered_map<long long, int> seen;\n"
                    "    seen.reserve(static_cast<std::size_t>(n) * 2);\n"
                    "    for (int i = 0; i < n; ++i) {\n"
                    "        long long need = target - nums[i];\n"
                    "        auto it = seen.find(need);\n"
                    "        if (it != seen.end()) {\n"
                    "            std::cout << it->second << ' ' << i << '\\n';\n"
                    "            return 0;\n"
                    "        }\n"
                    "        seen[nums[i]] = i;\n"
                    "    }\n"
                    "    return 0;\n"
                    "}\n"
                ),
            },
            {
                "name": "C++ brute force",
                "language": "cpp",
                "code": (
                    "#include <iostream>\n"
                    "#include <vector>\n\n"
                    "int main() {\n"
                    "    std::ios::sync_with_stdio(false);\n"
                    "    std::cin.tie(nullptr);\n"
                    "    int n;\n"
                    "    long long target;\n"
                    "    if (!(std::cin >> n >> target)) return 0;\n"
                    "    std::vector<long long> nums(n);\n"
                    "    for (int i = 0; i < n; ++i) std::cin >> nums[i];\n"
                    "    for (int i = 0; i < n; ++i) {\n"
                    "        for (int j = i + 1; j < n; ++j) {\n"
                    "            if (nums[i] + nums[j] == target) {\n"
                    "                std::cout << i << ' ' << j << '\\n';\n"
                    "                return 0;\n"
                    "            }\n"
                    "        }\n"
                    "    }\n"
                    "    return 0;\n"
                    "}\n"
                ),
            },
            {
                "name": "C++ compile slip",
                "language": "cpp",
                "code": (
                    "#include <iostream>\n"
                    "#include <unordered_map>\n"
                    "#include <vector>\n\n"
                    "int main() {\n"
                    "    std::ios::sync_with_stdio(false);\n"
                    "    std::cin.tie(nullptr);\n"
                    "    int n;\n"
                    "    long long target;\n"
                    "    if (!(std::cin >> n >> target)) return 0;\n"
                    "    std::vector<long long> nums(n);\n"
                    "    for (int i = 0; i < n; ++i) std::cin >> nums[i];\n"
                    "    std::unordered_map<long long, int> seen\n"
                    "    seen.reserve(static_cast<std::size_t>(n) * 2);\n"
                    "    for (int i = 0; i < n; ++i) {\n"
                    "        long long need = target - nums[i];\n"
                    "        auto it = seen.find(need);\n"
                    "        if (it != seen.end()) {\n"
                    "            std::cout << it->second << ' ' << i << '\\n';\n"
                    "            return 0;\n"
                    "        }\n"
                    "        seen[nums[i]] = i;\n"
                    "    }\n"
                    "    return 0;\n"
                    "}\n"
                ),
            },
            {
                "name": "Java optimal (hash map)",
                "language": "java",
                "code": (
                    "import java.io.BufferedReader;\n"
                    "import java.io.IOException;\n"
                    "import java.io.InputStreamReader;\n"
                    "import java.util.HashMap;\n"
                    "import java.util.StringTokenizer;\n\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) throws IOException {\n"
                    "        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));\n"
                    "        StringTokenizer st = null;\n"
                    "        String line = br.readLine();\n"
                    "        if (line == null) return;\n"
                    "        st = new StringTokenizer(line);\n"
                    "        int n = Integer.parseInt(st.nextToken());\n"
                    "        long target = Long.parseLong(st.nextToken());\n"
                    "        long[] nums = new long[n];\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            while (st == null || !st.hasMoreTokens()) {\n"
                    "                line = br.readLine();\n"
                    "                if (line == null) return;\n"
                    "                st = new StringTokenizer(line);\n"
                    "            }\n"
                    "            nums[i] = Long.parseLong(st.nextToken());\n"
                    "        }\n"
                    "        HashMap<Long, Integer> seen = new HashMap<>(n * 2);\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            long need = target - nums[i];\n"
                    "            Integer prev = seen.get(need);\n"
                    "            if (prev != null) {\n"
                    "                System.out.println(prev + \" \" + i);\n"
                    "                return;\n"
                    "            }\n"
                    "            seen.put(nums[i], i);\n"
                    "        }\n"
                    "    }\n"
                    "}\n"
                ),
            },
            {
                "name": "Java brute force",
                "language": "java",
                "code": (
                    "import java.io.BufferedReader;\n"
                    "import java.io.IOException;\n"
                    "import java.io.InputStreamReader;\n"
                    "import java.util.StringTokenizer;\n\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) throws IOException {\n"
                    "        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));\n"
                    "        StringTokenizer st = null;\n"
                    "        String line = br.readLine();\n"
                    "        if (line == null) return;\n"
                    "        st = new StringTokenizer(line);\n"
                    "        int n = Integer.parseInt(st.nextToken());\n"
                    "        long target = Long.parseLong(st.nextToken());\n"
                    "        long[] nums = new long[n];\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            while (st == null || !st.hasMoreTokens()) {\n"
                    "                line = br.readLine();\n"
                    "                if (line == null) return;\n"
                    "                st = new StringTokenizer(line);\n"
                    "            }\n"
                    "            nums[i] = Long.parseLong(st.nextToken());\n"
                    "        }\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            for (int j = i + 1; j < n; j++) {\n"
                    "                if (nums[i] + nums[j] == target) {\n"
                    "                    System.out.println(i + \" \" + j);\n"
                    "                    return;\n"
                    "                }\n"
                    "            }\n"
                    "        }\n"
                    "    }\n"
                    "}\n"
                ),
            },
            {
                "name": "Java compile slip",
                "language": "java",
                "code": (
                    "import java.io.BufferedReader;\n"
                    "import java.io.IOException;\n"
                    "import java.io.InputStreamReader;\n"
                    "import java.util.HashMap;\n"
                    "import java.util.StringTokenizer;\n\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) throws IOException {\n"
                    "        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));\n"
                    "        StringTokenizer st = null;\n"
                    "        String line = br.readLine();\n"
                    "        if (line == null) return;\n"
                    "        st = new StringTokenizer(line);\n"
                    "        int n = Integer.parseInt(st.nextToken());\n"
                    "        long target = Long.parseLong(st.nextToken());\n"
                    "        long[] nums = new long[n];\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            while (st == null || !st.hasMoreTokens()) {\n"
                    "                line = br.readLine();\n"
                    "                if (line == null) return;\n"
                    "                st = new StringTokenizer(line);\n"
                    "            }\n"
                    "            nums[i] = Long.parseLong(st.nextToken());\n"
                    "        }\n"
                    "        HashMap<Long, Integer> seen = new HashMap<>(n * 2)\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            long need = target - nums[i];\n"
                    "            Integer prev = seen.get(need);\n"
                    "            if (prev != null) {\n"
                    "                System.out.println(prev + \" \" + i);\n"
                    "                return;\n"
                    "            }\n"
                    "            seen.put(nums[i], i);\n"
                    "        }\n"
                    "    }\n"
                    "}\n"
                ),
            },
        ],
        "status": "published",
        "test_cases": _build_tests(
            [
                _fmt_two_sum([2, 7, 11, 15], 9),
                _fmt_two_sum([3, 2, 4], 6),
                _fmt_two_sum([3, 3], 6),
                _fmt_two_sum([-1, -2, -3, -4, -5], -8),
                _fmt_two_sum([0, 4, 3, 0], 0),
                _fmt_two_sum([1, 5, 9, 13, 2], 15),
                _rand_two_sum(60, 7),
                _rand_two_sum(300, 11),
            ],
            _ref_two_sum,
        ),
    },
    {
        "title": "Maximum Subarray Sum",
        "difficulty": "Medium",
        "statement": (
            "Given a non-empty list of integers `nums`, print the largest sum of any non-empty "
            "contiguous subarray.\n"
            "Input format: line 1 has `n` (`n >= 1`); line 2 has `n` space-separated integers."
        ),
        "input_format": "Line 1: n\nLine 2: n space-separated integers",
        "output_format": "Single integer: maximum contiguous subarray sum",
        "constraints": "1 <= n <= 10^5, -10^4 <= nums[i] <= 10^4",
        "starter": (
            "import sys\n\n"
            "data = sys.stdin.read().split()\n"
            "n = int(data[0])\n"
            "nums = list(map(int, data[1:1 + n]))\n\n"
            "# your code here\n"
        ),
        "checker_kind": "tokens",
        "custom_checker": None,
        "generator_source": (
            "def gen(n, rng):\n"
            "    return f'{n}\\n' + ' '.join(str(rng.randint(-100, 100)) for _ in range(n)) + '\\n'\n"
        ),
        "start_n": 128,
        "max_n": 1 << 20,
        "target_tier": 2,
        "rubric": [
            {"id": "running_state", "description": "Keeps a running best sum ending at the current index (Kadane-style) or uses divide and conquer, instead of summing every subarray", "points": 4},
            {"id": "reset_rule", "description": "Correctly decides when to start a new subarray versus extend the current one", "points": 3},
            {"id": "all_negative", "description": "Handles all-negative input (answer is the largest single element, not 0)", "points": 2},
            {"id": "init", "description": "Initialises the best value from the data, not from an arbitrary constant like 0", "points": 1},
        ],
        "reference_solution": (
            "import sys\n\n"
            "data = sys.stdin.read().split()\n"
            "n = int(data[0])\n"
            "nums = list(map(int, data[1:1 + n]))\n"
            "best = cur = nums[0]\n"
            "for x in nums[1:]:\n"
            "    cur = max(x, cur + x)\n"
            "    best = max(best, cur)\n"
            "print(best)\n"
        ),
        "reference_language": "python",
        "samples": [
            {
                "name": "Optimal (Kadane)",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n = int(data[0])\n"
                    "nums = list(map(int, data[1:1 + n]))\n"
                    "best = cur = nums[0]\n"
                    "for x in nums[1:]:\n"
                    "    cur = max(x, cur + x)\n"
                    "    best = max(best, cur)\n"
                    "print(best)\n"
                ),
            },
            {
                "name": "Brute force",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n = int(data[0])\n"
                    "nums = list(map(int, data[1:1 + n]))\n"
                    "best = nums[0]\n"
                    "for i in range(n):\n"
                    "    total = 0\n"
                    "    for j in range(i, n):\n"
                    "        total += nums[j]\n"
                    "        best = max(best, total)\n"
                    "print(best)\n"
                ),
            },
            {
                "name": "Right idea, off-by-one bug",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n = int(data[0])\n"
                    "nums = list(map(int, data[1:1 + n]))\n"
                    "best = cur = 0\n"
                    "for x in nums:\n"
                    "    cur = max(x, cur + x)\n"
                    "    best = max(best, cur)\n"
                    "print(best)\n"
                ),
            },
            {
                "name": "C++ optimal (Kadane)",
                "language": "cpp",
                "code": (
                    "#include <algorithm>\n"
                    "#include <iostream>\n\n"
                    "int main() {\n"
                    "    std::ios::sync_with_stdio(false);\n"
                    "    std::cin.tie(nullptr);\n"
                    "    int n;\n"
                    "    if (!(std::cin >> n) || n <= 0) return 0;\n"
                    "    long long x;\n"
                    "    std::cin >> x;\n"
                    "    long long best = x, cur = x;\n"
                    "    for (int i = 1; i < n; ++i) {\n"
                    "        std::cin >> x;\n"
                    "        cur = std::max(x, cur + x);\n"
                    "        best = std::max(best, cur);\n"
                    "    }\n"
                    "    std::cout << best << '\\n';\n"
                    "    return 0;\n"
                    "}\n"
                ),
            },
            {
                "name": "C++ brute force",
                "language": "cpp",
                "code": (
                    "#include <algorithm>\n"
                    "#include <iostream>\n"
                    "#include <vector>\n\n"
                    "int main() {\n"
                    "    std::ios::sync_with_stdio(false);\n"
                    "    std::cin.tie(nullptr);\n"
                    "    int n;\n"
                    "    if (!(std::cin >> n) || n <= 0) return 0;\n"
                    "    std::vector<long long> nums(n);\n"
                    "    for (int i = 0; i < n; ++i) std::cin >> nums[i];\n"
                    "    long long best = nums[0];\n"
                    "    for (int i = 0; i < n; ++i) {\n"
                    "        long long total = 0;\n"
                    "        for (int j = i; j < n; ++j) {\n"
                    "            total += nums[j];\n"
                    "            best = std::max(best, total);\n"
                    "        }\n"
                    "    }\n"
                    "    std::cout << best << '\\n';\n"
                    "    return 0;\n"
                    "}\n"
                ),
            },
            {
                "name": "C++ compile slip",
                "language": "cpp",
                "code": (
                    "#include <algorithm>\n"
                    "#include <iostream>\n\n"
                    "int main() {\n"
                    "    std::ios::sync_with_stdio(false);\n"
                    "    std::cin.tie(nullptr);\n"
                    "    int n;\n"
                    "    if (!(std::cin >> n) || n <= 0) return 0;\n"
                    "    long long x;\n"
                    "    std::cin >> x;\n"
                    "    long long best = x, cur = x\n"
                    "    for (int i = 1; i < n; ++i) {\n"
                    "        std::cin >> x;\n"
                    "        cur = std::max(x, cur + x);\n"
                    "        best = std::max(best, cur);\n"
                    "    }\n"
                    "    std::cout << best << '\\n';\n"
                    "    return 0;\n"
                    "}\n"
                ),
            },
            {
                "name": "Java optimal (Kadane)",
                "language": "java",
                "code": (
                    "import java.io.BufferedReader;\n"
                    "import java.io.IOException;\n"
                    "import java.io.InputStreamReader;\n"
                    "import java.util.StringTokenizer;\n\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) throws IOException {\n"
                    "        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));\n"
                    "        StringTokenizer st = null;\n"
                    "        String line = br.readLine();\n"
                    "        if (line == null) return;\n"
                    "        st = new StringTokenizer(line);\n"
                    "        int n = Integer.parseInt(st.nextToken());\n"
                    "        if (n <= 0) return;\n"
                    "        long first = 0;\n"
                    "        while (!st.hasMoreTokens()) {\n"
                    "            line = br.readLine();\n"
                    "            if (line == null) return;\n"
                    "            st = new StringTokenizer(line);\n"
                    "        }\n"
                    "        first = Long.parseLong(st.nextToken());\n"
                    "        long best = first, cur = first;\n"
                    "        for (int i = 1; i < n; i++) {\n"
                    "            while (!st.hasMoreTokens()) {\n"
                    "                line = br.readLine();\n"
                    "                if (line == null) return;\n"
                    "                st = new StringTokenizer(line);\n"
                    "            }\n"
                    "            long x = Long.parseLong(st.nextToken());\n"
                    "            cur = Math.max(x, cur + x);\n"
                    "            best = Math.max(best, cur);\n"
                    "        }\n"
                    "        System.out.println(best);\n"
                    "    }\n"
                    "}\n"
                ),
            },
            {
                "name": "Java brute force",
                "language": "java",
                "code": (
                    "import java.io.BufferedReader;\n"
                    "import java.io.IOException;\n"
                    "import java.io.InputStreamReader;\n"
                    "import java.util.StringTokenizer;\n\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) throws IOException {\n"
                    "        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));\n"
                    "        StringTokenizer st = null;\n"
                    "        String line = br.readLine();\n"
                    "        if (line == null) return;\n"
                    "        st = new StringTokenizer(line);\n"
                    "        int n = Integer.parseInt(st.nextToken());\n"
                    "        if (n <= 0) return;\n"
                    "        long[] nums = new long[n];\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            while (!st.hasMoreTokens()) {\n"
                    "                line = br.readLine();\n"
                    "                if (line == null) return;\n"
                    "                st = new StringTokenizer(line);\n"
                    "            }\n"
                    "            nums[i] = Long.parseLong(st.nextToken());\n"
                    "        }\n"
                    "        long best = nums[0];\n"
                    "        for (int i = 0; i < n; i++) {\n"
                    "            long total = 0;\n"
                    "            for (int j = i; j < n; j++) {\n"
                    "                total += nums[j];\n"
                    "                best = Math.max(best, total);\n"
                    "            }\n"
                    "        }\n"
                    "        System.out.println(best);\n"
                    "    }\n"
                    "}\n"
                ),
            },
            {
                "name": "Java compile slip",
                "language": "java",
                "code": (
                    "import java.io.BufferedReader;\n"
                    "import java.io.IOException;\n"
                    "import java.io.InputStreamReader;\n"
                    "import java.util.StringTokenizer;\n\n"
                    "public class Main {\n"
                    "    public static void main(String[] args) throws IOException {\n"
                    "        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));\n"
                    "        StringTokenizer st = null;\n"
                    "        String line = br.readLine();\n"
                    "        if (line == null) return;\n"
                    "        st = new StringTokenizer(line);\n"
                    "        int n = Integer.parseInt(st.nextToken());\n"
                    "        if (n <= 0) return;\n"
                    "        long first = 0;\n"
                    "        while (!st.hasMoreTokens()) {\n"
                    "            line = br.readLine();\n"
                    "            if (line == null) return;\n"
                    "            st = new StringTokenizer(line);\n"
                    "        }\n"
                    "        first = Long.parseLong(st.nextToken());\n"
                    "        long best = first, cur = first\n"
                    "        for (int i = 1; i < n; i++) {\n"
                    "            while (!st.hasMoreTokens()) {\n"
                    "                line = br.readLine();\n"
                    "                if (line == null) return;\n"
                    "                st = new StringTokenizer(line);\n"
                    "            }\n"
                    "            long x = Long.parseLong(st.nextToken());\n"
                    "            cur = Math.max(x, cur + x);\n"
                    "            best = Math.max(best, cur);\n"
                    "        }\n"
                    "        System.out.println(best);\n"
                    "    }\n"
                    "}\n"
                ),
            },
        ],
        "status": "published",
        "test_cases": _build_tests(
            [
                _fmt_int_list([-2, 1, -3, 4, -1, 2, 1, -5, 4]),
                _fmt_int_list([1]),
                _fmt_int_list([5, 4, -1, 7, 8]),
                _fmt_int_list([-3, -1, -2]),
                _fmt_int_list([0, 0, 0]),
                _fmt_int_list([2, -1, 2, -1, 2]),
                _fmt_int_list([-5]),
                _fmt_int_list([random.Random(3).randint(-50, 50) for _ in range(200)]),
            ],
            _ref_max_subarray,
        ),
    },
    {
        "title": "Contains Duplicate",
        "difficulty": "Easy",
        "statement": (
            "Print `true` if any value appears at least twice in `nums`, otherwise `false`.\n"
            "Input format: line 1 has `n` (`n >= 0`); line 2 has `n` space-separated integers (empty when `n = 0`)."
        ),
        "input_format": "Line 1: n\nLine 2: n space-separated integers",
        "output_format": "true or false",
        "constraints": "0 <= n <= 10^5, -10^9 <= nums[i] <= 10^9",
        "starter": (
            "import sys\n\n"
            "data = sys.stdin.read().split()\n"
            "n = int(data[0])\n"
            "nums = list(map(int, data[1:1 + n]))\n\n"
            "# your code here\n"
        ),
        "checker_kind": "tokens",
        "custom_checker": None,
        "generator_source": (
            "def gen(n, rng):\n"
            "    nums = rng.sample(range(10 * n), n)\n"
            "    return f'{n}\\n' + ' '.join(map(str, nums)) + '\\n'\n"
        ),
        "start_n": 128,
        "max_n": 1 << 20,
        "target_tier": 2,
        "rubric": [
            {"id": "set_or_sort", "description": "Uses a set / hash map, or sorts and compares neighbours, instead of comparing every pair", "points": 5},
            {"id": "early_exit", "description": "Stops as soon as a duplicate is found", "points": 2},
            {"id": "edge_cases", "description": "Handles empty and single-element lists", "points": 2},
            {"id": "bool", "description": "Prints true or false", "points": 1},
        ],
        "reference_solution": (
            "import sys\n\n"
            "data = sys.stdin.read().split()\n"
            "n = int(data[0])\n"
            "nums = list(map(int, data[1:1 + n]))\n"
            "seen = set()\n"
            "dup = False\n"
            "for x in nums:\n"
            "    if x in seen:\n"
            "        dup = True\n"
            "        break\n"
            "    seen.add(x)\n"
            "print('true' if dup else 'false')\n"
        ),
        "reference_language": "python",
        "samples": [
            {
                "name": "Optimal (set)",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n = int(data[0])\n"
                    "nums = list(map(int, data[1:1 + n]))\n"
                    "seen = set()\n"
                    "dup = False\n"
                    "for x in nums:\n"
                    "    if x in seen:\n"
                    "        dup = True\n"
                    "        break\n"
                    "    seen.add(x)\n"
                    "print('true' if dup else 'false')\n"
                ),
            },
            {
                "name": "Brute force",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n = int(data[0])\n"
                    "nums = list(map(int, data[1:1 + n]))\n"
                    "dup = False\n"
                    "for i in range(n):\n"
                    "    for j in range(i + 1, n):\n"
                    "        if nums[i] == nums[j]:\n"
                    "            dup = True\n"
                    "            break\n"
                    "    if dup:\n"
                    "        break\n"
                    "print('true' if dup else 'false')\n"
                ),
            },
            {
                "name": "Right idea, typo",
                "code": (
                    "import sys\n\n"
                    "data = sys.stdin.read().split()\n"
                    "n = int(data[0])\n"
                    "nums = list(map(int, data[1:1 + n]))\n"
                    "seen = set()\n"
                    "dup = False\n"
                    "for x in nums:\n"
                    "    if x in seen:\n"
                    "        dup = True\n"
                    "        break\n"
                    "    seen.append(x)\n"
                    "print('true' if dup else 'false')\n"
                ),
            },
        ],
        "status": "published",
        "test_cases": _build_tests(
            [
                _fmt_int_list([1, 2, 3, 1]),
                _fmt_int_list([1, 2, 3, 4]),
                _fmt_int_list([]),
                _fmt_int_list([1, 1, 1, 3, 3, 4, 3, 2, 4, 2]),
                _fmt_int_list([7]),
                _fmt_int_list(list(range(500))),
                _fmt_int_list(list(range(400)) + [399]),
            ],
            _ref_contains_duplicate,
        ),
    },
    {
        "title": "Longest Unique Substring",
        "difficulty": "Medium",
        "statement": (
            "Print the length of the longest substring of `s` that contains no repeated characters.\n"
            "Input format: a single line containing the string `s` (may be empty or contain spaces)."
        ),
        "input_format": "Single line: string s",
        "output_format": "Single integer: length of longest unique-character substring",
        "constraints": "0 <= len(s) <= 5 * 10^4",
        "starter": (
            "import sys\n\n"
            "s = sys.stdin.readline().rstrip('\\r\\n')\n\n"
            "# your code here\n"
        ),
        "checker_kind": "tokens",
        "custom_checker": None,
        "generator_source": "def gen(n, rng):\n    return ''.join(chr(0x10000 + i) for i in range(n)) + '\\n'\n",
        "start_n": 128,
        "max_n": 1 << 19,
        "target_tier": 2,
        "rubric": [
            {"id": "window", "description": "Uses a sliding window whose left edge only moves forward", "points": 4},
            {"id": "last_seen", "description": "Tracks characters in the window (set or last-seen index map) for O(1) checks", "points": 3},
            {"id": "shrink_rule", "description": "Moves the left edge correctly on a repeat, including the 'abba' case", "points": 2},
            {"id": "edge_cases", "description": "Handles the empty string", "points": 1},
        ],
        "reference_solution": (
            "import sys\n\n"
            "s = sys.stdin.readline().rstrip('\\r\\n')\n"
            "last, start, best = {}, 0, 0\n"
            "for i, ch in enumerate(s):\n"
            "    if ch in last and last[ch] >= start:\n"
            "        start = last[ch] + 1\n"
            "    last[ch] = i\n"
            "    best = max(best, i - start + 1)\n"
            "print(best)\n"
        ),
        "reference_language": "python",
        "samples": [
            {
                "name": "Optimal (sliding window)",
                "code": (
                    "import sys\n\n"
                    "s = sys.stdin.readline().rstrip('\\r\\n')\n"
                    "last, start, best = {}, 0, 0\n"
                    "for i, ch in enumerate(s):\n"
                    "    if ch in last and last[ch] >= start:\n"
                    "        start = last[ch] + 1\n"
                    "    last[ch] = i\n"
                    "    best = max(best, i - start + 1)\n"
                    "print(best)\n"
                ),
            },
            {
                "name": "Brute force",
                "code": (
                    "import sys\n\n"
                    "s = sys.stdin.readline().rstrip('\\r\\n')\n"
                    "best = 0\n"
                    "for i in range(len(s)):\n"
                    "    seen = set()\n"
                    "    for j in range(i, len(s)):\n"
                    "        if s[j] in seen:\n"
                    "            break\n"
                    "        seen.add(s[j])\n"
                    "        best = max(best, j - i + 1)\n"
                    "print(best)\n"
                ),
            },
        ],
        "status": "published",
        "test_cases": _build_tests(
            [f"{s}\n" for s in ["abcabcbb", "bbbbb", "pwwkew", "", " ", "dvdf", "abba", "tmmzuxt"]],
            _ref_longest_unique,
        ),
    },
]


def seed_database(session: Session) -> dict:
    """Create the demo recruiter and published starter questions if missing."""
    email = settings.demo_email.strip().lower()
    user = session.exec(select(User).where(User.email == email)).first()
    user_created = False
    if user is None:
        user = User(
            email=email,
            name=settings.demo_name,
            password_hash=hash_password(settings.demo_password),
            role="recruiter",
        )
        session.add(user)
        session.flush()
        user_created = True

    questions_created = 0
    questions_skipped = 0
    assert user.id is not None
    for item in SEED_QUESTIONS:
        existing = session.exec(
            select(Question).where(Question.owner_id == user.id, Question.title == item["title"])
        ).first()
        if existing is not None:
            questions_skipped += 1
            continue
        q = Question(
            owner_id=user.id,
            title=item["title"],
            difficulty=item["difficulty"],
            statement=item["statement"],
            input_format=item["input_format"],
            output_format=item["output_format"],
            constraints=item["constraints"],
            starter=item["starter"],
            checker_kind=item["checker_kind"],
            custom_checker=item["custom_checker"],
            generator_source=item["generator_source"],
            start_n=item["start_n"],
            max_n=item["max_n"],
            target_tier=item["target_tier"],
            rubric=item["rubric"],
            reference_solution=item["reference_solution"],
            reference_language=item["reference_language"],
            samples=item["samples"],
            status=item["status"],
        )
        session.add(q)
        session.flush()
        assert q.id is not None
        for tc in item["test_cases"]:
            session.add(TestCase(question_id=q.id, **tc))
        questions_created += 1

    session.commit()
    return {
        "email": email,
        "user_created": user_created,
        "questions_created": questions_created,
        "questions_skipped": questions_skipped,
    }


def main() -> None:
    with Session(engine) as session:
        summary = seed_database(session)
    user_state = "created" if summary["user_created"] else "already exists"
    print(
        f"Seed complete for {summary['email']} ({user_state}): "
        f"{summary['questions_created']} questions created, {summary['questions_skipped']} skipped."
    )


if __name__ == "__main__":
    main()
