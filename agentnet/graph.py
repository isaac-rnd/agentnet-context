"""Export a bounded evidence graph from a verified snapshot, without dependencies."""
from contextlib import closing
from importlib.resources import files
import os
from pathlib import Path

from .mapping import infer
from .engine import walk, node
from .features import canonical
from .store import config, connect, require_fresh


def export(path, root, output, *, semantic=False):
    output = Path(output)
    cfg = config(path)
    roots = [Path(cfg["_root"]), *(Path(cfg["_base"]) / value
                                   for value in cfg.get("repositories", {}).values())]
    if output.suffix.lower() != ".html" or any(output.resolve().is_relative_to(p.resolve()) for p in roots):
        raise ValueError("Use a new HTML file outside the checkouts")
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        state = require_fresh(db, cfg)
        if not node(db, root):
            raise ValueError("Use an indexed ID such as src/OPS-12")
        proposals = []
        if semantic:
            if not root.startswith("src/") or cfg["provider"] == "hash":
                raise ValueError("Use a configured source ID and a neural provider")
            _, matches = infer(db, cfg, root[4:])
            for item in matches:
                if item["decision"] == "candidate":
                    relation = f"may_implement (cosine {item['cosine']:.2f})"
                    proposals.append([item["requirement"]["id"], relation, item["id"]])
        seeds = list(dict.fromkeys([root] + [k for a, _, b in proposals for k in (a, b)]))
        paths = walk(db, seeds, hops=4, limit=60)
        records = []
        for key in paths:
            row = dict(node(db, key))
            row["body"] = row["body"][:600]
            records.append(row)
        links = proposals
        for key in paths:
            for rel, target in db.execute("SELECT rel,dst FROM edge WHERE src=? ORDER BY rel,dst", (key,)):
                if target in paths:
                    links.append([key, rel, target])
        for rule in cfg.get("rules", []):
            source = "src/" + rule["source"]
            for ticket in rule["tickets"]:
                if source in paths and "src/" + ticket in paths:
                    links.append([source, "configured_for", "src/" + ticket])
        data = dict(snapshot=state["snapshot"], nodes=records, edges=links)
        template = files("agentnet").joinpath("viewer.html").read_text(encoding="utf8")
        encoded = canonical(data).replace("&", r"\u0026").replace("<", r"\u003c")
        html = template.replace("@GRAPH@", encoded)
        require_fresh(db, config(path))
        with open(output, "x", encoding="utf8", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
            f.write(html)
    return dict(snapshot=state["snapshot"], nodes=len(records), edges=len(links))
