"""Untrusted side of the sandbox.

Loads the student's solution and answers requests from the trusted harness over
a private line-based JSON protocol. Student code never sees expected outputs,
never controls the clock used for timing, and cannot forge replies because
every reply must echo a random nonce chosen by the harness per message.

Must stay compatible with the sandbox image's Python (3.10+), stdlib only.
"""
import copy
import json
import os
import sys

# --- Take the protocol channels away from student code -----------------------
_proto_out = os.fdopen(os.dup(1), "w", buffering=1)
_proto_in = os.fdopen(os.dup(0), "r")
os.dup2(2, 1)  # anything the student prints goes to stderr
_null = os.open(os.devnull, os.O_RDONLY)
os.dup2(_null, 0)  # student input() reads nothing
sys.stdout = sys.stderr
sys.stdin = open(os.devnull)
sys.setrecursionlimit(20000)


def _default(o):
    if isinstance(o, (set, frozenset, tuple)):
        return list(o)
    return repr(o)


def _send(obj):
    _proto_out.write(json.dumps(obj, default=_default) + "\n")
    _proto_out.flush()


def _load_solution(path, entry):
    with open(path, "r", encoding="utf-8") as fh:
        src = fh.read()
    ns = {"__name__": "solution"}
    try:
        exec(compile(src, "solution.py", "exec"), ns)
    except SyntaxError as e:
        _send({"type": "fatal", "kind": "syntax",
               "error": "SyntaxError: %s (line %s)" % (e.msg, e.lineno)})
        return None
    except BaseException as e:  # noqa: BLE001 - report anything the module raises
        _send({"type": "fatal", "kind": "import",
               "error": "%s while loading solution: %s" % (type(e).__name__, e)})
        return None
    fn = ns.get(entry)
    if not callable(fn):
        _send({"type": "fatal", "kind": "missing",
               "error": "Function `%s` was not defined" % entry})
        return None
    return fn


def main():
    path, entry = sys.argv[1], sys.argv[2]
    fn = _load_solution(path, entry)
    if fn is None:
        return
    _send({"type": "ready"})
    slots = {}
    for line in _proto_in:
        msg = json.loads(line)
        op, nonce = msg["op"], msg["nonce"]
        if op == "ping":
            _send({"nonce": nonce, "ok": True})
        elif op == "load":
            slots["args"] = msg["args"]
            _send({"nonce": nonce, "ok": True})
        elif op == "prep":
            slots["cur"] = copy.deepcopy(slots["args"])
            _send({"nonce": nonce, "ok": True})
        elif op == "run":
            try:
                result = fn(*slots["cur"])
                _send({"nonce": nonce, "ok": True, "result": result})
            except BaseException as e:  # noqa: BLE001
                _send({"nonce": nonce, "ok": False,
                       "error": "%s: %s" % (type(e).__name__, e)})


if __name__ == "__main__":
    main()
