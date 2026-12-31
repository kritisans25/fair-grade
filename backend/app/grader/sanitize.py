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
import functools
import io
import re
import tokenize

_BUILTINS = set(dir(builtins))

_CPP_STDLIB = frozenset({
    "std", "cin", "cout", "cerr", "clog", "endl", "ios", "ios_base", "sync_with_stdio", "tie",
    "vector", "string", "wstring", "array", "deque", "list", "forward_list",
    "map", "unordered_map", "multimap", "unordered_multimap",
    "set", "unordered_set", "multiset", "unordered_multiset",
    "stack", "queue", "priority_queue", "pair", "tuple", "optional", "variant",
    "make_pair", "make_tuple", "get", "move", "forward", "swap", "min", "max", "minmax",
    "sort", "stable_sort", "partial_sort", "nth_element", "reverse", "rotate", "unique",
    "lower_bound", "upper_bound", "binary_search", "find", "find_if", "count", "count_if",
    "accumulate", "fill", "copy", "transform", "iota", "next_permutation",
    "push_back", "emplace_back", "pop_back", "push_front", "emplace_front", "pop_front",
    "push", "emplace", "pop", "top", "front", "back", "insert", "erase", "clear",
    "reserve", "resize", "assign", "size", "empty", "length", "capacity", "shrink_to_fit",
    "begin", "end", "rbegin", "rend", "cbegin", "cend", "data", "at", "substr", "append",
    "first", "second", "contains", "equal_range", "bucket_count", "rehash",
    "getline", "stoi", "stol", "stoll", "stod", "to_string",
    "abs", "labs", "llabs", "fabs", "sqrt", "pow", "log", "log2", "log10", "exp",
    "floor", "ceil", "round", "gcd", "lcm", "hypot", "clamp",
    "numeric_limits", "INT_MAX", "INT_MIN", "LLONG_MAX", "LLONG_MIN", "UINT_MAX", "ULLONG_MAX",
    "size_t", "ssize_t", "ptrdiff_t", "int8_t", "int16_t", "int32_t", "int64_t",
    "uint8_t", "uint16_t", "uint32_t", "uint64_t", "string_view", "function", "greater", "less",
    "nullptr", "NULL", "true", "false", "main", "cstdio", "printf", "scanf", "puts", "getchar",
    "putchar", "memset", "memcpy", "memmove", "strlen", "strcmp", "isdigit", "isalpha", "isalnum",
    "isspace", "tolower", "toupper", "istream", "ostream", "stringstream", "istringstream",
    "ostringstream", "bitset", "complex", "shared_ptr", "unique_ptr", "make_unique", "make_shared",
    "auto", "override", "final", "bool", "char", "int", "long", "short", "float", "double", "void",
})

_JAVA_STDLIB = frozenset({
    "java", "javax", "lang", "util", "io", "math", "nio", "text", "regex", "function", "stream",
    "System", "out", "in", "err", "println", "print", "printf", "format",
    "Object", "String", "StringBuilder", "StringBuffer", "CharSequence", "Character",
    "Integer", "Long", "Double", "Float", "Short", "Byte", "Boolean", "Number",
    "Math", "BigInteger", "BigDecimal", "Arrays", "Collections", "Objects", "Optional",
    "List", "ArrayList", "LinkedList", "Vector", "Stack",
    "Map", "HashMap", "TreeMap", "LinkedHashMap", "Entry",
    "Set", "HashSet", "TreeSet", "LinkedHashSet", "SortedSet", "SortedMap", "NavigableMap", "NavigableSet",
    "Queue", "Deque", "ArrayDeque", "PriorityQueue", "Iterator", "Iterable", "Comparator", "Comparable",
    "Scanner", "BufferedReader", "BufferedWriter", "InputStreamReader", "OutputStreamWriter",
    "PrintWriter", "PrintStream", "StringTokenizer", "StreamTokenizer", "InputStream", "OutputStream",
    "IOException", "Exception", "RuntimeException", "Throwable", "Error", "IllegalArgumentException",
    "IndexOutOfBoundsException", "NullPointerException", "NumberFormatException", "Override",
    "parseInt", "parseLong", "parseDouble", "parseFloat", "parseBoolean", "valueOf",
    "toString", "toBinaryString", "toHexString", "toCharArray", "toLowerCase", "toUpperCase",
    "compare", "compareTo", "compareUnsigned", "equals", "equalsIgnoreCase", "hashCode",
    "max", "min", "abs", "sqrt", "pow", "log", "log10", "exp", "floor", "ceil", "round", "signum",
    "sort", "binarySearch", "fill", "copyOf", "copyOfRange", "asList", "reverse", "swap", "rotate",
    "put", "putIfAbsent", "get", "getOrDefault", "computeIfAbsent", "computeIfPresent", "merge",
    "containsKey", "containsValue", "contains", "add", "addAll", "addFirst", "addLast",
    "remove", "removeFirst", "removeLast", "removeAll", "retainAll", "clear",
    "offer", "offerFirst", "offerLast", "poll", "pollFirst", "pollLast", "peek", "peekFirst", "peekLast",
    "push", "pop", "set", "size", "isEmpty", "length", "charAt", "codePointAt", "codePointCount",
    "offsetByCodePoints", "substring", "subSequence", "indexOf", "lastIndexOf", "startsWith",
    "endsWith", "split", "trim", "strip", "replace", "replaceAll", "matches", "join", "chars",
    "append", "insert", "delete", "deleteCharAt", "reverse", "capacity",
    "readLine", "read", "nextToken", "hasMoreTokens", "countTokens",
    "nextInt", "nextLong", "nextDouble", "nextFloat", "nextBoolean", "next", "nextLine",
    "hasNext", "hasNextInt", "hasNextLong", "hasNextLine", "flush", "close",
    "keySet", "entrySet", "values", "getKey", "getValue", "setValue", "iterator", "stream",
    "MAX_VALUE", "MIN_VALUE", "SIZE", "BYTES", "PI", "E",
    "isDigit", "isLetter", "isLetterOrDigit", "isWhitespace", "isUpperCase", "isLowerCase",
    "main", "Main",
})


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


@functools.lru_cache(maxsize=2)
def _ts_parser(language: str):
    from tree_sitter import Language, Parser

    if language == "cpp":
        import tree_sitter_cpp

        return Parser(Language(tree_sitter_cpp.language()))
    if language == "java":
        import tree_sitter_java

        return Parser(Language(tree_sitter_java.language()))
    raise ValueError(f"No tree-sitter parser for language: {language}")


def _is_std_qualified_cpp(node) -> bool:
    """Return True when `node` is part of a `std::...` qualified name (not its template args)."""
    cur = node
    while cur.parent is not None:
        parent = cur.parent
        if parent.type == "template_argument_list":
            return False
        if parent.type == "qualified_identifier":
            scope = parent.child_by_field_name("scope")
            name = parent.child_by_field_name("name")
            if scope is not None and scope.text is not None:
                scope_txt = scope.text.decode("utf-8", errors="replace").lstrip(":")
                if scope_txt == "std" or scope_txt.startswith("std::"):
                    if cur == scope or cur == name:
                        return True
        cur = parent
    return False


def _is_java_stdlib_chain(node) -> bool:
    """Return True when `node` sits inside a `java.*`/`javax.*`/`System.*` reference."""
    cur = node
    while cur.parent is not None:
        parent = cur.parent
        if parent.type == "argument_list":
            return False
        if parent.type in ("scoped_identifier", "field_access"):
            txt = parent.text.decode("utf-8", errors="replace") if parent.text else ""
            if txt.startswith(("java.", "javax.", "System.")):
                return True
        cur = parent
    return False


def _has_ancestor(node, types: tuple[str, ...]) -> bool:
    cur = node.parent
    while cur is not None:
        if cur.type in types:
            return True
        cur = cur.parent
    return False


def _apply_replacements(src: bytes, replacements: list[tuple[int, int, bytes]]) -> str:
    if not replacements:
        return src.decode("utf-8", errors="replace")
    replacements.sort(key=lambda r: (r[0], r[1]))
    out = bytearray()
    pos = 0
    for start, end, repl in replacements:
        if start < pos:
            continue
        out.extend(src[pos:start])
        out.extend(repl)
        pos = end
    out.extend(src[pos:])
    return out.decode("utf-8", errors="replace")


def _string_content_len(text: str) -> int:
    if text.startswith('"""') and text.endswith('"""') and len(text) >= 6:
        return len(text) - 6
    if text.startswith('R"') and text.endswith('"'):
        lp = text.find("(")
        rp = text.rfind(")")
        if lp != -1 and rp > lp:
            return rp - lp - 1
    if text.startswith('"') and text.endswith('"') and len(text) >= 2:
        return len(text) - 2
    return len(text)


def _sanitize_tree_sitter(code: str, language: str, entry: str = "") -> tuple[str, bool]:
    src = code.encode("utf-8")
    parser = _ts_parser(language)
    tree = parser.parse(src)
    parsed_ok = not tree.root_node.has_error

    keep = set(_CPP_STDLIB if language == "cpp" else _JAVA_STDLIB)
    if entry:
        keep.add(entry)

    # First pass: collect declaration kinds so identifiers get fN / cN / vN consistently.
    kinds: dict[str, str] = {}

    def _collect_decls(node) -> None:
        if language == "cpp":
            if node.type == "function_declarator":
                decl = node.child_by_field_name("declarator")
                if decl is not None and decl.type == "identifier" and decl.text:
                    kinds.setdefault(decl.text.decode("utf-8", errors="replace"), "f")
            elif node.type in ("struct_specifier", "class_specifier", "enum_specifier"):
                name = node.child_by_field_name("name")
                if name is not None and name.type == "type_identifier" and name.text:
                    kinds.setdefault(name.text.decode("utf-8", errors="replace"), "c")
        elif language == "java":
            if node.type == "method_declaration":
                name = node.child_by_field_name("name")
                if name is not None and name.type == "identifier" and name.text:
                    kinds.setdefault(name.text.decode("utf-8", errors="replace"), "f")
            elif node.type in ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration"):
                name = node.child_by_field_name("name")
                if name is not None and name.type == "identifier" and name.text:
                    kinds.setdefault(name.text.decode("utf-8", errors="replace"), "c")
        for child in node.children:
            _collect_decls(child)

    _collect_decls(tree.root_node)

    name_map: dict[str, str] = {}
    counts = {"v": 0, "f": 0, "c": 0}

    def _rename(old: str) -> bytes:
        if old in keep:
            return old.encode("utf-8")
        if old not in name_map:
            prefix = kinds.get(old, "v")
            counts[prefix] += 1
            name_map[old] = f"{prefix}{counts[prefix]}"
        return name_map[old].encode("utf-8")

    replacements: list[tuple[int, int, bytes]] = []
    comment_types = {"comment", "line_comment", "block_comment"}
    string_types = {"string_literal", "raw_string_literal", "text_block"}
    ident_types = {"identifier", "type_identifier", "field_identifier"}
    skip_ancestors = (
        ("preproc_include",) if language == "cpp" else ("import_declaration", "package_declaration")
    )

    def _walk(node) -> None:
        ntype = node.type
        if ntype in comment_types:
            raw = node.text.decode("utf-8", errors="replace") if node.text else ""
            repl = b" " if raw.startswith("/*") else b""
            replacements.append((node.start_byte, node.end_byte, repl))
            return
        if _has_ancestor(node, skip_ancestors):
            return
        if ntype in string_types:
            raw = node.text.decode("utf-8", errors="replace") if node.text else ""
            if _string_content_len(raw) > 12:
                replacements.append((node.start_byte, node.end_byte, b'"<text>"'))
            return
        if ntype in ident_types:
            if language == "cpp" and _is_std_qualified_cpp(node):
                return
            if language == "java" and _is_java_stdlib_chain(node):
                return
            if language == "cpp" and ntype == "identifier" and node.parent is not None:
                if node.parent.type == "using_declaration":
                    return
                if node.parent.type == "namespace_definition":
                    return
            raw = node.text.decode("utf-8", errors="replace") if node.text else ""
            if raw and raw not in keep:
                replacements.append((node.start_byte, node.end_byte, _rename(raw)))
            return
        for child in node.children:
            _walk(child)

    _walk(tree.root_node)
    result = _apply_replacements(src, replacements)
    if not parsed_ok:
        return strip_comments(code, language=language), False
    return result, True


def sanitize(code: str, entry: str = "", language: str = "python") -> tuple[str, bool]:
    """Return (sanitized_code, parsed_ok)."""
    lang = (language or "python").strip().lower()
    if lang in ("cpp", "java"):
        return _sanitize_tree_sitter(code, lang, entry=entry)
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


def strip_comments_c_like(code: str) -> str:
    """Remove `//` and `/* */` comments while preserving string, raw string, and char literals."""
    n = len(code)
    i = 0
    out: list[str] = []
    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        # Single-line comment
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and code[i] != "\n":
                i += 1
            continue

        # Block comment
        if ch == "/" and nxt == "*":
            i += 2
            while i < n and not (code[i] == "*" and i + 1 < n and code[i + 1] == "/"):
                i += 1
            i = i + 2 if i < n else n
            out.append(" ")
            continue

        # Java text block: """..."""
        if ch == '"' and code[i:i + 3] == '"""':
            start = i
            i += 3
            while i < n:
                if code[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if code[i:i + 3] == '"""':
                    i += 3
                    break
                i += 1
            out.append(code[start:i])
            continue

        # C++ raw string literal: R"delim(...)delim"
        if ch == "R" and nxt == '"':
            lp = code.find("(", i + 2)
            nl = code.find("\n", i + 2)
            if lp != -1 and (nl == -1 or lp < nl):
                delim = code[i + 2:lp]
                end_marker = ")" + delim + '"'
                end = code.find(end_marker, lp + 1)
                if end != -1:
                    out.append(code[i:end + len(end_marker)])
                    i = end + len(end_marker)
                    continue

        # Double-quoted string literal
        if ch == '"':
            start = i
            i += 1
            while i < n:
                if code[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if code[i] == '"':
                    i += 1
                    break
                if code[i] == "\n":
                    break
                i += 1
            out.append(code[start:i])
            continue

        # Single-quoted char literal (ignore C++14 digit separators like 1'000)
        if ch == "'":
            prev = code[i - 1] if i > 0 else ""
            if prev.isalnum() or prev == "_":
                out.append(ch)
                i += 1
                continue
            start = i
            j = i + 1
            closed = False
            while j < n and code[j] != "\n":
                if code[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if code[j] == "'":
                    j += 1
                    closed = True
                    break
                j += 1
            if closed:
                out.append(code[start:j])
                i = j
            else:
                out.append(ch)
                i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def strip_comments(code: str, language: str = "python") -> str:
    """Best-effort comment removal for code that does not parse."""
    lang = (language or "python").strip().lower()
    if lang in ("cpp", "java"):
        return strip_comments_c_like(code)
    try:
        out = []
        for tok in tokenize.generate_tokens(io.StringIO(code).readline):
            if tok.type != tokenize.COMMENT:
                out.append(tok)
        return tokenize.untokenize(out)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return re.sub(r"#[^\n]*", "", code)
