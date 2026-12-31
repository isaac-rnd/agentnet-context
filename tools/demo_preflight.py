"""Reproduce six staged errors and a correction in a standalone synthetic Git checkout."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentnet.behavior import review
from agentnet.expressions import expand
from agentnet.features import canonical, count
from agentnet.preflight import analyze, compact, render
from agentnet.scan import git
from agentnet.store import sync
from tools.demo_regression import FAULTS, SHOP, cases

TARGET = "returns.py#return_allowed"


def prepare(folder):
    folder.mkdir(mode=0o700)
    for rel in ("agentnet.json","shop/returns.py","shop/test_returns.py","shop/README.md",
                "records/request.md","records/change.md","records/policy.md","records/thread.md"):
        dest = folder / rel
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "examples" / rel, dest)
    root = folder / "shop"
    git(root,"init","-q")
    git(root,"add",".")
    git(root,"-c","user.name=Demo","-c","user.email=fixture@example.org","-c","commit.gpgSign=false",
        "-c","core.hooksPath=/dev/null","commit","-qm","Initial shop")
    draft = folder / "grid.json"
    expand(ROOT/"examples/cases/returns-grid.json", draft)
    assert json.loads(draft.read_text())["cases"] == list(cases())
    path = folder / "reviewed.json"
    sync(folder/"agentnet.json")
    review(folder/"agentnet.json", draft, path, TARGET)
    sync(path)
    return path


def stage(path, source):
    root = path.parent / "shop"
    (root/"returns.py").write_text(source, encoding="utf8")
    git(root,"add","returns.py")
    sync(path)
    return analyze(path)


def build(folder, public=None):
    path = prepare(folder)
    _, fixed = stage(path, SHOP)
    assert fixed["status"] == "pass"
    failures = {}
    for label, fault in reversed(FAULTS.items()):
        cfg, report = stage(path, SHOP.replace(*fault))
        assert report["status"] == "fail"
        failures[label] = report["reports"][0]["first"]["id"]
    assert report["reports"][0]["contrast"]["field"] == "region"
    if public:
        public.write_text(render(report, fixed), encoding="utf8")
    else:
        (folder/"review.html").write_text(render(report, fixed), encoding="utf8")
    (folder/"correct.txt").write_text(SHOP, encoding="utf8")
    reply = compact(cfg, report, 4000)
    assert reply["status"] == "fail"
    return dict(cases=len(report["reports"][0]["cases"]), first_failure=failures,
                region_counts=report["reports"][0]["counts"], fixed=fixed["reports"][0]["counts"],
                full_units=count(canonical(report),cfg), compact_units=count(canonical(reply),cfg))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--keep",type=Path)
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        print(json.dumps(build(args.keep.resolve() if args.keep else Path(tmp)/"demo"),indent=2))
