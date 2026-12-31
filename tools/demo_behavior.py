"""Execute only the bundled synthetic shop and notification fixtures in fresh directories."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from agentnet.behavior import evaluate
from agentnet.store import sync

SHOP = """def return_allowed(days, region, member, final_sale, pilot):
    eligible = region == 'north' and member and pilot
    return not final_sale and 0 <= days <= (30 if eligible else 14)
"""
WORKER = """def register_alerts(bus, notify):
    seen = set()
    def once(key):
        if key not in seen:
            notify(key)
            seen.add(key)
    bus.subscribe("orders.delay.v1", once)
"""
RETURNS = """
from returns import return_allowed
from test_returns import test_standard
test_standard()
run = return_allowed
"""
ALERTS = """
from types import SimpleNamespace
from orders.dispatch import signal_delay
from alerts.worker import register_alerts
def run(minutes, express, deliveries):
    callbacks, received = {}, []
    bus = SimpleNamespace(subscribe=callbacks.__setitem__,publish=lambda k,v:callbacks[k](v))
    register_alerts(bus, received.append)
    for i in range(deliveries):
        signal_delay(bus, SimpleNamespace(id=1,express=express), minutes)
    return len(received)
"""
COLLECT = """
import json, sys
inputs = json.load(sys.stdin)
print(json.dumps({key:dict(status="ok",value=run(**args)) for key,args in inputs.items()}))
"""


def example(folder, shipping=False):
    name, ticket, scope = ("delivery.json","OPS-12",{}) if shipping else ("business.json","RET-42",{"product":"shop"})
    folder.mkdir(mode=0o700)
    manifest = folder/name
    paths = (["orders/dispatch.py","alerts/worker.py","records/event.md",
              "records/event-rule.md","records/event-legacy.md"] if shipping else
             ["shop/returns.py","shop/test_returns.py","shop/README.md","records/request.md",
              "records/policy.md","records/thread.md","records/change.md"])
    for rel in paths+[name]:
        target = folder/rel
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(ROOT/"examples"/rel,target)
    base = folder/"base.json"

    def observe(filename, parent=None):
        sync(manifest)
        plan = evaluate(manifest,ticket,scope,parent)
        values = subprocess.check_output([sys.executable,"-B","-c",(ALERTS if shipping else RETURNS)+COLLECT],
                     input=json.dumps(plan["inputs"]),text=True,timeout=10,
                     cwd=folder if shipping else folder/"shop")
        plan["results"] = json.loads(values)
        filename.write_text(json.dumps(plan,indent=2))

    observe(base)
    if shipping:
        dispatch = folder/"orders/dispatch.py"
        dispatch.write_text(dispatch.read_text().replace(">= 60",">= 45"))
    else:
        (folder/"shop/returns.py").write_text(SHOP.replace("region == 'north' and ",""))
    candidate = folder/"candidate.json"
    observe(candidate,base)
    failed = evaluate(manifest,ticket,scope,base,candidate)
    assert failed["status"]=="fail" and failed["cases"][0]["id"]==("duplicate" if shipping else "south")
    if shipping:
        (folder/"alerts/worker.py").write_text(WORKER)
    else:
        (folder/"shop/returns.py").write_text(SHOP)
    observe(folder/"fixed.json",base)
    fixed = evaluate(manifest,ticket,scope,base,folder/"fixed.json")
    assert fixed["status"]=="pass"
    assert evaluate(manifest,ticket,scope,base,candidate)["status"]=="unknown"
    # Leave the deliberately faulty version active so users can inspect its report.
    if shipping:
        shutil.copyfile(ROOT/"examples/alerts/worker.py",folder/"alerts/worker.py")
    else:
        (folder/"shop/returns.py").write_text(SHOP.replace("region == 'north' and ",""))
    sync(manifest)
    assert evaluate(manifest,ticket,scope,base,candidate)==failed
    return dict(ticket=ticket,first_failure=failed["cases"][0],faulty=failed["counts"],fixed=fixed["counts"])


def demo(root):
    for name in ("returns","shipping"):
        print(json.dumps(example(root/name,name=="shipping"),indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--keep",type=Path,help="Create a new private directory for the two examples")
    args=parser.parse_args()
    if args.keep:
        args.keep.mkdir(mode=0o700)
        demo(args.keep.resolve())
    else:
        with TemporaryDirectory() as tmp:
            demo(Path(tmp))
