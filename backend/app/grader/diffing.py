"""Measure how much of a submission a repair had to change."""
from __future__ import annotations

import difflib
import re

from .sanitize import strip_comments_c_like

_TOKEN = re.compile(r"[A-Za-z_]\w*|\d+(?:\.\d+)?|\S")
_C_TOKEN = re.compile(
    r'"""[\s\S]*?"""'
    r'|"(?:\\.|[^"\\])*"'
    r"|'(?:\\.|[^'\\])*'"
    r"|[A-Za-z_]\w*"
    r"|\d+(?:'\d+)*(?:\.\d+(?:'\d+)*)?"
    r"|<<=|>>=|===|!==|\.\.\."
    r"|==|!=|<=|>=|&&|\|\||::|->|\+\+|--|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<|>>"
    r"|[{}\(\)\[\];,.]"
    r"|\S"
)


def _strip_comments(code: str, language: str = "python") -> str:
    lang = (language or "python").strip().lower()
    if lang in ("cpp", "java"):
        return strip_comments_c_like(code)
    return re.sub(r"#[^\n]*", "", code)


def _normalized_code(code: str, language: str = "python") -> str:
    return "".join(_strip_comments(code, language=language).split())


def tokens(code: str, language: str = "python") -> list[str]:
    # Comments do not count towards the size of a fix.
    lang = (language or "python").strip().lower()
    if lang in ("cpp", "java"):
        stripped = strip_comments_c_like(code)
        return _C_TOKEN.findall(stripped)
    stripped = re.sub(r"#[^\n]*", "", code)
    out = []
    for line in stripped.splitlines():
        if line.strip():
            indent = len(line) - len(line.lstrip())
            out.append(f"<indent{indent}>")
            out.extend(_TOKEN.findall(line))
    return out


def edit_stats(original: str, fixed: str, language: str = "python") -> dict:
    a, b = tokens(original, language=language), tokens(fixed, language=language)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    changed = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "equal":
            changed += max(i2 - i1, j2 - j1)
    if changed == 0 and _normalized_code(original, language) != _normalized_code(fixed, language):
        changed = 1
    base = max(len(a), 1)
    return {"changed_tokens": changed, "total_tokens": len(a), "ratio": round(changed / base, 4)}


def unified(original: str, fixed: str) -> str:
    return "".join(difflib.unified_diff(
        original.splitlines(keepends=True), fixed.splitlines(keepends=True),
        fromfile="submitted", tofile="minimal fix", n=2))
