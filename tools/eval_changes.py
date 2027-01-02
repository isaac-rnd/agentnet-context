"""Ask for real changes in four open-source projects, and look for the functions that the maintainers then edited.

The question is the maintainers' own changelog entry in Flask and Werkzeug, and the title of the commit in Preact and Hono. The index holds the code, documentation and past commits from
before that change. No model runs, so this measures what an agent would be given, not what it would do with it.

    git clone https://github.com/pallets/flask REPOS/flask
    git clone https://github.com/pallets/werkzeug REPOS/werkzeug
    git clone https://github.com/preactjs/preact REPOS/preact
    git clone https://github.com/honojs/hono REPOS/hono
    python tools/eval_changes.py REPOS
"""
import ast
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Release that is indexed, and the last commit whose change is asked for.
PINS = {"flask": ("2.0.0", "49943b5a94413a530761350f04e896f76e8d620e"), "werkzeug": ("2.0.0", "8c997aa1b7b7ebdf837be46896f26e1ac5d57ef9"),
        "preact": ("7b7ac5f535c1c41d70b4515b106fbd649c087613", "c3867676f183b86c6e7f5cf29ba3ca8a3a9d34d5"),
        "hono": ("c43c53fb564849874e93f5dfaea1956713c8b3d7", "120a57190e7193187a0e8e40dba08894acedb98c")}
FOLDERS = {"flask": ["src"], "werkzeug": ["src"], "preact": ["src", "compat/src", "hooks/src"], "hono": ["src"]}
TESTS = {"flask": ["tests"], "werkzeug": ["tests"], "preact": ["test"], "hono": []}
SCRIPT = ("preact", "hono")
CODE = re.compile(r"\.(?:py|[cm]?[jt]sx?)$")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace", check=True).stdout


def functions(text, path="x.py"):
    if not path.endswith(".py"):
        from agentnet import web
        return web.definitions(text)
    try:
        return [(f.lineno, f.end_lineno, f.name) for f in ast.walk(ast.parse(text)) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    except SyntaxError:
        return []


def changed(repo, sha, folders):
    """Functions of the parent that this commit touched."""
    out = set()
    for part in re.split(r"^diff --git ", git(repo, "diff", "--no-renames", "-U0", sha+"~1", sha, "--", *folders), flags=re.M)[1:]:
        name = re.search(r"^--- a/(.*)$", part, re.M)
        if name and CODE.search(name[1]) and not re.search(r"\.(?:test|spec)\.|(?:^|/)(?:tests?|__tests__)/", name[1]):
            found = functions(git(repo, "show", f"{sha}~1:{name[1]}"), name[1])
            for start, size in re.findall(r"^@@ -(\d+)(?:,(\d+))? ", part, re.M):
                for line in range(int(start), int(start)+max(1, int(size or 1))):
                    inside = [f for f in found if f[0] <= line <= f[1]]
                    if inside:
                        out.add((name[1], max(inside)[2]))
    return out


def plain(text):
    text = re.sub(r":(?:issue|pr|ghsa|cve):`[^`]*`", "", text)
    text = re.sub(r":\w+(?::\w+)?:`~?([^`<]*?)(?:\s*<[^>]*>)?`", r"\1", text)
    return " ".join(text.replace("`", "").split()).strip(" -,.")


def questions(name, repo, tag, last):
    """One new changelog entry, or one commit title, and one to five edited functions that already existed."""
    have = {(p, f[2]) for p in git(repo, "ls-tree", "-r", "--name-only", tag, *FOLDERS[name]).split() if CODE.search(p) for f in functions(git(repo, "show", f"{tag}:{p}"), p)}
    for sha in git(repo, "log", "--no-merges", "--format=%H", f"{tag}..{last}", "--", *FOLDERS[name]).split():
        if name in SCRIPT:
            title = re.sub(r"^\w+(?:\([^)]*\))?!?:\s*|\s*\(#\d+\)$", "", git(repo, "log", "-1", "--format=%s", sha).strip())
            entries = [title] if len(title) > 25 else []
        else:
            added = "\n".join(line[1:] for line in git(repo, "diff", "-U0", sha+"~1", sha, "--", "CHANGES.rst").splitlines() if line.startswith("+") and not line.startswith("+++"))
            entries = [e for e in map(plain, re.findall(r"^-\s{3}(.*?)(?=^-\s{3}|^\S|\Z)", added, flags=re.M | re.S)) if len(e) > 25]
        if len(entries) == 1 and 1 <= len(targets := changed(repo, sha, FOLDERS[name]) & have) <= 5:
            yield entries[0][:900], {f"repo/{p}#{n}" for p, n in targets}


def markdown(text):
    lines, out, skip = text.splitlines(), [], False
    for line, below in zip(lines, lines[1:]+[""]):
        if skip:
            skip = False
        elif line.strip() and re.fullmatch(r"([=\-~^\"'`])\1{2,}", below.strip()):
            out.append({"=": "# ", "-": "## ", "~": "### "}.get(below.strip()[0], "#### ")+line.strip())
            skip = True
        else:
            out.append(line)
    return "\n".join(out)


def prepare(name, repo, tag, folder):
    """Write the release as a project: src, tests, documentation pages and the subjects of 400 past commits."""
    archive = folder/"release.tar"
    git(repo, "archive", "-o", str(archive), tag, *FOLDERS[name], *TESTS[name])
    with tarfile.open(archive) as tar:
        tar.extractall(folder/"repo", filter="data")
    records = {}
    for p in git(repo, "ls-tree", "-r", "--name-only", tag, "docs").split() if name not in SCRIPT else ():
        text = markdown(git(repo, "show", f"{tag}:{p}"))[:118000] if p.endswith((".rst", ".md")) and "changes" not in p and "license" not in p else ""
        if len(text) > 200:
            records["DOC-"+re.sub(r"\W+", "-", p[5:-4]).strip("-")] = ("doc", text)
    for sha in git(repo, "log", "--no-merges", "-400", "--format=%H", tag, "--", *FOLDERS[name]).split():
        records["PR-"+sha[:10]] = ("change", git(repo, "log", "-1", "--format=%s%n%b", sha).strip()[:600])
    # AgentNet refuses a record that looks like it holds a secret, such as the sample keys in a tutorial.
    from agentnet.scan import SENSITIVE_PATTERN
    records = {k: v for k, v in records.items() if not SENSITIVE_PATTERN.search(v[1])}
    (folder/"records").mkdir()
    for name, (_, text) in records.items():
        (folder/"records"/(name+".md")).write_text(text, encoding="utf8")
    sources = [dict(id=name, kind=kind, path=f"records/{name}.md") for name, (kind, _) in records.items()]
    (folder/"agentnet.json").write_text(json.dumps(dict(root="repo", allow_folder=True, sources=sources, rules=[])))
    return folder/"agentnet.json"


def measure(name, repo):
    warnings.simplefilter("ignore")
    from agentnet.adaptive import assist
    from agentnet.store import sync
    tag, last = PINS[name]
    with TemporaryDirectory() as tmp:
        path = prepare(name, repo, tag, Path(tmp))
        sync(path)
        asked = right = 0
        for question, targets in questions(name, repo, tag, last):
            reply = assist(path, question)
            named = {re.sub(r":\d+#", "#", k) for k in reply.get("context", {}).get("implementation", [])}
            asked += 1
            right += reply["status"] != "clarify" and bool(named & targets)
        return dict(project=name, release=tag, questions=asked, named_an_edited_function=right)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    with ProcessPoolExecutor() as pool:
        print(json.dumps(list(pool.map(measure, names := [n for n in PINS if (folder/n).is_dir()], [folder/n for n in names])), indent=2))
