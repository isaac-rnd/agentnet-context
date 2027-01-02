"""Build one fresh checkout for an arm, and grade only the patch that comes back."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .tasks import CODE, PAGES, RULES

PACKAGE = Path(__file__).resolve().parents[2]
ARMS = {"blind": "No documents. A floor, never the headline.", "docs": "The same pages as files in the repository, with a pointer. The main comparison.",
        "curated": "Only the approved rules, written into the instructions. The hardest comparison.", "agentnet": "The pages in AgentNet, approved by a person, over MCP."}
POINTER = "# Working here\n\nThe business decisions behind this code are in `docs/`. Check them before you change behavior. Some pages are outdated and say so.\n"
GIT = ["git", "-c", "user.name=Bench", "-c", "user.email=bench@example.org", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]


def write(root, files):
    for name, text in files.items():
        (root/name).parent.mkdir(parents=True, exist_ok=True)
        (root/name).write_text(text, encoding="utf8")


def git(root, *args):
    return subprocess.run([*GIT, *args], cwd=root, check=True, capture_output=True, timeout=60).stdout


def build(folder, arm):
    """Return the checkout. Everything the agent must not see stays outside `folder`."""
    work = Path(folder)/"work"
    files = dict(CODE)
    if arm == "docs":
        files.update({"docs/"+k: v for k, v in PAGES.items()}, **{"CLAUDE.md": POINTER, "AGENTS.md": POINTER})
    if arm == "curated":
        said = "\n".join(section(PAGES[p], s) for p, s, _, _ in RULES)
        text = "# Approved rules\n\nFollow these when a change touches them.\n\n"+said
        files.update({"CLAUDE.md": text, "AGENTS.md": text})
    write(work, files)
    git(work, "init", "-q")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "First version")
    if arm == "agentnet":
        prepare(Path(folder), work)
    return work


def section(text, path):
    from agentnet.documents import sections
    return next(s["body"] for s in sections(text) if s["path"] == path)


def prepare(folder, work):
    """Add the pages and approve the rules, as a person does on the review screen. Runs in the private home of this checkout."""
    write(folder/"pages", PAGES)
    # A copy of the package alone. The hidden tests in tools/ must not be reachable from it.
    shutil.copytree(PACKAGE/"agentnet", folder/"lib"/"agentnet", ignore=shutil.ignore_patterns("__pycache__"))
    script = ("import json,sys\nfrom pathlib import Path\nfrom agentnet import review\nfrom agentnet.intake import add\nfrom agentnet.onboard import onboard,workspace\nfrom agentnet.store import sync\n"
              "work,pages,rules=Path(sys.argv[1]),Path(sys.argv[2]),json.loads(sys.argv[3])\nonboard(work)\npath=workspace(work)[1]\n"
              "for p in sorted(pages.iterdir()):add(path,p)\nsync(path)\nsession=review.Session(path,'Bench reviewer')\nview=session.view()\n"
              "for page,section,name,target in rules:\n card=next(c for c in view['proposals'] if c['section']==section)\n target='repo/'+target\n found=[c['target'] for c in card['code']]\n"
              " checks=[i for i,c in enumerate(card['checks']) if c['target']==target]\n"
              " session.decide(dict(id=card['id'],action='approve',field=name,owner=card['owner'] or 'Team',**{'from':view['today']},until=view['until'],targets=[target] if target in found else [],"
              "anywhere=target not in found,tickets=[],**({'check':checks[0]} if checks else {})))\nsync(path)\n")
    subprocess.run([sys.executable, "-c", script, str(work), str(folder/"pages"), json.dumps(RULES)], env=home(folder), cwd=folder, check=True, capture_output=True, timeout=120)


def home(folder, **extra):
    """A private home without the operator's settings or secrets."""
    place = Path(folder)/"home"
    place.mkdir(mode=0o700, exist_ok=True)
    keep = {k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT", "TMPDIR") if k in os.environ}
    return dict(keep, HOME=str(place), USERPROFILE=str(place), PYTHONPATH=str(Path(folder)/"lib"), PYTHONDONTWRITEBYTECODE="1", **extra)


def patch_of(work):
    git(work, "add", "-A", "-N")
    return git(work, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "HEAD").decode("utf8", errors="replace")


def edit(root, changes):
    for name, before, after in changes:
        text = (root/name).read_text(encoding="utf8")
        if text.count(before) != 1:
            raise ValueError(f"The text to change in {name} is not unique")
        (root/name).write_text(text.replace(before, after), encoding="utf8")


def grade(folder, task, patch):
    """Apply the patch to a clean copy, put back the original tests, add the hidden one and run both."""
    root = Path(folder)
    shutil.rmtree(root, ignore_errors=True)
    write(root, CODE)
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "First version")
    touched = {line[6:].split("\t")[0] for line in patch.split("\n") if line.startswith(("+++ b/", "--- a/"))}
    ours = {t for t in touched if not t.startswith("tests/")}
    result = dict(applies=True, hidden=False, existing=False, scope=ours <= set(task["files"]), files=len(ours))
    if patch.strip():
        done = subprocess.run([*GIT, "apply", "--whitespace=nowarn", "-"], cwd=root, input=patch.encode(), capture_output=True, timeout=60)
        if done.returncode:
            return dict(result, applies=False, accepted=False)
    shutil.rmtree(root/"tests", ignore_errors=True)
    write(root, {k: v for k, v in CODE.items() if k.startswith("tests/")})
    hidden = "import unittest\n\n\nclass TestHidden(unittest.TestCase):\n    def test_request(self):\n" + "".join("        "+line+"\n" for line in task["hidden"].split("\n"))
    write(root, {"tests/test_hidden.py": hidden})
    for name in ("hidden", "fleet"):
        try:
            run = subprocess.run([sys.executable, "-I", "-c", f"import sys,unittest;sys.path.insert(0,'.');unittest.main(module='tests.test_{name}',argv=['x'])"], cwd=root,
                                 env={k: v for k, v in home(root.parent).items() if k != "PYTHONPATH"}, capture_output=True, timeout=60)
            result["hidden" if name == "hidden" else "existing"] = run.returncode == 0
        except subprocess.TimeoutExpired:
            pass
    return dict(result, accepted=result["hidden"] and result["existing"] and result["scope"])
