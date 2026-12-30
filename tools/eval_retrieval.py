"""Transparent vocabulary probe. Measures training-domain recall, not generalization."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agentnet.engine import Engine
from agentnet.store import sync


def measure():
    groups = json.loads((ROOT/"examples/terminology.json").read_text(encoding="utf-8"))
    # Every label and query is public. These are deliberately the same concept
    # families used in training the tiny encoder, never a held-out evaluation.
    with TemporaryDirectory() as folder:
        root = Path(folder)
        cfg = root/"config.json"
        docs = root/"records"
        docs.mkdir()
        for i, group in enumerate(groups):
            (docs/f"note{i:02}.md").write_text(group[1], encoding="utf-8")
        report = {"domain": "training phrases", "questions": len(groups), "methods": {}}
        for label, provider, mode in (("bm25", "hash", "lexical"), ("hash+bm25", "hash", "flat"),
                                      ("compact+bm25", "compact", "flat")):
            cfg.write_text(json.dumps(dict(root="records",allow_folder=True,provider=provider)))
            sync(cfg)
            engine = Engine(cfg)
            ranks = []
            for i, group in enumerate(groups):
                result = json.loads(engine.query("search",group[0],mode=mode,budget=8000))
                retrieved = [x["id"].split(":")[0] for x in result["evidence"]]
                target = f"repo/note{i:02}.md"
                ranks.append(1+retrieved.index(target) if target in retrieved else None)
            report["methods"][label] = dict(first=ranks.count(1),top3=sum(bool(r and r<=3) for r in ranks),
                                            ranks=ranks)
        return report


if __name__=="__main__":
    print(json.dumps(measure(),indent=2))
