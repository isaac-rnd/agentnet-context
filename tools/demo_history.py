"""Run a synthetic policy review without modifying a user's workspace."""
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentnet.engine import Engine
from agentnet.store import sync


def demo():
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        shutil.copytree(ROOT / "examples", base, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".agentnet", "__pycache__"))
        path = base / "agentnet.json"
        cfg = json.loads(path.read_text())
        cfg["decision_history"] = 5
        path.write_text(json.dumps(cfg))
        sync(path)
        rule = base / "records/policy.md"
        rule.write_text(rule.read_text().replace("North", "South"))
        updated = sync(path)
        # Simulate an owner approving this synthetic document only.
        cfg["rules"][0]["sha256"] = updated["records"]["src/POL-9"]
        path.write_text(json.dumps(cfg))
        sync(path)
        return json.loads(Engine(path).query("timeline", "RET-42", budget=10000))


if __name__ == "__main__":
    data = demo()
    assert [e["rules"][0]["digest_matches"] for e in data["evidence"]] == [True, False, True]
    print(json.dumps(data, indent=2))
