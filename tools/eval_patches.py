"""Replay three original feature patches on verified public release sources in scratch folders."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from probe_releases import PROJECTS, SLUG_TEST, unpack

# Paths and functions were located with AgentNet's stdio tools. These are agent-authored
# change instructions, not copies of the upstream packages. Freeze edits for replay.
CASES = {
    "humanize-4.11.0": ("src/humanize/filesize.py","compact: bool = False", """
from humanize import naturalsize as size
assert size(1, compact=True) == '1Byte'
assert size(-4, compact=True) == '-4Bytes'
assert size(1500, compact=True) == '1.5kB'
assert size(1024, binary=True, compact=True) == '1.0KiB'
assert size(2048, gnu=True, compact=True) == size(2048, gnu=True)
assert size(1500) == '1.5 kB'
"""),
    "more-itertools-10.5.0": ("more_itertools/more.py","drop_last=False","""
from more_itertools import chunked
from itertools import count
assert list(chunked(range(3), 2, drop_last=True)) == [[0, 1]]
assert list(chunked(range(2), 2, drop_last=True)) == [[0, 1]]
assert not list(chunked([], 2, drop_last=True))
assert list(chunked(range(3), 2)) == [[0, 1], [2]]
assert next(chunked(count(), 2, drop_last=True)) == [0, 1]
for n,strict in ((2, True), (None, False), (0, False)):
    try:
        chunked([], n, strict=strict, drop_last=True)
    except ValueError:
        continue
    raise AssertionError("invalid combination accepted")
"""),
    "python-slugify-8.0.4": ("slugify/slugify.py", "fallback: str = ''","""
from slugify import slugify
assert slugify('!!!', fallback='untitled') == 'untitled'
assert slugify('the', stopwords=['the'], fallback='x') == 'x'
assert slugify('!!!', fallback='new page', separator='_') == 'new_page'
assert slugify('', fallback='hello world', max_length=5) == 'hello'
assert slugify('', fallback='!!!') == ''
assert slugify('Existing slug', fallback='other') == 'existing-slug'
assert slugify('!!!') == ''
"""),
}


def apply(path, name, option):
    raw = path.read_text(encoding="utf8")
    fn = next(n for n in ast.parse(raw).body if isinstance(n, ast.FunctionDef) and n.name == PROJECTS[name][2])
    lines = raw.splitlines(keepends=True)
    last = fn.args.defaults[-1]
    if fn.name == "naturalsize":
        # Compact display strips whitespace only when explicitly requested.
        index = fn.body[1].lineno - 1
        lines.insert(index, '    if compact:\n        return "".join(naturalsize(value, binary, gnu, format).split())\n')
    elif fn.name == "chunked":
        index = fn.body[1].lineno - 1
        lines.insert(index, """    if drop_last:
        if strict or n is None or n <= 0:
            raise ValueError("drop_last requires a positive size without strict mode")
        return (group for group in chunked(iterable, n) if len(group) == n)
""")
    else:
        index = fn.body[-1].lineno - 1
        lines.insert(index, """    if not text and fallback:
        return slugify(fallback, max_length=max_length, word_boundary=word_boundary,
                       separator=separator, save_order=save_order, lowercase=lowercase,
                       allow_unicode=allow_unicode)
""")
    pos = last.end_col_offset
    row = lines[last.end_lineno-1]
    lines[last.end_lineno-1] = row[:pos] + ", *, " + option + row[pos:]
    path.write_text("".join(lines), encoding="utf8")


def evaluate(folder, name):
    relative, option, checks = CASES[name]
    with TemporaryDirectory() as tmp:
        root = unpack(folder, name, Path(tmp))
        src = root / "src" if (root/"src").is_dir() else root
        env = dict(os.environ, PYTHONPATH=str(src), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                   PYTHONDONTWRITEBYTECODE="1", PYTHONOPTIMIZE="")
        def execute(*args):
            return subprocess.run([sys.executable, *args], cwd=root, env=env, timeout=120,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        before = execute("-c", checks)
        if before.returncode == 0 or "unexpected keyword argument" not in before.stdout:
            raise RuntimeError("Unexpected baseline result for " + name + ": " + before.stdout[-600:])
        apply(root / relative, name, option)
        result = execute("-c", checks)
        summary = dict(project=name, baseline="missing option", acceptance=result.returncode == 0,
                       upstream=None)
        if result.returncode:
            print(result.stdout[-800:],file=sys.stderr)
        if name.startswith("python-slugify"):
            data = (folder / "test.py").read_bytes()
            if hashlib.sha256(data).hexdigest() != SLUG_TEST:
                raise ValueError("Expected the unmodified v8.0.4 test.py")
            (root / "tests").mkdir()
            (root / "tests/test_slugify.py").write_bytes(data)
        if (root / "tests").is_dir():
            suite = execute("-m", "pytest", "-q", "tests", "--color=no", "--disable-warnings")
            if suite.returncode:
                print(suite.stdout[-1400:],file=sys.stderr)
            summary["upstream"] = suite.stdout.strip().splitlines()[-1].split(" in ")[0]
            summary["upstream_passed"] = suite.returncode == 0
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    results = [evaluate(args.directory.resolve(), name) for name in CASES]
    print(json.dumps(results, indent=2))
    if any(not row["acceptance"] or not row.get("upstream_passed", False) for row in results):
        sys.exit(1)
