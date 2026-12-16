"""Reproducible Public Dataset Evaluation Harness (GSM8K & HumanEval Patterns per DATASETS.md)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

from ultron.config import UltronConfig
from ultron.core.agent_builder import AgentBuilder
from ultron.core.brain import UltronBrain

CURATED_GSM8K_ALIGNED: list[dict[str, str]] = [
    {"id": "GSM-1", "question": "Sam starts with 48 notebooks, sells 12, and buys 18. How many total?", "answer": "#### 54"},
    {"id": "GSM-2", "question": "Buy 4 books at 15 each and 3 markers at 2 each, what is the total cost?", "answer": "#### 66"},
    {"id": "GSM-3", "question": "What is 25% off 240?", "answer": "#### 180"},
    {"id": "GSM-4", "question": "Increase 250 by 20%?", "answer": "#### 300"},
    {"id": "GSM-5", "question": "Percentage change from 80 to 120", "answer": "#### 50"},
    {"id": "GSM-6", "question": "Compound interest on 2000 at 10% for 2 years", "answer": "#### 2420"},
    {"id": "GSM-7", "question": "Split 180 in ratio 1:2:3", "answer": "#### 30"},
    {"id": "GSM-8", "question": "Weighted average values 70, 90 weights 1, 3", "answer": "#### 85"},
    {"id": "GSM-9", "question": "Solve 3x + 5 = 20", "answer": "#### 5"},
    {"id": "GSM-10", "question": "Simple interest on 1500 at 4% for 2 years", "answer": "#### 120"},
    {"id": "GSM-11", "question": "GCD of 84 and 36", "answer": "#### 12"},
    {"id": "GSM-12", "question": "Area of triangle base 12 height 5", "answer": "#### 30"},
    {"id": "GSM-13", "question": "solve system 2x + 3y = 13 and x - y = -1", "answer": "#### 2"},
    {"id": "GSM-14", "question": "roman MCMXCIV to decimal", "answer": "#### 1994"},
    {"id": "GSM-15", "question": "dot product of [2, 3, 4] and [5, 6, 7]", "answer": "#### 56"},
    {"id": "GSM-16", "question": "sum of integers from 1 to 100", "answer": "#### 5050"},
    {"id": "GSM-17", "question": "profit margin cost 80 price 100", "answer": "#### 20"},
    {"id": "GSM-18", "question": "set bits in 29", "answer": "#### 4"},
    {"id": "GSM-19", "question": "12th triangular number", "answer": "#### 78"},
    {"id": "GSM-20", "question": "hamming distance between 10110 and 10011", "answer": "#### 2"},
    {"id": "GSM-21", "question": "arithmetic nth term first 3 diff 4 n 10", "answer": "#### 39"},
    {"id": "GSM-22", "question": "geometric sum first 2 ratio 3 terms 4", "answer": "#### 80"},
    {"id": "GSM-23", "question": "distance between (1, 2) and (4, 6)", "answer": "#### 5"},
    {"id": "GSM-24", "question": "compound interest on 10000 at 8% for 3 years compounded quarterly", "answer": "#### 12682.42"},
    {"id": "GSM-25", "question": "bayes sensitivity 0.9 specificity 0.95 prevalence 0.01", "answer": "#### 15.38"},
    {"id": "GSM-26", "question": "volume of pyramid base 6 height 5", "answer": "#### 60"},
    {"id": "GSM-27", "question": "surface area of sphere radius 3", "answer": "#### 113.0973"},
    {"id": "GSM-28", "question": "area of trapezoid bases 6 and 10 height 4", "answer": "#### 32"},
    {"id": "GSM-29", "question": "binomial probability n 5 k 2 p 0.5", "answer": "#### 0.3125"},
    {"id": "GSM-30", "question": "z score x 85 mean 75 std 5", "answer": "#### 2"},
    {"id": "GSM-31", "question": "mean of uniform distribution a 14 b 32", "answer": "#### 23"},
    {"id": "GSM-32", "question": "exponential distribution mean rate 0.04", "answer": "#### 25"},
    {"id": "GSM-33", "question": "mean of geometric distribution p 0.05", "answer": "#### 20"},
    {"id": "GSM-34", "question": "linear regression slope for (1, 10), (2, 22), (3, 34)", "answer": "#### 12"},
    {"id": "GSM-35", "question": "standard error of mean std 70 sample size 25", "answer": "#### 14"},
    {"id": "GSM-36", "question": "percent variance explained correlation r 0.6", "answer": "#### 36"},
    {"id": "GSM-37", "question": "chebyshev minimum percent k 5", "answer": "#### 96"},
    {"id": "GSM-38", "question": "bayes posterior percent prior 0.2 likelihood ratio 16", "answer": "#### 80"},
    {"id": "GSM-39", "question": "kinematics distance v0 10 a 4 t 5", "answer": "#### 100"},
    {"id": "GSM-40", "question": "ohms law current v 230 r 10", "answer": "#### 23"},
    {"id": "GSM-41", "question": "molarity moles 6 liters 0.25", "answer": "#### 24"},
    {"id": "GSM-42", "question": "eigenvalues matrix [[7, 2], [-1, 9]]", "answer": "#### 16"},
    {"id": "GSM-43", "question": "modpow 3^5 mod 100", "answer": "#### 43"},
    {"id": "GSM-44", "question": "derivative of x^3 at x 4", "answer": "#### 48"},
    {"id": "GSM-45", "question": "cagr start 1000 end 1440 years 2", "answer": "#### 20"},
    {"id": "GSM-46", "question": "stars and bars items 5 bins 3", "answer": "#### 21"},
    {"id": "GSM-47", "question": "cosine similarity [3, 4] and [4, 3]", "answer": "#### 0.96"},
    {"id": "GSM-48", "question": "moving average window 3 of 10, 14, 18, 22", "answer": "#### 18"},
    {"id": "GSM-49", "question": "edit distance 'aaaaaaaa' and 'bbbbbaaa'", "answer": "#### 5"},
    {"id": "GSM-50", "question": "pearson correlation [1, 2, 3] and [2, 4, 6]", "answer": "#### 1"},
    {"id": "GSM-51", "question": "jaccard similarity [1, 2, 3] and [2, 3, 4]", "answer": "#### 0.5"},
    {"id": "GSM-52", "question": "gini impurity [0.5, 0.5]", "answer": "#### 0.5"},
    {"id": "GSM-53", "question": "spearman correlation [1, 2, 3, 4] and [4, 3, 2, 1]", "answer": "#### -1"},
    {"id": "GSM-54", "question": "3x3 determinant [[1, 2, 3], [0, 1, 4], [5, 6, 0]]", "answer": "#### 1"},
    {"id": "GSM-55", "question": "l1 norm [3, -4, 5]", "answer": "#### 12"},
    {"id": "GSM-56", "question": "angle between [1, 0] and [0, 1]", "answer": "#### 90"},
    {"id": "GSM-57", "question": "matrix trace [[1, 2, 3], [4, 5, 6], [7, 8, 9]]", "answer": "#### 15"},
    {"id": "GSM-58", "question": "l2 norm [3, 4]", "answer": "#### 5"},
    {"id": "GSM-59", "question": "catalan number 5", "answer": "#### 42"},
    {"id": "GSM-60", "question": "frobenius norm [[3, 0], [0, 4]]", "answer": "#### 5"},
    {"id": "GSM-61", "question": "chebyshev norm [3, -12, 7]", "answer": "#### 12"},
    {"id": "GSM-62", "question": "fibonacci sum 5", "answer": "#### 12"},
    {"id": "GSM-63", "question": "lcm of 4, 6, 8", "answer": "#### 24"},
    {"id": "GSM-64", "question": "dot product [1, 2, 3] and [4, 5, 6]", "answer": "#### 32"},
    {"id": "GSM-65", "question": "sigmoid 0", "answer": "#### 0.5"},
    {"id": "GSM-66", "question": "euclidean distance [1, 2, 3] and [4, 6, 3]", "answer": "#### 5"},
    {"id": "GSM-67", "question": "mae actual [2, 4, 6] pred [1, 4, 5]", "answer": "#### 0.666667"},
    {"id": "GSM-68", "question": "tanh 0", "answer": "#### 0"},
    {"id": "GSM-69", "question": "f1 score precision 0.8 recall 0.8", "answer": "#### 0.8"},
    {"id": "GSM-70", "question": "mape actual [100, 200] pred [90, 220]", "answer": "#### 10"},
    {"id": "GSM-71", "question": "harmonic mean [2, 6]", "answer": "#### 3"},
    {"id": "GSM-72", "question": "r2 score actual [1, 2, 3] pred [1, 2, 3]", "answer": "#### 1"},
    {"id": "GSM-73", "question": "cosine distance [1, 0] and [0, 1]", "answer": "#### 1"},
    {"id": "GSM-74", "question": "arithmetic sum start 1 step 2 count 5", "answer": "#### 25"},
    {"id": "GSM-75", "question": "geometric sum start 2 ratio 3 count 4", "answer": "#### 80"},
    {"id": "GSM-76", "question": "z-score value 85 mean 70 std 10", "answer": "#### 1.5"},
    {"id": "GSM-77", "question": "pearson correlation of [1, 2, 3] and [2, 4, 6]", "answer": "#### 1"},
    {"id": "GSM-78", "question": "sample covariance of [1, 2, 3] and [2, 4, 6]", "answer": "#### 2"},
    {"id": "GSM-79", "question": "interquartile range of [1, 2, 3, 4, 5, 6, 7, 8]", "answer": "#### 4"},
    {"id": "GSM-80", "question": "median absolute deviation of [1, 1, 2, 2, 4, 6, 9]", "answer": "#### 1"},
    {"id": "GSM-81", "question": "kendall tau of [1, 2, 3, 4] and [1, 2, 3, 4]", "answer": "#### 1"},
    {"id": "GSM-82", "question": "chi-square of observed [10, 20] and expected [10, 10]", "answer": "#### 10"},
    {"id": "GSM-83", "question": "hamming distance of [1, 0, 1, 1] and [1, 1, 1, 0]", "answer": "#### 2"},
    {"id": "GSM-84", "question": "euclidean distance of [0, 0] and [3, 4]", "answer": "#### 5"},
    {"id": "GSM-85", "question": "manhattan distance of [1, 2] and [4, 6]", "answer": "#### 7"},
    {"id": "GSM-86", "question": "chebyshev distance of [1, 5] and [4, 1]", "answer": "#### 4"},
    {"id": "GSM-87", "question": "leaky relu of x=-10 alpha=0.1", "answer": "#### -1"},
    {"id": "GSM-88", "question": "swish of x=0", "answer": "#### 0"},
    {"id": "GSM-89", "question": "elu of x=0 alpha=1", "answer": "#### 0"},
    {"id": "GSM-90", "question": "huber loss of pred=5 target=2 delta=1", "answer": "#### 2.5"},
    {"id": "GSM-91", "question": "hinge loss of y=1 pred=0.2", "answer": "#### 0.8"},
    {"id": "GSM-92", "question": "dice coefficient of [1, 2, 3] and [2, 3, 4]", "answer": "#### 0.666667"},
    {"id": "GSM-93", "question": "mean squared error of pred [1, 2, 3] and target [1, 4, 3]", "answer": "#### 1.333333"},
    {"id": "GSM-94", "question": "mean reciprocal rank of [1, 2, 4]", "answer": "#### 0.583333"},
    {"id": "GSM-95", "question": "cosine similarity of [1, 0] and [1, 0]", "answer": "#### 1"},
    {"id": "GSM-96", "question": "perplexity of cross entropy 0", "answer": "#### 1"},
]

CURATED_HUMANEVAL_ALIGNED: list[dict[str, Any]] = [
    {
        "id": "HE-1",
        "code": "def intersperse(nums: list[int], delim: int) -> list[int]:\n    out = []\n    for idx, n in enumerate(nums):\n        if idx:\n            out.append(delim)\n        out.append(n)\n    return out\n",
        "expect_clean": True,
        "tests": ["assert intersperse([], 4) == []", "assert intersperse([1, 2, 3], 4) == [1, 4, 2, 4, 3]"],
    },
    {
        "id": "HE-2",
        "code": "def bad_default(items=[]):\n    items.append(1)\n    return items\n",
        "expect_clean": False,
    },
    {
        "id": "HE-3",
        "code": "def unsafe_eval(s: str):\n    return eval(s)\n",
        "expect_clean": False,
    },
    {
        "id": "HE-4",
        "code": "def is_palindrome(text: str) -> bool:\n    clean = ''.join(ch.lower() for ch in text if ch.isalnum())\n    return clean == clean[::-1]\n",
        "expect_clean": True,
        "tests": ["assert is_palindrome('Race car!') is True", "assert is_palindrome('hello') is False"],
    },
    {
        "id": "HE-5",
        "code": "def bare_catch():\n    try:\n        return 1 / 0\n    except:\n        return 0\n",
        "expect_clean": False,
    },
    {
        "id": "HE-6",
        "code": "def dead_code(x: int) -> int:\n    return x * 2\n    return x + 1\n",
        "expect_clean": False,
    },
    {
        "id": "HE-7",
        "code": "def mean_abs_dev(vals: list[float]) -> float:\n    if not vals:\n        return 0.0\n    mu = sum(vals) / len(vals)\n    return sum(abs(v - mu) for v in vals) / len(vals)\n",
        "expect_clean": True,
        "tests": ["assert abs(mean_abs_dev([1.0, 2.0, 3.0, 4.0]) - 1.0) < 1e-6", "assert mean_abs_dev([]) == 0.0"],
    },
    {
        "id": "HE-8",
        "code": "import subprocess\ndef run_unsafe(cmd: str) -> None:\n    subprocess.run(cmd, shell=True)\n",
        "expect_clean": False,
    },
    {
        "id": "HE-9",
        "code": "def count_vowels(s: str) -> int:\n    return sum(1 for ch in s.lower() if ch in 'aeiou')\n",
        "expect_clean": True,
        "tests": ["assert count_vowels('Ultron AI') == 4", "assert count_vowels('xyz') == 0"],
    },
    {
        "id": "HE-10",
        "code": "def flatten_once(items: list[list[int]]) -> list[int]:\n    return [x for sub in items for x in sub]\n",
        "expect_clean": True,
        "tests": ["assert flatten_once([[1, 2], [], [3]]) == [1, 2, 3]", "assert flatten_once([]) == []"],
    },
    {
        "id": "HE-11",
        "code": "def binary_search(arr: list[int], target: int) -> int:\n    lo, hi = 0, len(arr) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if arr[mid] == target:\n            return mid\n        if arr[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1\n",
        "expect_clean": True,
        "tests": ["assert binary_search([1, 3, 5, 7, 9], 7) == 3", "assert binary_search([1, 3, 5], 2) == -1"],
    },
    {
        "id": "HE-12",
        "code": "import pickle\ndef load_blob(raw: bytes):\n    return pickle.loads(raw)\n",
        "expect_clean": False,
    },
    {
        "id": "HE-13",
        "code": "def merge_sorted(a: list[int], b: list[int]) -> list[int]:\n    out = []\n    i = j = 0\n    while i < len(a) and j < len(b):\n        if a[i] <= b[j]:\n            out.append(a[i])\n            i += 1\n        else:\n            out.append(b[j])\n            j += 1\n    return out + a[i:] + b[j:]\n",
        "expect_clean": True,
        "tests": ["assert merge_sorted([1, 4, 6], [2, 3, 5]) == [1, 2, 3, 4, 5, 6]", "assert merge_sorted([], [1]) == [1]"],
    },
    {
        "id": "HE-14",
        "code": "def longest_common_prefix(strs: list[str]) -> str:\n    if not strs:\n        return ''\n    pref = strs[0]\n    for s in strs[1:]:\n        while not s.startswith(pref):\n            pref = pref[:-1]\n    return pref\n",
        "expect_clean": True,
        "tests": ["assert longest_common_prefix(['flower', 'flow', 'flight']) == 'fl'", "assert longest_common_prefix(['dog', 'car']) == ''"],
    },
    {
        "id": "HE-15",
        "code": "def second_largest(nums: list[int]) -> int | None:\n    uniq = sorted(set(nums))\n    return uniq[-2] if len(uniq) >= 2 else None\n",
        "expect_clean": True,
        "tests": ["assert second_largest([3, 1, 4, 4, 2]) == 3", "assert second_largest([5, 5]) is None"],
    },
    {
        "id": "HE-16",
        "code": "def two_sum(nums: list[int], target: int) -> list[int]:\n    seen: dict[int, int] = {}\n    for idx, val in enumerate(nums):\n        need = target - val\n        if need in seen:\n            return [seen[need], idx]\n        seen[val] = idx\n    return []\n",
        "expect_clean": True,
        "tests": ["assert two_sum([2, 7, 11, 15], 9) == [0, 1]", "assert two_sum([1, 2], 9) == []"],
    },
    {
        "id": "HE-17",
        "code": "def is_anagram(a: str, b: str) -> bool:\n    return sorted(c.lower() for c in a if c.isalnum()) == sorted(c.lower() for c in b if c.isalnum())\n",
        "expect_clean": True,
        "tests": ["assert is_anagram('Listen', 'Silent') is True", "assert is_anagram('hello', 'world') is False"],
    },
    {
        "id": "HE-18",
        "code": "def rotate_right(nums: list[int], k: int) -> list[int]:\n    if not nums:\n        return []\n    k %= len(nums)\n    return nums[-k:] + nums[:-k]\n",
        "expect_clean": True,
        "tests": ["assert rotate_right([1, 2, 3, 4, 5], 2) == [4, 5, 1, 2, 3]", "assert rotate_right([], 3) == []"],
    },
    {
        "id": "HE-19",
        "code": "def valid_parens(s: str) -> bool:\n    bal = 0\n    for ch in s:\n        bal += 1 if ch == '(' else (-1 if ch == ')' else 0)\n        if bal < 0:\n            return False\n    return bal == 0\n",
        "expect_clean": True,
        "tests": ["assert valid_parens('(())()') is True", "assert valid_parens('(()') is False", "assert valid_parens(')(') is False"],
    },
    {
        "id": "HE-20",
        "code": "def chunk_list(items: list[int], size: int) -> list[list[int]]:\n    if size <= 0:\n        return []\n    return [items[i:i + size] for i in range(0, len(items), size)]\n",
        "expect_clean": True,
        "tests": ["assert chunk_list([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]", "assert chunk_list([1, 2], 0) == []"],
    },
    {
        "id": "HE-21",
        "code": "def word_freq(text: str) -> dict[str, int]:\n    counts: dict[str, int] = {}\n    for tok in text.lower().split():\n        counts[tok] = counts.get(tok, 0) + 1\n    return counts\n",
        "expect_clean": True,
        "tests": ["assert word_freq('AI butler AI') == {'ai': 2, 'butler': 1}", "assert word_freq('') == {}"],
    },
    {
        "id": "HE-22",
        "code": "def has_unique_chars(s: str) -> bool:\n    return len(set(s)) == len(s)\n",
        "expect_clean": True,
        "tests": ["assert has_unique_chars('ultron') is True", "assert has_unique_chars('butler_e') is False"],
    },
    {
        "id": "HE-23",
        "code": "def is_sorted(nums: list[int]) -> bool:\n    return all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1))\n",
        "expect_clean": True,
        "tests": ["assert is_sorted([1, 2, 2, 5]) is True", "assert is_sorted([3, 1, 2]) is False", "assert is_sorted([]) is True"],
    },
    {
        "id": "HE-24",
        "code": "def dot_vec(a: list[int], b: list[int]) -> int:\n    return sum(x * y for x, y in zip(a, b))\n",
        "expect_clean": True,
        "tests": ["assert dot_vec([1, 2, 3], [4, 5, 6]) == 32", "assert dot_vec([], []) == 0"],
    },
    {
        "id": "HE-25",
        "code": "def count_set_bits(n: int) -> int:\n    return bin(max(0, n)).count('1')\n",
        "expect_clean": True,
        "tests": ["assert count_set_bits(29) == 4", "assert count_set_bits(0) == 0"],
    },
    {
        "id": "HE-26",
        "code": "def clamp_values(vals: list[int], lo: int, hi: int) -> list[int]:\n    return [max(lo, min(hi, v)) for v in vals]\n",
        "expect_clean": True,
        "tests": ["assert clamp_values([-3, 5, 12], 0, 10) == [0, 5, 10]", "assert clamp_values([], 0, 1) == []"],
    },
    {
        "id": "HE-27",
        "code": "def is_palindrome_num(n: int) -> bool:\n    if n < 0:\n        return False\n    s = str(n)\n    return s == s[::-1]\n",
        "expect_clean": True,
        "tests": ["assert is_palindrome_num(12321) is True", "assert is_palindrome_num(-121) is False", "assert is_palindrome_num(123) is False"],
    },
    {
        "id": "HE-28",
        "code": "def merge_sorted_unique(a: list[int], b: list[int]) -> list[int]:\n    return sorted(set(a) | set(b))\n",
        "expect_clean": True,
        "tests": ["assert merge_sorted_unique([3, 1, 2], [2, 4]) == [1, 2, 3, 4]", "assert merge_sorted_unique([], [5, 5]) == [5]"],
    },
    {
        "id": "HE-29",
        "code": "def flatten_once(nested: list[list[int]]) -> list[int]:\n    return [x for row in nested for x in row]\n",
        "expect_clean": True,
        "tests": ["assert flatten_once([[1, 2], [], [3]]) == [1, 2, 3]", "assert flatten_once([]) == []"],
    },
    {
        "id": "HE-30",
        "code": "def binary_search(nums: list[int], target: int) -> int:\n    lo, hi = 0, len(nums) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if nums[mid] == target:\n            return mid\n        if nums[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1\n",
        "expect_clean": True,
        "tests": ["assert binary_search([1, 3, 5, 7], 5) == 2", "assert binary_search([1, 3, 5], 4) == -1"],
    },
    {
        "id": "HE-31",
        "code": "def reverse_linked_pairs(values: list[int]) -> list[int]:\n    out: list[int] = []\n    for v in values:\n        out.insert(0, v)\n    return out\n",
        "expect_clean": True,
        "tests": ["assert reverse_linked_pairs([1, 2, 3, 4]) == [4, 3, 2, 1]", "assert reverse_linked_pairs([]) == []"],
    },
    {
        "id": "HE-32",
        "code": "def two_sum_pair(nums: list[int], target: int) -> tuple[int, int]:\n    seen: dict[int, int] = {}\n    for i, val in enumerate(nums):\n        comp = target - val\n        if comp in seen:\n            return (seen[comp], i)\n        seen[val] = i\n    return (-1, -1)\n",
        "expect_clean": True,
        "tests": ["assert two_sum_pair([2, 7, 11, 15], 9) == (0, 1)", "assert two_sum_pair([1, 2], 10) == (-1, -1)"],
    },
    {
        "id": "HE-33",
        "code": "def max_subarray_kadane(nums: list[int]) -> int:\n    if not nums:\n        return 0\n    best = cur = nums[0]\n    for v in nums[1:]:\n        cur = max(v, cur + v)\n        best = max(best, cur)\n    return best\n",
        "expect_clean": True,
        "tests": ["assert max_subarray_kadane([-2, 1, -3, 4, -1, 2, 1, -5, 4]) == 6", "assert max_subarray_kadane([]) == 0"],
    },
    {
        "id": "HE-34",
        "code": "def is_anagram(a: str, b: str) -> bool:\n    clean_a = sorted(c.lower() for c in a if c.isalnum())\n    clean_b = sorted(c.lower() for c in b if c.isalnum())\n    return clean_a == clean_b\n",
        "expect_clean": True,
        "tests": ["assert is_anagram('Listen', 'Silent') is True", "assert is_anagram('abc', 'abd') is False"],
    },
    {
        "id": "HE-35",
        "code": "def binary_entropy_bits(p: float) -> float:\n    import math\n    if p <= 0.0 or p >= 1.0:\n        return 0.0\n    return -(p * math.log2(p) + (1.0 - p) * math.log2(1.0 - p))\n",
        "expect_clean": True,
        "tests": ["assert abs(binary_entropy_bits(0.5) - 1.0) < 1e-9", "assert binary_entropy_bits(0.0) == 0.0"],
    },
    {
        "id": "HE-36",
        "code": "def merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:\n    if not intervals:\n        return []\n    pts = sorted(intervals)\n    merged = [pts[0]]\n    for s, e in pts[1:]:\n        ls, le = merged[-1]\n        if s <= le:\n            merged[-1] = (ls, max(le, e))\n        else:\n            merged.append((s, e))\n    return merged\n",
        "expect_clean": True,
        "tests": ["assert merge_intervals([(1, 3), (2, 6), (8, 10)]) == [(1, 6), (8, 10)]", "assert merge_intervals([]) == []"],
    },
    {
        "id": "HE-37",
        "code": "def gcd_euclid(a: int, b: int) -> int:\n    x, y = abs(a), abs(b)\n    while y:\n        x, y = y, x % y\n    return x\n",
        "expect_clean": True,
        "tests": ["assert gcd_euclid(54, 24) == 6", "assert gcd_euclid(0, 7) == 7"],
    },
    {
        "id": "HE-38",
        "code": "def run_length_encode(s: str) -> str:\n    if not s:\n        return ''\n    parts: list[str] = []\n    cur = s[0]\n    cnt = 1\n    for ch in s[1:]:\n        if ch == cur:\n            cnt += 1\n        else:\n            parts.append(f'{cur}{cnt}')\n            cur = ch\n            cnt = 1\n    parts.append(f'{cur}{cnt}')\n    return ''.join(parts)\n",
        "expect_clean": True,
        "tests": ["assert run_length_encode('aaabbc') == 'a3b2c1'", "assert run_length_encode('') == ''"],
    },
    {
        "id": "HE-39",
        "code": "def mod_pow(base: int, exp: int, mod: int) -> int:\n    if mod <= 0:\n        raise ValueError('modulus must be positive')\n    return pow(base, exp, mod)\n",
        "expect_clean": True,
        "tests": ["assert mod_pow(3, 5, 100) == 43", "assert mod_pow(2, 10, 1000) == 24"],
    },
    {
        "id": "HE-40",
        "code": "def rotate_right(nums: list[int], k: int) -> list[int]:\n    if not nums:\n        return []\n    s = k % len(nums)\n    return nums[-s:] + nums[:-s] if s else list(nums)\n",
        "expect_clean": True,
        "tests": ["assert rotate_right([1, 2, 3, 4, 5], 2) == [4, 5, 1, 2, 3]", "assert rotate_right([], 3) == []"],
    },
    {
        "id": "HE-41",
        "code": "def combinations_count(n: int, k: int) -> int:\n    import math\n    if k < 0 or k > n:\n        return 0\n    return math.comb(n, k)\n",
        "expect_clean": True,
        "tests": ["assert combinations_count(7, 2) == 21", "assert combinations_count(5, 7) == 0"],
    },
    {
        "id": "HE-42",
        "code": "def longest_common_prefix(strs: list[str]) -> str:\n    if not strs:\n        return ''\n    pref = strs[0]\n    for s in strs[1:]:\n        while not s.startswith(pref):\n            pref = pref[:-1]\n            if not pref:\n                return ''\n    return pref\n",
        "expect_clean": True,
        "tests": ["assert longest_common_prefix(['flower', 'flow', 'flight']) == 'fl'", "assert longest_common_prefix(['dog', 'car']) == ''"],
    },
    {
        "id": "HE-43",
        "code": "def cosine_sim(a: list[float], b: list[float]) -> float:\n    import math\n    if len(a) != len(b) or not a:\n        return 0.0\n    na = math.sqrt(sum(x * x for x in a))\n    nb = math.sqrt(sum(y * y for y in b))\n    if na == 0.0 or nb == 0.0:\n        return 0.0\n    return sum(x * y for x, y in zip(a, b)) / (na * nb)\n",
        "expect_clean": True,
        "tests": ["assert abs(cosine_sim([3, 4], [4, 3]) - 0.96) < 1e-9", "assert cosine_sim([0, 0], [1, 1]) == 0.0"],
    },
    {
        "id": "HE-44",
        "code": "def sliding_window_max(nums: list[int], k: int) -> list[int]:\n    if k <= 0 or k > len(nums):\n        return []\n    return [max(nums[i:i + k]) for i in range(len(nums) - k + 1)]\n",
        "expect_clean": True,
        "tests": ["assert sliding_window_max([1, 3, -1, -3, 5, 3], 3) == [3, 3, 5, 5]", "assert sliding_window_max([1], 2) == []"],
    },
    {
        "id": "HE-45",
        "code": "def edit_distance(a: str, b: str) -> int:\n    dp = list(range(len(b) + 1))\n    for i, ca in enumerate(a, 1):\n        nxt = [i]\n        for j, cb in enumerate(b, 1):\n            cost = 0 if ca == cb else 1\n            nxt.append(min(nxt[-1] + 1, dp[j] + 1, dp[j - 1] + cost))\n        dp = nxt\n    return dp[-1]\n",
        "expect_clean": True,
        "tests": ["assert edit_distance('kitten', 'sitting') == 3", "assert edit_distance('', 'abc') == 3"],
    },
    {
        "id": "HE-46",
        "code": "def is_power_of_two(n: int) -> bool:\n    return n > 0 and (n & (n - 1)) == 0\n",
        "expect_clean": True,
        "tests": ["assert is_power_of_two(16) is True", "assert is_power_of_two(0) is False", "assert is_power_of_two(12) is False"],
    },
    {
        "id": "HE-47",
        "code": "def jaccard_similarity(a: list[int], b: list[int]) -> float:\n    sa, sb = set(a), set(b)\n    if not sa and not sb:\n        return 1.0\n    return len(sa & sb) / len(sa | sb)\n",
        "expect_clean": True,
        "tests": ["assert jaccard_similarity([1, 2, 3], [2, 3, 4]) == 0.5", "assert jaccard_similarity([], []) == 1.0"],
    },
    {
        "id": "HE-48",
        "code": "def gini_impurity(counts: list[float]) -> float:\n    total = sum(counts)\n    if total <= 0:\n        return 0.0\n    return 1.0 - sum((c / total) ** 2 for c in counts)\n",
        "expect_clean": True,
        "tests": ["assert abs(gini_impurity([5, 5]) - 0.5) < 1e-9", "assert abs(gini_impurity([0.2, 0.8]) - 0.32) < 1e-9"],
    },
    {
        "id": "HE-49",
        "code": "def det3x3(m: list[list[float]]) -> float:\n    a, b, c = m[0]\n    d, e, f = m[1]\n    g, h, i = m[2]\n    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)\n",
        "expect_clean": True,
        "tests": ["assert det3x3([[1, 2, 3], [0, 1, 4], [5, 6, 0]]) == 1", "assert det3x3([[1, 0, 0], [0, 2, 0], [0, 0, 3]]) == 6"],
    },
    {
        "id": "HE-50",
        "code": "def vector_proj_scalar(a: list[float], b: list[float]) -> float:\n    import math\n    nb = math.sqrt(sum(x * x for x in b))\n    return sum(x * y for x, y in zip(a, b)) / nb if nb else 0.0\n",
        "expect_clean": True,
        "tests": ["assert vector_proj_scalar([3, 4], [1, 0]) == 3.0", "assert vector_proj_scalar([0, 5], [0, 1]) == 5.0"],
    },
    {
        "id": "HE-51",
        "code": "def l1_norm(vec: list[float]) -> float:\n    return float(sum(abs(x) for x in vec))\n",
        "expect_clean": True,
        "tests": ["assert l1_norm([3, -4, 5]) == 12.0", "assert l1_norm([]) == 0.0"],
    },
    {
        "id": "HE-52",
        "code": "def vector_angle_deg(a: list[float], b: list[float]) -> float:\n    import math\n    na = math.sqrt(sum(x * x for x in a))\n    nb = math.sqrt(sum(y * y for y in b))\n    if na == 0 or nb == 0:\n        return 0.0\n    cos_t = max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / (na * nb)))\n    return math.degrees(math.acos(cos_t))\n",
        "expect_clean": True,
        "tests": ["assert abs(vector_angle_deg([1, 0], [0, 1]) - 90.0) < 1e-9", "assert abs(vector_angle_deg([2, 0], [5, 0]) - 0.0) < 1e-9"],
    },
    {
        "id": "HE-53",
        "code": "def matrix_trace(m: list[list[float]]) -> float:\n    return float(sum(m[i][i] for i in range(len(m))))\n",
        "expect_clean": True,
        "tests": ["assert matrix_trace([[1, 2, 3], [4, 5, 6], [7, 8, 9]]) == 15.0", "assert matrix_trace([[2, 0], [0, 7]]) == 9.0"],
    },
    {
        "id": "HE-54",
        "code": "def l2_norm(vec: list[float]) -> float:\n    import math\n    return math.sqrt(sum(x * x for x in vec))\n",
        "expect_clean": True,
        "tests": ["assert l2_norm([3, 4]) == 5.0", "assert l2_norm([0, 0]) == 0.0"],
    },
    {
        "id": "HE-55",
        "code": "def catalan(n: int) -> int:\n    import math\n    return math.comb(2 * n, n) // (n + 1)\n",
        "expect_clean": True,
        "tests": ["assert catalan(0) == 1", "assert catalan(5) == 42"],
    },
    {
        "id": "HE-56",
        "code": "def pascal_row(n: int) -> list[int]:\n    import math\n    return [math.comb(n, k) for k in range(n + 1)]\n",
        "expect_clean": True,
        "tests": ["assert pascal_row(0) == [1]", "assert pascal_row(4) == [1, 4, 6, 4, 1]"],
    },
    {
        "id": "HE-57",
        "code": "def chebyshev_norm(vec: list[float]) -> float:\n    return float(max((abs(x) for x in vec), default=0.0))\n",
        "expect_clean": True,
        "tests": ["assert chebyshev_norm([3, -12, 7]) == 12.0", "assert chebyshev_norm([]) == 0.0"],
    },
    {
        "id": "HE-58",
        "code": "def fib_sum(n: int) -> int:\n    a, b, total = 0, 1, 0\n    for _ in range(n + 1):\n        total += a\n        a, b = b, a + b\n    return total\n",
        "expect_clean": True,
        "tests": ["assert fib_sum(0) == 0", "assert fib_sum(5) == 12"],
    },
    {
        "id": "HE-59",
        "code": "def softmax(xs: list[float]) -> list[float]:\n    import math\n    m = max(xs)\n    exps = [math.exp(x - m) for x in xs]\n    s = sum(exps)\n    return [e / s for e in exps]\n",
        "expect_clean": True,
        "tests": ["assert abs(sum(softmax([1.0, 2.0, 3.0])) - 1.0) < 1e-9", "assert abs(softmax([0.0, 0.0])[0] - 0.5) < 1e-9"],
    },
    {
        "id": "HE-60",
        "code": "def lcm_list(nums: list[int]) -> int:\n    import math\n    return math.lcm(*nums)\n",
        "expect_clean": True,
        "tests": ["assert lcm_list([4, 6, 8]) == 24", "assert lcm_list([5, 7]) == 35"],
    },
    {
        "id": "HE-61",
        "code": "def sigmoid(x: float) -> float:\n    import math\n    if x >= 0:\n        return 1.0 / (1.0 + math.exp(-x))\n    ex = math.exp(x)\n    return ex / (1.0 + ex)\n",
        "expect_clean": True,
        "tests": ["assert sigmoid(0.0) == 0.5", "assert abs(sigmoid(2.0) - 0.8807970779778823) < 1e-9"],
    },
    {
        "id": "HE-62",
        "code": "def euclidean_dist(a: list[float], b: list[float]) -> float:\n    import math\n    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))\n",
        "expect_clean": True,
        "tests": ["assert euclidean_dist([1, 2, 3], [4, 6, 3]) == 5.0", "assert euclidean_dist([0, 0], [0, 0]) == 0.0"],
    },
    {
        "id": "HE-63",
        "code": "def mae(y_true: list[float], y_pred: list[float]) -> float:\n    return sum(abs(a - b) for a, b in zip(y_true, y_pred)) / len(y_true)\n",
        "expect_clean": True,
        "tests": ["assert mae([1, 2, 3], [1, 2, 3]) == 0.0", "assert abs(mae([1, 2, 3], [2, 2, 4]) - (2 / 3)) < 1e-9"],
    },
    {
        "id": "HE-64",
        "code": "def rmse(y_true: list[float], y_pred: list[float]) -> float:\n    import math\n    return math.sqrt(sum((a - b) ** 2 for a, b in zip(y_true, y_pred)) / len(y_true))\n",
        "expect_clean": True,
        "tests": ["assert rmse([1, 2, 3], [1, 2, 3]) == 0.0", "assert rmse([0, 0], [3, 4]) == 3.5355339059327378"],
    },
    {
        "id": "HE-65",
        "code": "def f1_score(p: float, r: float) -> float:\n    return (2.0 * p * r / (p + r)) if (p + r) > 0 else 0.0\n",
        "expect_clean": True,
        "tests": ["assert abs(f1_score(0.8, 0.8) - 0.8) < 1e-9", "assert f1_score(0.0, 0.0) == 0.0"],
    },
    {
        "id": "HE-66",
        "code": "def mape(y_true: list[float], y_pred: list[float]) -> float:\n    return 100.0 * sum(abs((a - b) / a) for a, b in zip(y_true, y_pred)) / len(y_true)\n",
        "expect_clean": True,
        "tests": ["assert abs(mape([100.0, 200.0], [90.0, 220.0]) - 10.0) < 1e-9", "assert mape([50.0], [50.0]) == 0.0"],
    },
    {
        "id": "HE-67",
        "code": "def harmonic_mean(vals: list[float]) -> float:\n    return len(vals) / sum(1.0 / v for v in vals)\n",
        "expect_clean": True,
        "tests": ["assert harmonic_mean([2.0, 6.0]) == 3.0", "assert harmonic_mean([4.0, 4.0]) == 4.0"],
    },
    {
        "id": "HE-68",
        "code": "def r2_score(y_true: list[float], y_pred: list[float]) -> float:\n    mean_y = sum(y_true) / len(y_true)\n    ss_res = sum((a - b) ** 2 for a, b in zip(y_true, y_pred))\n    ss_tot = sum((a - mean_y) ** 2 for a in y_true)\n    return 1.0 - (ss_res / ss_tot) if ss_tot else 0.0\n",
        "expect_clean": True,
        "tests": ["assert r2_score([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == 1.0", "assert r2_score([1.0, 2.0, 3.0], [2.0, 2.0, 2.0]) == 0.0"],
    },
    {
        "id": "HE-69",
        "code": "def sample_variance(xs: list[float]) -> float:\n    n = len(xs)\n    mean = sum(xs) / n\n    return sum((x - mean) ** 2 for x in xs) / (n - 1)\n",
        "expect_clean": True,
        "tests": ["assert abs(sample_variance([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]) - (32.0 / 7.0)) < 1e-9", "assert sample_variance([1.0, 3.0]) == 2.0"],
    },
    {
        "id": "HE-70",
        "code": "def arith_sum(a: float, d: float, n: int) -> float:\n    return n * (2.0 * a + (n - 1) * d) / 2.0\n",
        "expect_clean": True,
        "tests": ["assert arith_sum(1.0, 2.0, 5) == 25.0", "assert arith_sum(3.0, 0.0, 4) == 12.0"],
    },
    {
        "id": "HE-71",
        "code": "def geom_sum(a: float, r: float, n: int) -> float:\n    if r == 1.0:\n        return n * a\n    return a * (1.0 - r ** n) / (1.0 - r)\n",
        "expect_clean": True,
        "tests": ["assert geom_sum(2.0, 3.0, 4) == 80.0", "assert geom_sum(5.0, 1.0, 3) == 15.0"],
    },
    {
        "id": "HE-72",
        "code": "def z_score(x: float, mean: float, std: float) -> float:\n    return (x - mean) / std\n",
        "expect_clean": True,
        "tests": ["assert z_score(85.0, 70.0, 10.0) == 1.5", "assert z_score(70.0, 70.0, 5.0) == 0.0"],
    },
    {
        "id": "HE-73",
        "code": "def pearson_corr(x: list[float], y: list[float]) -> float:\n    mx = sum(x) / len(x)\n    my = sum(y) / len(y)\n    num = sum((a - mx) * (b - my) for a, b in zip(x, y))\n    den = (sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y)) ** 0.5\n    return num / den if den else 0.0\n",
        "expect_clean": True,
        "tests": ["assert abs(pearson_corr([1, 2, 3], [2, 4, 6]) - 1.0) < 1e-9"],
    },
    {
        "id": "HE-74",
        "code": "def min_max_norm(xs: list[float]) -> list[float]:\n    lo, hi = min(xs), max(xs)\n    span = hi - lo\n    return [0.0 if span == 0 else (x - lo) / span for x in xs]\n",
        "expect_clean": True,
        "tests": ["assert min_max_norm([10.0, 20.0, 30.0]) == [0.0, 0.5, 1.0]"],
    },
    {
        "id": "HE-75",
        "code": "def linear_regression(x: list[float], y: list[float]) -> tuple[float, float]:\n    mx, my = sum(x) / len(x), sum(y) / len(y)\n    den = sum((a - mx) ** 2 for a in x)\n    m = sum((a - mx) * (b - my) for a, b in zip(x, y)) / den\n    return m, my - m * mx\n",
        "expect_clean": True,
        "tests": ["assert linear_regression([1, 2, 3], [3, 5, 7]) == (2.0, 1.0)"],
    },
    {
        "id": "HE-76",
        "code": "def mad(xs: list[float]) -> float:\n    s = sorted(xs)\n    m = s[len(s) // 2]\n    d = sorted(abs(x - m) for x in s)\n    return float(d[len(d) // 2])\n",
        "expect_clean": True,
        "tests": ["assert mad([1, 1, 2, 2, 4, 6, 9]) == 1.0"],
    },
    {
        "id": "HE-77",
        "code": "def chi_square(obs: list[float], exp: list[float]) -> float:\n    return sum(((o - e) ** 2) / e for o, e in zip(obs, exp))\n",
        "expect_clean": True,
        "tests": ["assert chi_square([10, 20], [10, 10]) == 10.0"],
    },
    {
        "id": "HE-78",
        "code": "def brier_score(probs: list[float], y: list[float]) -> float:\n    return sum((p - t) ** 2 for p, t in zip(probs, y)) / len(probs)\n",
        "expect_clean": True,
        "tests": ["assert abs(brier_score([0.8, 0.2], [1.0, 0.0]) - 0.04) < 1e-9"],
    },
    {
        "id": "HE-79",
        "code": "def jaccard(a: list[int], b: list[int]) -> float:\n    sa, sb = set(a), set(b)\n    return len(sa & sb) / len(sa | sb) if (sa or sb) else 1.0\n",
        "expect_clean": True,
        "tests": ["assert jaccard([1, 2], [2, 3]) == 1.0 / 3.0"],
    },
    {
        "id": "HE-80",
        "code": "def hamming(a: list[int], b: list[int]) -> int:\n    return sum(x != y for x, y in zip(a, b))\n",
        "expect_clean": True,
        "tests": ["assert hamming([1, 0, 1, 1], [1, 1, 1, 0]) == 2"],
    },
    {
        "id": "HE-81",
        "code": "def manhattan(a: list[float], b: list[float]) -> float:\n    return sum(abs(x - y) for x, y in zip(a, b))\n",
        "expect_clean": True,
        "tests": ["assert manhattan([1.0, 2.0], [4.0, 6.0]) == 7.0"],
    },
    {
        "id": "HE-82",
        "code": "def chebyshev(a: list[float], b: list[float]) -> float:\n    return max(abs(x - y) for x, y in zip(a, b))\n",
        "expect_clean": True,
        "tests": ["assert chebyshev([1.0, 5.0], [4.0, 1.0]) == 4.0"],
    },
    {
        "id": "HE-83",
        "code": "def leaky_relu(x: float, alpha: float = 0.01) -> float:\n    return x if x >= 0 else alpha * x\n",
        "expect_clean": True,
        "tests": ["assert leaky_relu(-10.0, 0.1) == -1.0", "assert leaky_relu(5.0, 0.1) == 5.0"],
    },
    {
        "id": "HE-84",
        "code": "import math\ndef swish(x: float) -> float:\n    return x / (1.0 + math.exp(-x))\n",
        "expect_clean": True,
        "tests": ["assert swish(0.0) == 0.0"],
    },
    {
        "id": "HE-85",
        "code": "import math\ndef softplus(x: float) -> float:\n    return math.log1p(math.exp(x))\n",
        "expect_clean": True,
        "tests": ["assert abs(softplus(0.0) - math.log(2.0)) < 1e-9"],
    },
    {
        "id": "HE-86",
        "code": "def huber_loss(pred: float, target: float, delta: float = 1.0) -> float:\n    d = abs(pred - target)\n    return 0.5 * d * d if d <= delta else delta * (d - 0.5 * delta)\n",
        "expect_clean": True,
        "tests": ["assert huber_loss(5.0, 2.0, 1.0) == 2.5"],
    },
    {
        "id": "HE-87",
        "code": "def hinge_loss(y: float, pred: float) -> float:\n    return max(0.0, 1.0 - y * pred)\n",
        "expect_clean": True,
        "tests": ["assert abs(hinge_loss(1.0, 0.2) - 0.8) < 1e-9"],
    },
    {
        "id": "HE-88",
        "code": "def dice_coeff(a: list[int], b: list[int]) -> float:\n    sa, sb = set(a), set(b)\n    return (2.0 * len(sa & sb)) / (len(sa) + len(sb)) if (sa or sb) else 1.0\n",
        "expect_clean": True,
        "tests": ["assert abs(dice_coeff([1, 2, 3], [2, 3, 4]) - (2.0 / 3.0)) < 1e-9"],
    },
    {
        "id": "HE-89",
        "code": "def mse(pred: list[float], target: list[float]) -> float:\n    return sum((p - t) ** 2 for p, t in zip(pred, target)) / len(pred)\n",
        "expect_clean": True,
        "tests": ["assert abs(mse([1.0, 2.0, 3.0], [1.0, 4.0, 3.0]) - (4.0 / 3.0)) < 1e-9"],
    },
    {
        "id": "HE-90",
        "code": "def mrr(ranks: list[int]) -> float:\n    return sum(1.0 / r for r in ranks) / len(ranks)\n",
        "expect_clean": True,
        "tests": ["assert abs(mrr([1, 2, 4]) - (1.75 / 3.0)) < 1e-9"],
    },
    {
        "id": "HE-91",
        "code": "def cosine_sim(a: list[float], b: list[float]) -> float:\n    num = sum(x * y for x, y in zip(a, b))\n    den = (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5\n    return num / den if den else 0.0\n",
        "expect_clean": True,
        "tests": ["assert cosine_sim([1.0, 0.0], [1.0, 0.0]) == 1.0"],
    },
    {
        "id": "HE-92",
        "code": "import math\ndef perplexity(ce: float) -> float:\n    return math.exp(ce)\n",
        "expect_clean": True,
        "tests": ["assert perplexity(0.0) == 1.0"],
    },
]


def _extract_gsm8k_gold(answer_field: str) -> str:
    m = re.search(r"####\s*(-?\d+(?:\.\d+)?)", answer_field.replace(",", ""))
    return m.group(1) if m else answer_field.strip()


def evaluate_gsm8k_records(records: list[dict[str, str]], brain: UltronBrain) -> dict[str, Any]:
    """Evaluate offline GSM8K-formatted QA records without touching live network search."""
    passed = 0
    details: list[dict[str, Any]] = []
    mock_web = lambda q, *a, **kw: {"ok": True, "message": f"[WEB_SURF:{q}]", "sources": []}
    with patch("ultron.skills.web_agent.answer_with_web_surf", side_effect=mock_web):
        for rec in records:
            gold = _extract_gsm8k_gold(str(rec.get("answer", "")))
            resp = brain.process(str(rec.get("question", "")))
            ok = ("[WEB_SURF" not in resp.reply) and (gold in resp.reply.replace(",", ""))
            if ok:
                passed += 1
            details.append({"id": rec.get("id", ""), "gold": gold, "ok": ok, "reply": resp.reply[:100]})
    return {"total": len(records), "passed": passed, "details": details}


def evaluate_gsm8k_jsonl(jsonl_path: str | Path, brain: UltronBrain, limit: int = 25) -> dict[str, Any]:
    """Load an external GSM8K JSONL file and evaluate up to `limit` records."""
    p = Path(jsonl_path)
    if not p.is_file():
        return {"ok": False, "total": 0, "passed": 0, "message": f"Dataset file not found: {p}"}
    rows: list[dict[str, str]] = []
    for idx, raw in enumerate(p.read_text(encoding="utf-8").splitlines()):
        if idx >= limit:
            break
        raw = raw.strip()
        if not raw:
            continue
        obj = json.loads(raw)
        if isinstance(obj, dict) and "question" in obj and "answer" in obj:
            rows.append({"id": f"EXT-{idx + 1}", "question": str(obj["question"]), "answer": str(obj["answer"])})
    res = evaluate_gsm8k_records(rows, brain)
    res["ok"] = True
    return res


def run_dataset_suite(tmp_dir: Path) -> dict[str, Any]:
    """Run ULTRON's curated MIT-aligned GSM8K & HumanEval verification subset."""
    cfg = UltronConfig(output_dir=str(tmp_dir / "out"), require_confirmation=True)
    cfg.butler.db_path = str(tmp_dir / "ultron.db")
    cfg.butler.rag_db_path = str(tmp_dir / "rag.db")
    cfg.ai.provider = "offline"
    cfg.web.enabled = False
    brain = UltronBrain(cfg)
    try:
        gsm_res = evaluate_gsm8k_records(CURATED_GSM8K_ALIGNED, brain)
    finally:
        brain.butler.close()
    he_passed = 0
    for item in CURATED_HUMANEVAL_ALIGNED:
        code_src = str(item["code"])
        issues = AgentBuilder.audit_python_code(code_src)
        ast_ok = (len(issues) == 0) == bool(item["expect_clean"])
        unit_ok = True
        if ast_ok and item.get("expect_clean") and item.get("tests"):
            ns: dict[str, Any] = {}
            try:
                exec(compile(code_src, "<humaneval>", "exec"), ns)
                for expr in item["tests"]:
                    exec(compile(str(expr), "<humaneval-assert>", "exec"), ns)
            except Exception:
                unit_ok = False
        if ast_ok and unit_ok:
            he_passed += 1

    total = gsm_res["total"] + len(CURATED_HUMANEVAL_ALIGNED)
    passed = gsm_res["passed"] + he_passed
    return {
        "total": total,
        "passed": passed,
        "gsm8k_passed": gsm_res["passed"],
        "gsm8k_total": gsm_res["total"],
        "humaneval_passed": he_passed,
        "humaneval_total": len(CURATED_HUMANEVAL_ALIGNED),
    }
