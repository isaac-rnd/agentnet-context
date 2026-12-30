"""Measure returned payloads on one public fixture. No client usage or billing estimates."""
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentnet.engine import Engine
from agentnet.features import count
from agentnet.store import sync

# Independent answer key. A source file hit does not count as locating a symbol.
EXPECTED = {
    "repo/java/Dispatch.java:3#deliveryOverdue": "minutes >= 60",
    "repo/java/DispatchTest.java:4#testBoundary": "Dispatch.deliveryOverdue(61)",
    "repo/web/retry.ts:1#exponentialBackoff": "2 ** attempt",
    "repo/web/retry.test.ts:2#testDelay": "delay(2)",
}


def measure(engine, prompts, method, budget):
    if method == "map":
        payloads = [engine.query("map", "OPS-24", budget=budget)]
    else:
        queries = ["\n".join(prompts)] if method == "one_search" else prompts
        payloads = [engine.query("search", text, budget=budget // len(queries)) for text in queries]
    found = set()
    for raw in payloads:
        for result in json.loads(raw).get("evidence", []):
            found.add(result.get("id"))
            found.update(result.get("possible_test_callers", []))
    complete = EXPECTED.keys() <= found
    discovery_units = sum(count(raw, {}) for raw in payloads)
    if complete:
        snapshot = json.loads(payloads[0])["snapshot"]
        for key, fragment in EXPECTED.items():
            raw = engine.query("inspect", key, snapshot=snapshot, budget=1000)
            if fragment not in json.loads(raw)["record"]["body"]:
                raise ValueError("Unexpected source in inspection")
            payloads.append(raw)
    return dict(method=method, discovery_budget=budget, symbols_found=len(EXPECTED.keys() & found),
                discovery_units=discovery_units, complete=complete,
                total_calls=len(payloads) if complete else None,
                total_units=sum(count(raw, {}) for raw in payloads) if complete else None,
                total_bytes=sum(len(raw.encode()) for raw in payloads) if complete else None)


def run():
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for rel in ("fulfillment.json", "records/fulfillment.md", "fulfillment/java/Dispatch.java",
                    "fulfillment/java/DispatchTest.java", "fulfillment/web/retry.ts",
                    "fulfillment/web/retry.test.ts"):
            dest = directory / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / "examples" / rel, dest)
        path = directory / "fulfillment.json"
        sync(path)
        prompts = (directory / "records/fulfillment.md").read_text().splitlines()
        return {"synthetic": True, "client_runs": 0, "billed_cost": None,
                "results": [measure(Engine(path), prompts, method, budget)
                            for budget in (800, 1500, 3000)
                            for method in ("one_search", "split_search", "map")]}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
