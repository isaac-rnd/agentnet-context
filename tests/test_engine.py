import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from contextlib import closing

from agentnet.engine import Engine
from agentnet.features import digest, count, quantize, tokenize, vector
from agentnet.store import connect, sync

EXAMPLE = Path(__file__).resolve().parents[1]/"examples"


class Fixture(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        shutil.copytree(EXAMPLE,self.root,dirs_exist_ok=True,ignore=shutil.ignore_patterns(".agentnet","__pycache__"))
        self.path=self.root/"agentnet.json"
        self.cfg=json.loads(self.path.read_text())
        self.engine=Engine(self.path)
        self.meta=sync(self.path)

    def refresh(self):
        self.path.write_text(json.dumps(self.cfg))
        return sync(self.path)

    def brief(self, **opts):
        opts.setdefault("scope",{"product":"shop"})
        opts.setdefault("as_of","2026-12-30")
        return json.loads(self.engine.query("brief","RET-42",**opts))


class TestBrief(Fixture):
    def test_three_hop_path(self):
        a=self.brief()
        self.assertEqual(a["status"],"inspect")
        self.assertNotIn("90 days",str(a))
        self.assertEqual([x[1] for x in a["evidence"][1]["via"]],["mentions","names","possible_call"])
        self.assertEqual(a["evidence"][1]["kind"],"test")

    def test_scope(self):
        for scope in ({},{"product":"other"}):
            self.assertEqual(self.brief(scope=scope)["status"],"clarify")

    def test_time(self):
        self.assertEqual(self.brief(as_of="2035-01-01")["status"],"clarify")
        self.assertEqual(self.brief(as_of="2026-01-01")["status"],"inspect")

    def test_conflict(self):
        self.cfg["rules"] *= 2
        self.refresh()
        self.assertIn("Multiple",self.brief()["questions"][0])

    def test_approval_required(self):
        self.cfg["rules"]=[]
        self.refresh()
        self.assertEqual(self.brief()["status"],"clarify")
        res=json.loads(self.engine.query("suggest","RET-42"))
        self.assertEqual(res["status"],"provisional")
        self.assertEqual(res["evidence"][0]["id"],"src/POL-9")

    def test_twins(self):
        a=self.brief()
        file=self.root/"records/policy.md"
        file.write_text(file.read_text().replace("North","South"))
        with self.assertRaises(ValueError):
            self.brief()
        self.assertEqual(sync(self.path)["changed"],1)
        self.assertEqual(self.brief()["status"],"clarify")
        self.cfg["rules"][0]["sha256"]=digest(file.read_bytes())
        self.refresh()
        b=self.brief()
        self.assertEqual(a["task"],b["task"])
        self.assertIn("South",b["rules"]["return_window"]["rule"])
        self.assertNotEqual(a["snapshot"],b["snapshot"])

    def test_budget(self):
        for size in (128,150,256,600,900,1500):
            raw=self.engine.query("brief","RET-42",budget=size,scope={"product":"shop"},as_of="2026-12-30")
            self.assertLessEqual(count(raw,{}),size)
            self.assertTrue("Always reject" in raw or "incomplete" in raw)

    def test_modes(self):
        for mode in ("lexical","flat","graph"):
            self.assertIn("North",self.brief(mode=mode)["rules"]["return_window"]["rule"])
            self.assertIn("return_allowed",self.engine.query("search","return_allowed",mode=mode))

    def test_inspect_and_impact(self):
        r=self.brief()
        symbol=r["evidence"][0]["id"]
        self.assertIn("days <= 14",self.engine.query("inspect",symbol,snapshot=r["snapshot"]))
        self.assertIn("src/RET-42",self.engine.query("impact",symbol,snapshot=r["snapshot"]))
        with self.assertRaises(ValueError):
            self.engine.query("inspect","../../etc/passwd",snapshot=r["snapshot"])
        with self.assertRaises(ValueError):
            self.engine.query("inspect",symbol,snapshot="wrong")

    def test_cross_scope_cache(self):
        a=self.brief()
        self.assertEqual(self.engine.last_cache,"miss")
        self.assertEqual(self.brief(),a)
        self.assertEqual(self.engine.last_cache,"memory")
        self.engine=Engine(self.path)
        self.assertEqual(self.brief(),a)
        self.assertEqual(self.engine.last_cache,"disk")
        self.assertEqual(self.brief(scope={})["status"],"clarify")
        self.assertEqual(self.engine.last_cache,"miss")

    def test_changed_files(self):
        self.assertEqual(sync(self.path)["changed"],0)
        test=self.root/"shop/test_returns.py"
        test.unlink()
        with self.assertRaises(ValueError):
            self.brief()
        self.assertEqual(sync(self.path)["removed"],1)
        self.assertNotIn("test_standard",str(self.brief()))

    def test_duplicate_name(self):
        shutil.copy(self.root/"shop/returns.py",self.root/"shop/other.py")
        sync(self.path)
        self.assertEqual(self.brief()["status"],"unmapped")

    def test_failed_refresh(self):
        self.brief()
        p=self.root/"records/thread.md"
        p.unlink()
        with self.assertRaises(ValueError):
            sync(self.path)
        with self.assertRaises(ValueError):
            self.brief()

    def test_rebuild(self):
        a=self.brief()
        shutil.rmtree(self.root/".agentnet")
        self.refresh()
        self.assertEqual(self.brief(),a)

    def test_java(self):
        (self.root/"shop/Price.java").write_text("class Price {\n public static int daysLimit() {return 14;}\n}")
        sync(self.path)
        r=json.loads(self.engine.query("search","daysLimit"))
        self.assertTrue(any(x["kind"]=="symbol" and x["id"].endswith("#daysLimit") for x in r["evidence"]))

    def test_git_record(self):
        repo=self.root/"shop"
        def git(*cmd):
            return subprocess.check_output(["git","-C",str(repo),"-c","user.name=Test","-c","user.email=test@example.org",*cmd])
        git("init","-q")
        git("add","-A")
        git("commit","-qm","RET-42 initial implementation")
        (repo/"untracked.py").write_text("def private(): pass")
        st=sync(self.path)
        self.assertEqual(st["head"],git("rev-parse","HEAD").decode().strip())
        with closing(connect(self.path)) as db:
            self.assertTrue(db.execute("SELECT 1 FROM edge WHERE rel='changed_file_containing'").fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM node WHERE name='private'").fetchone())
        (repo/"returns.py").write_text("def edited(): pass")
        with self.assertRaises(ValueError):
            self.brief()

    def test_local_inference_contract(self):
        self.cfg.update(model="fixture-v1",embedding_port=8081,tokenizer_port=8082)
        def reply(port,endpoint,data):
            if endpoint=="/tokenize":
                return {"tokens":[1]*len(data["content"])}
            return {"data":[{"index":i,"embedding":[0.1,0.2,0.4]} for i in range(len(data["input"]))]}
        with patch("agentnet.features.local_post",side_effect=reply):
            self.refresh()
            self.assertEqual(self.brief()["status"],"inspect")
            with closing(connect(self.path)) as db:
                self.assertEqual(db.execute("SELECT max(length(vec)) FROM node").fetchone()[0],3)

    def test_removed_remote_fails_closed(self):
        self.cfg["sources"].append(dict(provider="github",owner="org",repo="shop",number=3,id="GH-3",kind="ticket"))
        self.path.write_text(json.dumps(self.cfg))
        sync(self.path,lambda *_:{"title":"Example","body":"Will disappear"})
        self.assertIn("disappear",self.engine.query("search","disappear"))
        with self.assertRaises(PermissionError):
            sync(self.path,unavailable)
        with self.assertRaises(ValueError):
            self.engine.query("search","disappear")
        self.cfg["sources"].pop()
        self.assertEqual(self.refresh()["removed"],1)
        self.assertNotIn("Will disappear",self.engine.query("search","disappear"))

    def test_ttl(self):
        self.cfg["sources"].append(dict(provider="github",owner="a",repo="b",number=2,id="GH-2",kind="ticket"))
        self.path.write_text(json.dumps(self.cfg))
        sync(self.path,lambda *_:{"title":"Example","body":"Will disappear"})
        self.brief()
        with patch("time.time",return_value=9e11),self.assertRaises(ValueError):
            self.brief()


def unavailable(*args):
    raise PermissionError()


class TestFeatures(unittest.TestCase):
    def test_tokenizer(self):
        value="Return policy ಏಜೆಂಟ್\n你好"
        self.assertEqual(b"".join(tokenize(value)),value.encode())
        self.assertLess(count(value,{}),len(value.encode()))

    def test_quantization(self):
        v=vector("MaxReturnWindow policy",{})
        data,scale,norm=quantize(v)
        self.assertEqual(len(data),768)
        self.assertGreater(norm,0)
        self.assertLessEqual(max(abs(i-j*scale) for i,j in zip(v,memoryview(data).cast("b"))),scale/2+1e-9)
