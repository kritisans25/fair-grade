"""Code similarity comparison using sanitized 5-gram token Jaccard similarity.

Always surfaced to recruiters as "similar code" (a prompt for human review),
never as an automatic misconduct verdict.
"""
from __future__ import annotations

import io
import re
import tokenize
from collections import Counter
from dataclasses import dataclass

from .grader.sanitize import sanitize

MIN_TOKENS = 40
NGRAM_SIZE = 5
_SKIP_TOKENS = frozenset({
    tokenize.COMMENT,
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.ENCODING,
    tokenize.ENDMARKER,
})
_FALLBACK_RE = re.compile(r"[A-Za-z_]\w*|\d+(?:\.\d+)?|==|!=|<=|>=|//|\*\*|\S")
_VAR_RE = re.compile(r"^v\d+$")
_FUNC_RE = re.compile(r"^f\d+$")
_CLASS_RE = re.compile(r"^c\d+$")


def _normalize_token(tok_str: str) -> str:
    """Collapse sanitizer-numbered identifiers so scope-rename shifts still match copies."""
    if _VAR_RE.match(tok_str):
        return "<VAR>"
    if _FUNC_RE.match(tok_str):
        return "<FUNC>"
    if _CLASS_RE.match(tok_str):
        return "<CLASS>"
    return tok_str


@dataclass(frozen=True)
class PreparedSubmission:
    submission_id: int
    attempt_id: int
    candidate_name: str
    question_id: int
    question_title: str
    code: str
    sanitized: str
    tokens: tuple[str, ...]
    ngrams: frozenset[tuple[str, ...]]


def tokenize_sanitized(sanitized_code: str) -> tuple[str, ...]:
    """Tokenize sanitized Python code into structural tokens."""
    tokens: list[str] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(sanitized_code).readline):
            if tok.type in _SKIP_TOKENS:
                continue
            if tok.type == tokenize.INDENT:
                tokens.append("<INDENT>")
            elif tok.type == tokenize.DEDENT:
                tokens.append("<DEDENT>")
            else:
                tokens.append(_normalize_token(tok.string))
        return tuple(tokens)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return tuple(_normalize_token(t) for t in _FALLBACK_RE.findall(sanitized_code))


def token_ngrams(tokens: tuple[str, ...], n: int = NGRAM_SIZE) -> frozenset[tuple[str, ...]]:
    """Build the set of contiguous token n-grams."""
    if len(tokens) < n:
        return frozenset([tokens]) if tokens else frozenset()
    return frozenset(tokens[i:i + n] for i in range(len(tokens) - n + 1))


def code_ngrams(code: str, n: int = NGRAM_SIZE) -> frozenset[tuple[str, ...]]:
    """Sanitize a code snippet (e.g. starter or reference) and return its n-grams."""
    if not code or not code.strip():
        return frozenset()
    sanitized, _ = sanitize(code)
    return token_ngrams(tokenize_sanitized(sanitized), n=n)


def find_similar_pairs(
    submissions: list[dict],
    starter_code: str = "",
    reference_code: str = "",
    threshold: float = 0.85,
    min_tokens: int = MIN_TOKENS,
    ngram_size: int = NGRAM_SIZE,
) -> list[dict]:
    """Compare all submission pairs for one question and return pairs >= threshold.

    Each item in `submissions` must have keys:
    `submission_id`, `attempt_id`, `candidate_name`, `question_id`, `question_title`, `code`.

    Before computing Jaccard similarity, removes n-grams that appear in:
    (a) starter_code
    (b) reference_code
    (c) more than 50% of eligible submissions (applied when cohort has >= 4 submissions
        so a lone pair of copies in a 2-3 submission cohort is not masked as boilerplate).

    Submissions shorter than `min_tokens` tokens after sanitizing are skipped.
    """
    eligible: list[PreparedSubmission] = []
    for item in submissions:
        sanitized, _ = sanitize(item["code"])
        tokens = tokenize_sanitized(sanitized)
        if len(tokens) < min_tokens:
            continue
        eligible.append(
            PreparedSubmission(
                submission_id=int(item["submission_id"]),
                attempt_id=int(item["attempt_id"]),
                candidate_name=str(item["candidate_name"]),
                question_id=int(item["question_id"]),
                question_title=str(item["question_title"]),
                code=item["code"],
                sanitized=sanitized,
                tokens=tokens,
                ngrams=token_ngrams(tokens, n=ngram_size),
            )
        )

    if len(eligible) < 2:
        return []

    excluded: set[tuple[str, ...]] = set()
    excluded |= code_ngrams(starter_code, n=ngram_size)
    excluded |= code_ngrams(reference_code, n=ngram_size)

    if len(eligible) >= 4:
        doc_freq: Counter[tuple[str, ...]] = Counter()
        for prep in eligible:
            doc_freq.update(prep.ngrams)
        cutoff = len(eligible) / 2.0
        excluded |= {ng for ng, cnt in doc_freq.items() if cnt > cutoff}

    filtered = [prep.ngrams - excluded for prep in eligible]
    flagged: list[dict] = []

    for i in range(len(eligible)):
        set_a = filtered[i]
        if not set_a:
            continue
        for j in range(i + 1, len(eligible)):
            if eligible[i].attempt_id == eligible[j].attempt_id:
                continue
            set_b = filtered[j]
            if not set_b:
                continue
            union_len = len(set_a | set_b)
            if union_len == 0:
                continue
            sim = len(set_a & set_b) / union_len
            if sim >= threshold:
                a, b = eligible[i], eligible[j]
                flagged.append({
                    "question_id": a.question_id,
                    "question_title": a.question_title,
                    "similarity": round(sim, 4),
                    "threshold": threshold,
                    "label": "similar code",
                    "submission_a_id": a.submission_id,
                    "attempt_a_id": a.attempt_id,
                    "candidate_a_name": a.candidate_name,
                    "code_a": a.code,
                    "sanitized_a": a.sanitized,
                    "submission_b_id": b.submission_id,
                    "attempt_b_id": b.attempt_id,
                    "candidate_b_name": b.candidate_name,
                    "code_b": b.code,
                    "sanitized_b": b.sanitized,
                })

    flagged.sort(key=lambda p: p["similarity"], reverse=True)
    return flagged
