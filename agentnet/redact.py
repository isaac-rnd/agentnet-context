"""Hide secrets inside Python files instead of leaving whole files out.

Strings are found by syntax, so names, numbers and line positions never change. Any other file that looks
sensitive is still left out, and sync reports it.
"""
import ast
import io
import re
import tokenize
import warnings

from .scan import SENSITIVE_PATTERN

# Raise this when the rules below change.
REVISION = 1
PRIVATE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY")
# Shapes that vendors publish for their tokens, and passwords inside addresses.
VENDOR = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{25,}|github_pat_\w{30,}|glpat-[\w-]{15,}|xox[a-z]-[\w-]{20,}|[sr]k_live_\w{16,}|sk-[\w-]{30,}|AIza[\w-]{30,}"
    r"|ATATT[\w=-]{30,}|npm_\w{30,}|(?:AKIA|ASIA)[A-Z2-7]{16}|eyJ[\w-]{10,}\.eyJ[\w-]{5,}\.[\w-]{10,})"
    r"|(?<=hooks\.slack\.com/services/)[\w/]{20,}|(?i:(?<=bearer )|(?<=basic ))[\w+/=.~-]{16,}|(?<=AccountKey=)[\w+/=]{20,}"
    r"|(?<=://)[^\s:/@'\"{}$%]{1,80}:[^\s/@'\"{}$%]{3,200}(?=@)")
SECRET = re.compile(
    r"(?i)(?:api[_-]?key|(?:access|account|private|signing|encryption|secret)[_-]?key|secret|password|passwd|passphrase|pwd|(?<![a-z])pass"
    r"|token|credentials?|authorization|(?<![a-z])auth)(?![a-rt-z])(?!s(?![a-z]))")
ASSIGNED = re.compile(r"(?i)((?:api[_-]?key|password|passwd|pwd|token|secret)[\\\"']{0,3}\s{0,3}[:=]\s{0,3}[\\\"']{0,3})([^\s\\\"']{6,200})")
HINT = re.compile(r"(?i)pass|pwd|secret|token|credential|auth|api[_-]?key|(?:access|account|private|signing|encryption)[_-]?key|://[^\s/]+@")
GETTERS = {"getenv", "get", "setdefault", "pop"}


def text_value(n):
    return isinstance(n, ast.JoinedStr) or isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)) and bool(n.value)


def name(n):
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute):
        return n.attr
    if isinstance(n, ast.Subscript):
        return name(n.slice)
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else ""


def pairs(tree):
    """Every value together with the name it is given to, compared with or looked up by."""
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            yield from ((name(t), n.value) for t in n.targets)
        elif isinstance(n, (ast.AnnAssign, ast.NamedExpr)) and n.value:
            yield name(n.target), n.value
        elif isinstance(n, ast.keyword):
            yield n.arg or "", n.value
        elif isinstance(n, ast.Dict):
            yield from ((name(k), v) for k, v in zip(n.keys, n.values) if k)
        elif isinstance(n, ast.Call) and len(n.args) > 1 and name(n.func) in GETTERS:
            yield name(n.args[0]), n.args[1]
        elif isinstance(n, ast.Tuple) and len(n.elts) == 2 and isinstance(n.elts[0], ast.Constant):
            yield name(n.elts[0]), n.elts[1]
        elif isinstance(n, ast.Compare) and len(n.comparators) == 1:
            yield name(n.left), n.comparators[0]
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [*n.args.posonlyargs, *n.args.args]
            yield from ((a.arg, d) for a, d in zip(args[len(args)-len(n.args.defaults):], n.args.defaults))
            yield from ((a.arg, d) for a, d in zip(n.args.kwonlyargs, n.args.kw_defaults) if d)


def clean(path, text):
    """Return the text that may be indexed, or None to leave the file out."""
    if PRIVATE.search(text):
        return None
    if not path.endswith(".py"):
        return None if SENSITIVE_PATTERN.search(text) or VENDOR.search(text) else text
    if not HINT.search(text) and not VENDOR.search(text):
        return text
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(text)
        spots = {(x.lineno-1, x.col_offset, x.end_lineno-1, x.end_col_offset) for k, v in pairs(tree) if k and SECRET.search(k)
                 for x in ([v.left, v.right] if isinstance(v, ast.BinOp) else [v]) if text_value(x)}
        raw = [line.encode() for line in text.split("\n")]
        for a, b, c, d in sorted(spots, reverse=True):
            if a == c:
                raw[a] = raw[a][:b] + b'"[redacted]"' + raw[a][d:]
            else:
                tail = raw[c][d:]
                raw[a], raw[a+1:c], raw[c] = raw[a][:b] + b'"""[redacted]', [b""]*(c-a-1), b'"""' + tail
        out = VENDOR.sub("[redacted]", b"\n".join(raw).decode())
        rows = out.split("\n")
        # Assignments written inside comments and strings.
        for t in reversed(list(tokenize.generate_tokens(io.StringIO(out).readline))):
            if t.type in (tokenize.COMMENT, tokenize.STRING) and t.start[0] == t.end[0] and "[redacted]" not in t.string and ASSIGNED.search(t.string):
                n = t.start[0]-1
                rows[n] = rows[n][:t.start[1]] + ASSIGNED.sub(r"\1[redacted]", t.string) + rows[n][t.end[1]:]
        out = "\n".join(rows)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            ast.parse(out)
        return out
    except (SyntaxError, ValueError, RecursionError, tokenize.TokenError):
        return None if SENSITIVE_PATTERN.search(text) or VENDOR.search(text) else text
