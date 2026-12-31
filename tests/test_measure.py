import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from agentnet.telemetry import project
from tools.measure_trials import prepare,measure
from tools.trials import git,prepare as trial


def attrs(**data):
    return [dict(key=k,value={"intValue" if isinstance(v,int) else "stringValue":str(v)}) for k,v in data.items()]


def sample(client,index):
    if client=="codex":
        rows=[dict(type="thread.started",thread_id="private"+str(index)),dict(type="turn.started"),
              dict(type="turn.completed",usage=dict(input_tokens=200,cached_input_tokens=50,output_tokens=20))]
        return "\n".join(map(json.dumps,rows)).encode()
    if client=="claude-code":
        values={"event.name":"api_request","session.id":"private"+str(index),"model":"example",
                "request_id":"req"+str(index),"input_tokens":320,"output_tokens":60,"cost_usd_micros":12000,
                "prompt":"must not appear"}
        return json.dumps(dict(resourceLogs=[dict(scopeLogs=[dict(logRecords=[
            dict(attributes=attrs(**values)),dict(attributes=attrs(**{"event.name":"user_prompt"}))])])])).encode()
    values={"gen_ai.operation.name":"invoke_agent","gen_ai.request.model":"example",
            "gen_ai.conversation.id":"private"+str(index),"gen_ai.usage.input_tokens":250,
            "github.copilot.nano_aiu":1500000000,"github.copilot.cost":200}
    root=dict(traceId=f"{index:032x}",spanId=f"{index:016x}",attributes=attrs(**values))
    child=dict(root,parentSpanId=root["spanId"],spanId="b"*16)
    return json.dumps(dict(resourceSpans=[dict(scopeSpans=[dict(spans=[root,child])])])).encode()


class Projection(TestCase):
    def test_ndjson(self):
        for client in ("claude-code","copilot"):
            raw=b"\n".join(sample(client,i) for i in (1,2))
            rows,ids=project(raw,client,"example")
            self.assertEqual(len(rows),2)
            self.assertEqual(len(ids),2)
            self.assertNotIn("private",str(rows))
            self.assertNotIn("prompt",str(rows))
            self.assertNotIn("github.copilot.cost",str(rows))
            with self.assertRaises(ValueError):
                project(raw+b"\n"+raw,client,"example")
            with self.assertRaises(ValueError):
                project(raw,client,"wrong-model")

    def study(self,client):
        t=TemporaryDirectory()
        self.addCleanup(t.cleanup)
        repo=Path(t.name)/"repo"
        repo.mkdir()
        git(repo,"init","-q")
        (repo/"limit").write_text("60")
        git(repo,"add",".")
        git(repo,"-c","user.name=Test","-c","user.email=t@example.org","commit","-qm","start")
        root=repo.parent/"trial"
        runs=trial(repo,root,"change limit",client,"example",2)["runs"]
        (root/"telemetry").mkdir()
        for i,r in enumerate(runs):
            (root/r["checkout"]/"limit").write_text("45")
            (root/"telemetry"/(r["checkout"]+".jsonl")).write_bytes(sample(client,i+1))
        review=prepare(root)
        grades=json.loads((review/"grades.json").read_text())
        grades["reviewer"]="reviewer"
        assignment=json.loads((review.parent/"assignment.json").read_text())
        rejected=assignment["runs"][2]["label"]
        for row in grades["grades"]:
            row["accepted"]=row["label"]!=rejected
        (review/"grades.json").write_text(json.dumps(grades))
        path=review.parent/"charges.json"
        data=json.loads(path.read_text())
        data["operator"]="billing"
        for r in data["entries"]:
            r["charges"]=None if client=="copilot" else [dict(receipt=r["checkout"],usd="0.6")]
        path.write_text(json.dumps(data))
        ledger=json.loads((root/"ledger.json").read_text())
        ledger.update(synthetic=True,setup_usd=dict(native="0",agentnet="0.1"))
        for r in ledger["runs"]:
            r.update(used=r["arm"]=="agentnet",retries=0,tool_calls=3,review_seconds=60)
        (root/"ledger.json").write_text(json.dumps(ledger))
        return root

    def test_claude(self):
        root=self.study("claude-code")
        result=measure(root)
        self.assertTrue(result["synthetic"])
        self.assertEqual(result["agentnet"]["accepted"],1)
        self.assertEqual(result["agentnet"]["total_usd"],"1.3")
        self.assertEqual(result["agentnet"]["usage"]["estimated_api_usd"],"0.024")
        self.assertEqual(result["savings_percent"],-116.67)
        self.assertNotIn("must not appear",(root/"audit/usage.json").read_text())
        (root/"01-native/limit").write_text("changed")
        with self.assertRaises(ValueError):
            measure(root)

    def test_codex(self):
        root=self.study("codex")
        result=measure(root)
        self.assertEqual(result["native"]["usage"]["input_tokens"],400)
        self.assertEqual(result["agentnet"]["usage"]["cached_input_tokens"],100)
        self.assertEqual(result["agentnet"]["accepted"],1)
        self.assertEqual(result["savings_percent"],-116.67)
        self.assertNotIn("private",(root/"audit/usage.json").read_text())
        (root/"telemetry/01-native.jsonl").write_bytes(sample("codex",2))
        with self.assertRaises(ValueError):
            measure(root)

    def test_copilot(self):
        root=self.study("copilot")
        result=measure(root)
        self.assertEqual(result["native"]["usage"]["ai_units"],"3")
        self.assertEqual(result["agentnet"]["usage_per_accepted"]["ai_units"],"3.0000000000")
        self.assertIsNone(result["savings_percent"])
        p=root/"telemetry/01-native.jsonl"
        p.write_bytes(sample("copilot",6))
        with self.assertRaises(ValueError):
            measure(root)
        p.write_bytes(sample("copilot",2))
        with self.assertRaises(ValueError):
            measure(root)
