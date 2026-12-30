"""Offline retrieval comparison against pinned upstream Python sources."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentnet.engine import Engine
from agentnet.store import sync, connect

INPUTS = {
    "flask-3.1.1": ("284c7b8f2f58cb737f0cf1c30fd7eaf0ccfcde196099d24ecede3fc2005aa59e", {
        "Route an incoming request to the matching view function": "flask/app.py:879#dispatch_request",
        "Read the signed cookie and restore the session": "flask/sessions.py:337#open_session",
        "Default cache lifetime for serving static files in the application": "flask/app.py:281#get_send_file_max_age",
        "Find a registered handler for an HTTP exception": "flask/app.py:744#handle_http_exception"}),
    "jinja2-3.1.6": ("0137fb05990d35f1275a587e9aee6d56da821fc83491a0fb838183be43f66d6d", {
        "Enable HTML autoescaping based on filename extension": "jinja2/utils.py:581#select_autoescape",
        "Look up a variable in context and return a sentinel when missing": "jinja2/runtime.py:229#resolve_or_missing",
        "Compile a template directly from a source string": "jinja2/environment.py:1092#from_string",
        "How are template paths relative to the parent resolved": "jinja2/environment.py:944#join_path"}),
    "pytest-8.4.2": ("86c0d0b93306b961d58d62a4db4879f27fe25513d4b969df351abdddb3c30e01", {
        "Parse a warning filter into action message category module and line": "_pytest/config/__init__.py:1919#parse_warning_filter",
        "Bind the fixture function to the request instance": "_pytest/fixtures.py:1142#resolve_fixture_function",
        "Import a module from a file using importlib mode": "_pytest/pathlib.py:489#import_path",
        "Hide internal frames in a traceback": "_pytest/_code/code.py:1529#filter_traceback"})
}


def measure(folder, package, checksum, tasks):
    with TemporaryDirectory() as tmp:
        archive = folder / (package+".tar.gz")
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=checksum:
            raise ValueError("Unexpected source archive")
        with tarfile.open(archive) as tar:
            tar.extractall(tmp,filter="data")
        path = Path(tmp)/"agentnet.json"
        path.write_text(json.dumps(dict(root=package+"/src",allow_folder=True,sources=[],rules=[])))
        meta = sync(path)
        engine = Engine(path)
        with closing(connect(path)) as db:
            for target in tasks.values():
                if not db.execute("SELECT 1 FROM node WHERE id=?",("repo/"+target,)).fetchone():
                    raise ValueError("Missing target "+target)
        trials = []
        for query, target in tasks.items():
            result = {}
            for mode in ("lexical","graph","explore"):
                raw = engine.query("explore" if mode=="explore" else "search",query,
                                   mode="lexical" if mode=="lexical" else "graph",budget=6000)
                keys = [hit["id"] for hit in json.loads(raw)["evidence"][:10]]
                result[mode] = next((i for i,k in enumerate(keys,1)
                                     if k.split("#")[0]=="repo/"+target.split("#")[0]
                                     and k.partition("#")[2].split("/")[0]==target.partition("#")[2]),None)
            trials.append(dict(query=query,target=target,rank_at_10=result))
        return dict(sha256=checksum,files=meta["indexed"],nodes=meta["nodes"],edges=meta["edges"],
                    hits={m:sum(t["rank_at_10"][m] is not None for t in trials) for m in result},
                    tasks=trials)


if __name__=="__main__":
    print(json.dumps({p:measure(Path(sys.argv[1]),p,*spec) for p,spec in INPUTS.items()},indent=2))
