"""Reproducible local retrieval exercise. No model calls, no third-party source data."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentnet.engine import Engine
from agentnet.features import count
from agentnet.store import sync, connect


def run(files=250, repeats=7):
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp)
        shutil.copytree(ROOT/"examples",base,dirs_exist_ok=True,ignore=shutil.ignore_patterns(".agentnet"))
        shop=base/"shop"
        cfg=base/"agentnet.json"
        for i in range(files):
            (shop/f"billing_{i}.py").write_text(
                f"def billing_{i}(amount,delay):\n    return amount if delay <= {i%30+1} else 0\n"
                f"def test_billing_{i}():\n    assert billing_{i}(10,0) == 10\n")
        def git(*args):
            subprocess.run(["git","-C",str(shop),"-c","user.name=Fixture",
                            "-c","user.email=fixture@example.org",*args],check=True)
        git("init","-q")
        git("add",".")
        git("commit","-qm","Initialize shop")
        t=time.perf_counter()
        meta=sync(cfg)
        report={"synthetic":True, "git_files":files+3,"nodes":meta["nodes"],"edges":meta["edges"],
                "initial_sync_ms":round((time.perf_counter()-t)*1000,1)}
        one=shop/"billing_0.py"
        one.write_text(one.read_text().replace("<= 1 ","<= 2 "))
        t=time.perf_counter()
        assert sync(cfg)["changed"]==1
        report["one_file_sync_ms"]=round((time.perf_counter()-t)*1000,1)
        with closing(connect(cfg)) as db:
            report["int8_payload_bytes"]=db.execute("SELECT sum(length(vec)) FROM node").fetchone()[0]
            for mode in ("lexical","flat","graph"):
                elapsed={"miss":[],"memory":[],"disk":[]}
                for _ in range(repeats):
                    db.execute("DELETE FROM cache")
                    e=Engine(cfg)
                    for reader in (e,e,Engine(cfg)):
                        start=time.perf_counter()
                        raw=reader.query("brief","RET-42",scope={"product":"shop"},
                                         mode=mode,as_of="2026-12-30",budget=1200)
                        elapsed[reader.last_cache].append((time.perf_counter()-start)*1000)
                r=json.loads(raw)
                report[mode]={
                    "median_ms":{k:round(statistics.median(v),2) for k,v in elapsed.items()},
                    "tokens_agentnet":count(raw,{}),
                    "top_two":[x["id"] for x in r["evidence"][:2]],
                    "has_path_to_test":any(x["kind"]=="test" and "via" in x for x in r["evidence"])}
        return report


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--files",type=int,default=250)
    ap.add_argument("--repeats",type=int,default=7)
    a=ap.parse_args()
    if a.files<1 or a.repeats<1:
        ap.error("Use positive values")
    print(json.dumps(run(a.files,a.repeats),indent=2))
