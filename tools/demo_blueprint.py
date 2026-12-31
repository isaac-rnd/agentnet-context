"""Disposable zero-configuration shop graph. Run from the source archive."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentnet.planning import request
from agentnet.scan import git
from agentnet.store import sync

FILES={
 "README.md":"Express returns must trigger a refund within 30 days.\n",
 "store/order.py":'def refund_order(order):\n    return client.post("/refunds",order)\n',
 "billing/endpoint.py":'@app.post("/refunds")\ndef pay(order):\n    db.execute("INSERT INTO refunds VALUES (?)",order)\n    bus.publish("refund.issued",order)\n',
 "mail/worker.py":'def register():\n    bus.subscribe("refund.issued",send)\n',
 "reports/summary.sql":"SELECT amount FROM refunds;\n",
 "store/test_order.py":"from order import refund_order\ndef test_refund():\n    assert refund_order(123)\n"
}


def build(folder):
    root=folder/"shop"
    root.mkdir()
    for name,body in FILES.items():
        p=root/name
        p.parent.mkdir(exist_ok=True)
        p.write_text(body,encoding="utf8")
    git(root,"init","-q")
    git(root,"add",".")
    git(root,"-c","user.name=Demo","-c","user.email=demo@example.org","-c","commit.gpgSign=false",
        "-c","core.hooksPath=/dev/null","commit","-qm","Refunds must always emit a notification")
    path=folder/"agentnet.json"
    path.write_text(json.dumps(dict(root="shop",sources=[],rules=[],discover_history=True)))
    sync(path)
    return path


def demo(folder):
    path=build(folder)
    start=request(path)
    plan=request(path,"refund_order",share=True)
    assert request(path,handle=plan["handoff"])["snapshot"]==plan["snapshot"]
    assert len(plan["affected_files"])==3
    p=folder/"shop/mail/worker.py"
    p.write_text("\n"+p.read_text())
    change=sync(path)["reconciliation"]
    assert change["relocated"]==1
    try:
        request(path,handle=plan["handoff"])
    except ValueError:
        pass
    else:
        raise AssertionError("Stale plan remained readable")
    return dict(rules=start["candidate_rules"],contracts=start["contracts"],affected=plan["affected_files"],
                tests=plan["tests"],refresh=change,stale_handoff="blocked")


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(demo(Path(tmp)),indent=2))
