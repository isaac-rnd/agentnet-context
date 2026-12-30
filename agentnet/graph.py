"""Export a bounded evidence graph from a verified snapshot, without dependencies."""
from contextlib import closing
from importlib.resources import files
import os
from pathlib import Path

from .engine import walk, node
from .features import canonical
from .store import config, connect, require_fresh


def export(path, root, output):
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
        paths = walk(db, [root], hops=4, limit=60)
        records = []
        for key in paths:
            row = dict(node(db, key))
            row["body"] = row["body"][:600]
            records.append(row)
        links = []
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
