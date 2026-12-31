"""Set up repeatable, separate Claude Code or Copilot trials. No automatic spending."""
import argparse
import json
from pathlib import Path
import subprocess
import os
import sys
from tempfile import TemporaryDirectory

from eval_patches import CASES
from probe_releases import PROJECTS,unpack
from trials import prepare as pairs

TASKS={
    "humanize-4.11.0":"Add keyword-only compact=False to naturalsize. When enabled, remove all whitespace from the formatted result. Preserve negative, binary, GNU and default behavior.",
    "more-itertools-10.5.0":"Add keyword-only drop_last=False to chunked. Lazily omit only incomplete chunks. Reject strict mode or nonpositive or absent sizes with ValueError immediately when enabled.",
    "python-slugify-8.0.4":"Add keyword-only fallback='' to slugify. When normalization yields nothing, normalize the fallback once under the same options. Preserve existing results and avoid recursion for an empty normalized fallback."
}


def prepare(folder,out,client,model,count):
    out.mkdir(mode=0o700)
    for project,task in TASKS.items():
        with TemporaryDirectory() as tmp:
            repo=unpack(folder,project,Path(tmp))
            env=dict(os.environ,GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",GIT_COMMITTER_DATE="2026-01-01T00:00:00Z")
            for args in (["init","-q"],["add","-f","--","."],["commit","-qm",project]):
                subprocess.run(["git","-c","core.autocrlf=false","-c","user.name=AgentNet Trial",
                                "-c","user.email=trial@example.org","-c","commit.gpgsign=false",*args],
                               cwd=repo,env=env,check=True,timeout=60)
            trial=out/project
            data=pairs(repo,trial,task,client,model,count)
            (trial/"telemetry").mkdir(mode=0o700)
            print(json.dumps(dict(project=project,archive_sha256=PROJECTS[project][0],
                                  revision=data["revision"],runs=len(data["runs"]))))


def check(project,root):
    # Run only in a disposable reviewer environment. A candidate is executable code.
    src=root/"src" if (root/"src").is_dir() else root
    program=("import sys\nsys.path.insert(0,sys.argv[1])\n"+CASES[project][2])
    return subprocess.run([sys.executable,"-I","-B","-c",program,str(src.resolve())],
                          cwd=root,timeout=45).returncode


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    actions=cli.add_subparsers(dest="action",required=True)
    plan=actions.add_parser("prepare")
    plan.add_argument("archives",type=Path)
    plan.add_argument("output",type=Path)
    plan.add_argument("--client",required=True,choices=["claude-code","codex","copilot"])
    plan.add_argument("--model",required=True)
    plan.add_argument("--pairs",type=int,default=1,choices=range(1,21))
    verify=actions.add_parser("check")
    verify.add_argument("project",choices=TASKS)
    verify.add_argument("checkout",type=Path)
    args=cli.parse_args()
    if args.action=="prepare":
        prepare(args.archives,args.output,args.client,args.model,args.pairs)
    else:
        sys.exit(check(args.project,args.checkout))
