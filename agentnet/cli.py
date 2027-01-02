import argparse
import json
from pathlib import Path
import socket
import sys
import time
from contextlib import closing
from . import __version__
from .features import canonical, count
from .engine import Engine
from .say import show
from .store import config, connect, sync, require_fresh


START = """Tell your coding agent what the business approved.

start here, from inside your project:
  agentnet start policy.docx  Set up this project with one document and connect your agents
  agentnet app                Connect sources and approve rules in your browser

the same, step by step in the terminal:
  agentnet onboard .          Set up this project
  agentnet agents add         Connect Claude Code, Codex and Copilot
  agentnet add FILE           Add a policy or other document
  agentnet connect --help     Connect Confluence, Jira, GitHub, GitLab, Guru or Bitbucket
  agentnet sync               Read what is new
  agentnet review             Approve rules on a local screen
  agentnet doctor             Test every connected service
  agentnet check              Compare every approved number with the code
  agentnet share NAME         Write an approved rule into the repository for your team
  agentnet notes add TEXT     Write down a reason for your team
  agentnet assist "QUESTION"  See what your agent would be told"""


def main(argv=None):
    parser=argparse.ArgumentParser(prog="agentnet",formatter_class=argparse.RawDescriptionHelpFormatter,description=START,
                                   epilog="Run any command with --help to see its options. Guides: https://isaac-rnd.github.io/agentnet-context/")
    parser.add_argument("--version",action="version",version=__version__)
    target=parser.add_mutually_exclusive_group()
    target.add_argument("-c","--config",help="Use this project file instead of the project you are in")
    target.add_argument("-p","--project",type=Path,help="Use the project in this folder instead of the one you are in")
    commands=parser.add_subparsers(dest="op",required=True,metavar="command",title="all commands")
    commands.add_parser("onboard").add_argument("root",nargs="?",default=".")
    begin=commands.add_parser("start",help="Set up this project, add documents and connect your agents in one step")
    begin.add_argument("files",nargs="*",type=Path,help="Word, PDF, HTML, Markdown or text files that hold business rules")
    for action in ("integrate","hook"):
        sub=commands.add_parser(action)
        sub.add_argument("--scope",type=json.loads,default={})
        style=sub.add_mutually_exclusive_group()
        style.add_argument("--focus",action="store_true",help="Include reviewed cases and code excerpts in the Claude hook")
        style.add_argument("--adaptive",action="store_true",help="Use a stable policy prefix for known tickets")
        if action=="integrate":
            sub.add_argument("output",type=Path)
    access=commands.add_parser("access")
    access.add_argument("--html",type=Path)
    mode=access.add_mutually_exclusive_group()
    mode.add_argument("--suspend",action="store_true")
    mode.add_argument("--resume",action="store_true")
    mode.add_argument("--lease-minutes",type=int)
    savings=commands.add_parser("savings",help="Compare paired execution costs in a standalone report")
    savings.add_argument("studies",nargs="+",type=Path)
    savings.add_argument("--html",type=Path,required=True)
    commands.add_parser("blueprint",help="Discover rule candidates and contract endpoints")
    plan=commands.add_parser("plan",help="Plan a change under a dynamic context budget")
    plan.add_argument("query")
    plan.add_argument("--scope",type=json.loads,default={})
    plan.add_argument("--window",type=int,default=16000)
    plan.add_argument("--reserve",type=int,default=4000)
    plan.add_argument("--budget",type=int,default=5400)
    plan.add_argument("--share",action="store_true")
    commands.add_parser("resume-plan",help="Open a current plan from this local index").add_argument("handle")
    session=commands.add_parser("replay-session",help="Analyze a single local JSONL stream without replaying commands")
    session.add_argument("source",help="JSONL path or - for stdin")
    session.add_argument("--client",choices=["codex","claude-code"],required=True)
    session.add_argument("--live",action="store_true",help="Show content-free progress on stderr")
    commands.add_parser("ledger",help="Compare local paired usage projections").add_argument("input",type=Path)
    for name in ("focus","prefetch","decisions","drift","services","record-decision"):
        sub=commands.add_parser(name)
        sub.add_argument("query")
        if name!="services":
            sub.add_argument("--scope",type=json.loads,default={})
        if name=="record-decision":
            sub.add_argument("--field",required=True)
            sub.add_argument("--until",required=True)
            sub.add_argument("--output",required=True,type=Path)
        else:
            sub.add_argument("--budget",type=int,default=4000)
            sub.add_argument("--metrics",action="store_true")
        if name=="drift":
            sub.add_argument("--base",type=Path)
            sub.add_argument("--candidate",type=Path)
        if name=="services":
            sub.add_argument("--snapshot")
    commands.add_parser("reset-learning")
    feedback=commands.add_parser("feedback")
    feedback.add_argument("receipt")
    feedback.add_argument("key")
    feedback.add_argument("--session",required=True)
    feedback.add_argument("--outcome",choices=["accepted","rejected"],required=True)
    assist=commands.add_parser("assist",help="Select adaptive context before a model call")
    assist.add_argument("task")
    assist.add_argument("--scope",type=json.loads,default={})
    assist.add_argument("--window",type=int,default=16000)
    assist.add_argument("--reserve",type=int,default=4000)
    assist.add_argument("--budget",type=int,default=5400)
    assist.add_argument("--since",help="Fingerprint of evidence still in your context")
    assist.add_argument("--prompt",action="store_true",help="Render prefix first, silent on bypass or reuse")
    route=commands.add_parser("route",help="Choose a lookup strategy and optionally request a delta")
    route.add_argument("query")
    route.add_argument("--scope",type=json.loads,default={})
    route.add_argument("--budget",type=int,default=4000)
    route.add_argument("--since",help="Receipt from the same query, scope and budget")
    route.add_argument("--metrics",action="store_true")
    select=commands.add_parser("select-tests",help="Cover observed faults with reviewed cases")
    select.add_argument("ticket")
    select.add_argument("--scope",type=json.loads,default={})
    select.add_argument("--base",type=Path,required=True)
    select.add_argument("--reference",type=Path,required=True)
    select.add_argument("--mutants",type=Path,nargs="+",required=True)
    select.add_argument("--always",action="append",default=[])
    pr=commands.add_parser("pr-report",help="Write a redacted Markdown review locally")
    pr.add_argument("ticket")
    pr.add_argument("--scope",type=json.loads,default={})
    pr.add_argument("--base",type=Path,required=True)
    pr.add_argument("--candidate",type=Path,required=True)
    pr.add_argument("--ledger",type=Path)
    pr.add_argument("--pair")
    pr.add_argument("--private-case-ids",action="store_true")
    pr.add_argument("--output",type=Path)
    setup=commands.add_parser("setup",help="Preview client configuration or check the local MCP connection")
    setup.add_argument("client",choices=["claude","copilot","codex","vscode"])
    setup.add_argument("--check",metavar="TICKET")
    setup.add_argument("--scope",type=json.loads,default={})
    setup.add_argument("--examples",action="store_true")
    setup.add_argument("--base",type=Path)
    setup.add_argument("--candidate",type=Path)
    setup.add_argument("--reference",type=Path)
    setup.add_argument("--mutants",type=Path,nargs="+")
    train=commands.add_parser("train",help="Train a compact encoder on groups of related phrases")
    train.add_argument("phrases",type=Path)
    train.add_argument("output",type=Path)
    commands.add_parser("init").add_argument("root")
    add=commands.add_parser("add",help="Add a Markdown, text, HTML, Word or PDF file to the private manifest")
    add.add_argument("file",type=Path)
    add.add_argument("--id",help="Source ID. Defaults to the file name")
    add.add_argument("--kind",choices=["doc","policy","ticket","change","discussion"],default="doc")
    add.add_argument("--preview",action="store_true",help="Show what would be read without changing the manifest")
    link=commands.add_parser("connect",help="Connect a Confluence space, a Jira project, a Guru collection, or a GitHub, GitLab or Bitbucket repository")
    link.add_argument("provider",choices=["confluence","jira","github","gitlab","guru","bitbucket"])
    link.add_argument("name",nargs="?",help="Short name used as the prefix of record IDs")
    for flag in ("tenant","cloud-id","space","project","jql","owner","repo","host","collection","auth-env"):
        # --project also names the onboarded checkout, so keep the two apart.
        link.add_argument("--"+flag,dest="at_"+flag.replace("-","_"))
    link.add_argument("--kind",choices=["doc","policy"])
    link.add_argument("--limit",type=int)
    link.add_argument("--list",action="store_true",help="Show the spaces, projects, repositories or collections that your token can read")
    link.add_argument("--check",action="store_true",help="Test this connection step by step without saving it")
    link.add_argument("--preview",action="store_true",help="Read and count without changing the manifest")
    gate=commands.add_parser("check",help="Compare the number in every approved rule with the code. Needs no model")
    gate.add_argument("--hook",action="store_true",help="Answer one edit event of Claude Code on standard input")
    gate.add_argument("--base",metavar="COMMIT",help="Judge a change by the shared rules of this commit. Needs no set-up, so a build server can run it")
    gate.add_argument("--head",metavar="COMMIT",help="End of the change. Defaults to the files on disk")
    gate.add_argument("--block",action="store_true",help="With --base: fail when the change leaves an approved number")
    gate.add_argument("--markdown",type=Path,help="With --base: add a summary to this file")
    gate.add_argument("--receipt",type=Path,help="With --base: write the full result to this file")
    gate.add_argument("--github",action="store_true",help="With --base: also mark the lines in a GitHub pull request")
    out=commands.add_parser("share",help="Write an approved rule into the repository, so that your team and the pull request check use it")
    out.add_argument("name",help="Short name of the rule")
    out.add_argument("--only-number",action="store_true",help="Leave the words of the page out")
    out.add_argument("--stop",action="store_true",help="Remove the shared file again")
    idea=commands.add_parser("whatif",help="See what a new number for an approved rule would touch. Changes nothing")
    idea.add_argument("name",help="Short name of the rule")
    idea.add_argument("value",type=float,help="The new number, in the unit of the rule")
    book=commands.add_parser("rulebook",help="Write one page with every approved rule: what the page says and what the code does")
    book.add_argument("file",type=Path,nargs="?",default=Path("rulebook.html"))
    commands.add_parser("withdraw",help="Take back an approved rule").add_argument("name",help="Short name of the rule")
    pairs=commands.add_parser("link",help="List sentences with a number, or suggest which number in the code belongs to them")
    pairs.add_argument("file",nargs="?",help="JSON list of suggestions, or - for standard input. A person still approves each one")
    commands.add_parser("connections",help="Show what is connected and how fresh it is")
    commands.add_parser("disconnect",help="Forget a connected space, project or repository").add_argument("name")
    doctor=commands.add_parser("doctor",help="Test every connected service. The report holds no tokens, names or text")
    doctor.add_argument("names",nargs="*",help="Only these connections")
    agents=commands.add_parser("agents",help="Connect Claude Code, Codex and GitHub Copilot to this project")
    agents.add_argument("action",choices=["status","add","remove"],nargs="?",default="status")
    agents.add_argument("clients",nargs="*",choices=["claude","codex","copilot",[]],metavar="agent",help="claude, codex or copilot. Defaults to every one that is installed")
    agents.add_argument("--preview",action="store_true",help="Show the commands without running them")
    agents.add_argument("--check-edits",action="store_true",help="Also tell Claude Code at once when an edit leaves an approved number. Writes .claude/settings.local.json in this project")
    notes=commands.add_parser("notes",help="Write down a reason once, and every later session gets it")
    notes.add_argument("action",choices=["list","add","keep","remove"],nargs="?",default="list")
    notes.add_argument("text",nargs="?",help="The note to add, or the ID to keep or remove")
    about=notes.add_mutually_exclusive_group()
    about.add_argument("--rule",help="Name of an approved rule")
    about.add_argument("--code",help="A function, such as shop/dispatch.py#signal_delay")
    about.add_argument("--ticket",help="A connected ticket")
    notes.add_argument("--share",action="store_true",help="Save in the repository so that your team gets it")
    notes.add_argument("--name",help="Your name. Defaults to your system user name")
    found=commands.add_parser("rules",help="List rules found in your documents that nobody has reviewed")
    found.add_argument("--limit",type=int,default=20)
    found.add_argument("--source",help="Only this record")
    window=commands.add_parser("app",help="Open AgentNet in your browser: sources, context, rules, notes and agents")
    window.add_argument("--name",help="Your name on approved rules. Defaults to your system user name")
    window.add_argument("--no-browser",action="store_true",help="Print the address without opening a browser")
    window.add_argument("--port",type=int,default=0)
    screen=commands.add_parser("review",help="Open a local screen to approve or dismiss proposed rules")
    screen.add_argument("--name",help="Reviewer to record. Defaults to your system user name")
    screen.add_argument("--port",type=int,default=0)
    screen.add_argument("--no-browser",action="store_true")
    commands.add_parser("sections",help="List the sections of a source that a rule can bind to").add_argument("source")
    dash=commands.add_parser("dashboard",help="Export a private ticket review")
    dash.add_argument("ticket")
    dash.add_argument("output",type=Path)
    dash.add_argument("--scope",type=json.loads,default={})
    dash.add_argument("--base",type=Path)
    dash.add_argument("--candidate",type=Path)
    review=commands.add_parser("approve",help="Accept a reviewed revision in a new manifest")
    review.add_argument("receipt",type=Path)
    review.add_argument("--output",type=Path,required=True)
    graph=commands.add_parser("graph", help="Export a private interactive HTML neighborhood")
    graph.add_argument("--semantic", action="store_true")
    graph.add_argument("key")
    graph.add_argument("output",type=Path)
    cases=commands.add_parser("review-cases",help="Accept an inspected case table in a separate manifest")
    cases.add_argument("draft",type=Path)
    cases.add_argument("--target",help="Review a clean Python, Java or TypeScript module, e.g. returns.py#return_allowed")
    commands.add_parser("mutate-cases",help="Challenge reviewed outcomes with policy variants").add_argument("spec",type=Path)
    grid=commands.add_parser("expand-cases",help="Expand a finite policy grid into a draft")
    grid.add_argument("spec",type=Path)
    grid.add_argument("--output",type=Path,required=True)
    patch=commands.add_parser("preflight",help="Check staged decisions against reviewed policies")
    patch.add_argument("--budget",type=int,default=4000)
    patch.add_argument("--html",type=Path)
    patch.add_argument("--tests",type=Path)
    patch.add_argument("--vectors",type=Path)
    cases.add_argument("--output",type=Path,required=True)
    for action in ("case-plan","compare","serve"):
        sub=commands.add_parser(action)
        if action=="serve":
            sub.add_argument("--reference",type=Path)
            sub.add_argument("--mutants",type=Path,nargs="+")
            sub.add_argument("--here",action="store_true",help="Serve the onboarded project that contains the current folder")
        if action!="serve":
            sub.add_argument("ticket")
            sub.add_argument("--scope",type=json.loads,default={})
        sub.add_argument("--base",type=Path,required=action=="compare")
        if action!="case-plan":
            sub.add_argument("--candidate",type=Path,required=action=="compare")
    for name in ("sync","status"):
        commands.add_parser(name)
    watch=commands.add_parser("watch")
    watch.add_argument("--interval",type=int,default=300)
    watch.add_argument("--events",action="store_true")
    watch.add_argument("--auto",action="store_true",help="Use filesystem events when installed, otherwise poll")
    watch.add_argument("--github-port",type=int)
    save=commands.add_parser("remember")
    save.add_argument("ticket")
    save.add_argument("--kind",choices=["handover","lesson"],default="handover")
    commands.add_parser("forget").add_argument("ticket")
    commands.add_parser("count").add_argument("text")
    for name in ("brief","search","impact","inspect","suggest","discover","map","timeline","extract","explore","recall"):
        sub=commands.add_parser(name)
        sub.add_argument("query")
        sub.add_argument("--budget",type=int,default=3000 if name in ("inspect","timeline","extract","explore","recall") else 1500)
        sub.add_argument("--snapshot",required=name=="inspect")
        sub.add_argument("--metrics",action="store_true")
        if name=="brief":
            sub.add_argument("--scope",type=json.loads,default={})
            sub.add_argument("--as-of")
            sub.add_argument("--examples", action="store_true")
            sub.set_defaults(budget=None)
        if name in ("brief","search"):
            sub.add_argument("--mode",choices=["graph","flat","lexical"],default="graph")
    a=parser.parse_args(argv)
    path=Path(a.config or "agentnet.json")
    try:
        if a.op=="savings":
            from .savings import export
            print(canonical(export(a.studies,a.html)))
            return 0
        if a.op=="replay-session":
            from .session import replay
            try:
                result=replay(a.source,a.client,a.live)
            except (ValueError,KeyError,TypeError,AttributeError,RecursionError,OSError):
                raise ValueError("Check the client, session boundary and complete JSONL usage records.") from None
            print(canonical(result))
            return 0 if result["status"]=="completed" else 3
        if a.op=="check" and a.hook:
            # A hook must never stop the agent because of its own trouble.
            try:
                from .gate import hook
                reply=hook(json.loads(sys.stdin.read(2_000_000)))
                if reply:
                    print(json.dumps(reply))
            except Exception:
                pass
            return 0
        if a.op=="check" and a.base:
            from .gate import change
            from .note import annotations,markdown,words
            found=change(a.project or ".",a.base,a.head)
            if a.markdown:
                with a.markdown.open("a",encoding="utf8") as f:
                    f.write(markdown(found))
            if a.receipt:
                a.receipt.write_text(json.dumps(found,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
            if a.github:
                print("\n".join([*annotations(found),*words(found)]))
            elif sys.stdout.isatty():
                print("\n".join(words(found)))
            else:
                print(json.dumps(found,indent=2,ensure_ascii=False))
            return 1 if a.block and found["counts"].get("breaks") else 0
        if a.op=="start":
            from .onboard import start
            show("start",start(a.project or ".",a.files),2)
            return 0
        if a.op=="agents":
            from .agents import manage
            result=manage(a.action,a.clients,a.project or ".",a.preview)
            if not a.preview and (a.check_edits and a.action=="add" or a.action=="remove" and (not a.clients or "claude" in a.clients)):
                from .gate import install
                file=Path(result["project"])/".claude"/"settings.local.json"
                if a.action=="add" or file.exists():
                    result["edit_check"]=dict(file=install(result["project"],a.action=="remove"),status="removed" if a.action=="remove" else "on")
            show("agents",result,2)
            return 3 if result["failed"] else 0
        if a.op=="serve" and a.here:
            from .server import serve_here
            serve_here()
            return 0
        if a.project:
            from .onboard import workspace
            root,path=workspace(a.project)
            if not path.is_file() or Path(config(path)["_root"])!=root:
                raise ValueError("Run onboard for this project first")
        elif a.config is None and not path.is_file() and a.op not in ("init","onboard"):
            # Without -c or -p, use the onboarded project that contains this folder.
            from .live import locate
            found=locate(".")
            path=found[1] if found else path
        if a.op=="assist":
            from .adaptive import assist,prompt
            result=assist(path,a.task,a.scope,a.window,a.reserve,a.budget,a.since)
            if a.prompt:
                sys.stdout.write(prompt(result))
            else:
                show("assist",result)
            return 3 if result["status"] in ("clarify","incomplete") else 0
        if a.op in ("blueprint","plan","resume-plan"):
            from .planning import request
            if a.op=="plan":
                result=request(path,a.query,a.scope,a.window,a.reserve,a.budget,a.share)
            elif a.op=="resume-plan":
                result=request(path,handle=a.handle)
            else:
                result=request(path)
            print(canonical(result))
            return 3 if result["status"] in ("incomplete","clarify") else 0
        if a.op=="add":
            from .intake import add
            show("add",add(path,a.file,a.id,a.kind,a.preview))
            return 0
        if a.op=="connect":
            from .intake import collect_only,connect_collection
            keys=("tenant","cloud_id","space","project","jql","owner","repo","host","collection","auth_env","kind","limit")
            spec=dict(id=a.name or a.provider.upper(),provider=a.provider,**{k:v for k in keys if (v:=getattr(a,"at_"+k,getattr(a,k,None))) is not None})
            if spec.get("tenant"):
                # People paste the whole address.
                spec["tenant"]=spec["tenant"].split("://")[-1].split(".atlassian.net")[0]
            if a.list:
                from .discover import choices
                rows,complete=choices(spec)
                show("choices",dict(choices=rows,complete=complete),2)
                return 0
            if a.check:
                from .doctor import examine
                collect_only(path,spec)
                result=examine(spec)
                show("doctor",[result],2)
                return 0 if result["ok"] else 3
            if not a.name:
                raise ValueError("Add a short name after the service, such as DOCS")
            show("connect",connect_collection(path,spec,a.preview))
            return 0
        if a.op=="check":
            from .gate import check
            result=check(path)
            show("check",result,2)
            return 1 if result["differs"] else 0
        if a.op=="whatif":
            from .live import ensure
            from .rulebook import whatif
            ensure(path)
            show("whatif",whatif(path,a.name,int(a.value) if a.value==int(a.value) else a.value),2)
            return 0
        if a.op=="rulebook":
            from .rulebook import page
            a.file.write_text(page(path),encoding="utf8")
            print("Wrote",a.file)
            return 0
        if a.op=="share":
            from .app import person
            from .rulebook import share,unshare
            person()
            show("share",unshare(path,a.name) if a.stop else share(path,a.name,a.only_number))
            return 0
        if a.op=="withdraw":
            from .app import person
            from .review import withdraw
            person()
            show("withdraw",withdraw(Path(path),None,None,a.name))
            sync(path)
            return 0
        if a.op=="link":
            from .linking import sentences,suggest
            from .live import ensure
            # Local edits since the last sync are read first.
            ensure(path)
            if a.file:
                text=sys.stdin.read(200_000) if a.file=="-" else Path(a.file).read_text(encoding="utf8")
                show("link",dict(links=suggest(path,json.loads(text))),2)
            else:
                show("link",sentences(path),2)
            return 0
        if a.op=="disconnect":
            from .intake import disconnect
            show("disconnect",disconnect(path,a.name))
            return 0
        if a.op=="doctor":
            from .doctor import examine
            found=[s for s in config(path).get("collections",[]) if not a.names or s["id"] in a.names]
            if not found or set(a.names)-{s["id"] for s in found}:
                raise ValueError("No connection with that name" if a.names else "Nothing is connected yet")
            result=[dict(connection=n,**examine(s)) for n,s in enumerate(found,1)]
            show("doctor",result,2)
            return 0 if all(r["ok"] for r in result) else 3
        if a.op=="connections":
            from .collect import status
            show("connections",status(path))
            return 0
        if a.op=="notes":
            from . import notes as people
            if a.action=="list":
                result=people.listing(path)
            else:
                people.person()
                from getpass import getuser
                who,text=a.name or getuser(),a.text or input("Note: " if a.action=="add" else "ID: ")
                result=(people.add(path,text,who,a.rule,a.code,a.ticket,a.share) if a.action=="add" else
                        people.change(path,text,a.action=="keep",who))
            show("notes" if a.action=="list" else "note",result,2)
            return 0
        if a.op=="rules":
            from .proposals import listing
            if not 1<=a.limit<=200:
                raise ValueError("limit must be 1..200")
            show("rules",listing(path,a.limit,a.source))
            return 0
        if a.op=="app":
            from .app import run
            print(canonical(run(path,a.name,not a.no_browser,a.port)))
            return 0
        if a.op=="review":
            from .review import run
            print(canonical(run(path,a.name,not a.no_browser,a.port)))
            return 0
        if a.op=="sections":
            from .intake import listing
            print(canonical(listing(path,a.source)))
            return 0
        if a.op=="onboard":
            from .onboard import onboard
            show("onboard",onboard(a.root))
            return 0
        if a.op=="access":
            from .access import manage
            print(canonical(manage(path,a.suspend,a.resume,a.lease_minutes,a.html)))
            return 0
        if a.op=="integrate":
            from .onboard import integrate
            print(canonical(integrate(path,a.output,a.scope,a.focus,a.adaptive)))
            return 0
        if a.op=="hook":
            from .onboard import hook
            raw=sys.stdin.read(131073)
            if len(raw)>131072:
                raise ValueError("Hook input too large")
            print(canonical(hook(path,json.loads(raw),a.scope,a.focus,a.adaptive)))
            return 0
        if a.op=="brief":
            if a.examples:
                a.op="examples"
            if a.budget is None:
                a.budget=4000 if a.examples else 1500
        if a.op in ("feedback","reset-learning"):
            from .anticipate import feedback
            result=feedback(path) if a.op=="reset-learning" else feedback(path,a.receipt,a.session,a.key,a.outcome)
            print(canonical(result))
        elif a.op=="record-decision":
            from .governance import record
            print(canonical(record(path,a.query,a.scope,a.field,a.until,sys.stdin.read(601),a.output)))
        elif a.op=="ledger":
            from .ledger import report
            print(json.dumps(report(a.input),indent=2))
        elif a.op=="select-tests":
            from .regression import select
            data=select(path,a.ticket,a.scope,a.base,a.reference,a.mutants,a.always)
            print(canonical(data))
            return 0 if data["status"]=="covered" else 3
        elif a.op=="pr-report":
            from .pr import render
            from .dashboard import private_write
            status,markdown=render(path,a.ticket,a.scope,a.base,a.candidate,a.ledger,a.pair,a.private_case_ids)
            if a.output:
                if a.output.suffix.lower()!=".md":
                    raise ValueError("Choose a new Markdown file")
                private_write(a.output,markdown)
            else:
                print(markdown,end="")
            return {"pass":0,"fail":1,"unknown":3}[status]
        elif a.op=="setup":
            from .setup_client import setup
            result=setup(path,a.client,a.check,a.scope,a.examples,a.base,a.candidate,a.reference,a.mutants)
            print(json.dumps(result,indent=2))
            if result["status"]=="review_response":
                return 3
        elif a.op=="mutate-cases":
            from .mutation import audit
            report=audit(path,a.spec)
            print(canonical(report))
            return {"covered":0,"gaps":1}.get(report["status"],3)
        elif a.op=="expand-cases":
            from .expressions import expand
            print(canonical(expand(a.spec,a.output)))
        elif a.op=="preflight":
            from .preflight import preflight
            result=preflight(path,a.budget,a.html,a.tests,a.vectors)
            print(canonical(result))
            return {"pass":0,"fail":1}.get(result["status"],3)
        elif a.op=="review-cases":
            from .behavior import review
            print(canonical(review(path,a.draft,a.output,a.target)))
        elif a.op in ("case-plan","compare"):
            from .behavior import evaluate
            data=evaluate(path,a.ticket,a.scope,a.base,getattr(a,"candidate",None))
            print(canonical(data))
            if a.op=="compare":
                return {"pass":0,"fail":1,"unknown":3}[data["status"]]
        elif a.op=="train":
            from .compact import train
            groups=json.loads(a.phrases.read_text(encoding="utf-8"))
            model=train(groups)
            with a.output.open("x", encoding="utf-8", newline="\n") as f:
                f.write(canonical(model)+"\n")
            print(canonical(dict(output=str(a.output),terms=len(model["weights"]),
                                 training_digest=model["training_digest"])))
        elif a.op=="init":
            root=Path(a.root).resolve()
            if path.resolve().is_relative_to(root) or not (root/".git").exists():
                raise ValueError("Use a Git root and a separate private config directory")
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("x",encoding="utf-8") as f:
                json.dump({"root":str(root),"sources":[],"rules":[]},f,indent=2)
            print("Created",path)
        elif a.op in ("remember","forget"):
            from .memory import edit
            if a.op == "remember":
                edit(path,a.ticket,sys.stdin.read(1201),a.kind)
            else:
                edit(path,a.ticket)
            print(canonical(dict(operation=a.op,ticket=a.ticket)))
        elif a.op=="dashboard":
            from .dashboard import export
            print(canonical(export(path,a.ticket,a.output,scope=a.scope,base=a.base,candidate=a.candidate)))
        elif a.op=="approve":
            from .dashboard import approve
            print(canonical(approve(path,a.receipt,a.output)))
        elif a.op=="graph":
            from .graph import export
            print(canonical(export(path,a.key,a.output,semantic=a.semantic)))
        elif a.op=="watch":
            from .background import run
            from importlib.util import find_spec
            run(path,a.interval,a.events or (a.auto and find_spec("watchfiles") is not None),a.github_port)
        elif a.op=="sync":
            show("sync",sync(path))
        elif a.op=="serve":
            from .server import serve
            if bool(a.base)!=bool(a.candidate):
                raise ValueError("Supply both observation files or neither")
            if bool(a.reference)!=bool(a.mutants) or (a.reference and not a.base):
                raise ValueError("Provide both --reference and --mutants alongside the observation pair")
            serve(path,a.base,a.candidate,a.reference,a.mutants)
        elif a.op=="status":
            with closing(connect(path)) as db:
                st=require_fresh(db,config(path))
                result={k:st[k] for k in ("head","snapshot","synced","provider","encoder_digest","access")}
                result.update(nodes=db.execute("SELECT count(*) FROM node").fetchone()[0],
                              edges=db.execute("SELECT count(*) FROM edge").fetchone()[0],
                              vector_bytes=db.execute("SELECT sum(length(vec)) FROM node").fetchone()[0] or 0,
                              cached=db.execute("SELECT count(*) FROM cache WHERE expires>?",(time.time(),)).fetchone()[0])
                print(canonical(result))
        elif a.op=="count":
            print(count(a.text,config(path)))
        else:
            engine=Engine(path)
            start=time.perf_counter()
            if a.op=="prefetch":
                from .anticipate import prefetch
                raw=canonical(prefetch(engine,a.query,a.scope,a.budget))
            elif a.op=="drift":
                from .governance import drift
                raw=drift(path,a.query,a.scope,a.budget,a.base,a.candidate)
            elif a.op=="route":
                from .routing import deliver
                raw=deliver(engine,a.query,a.scope,a.budget,a.since)
            else:
                raw=engine.query(a.op,a.query,**{k:v for k,v in vars(a).items()
                                  if k in ("budget","scope","as_of","snapshot","mode")})
            print(raw)
            if a.metrics:
                ms=round((time.perf_counter()-start)*1000,2)
                print(canonical(dict(cache=engine.last_cache if a.op!="prefetch" else None,elapsed_ms=ms,
                                     tokens=count(raw,config(path)))),file=sys.stderr)
            if a.op=="drift":
                return {"drift":1,"match":0}.get(json.loads(raw)["status"],3)
    except KeyboardInterrupt:
        return 130
    except (ValueError,FileExistsError,ModuleNotFoundError) as e:
        print("AgentNet:",e,file=sys.stderr)
        return 2
    except (ConnectionError,TimeoutError,socket.gaierror):
        print("AgentNet: The service could not be reached. Check your internet connection and the tenant or host name.",file=sys.stderr)
        return 2
    except FileNotFoundError as e:
        if a.config is None and e.filename and Path(e.filename).name==path.name:
            print("AgentNet: No project is set up here. Go to your project folder and run: agentnet onboard .",file=sys.stderr)
        elif e.filename:
            print("AgentNet: File not found:",e.filename,file=sys.stderr)
        else:
            print("AgentNet: FileNotFoundError Check config, source permissions and credentials.",file=sys.stderr)
        return 2
    except Exception as e:
        print("AgentNet:",type(e).__name__,"Check config, source permissions and credentials.",file=sys.stderr)
        return 2
    return 0
