"""Bounded observed decision states. Effective rule dates are separate from observation time."""
import json
from datetime import datetime, timezone
from .features import canonical, digest


def validate(cfg):
    limit = cfg.get("decision_history", 0)
    if type(limit) is not int or not 0 <= limit <= 100:
        raise ValueError("decision_history must be an integer from 0 to 100")
    if limit and (cfg.get("access_file") or any("provider" in s for s in cfg.get("sources", []))):
        raise ValueError("Decision history requires a private local-only workspace without access grants")


def record(db, cfg, snapshot, versions, started, previous):
    from .engine import walk
    limit = cfg.get("decision_history", 0)
    # Scope by exact bindings to input files. Never carry history into another workspace.
    scope = digest([cfg["_root"], cfg.get("repositories"), cfg.get("sources")]) if limit else None
    if not limit or scope != previous:
        db.execute("DELETE FROM decisions")
    if not limit:
        return None
    for spec in cfg.get("sources", []):
        if spec["kind"] != "ticket":
            continue
        ticket = spec["id"]
        key = "src/" + ticket
        rules = []
        roots = [key]
        for rule in cfg.get("rules", []):
            if ticket not in rule["tickets"]:
                continue
            policy = "src/" + rule["source"]
            roots.append(policy)
            revision = versions[policy]
            row = db.execute("SELECT body FROM node WHERE id=?", (policy,)).fetchone()
            rules.append(dict(source=policy, field=rule["field"], owner=rule["owner"],
                              scope=rule.get("scope", {}), valid_from=rule["from"],
                              valid_until=rule["until"], reviewed_sha256=rule["sha256"],
                              observed_sha256=revision, digest_matches=revision == rule["sha256"],
                              excerpt=row[0][:240] if row else ""))
        paths = walk(db, roots, hops=3, limit=40)
        related = []
        for k, path in paths.items():
            if not path:
                continue
            row = db.execute("SELECT kind,rev FROM node WHERE id=?", (k,)).fetchone()
            if row and row[0] in ("symbol","test"):
                related.append(dict(id=k, revision=row[1][:16], via=path))
        data = canonical(dict(ticket_revision=versions.get(key), rules=rules,
                              related=related[:8], bounded=True))
        last = db.execute("SELECT data FROM decisions WHERE ticket=? ORDER BY seq DESC LIMIT 1",
                          (ticket,)).fetchone()
        if last is None or last[0] != data:
            db.execute("INSERT INTO decisions(ticket,observed,snapshot,data) VALUES(?,?,?,?)",
                       (ticket, datetime.fromtimestamp(started, timezone.utc).isoformat(), snapshot, data))
        db.execute("""DELETE FROM decisions WHERE ticket=? AND seq NOT IN
                      (SELECT seq FROM decisions WHERE ticket=? ORDER BY seq DESC LIMIT ?)""",
                   (ticket, ticket, limit))
    return scope


def events(db, ticket):
    if not db.execute("SELECT 1 FROM node WHERE id=? AND kind='ticket'", ("src/"+ticket,)).fetchone():
        raise ValueError("Unknown ticket")
    for seq, observed, snap, data in db.execute(
            "SELECT seq,observed,snapshot,data FROM decisions WHERE ticket=? ORDER BY seq DESC", (ticket,)):
        yield dict(sequence=seq, observed_utc=observed, observed_snapshot=snap, **json.loads(data))
