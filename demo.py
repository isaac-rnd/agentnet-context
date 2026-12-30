"""Try a policy change and a conflicting suggestion without editing the original data."""
import json
from pathlib import Path
from shutil import copytree, ignore_patterns
from tempfile import TemporaryDirectory

from agentnet.engine import Engine
from agentnet.features import digest
from agentnet.store import sync


def main():
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        copytree(Path(__file__).resolve().parent/"examples",root,dirs_exist_ok=True,
                 ignore=ignore_patterns(".agentnet","__pycache__"))
        path=root/"agentnet.json"
        eng=Engine(path)
        summary=sync(path)
        print("AgentNet  /  returns pilot")
        print(f"Indexed {summary['nodes']} records and chunks with {summary['edges']} links.")
        def ask(scope):
            raw=eng.query("brief","RET-42",scope=scope,as_of="2026-12-30")
            return json.loads(raw)
        scope={"product":"shop"}
        print("1. Missing scope  |",ask({})["questions"][0])
        a=ask(scope)
        print("2. Approved rule  |",a["rules"]["return_window"]["rule"].strip())
        symbol,test=a["evidence"][:2]
        print("   Candidate      |",symbol["id"])
        print("   Possible test  |",test["id"])
        assert "90 days" not in str(a)
        ask(scope)
        print("3. Repeated query |",eng.last_cache,"cache hit")
        file=root/"records/policy.md"
        file.write_bytes(file.read_bytes().replace(b"North",b"South"))
        sync(path)
        print("4. Edited policy  |",ask(scope)["questions"][0])
        cfg=json.loads(path.read_text())
        # Only this fictional demonstration auto-approves its own known fixture.
        cfg["rules"][0]["sha256"]=digest(file.read_bytes())
        path.write_text(json.dumps(cfg))
        sync(path)
        b=ask(scope)
        assert a["snapshot"]!=b["snapshot"] and a["task"]==b["task"]
        print("5. Reviewed rule  |",b["rules"]["return_window"]["rule"].strip())
        print("The ticket and code stayed fixed. Only the approved region changed.")
        path = root / "semantic.json"
        sync(path)
        finder = Engine(path)
        brief = json.loads(finder.query("brief", "SHP-8", as_of="2026-12-30"))
        print("\nAgentNet Context  /  semantic discovery")
        print("Request           |", brief["task"].strip())
        for item in brief["evidence"]:
            if "basis" in item:
                print(f"{item['basis']:17s} | {item['id']}")
        assert brief["status"] == "unmapped"
        assert [item.get("basis") for item in brief["evidence"][:3]] == [
            "similarity", "candidate caller", "candidate setting"]
        print("Review required. No explicit ticket-to-symbol link was found.")


if __name__=="__main__":
    main()
