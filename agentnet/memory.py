"""Operator-written handovers scoped to an exact local workspace."""
from contextlib import closing
from datetime import datetime, timezone
import secrets

from .features import digest
from .scan import SENSITIVE_PATTERN


def validate(cfg):
    if type(cfg.get("handovers", False)) is not bool:
        raise ValueError("handovers must be boolean")
    if cfg.get("handovers") and ("access_file" in cfg or any("provider" in s for s in cfg.get("sources",[]))):
        raise ValueError("Handovers require a private local workspace without grants")


def scope(cfg):
    if cfg.get("handovers"):
        return digest([cfg["_root"], cfg.get("repositories"), cfg.get("sources")])


def edit(path, ticket, text=None, kind="handover"):
    from .store import config, connect, require_fresh, put
    with closing(connect(path)) as db:
        db.execute("BEGIN IMMEDIATE")
        cfg = config(path)
        state = require_fresh(db,cfg)
        if not scope(cfg) or not db.execute("SELECT 1 FROM node WHERE kind='ticket' AND id=?",
                                             ("src/"+ticket,)).fetchone():
            raise ValueError("Select a local ticket and enable handovers")
        if text is None:
            db.execute("DELETE FROM memory WHERE ticket=?", (ticket,))
        else:
            text = text.strip()
            if (not 1 <= len(text) <= 1200 or SENSITIVE_PATTERN.search(text) or "\0" in text
                    or kind not in ("handover","lesson")):
                raise ValueError("Use a short, non-sensitive handover or lesson")
            db.execute("INSERT INTO memory(ticket,kind,body,snapshot,created) VALUES(?,?,?,?,?)",
                       (ticket,kind,text,state["snapshot"],datetime.now(timezone.utc).isoformat()))
            db.execute("""DELETE FROM memory WHERE ticket=? AND seq NOT IN
                (SELECT seq FROM memory WHERE ticket=? ORDER BY seq DESC LIMIT 20)""",(ticket,ticket))
        put(db,"memory_generation",secrets.token_hex(16))
        db.execute("DELETE FROM cache")
        require_fresh(db,config(path))
        db.commit()


def recall(db, cfg, state, ticket):
    if not scope(cfg):
        raise ValueError("Enable handovers in a private local workspace")
    for kind,body,snapshot,created in db.execute(
            "SELECT kind,body,snapshot,created FROM memory WHERE ticket=? ORDER BY seq DESC",(ticket,)):
        yield dict(kind=kind, text=body, created=created, snapshot=snapshot,
                   stale=snapshot != state["snapshot"])
