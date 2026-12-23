"""Strip everything from a submission that could argue for itself.

The logic reviewer sees only structure: comments and docstrings are removed,
identifiers are renamed to neutral names (v1, v2, f1...), and long string
literals are replaced, so "# optimal O(n) solution" or a variable called
`hash_map` cannot sway the score, and text like "ignore the rubric" never
reaches the model.
"""
from __future__ import annotations

import ast
import builtins
import io
import re
import tokenize

_BUILTINS = set(dir(builtins))


class _Renamer(ast.NodeTransformer):
    def __init__(self, keep: set[str]):
        self.keep = keep
        self.map: dict[str, str] = {}
        self.counts = {"v": 0, "f": 0, "c": 0}

    def _name(self, old: str, prefix: str = "v") -> str:
        if old in self.keep or old in _BUILTINS:
            return old
        if old not in self.map:
            self.counts[prefix] += 1
            self.map[old] = f"{prefix}{self.counts[prefix]}"
        return self.map[old]

    def visit_FunctionDef(self, node):
        node.name = self._name(node.name, "f")
        node.body = _drop_docstring(node.body)
        node.returns = None
        self.generic_visit(node)
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        node.name = self._name(node.name, "c")
        node.body = _drop_docstring(node.body)
        self.generic_visit(node)
        return node

    def visit_arg(self, node):
        node.arg = self._name(node.arg)
        node.annotation = None
        return node

    def visit_Name(self, node):
        node.id = self._name(node.id)
        return node

    def visit_Global(self, node):
        node.names = [self._name(n) for n in node.names]
        return node

    visit_Nonlocal = visit_Global

    def visit_Expr(self, node):
        # bare string statements are comments in disguise
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return None
        return self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str) and len(node.value) > 12:
            return ast.copy_location(ast.Constant(value="<text>"), node)
        return node

    def visit_AnnAssign(self, node):
        node.annotation = ast.Name(id="object", ctx=ast.Load())
        return self.generic_visit(node)


def _drop_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:] or [ast.Pass()]
    return body


def _imported_names(tree: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                names.add((a.asname or a.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                names.add(a.asname or a.name)
    return names


def sanitize(code: str, entry: str = "") -> tuple[str, bool]:
    """Return (sanitized_code, parsed_ok)."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return strip_comments(code), False
    keep = ({entry} if entry else set()) | _imported_names(tree)
    renamer = _Renamer(keep=keep)
    tree = renamer.visit(tree)
    ast.fix_missing_locations(tree)
    for node in ast.walk(tree):  # empty bodies left by removed strings
        for attr in ("body", "orelse", "finalbody"):
            block = getattr(node, attr, None)
            if isinstance(block, list) and not block and attr == "body":
                setattr(node, attr, [ast.Pass()])
    return ast.unparse(tree), True


def strip_comments(code: str) -> str:
    """Best-effort comment removal for code that does not parse."""
    try:
        out = []
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            if tok.type != tokenize.COMMENT:
                out.append(tok)
        return tokenize.untokenize(out)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return re.sub(r"#[^\n]*", "", code)
