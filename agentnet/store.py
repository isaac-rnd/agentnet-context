"""Single-operator durable snapshot and vector index. A failed refresh closes reads."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from contextlib import closing, contextmanager

from . import __version__
from . import collect, connectors, documents, facts, syntax, temporal, assisted, feeds, memory
from .jvm_ts import dependencies
from .features import canonical, digest, quantize, terms, vectors, encoder_config
from . import links, redact, retrieve, rulebook, scan
from .scan import inventory, parse, edges, SENSITIVE_PATTERN, split_text, history, touched

SCHEMA = """
CREATE TABLE IF NOT EXISTS endpoint(kind TEXT,contract TEXT,role TEXT,origin TEXT,line INTEGER,rev TEXT);
CREATE TABLE IF NOT EXISTS handoff(key TEXT PRIMARY KEY,snapshot TEXT,day TEXT,expires REAL,payload TEXT);
CREATE TABLE IF NOT EXISTS section(origin TEXT, ordinal INTEGER, last INTEGER, path TEXT,
 level INTEGER, line INTEGER, size INTEGER, sha TEXT, body TEXT, PRIMARY KEY(origin,ordinal));
CREATE UNIQUE INDEX IF NOT EXISTS section_path ON section(origin,path);
CREATE TABLE IF NOT EXISTS fact(origin TEXT, ordinal INTEGER, id TEXT, kind TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS fact_origin ON fact(origin,ordinal);
CREATE TABLE IF NOT EXISTS verdict(id TEXT PRIMARY KEY, who TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY, source TEXT, section TEXT, sha TEXT, quote TEXT, page REAL, at TEXT, line INTEGER, says TEXT, who TEXT, made TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS full_unit(id TEXT PRIMARY KEY,body TEXT);
CREATE TABLE IF NOT EXISTS outcomes(session TEXT PRIMARY KEY,task TEXT,item TEXT,vote INTEGER,day INTEGER);
CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY,binding TEXT,data TEXT,expires REAL);
CREATE TABLE IF NOT EXISTS memory(seq INTEGER PRIMARY KEY AUTOINCREMENT, ticket TEXT,
 kind TEXT, body TEXT, snapshot TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS decisions(seq INTEGER PRIMARY KEY AUTOINCREMENT, ticket TEXT,
 observed TEXT, snapshot TEXT, data TEXT);
CREATE INDEX IF NOT EXISTS decision_ticket ON decisions(ticket,seq);
CREATE TABLE IF NOT EXISTS syntax_unit(origin TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS node(
 id TEXT PRIMARY KEY, kind TEXT, name TEXT, body TEXT, origin TEXT,
 line INTEGER, rev TEXT, vec BLOB, scale REAL, norm REAL);
CREATE INDEX IF NOT EXISTS node_name ON node(name,kind);
CREATE INDEX IF NOT EXISTS origin_idx ON node(origin);
CREATE VIRTUAL TABLE IF NOT EXISTS ft USING fts5(id UNINDEXED, name, body);
CREATE TABLE IF NOT EXISTS edge(src TEXT,rel TEXT,dst TEXT,PRIMARY KEY(src,rel,dst));
CREATE INDEX IF NOT EXISTS incoming ON edge(dst);
CREATE TABLE IF NOT EXISTS link(src TEXT,rel TEXT,dst TEXT,basis TEXT,conf REAL,PRIMARY KEY(src,rel,dst));
CREATE INDEX IF NOT EXISTS link_in ON link(dst);
CREATE TABLE IF NOT EXISTS outline(origin TEXT PRIMARY KEY,rev TEXT,data TEXT);
CREATE TABLE IF NOT EXISTS unit(rid INTEGER PRIMARY KEY,id TEXT UNIQUE,node TEXT,origin TEXT,kind TEXT,name TEXT,place TEXT,line INTEGER);
CREATE INDEX IF NOT EXISTS unit_origin ON unit(origin);
CREATE INDEX IF NOT EXISTS unit_name ON unit(name);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(name,place,body,tokenize='porter unicode61');
CREATE TABLE IF NOT EXISTS past(sha TEXT PRIMARY KEY,tickets TEXT,data TEXT);
CREATE TABLE IF NOT EXISTS cleaned(origin TEXT PRIMARY KEY,rev TEXT,text TEXT);
CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY,payload TEXT,expires REAL,used REAL);
""" + collect.SCHEMA


def config(path):
    file = Path(path).resolve()
    cfg = json.loads(file.read_text("utf-8"))
    root = (file.parent / cfg["root"]).resolve()
    if file.is_relative_to(root):
        raise ValueError("Keep trusted config outside the indexed root")
    cfg.update(_base=str(file.parent), _root=str(root), _version=__version__)
    roots = [root]
    for alias, directory in cfg.get("repositories", {}).items():
        other = (file.parent / directory).resolve()
        if (not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", alias) or alias == "main"
                or file.is_relative_to(other) or any(other.is_relative_to(r)
                or r.is_relative_to(other) for r in roots)):
            raise ValueError("Use distinct non-overlapping roots and unique repository aliases")
        roots.append(other)
    rulebook.merge(cfg)
    if cfg.get("parser", "builtin") not in ("builtin", "tree-sitter"):
        raise ValueError("Select builtin or tree-sitter")
    if cfg.get("parser") == "tree-sitter":
        syntax.languages()
    encoder_config(cfg)
    if not 1 <= cfg.get("fresh_seconds", 900) <= 86400:
        raise ValueError("fresh_seconds must be 1..86400")
    ids = set()
    for x in cfg.get("sources", []):
        if (not re.fullmatch(r"[\w]+(?:-[\w]+)*",x["id"]) or x["id"] in ids
                or x["kind"] not in ("ticket","policy","change","discussion","doc")
                or ("provider" in x) == ("path" in x)):
            raise ValueError("Invalid or duplicate source")
        if x.get("provider") in ("slack","teams") and x["kind"] == "policy":
            raise ValueError("Chat cannot govern policy")
        feeds.validate(x)
        ids.add(x["id"])
    if type(cfg.get("discover_history",False)) is not bool:
        raise ValueError("discover_history must be boolean")
    if type(cfg.get("intelligence",False)) is not bool:
        raise ValueError("intelligence must be boolean")
    if (cfg.get("intelligence") or cfg.get("decision_notes")) and (
            "access_file" in cfg or connectors.remote(cfg)):
        raise ValueError("Persistent learning and notes require a private local index")
    memory.validate(cfg)
    temporal.validate(cfg)
    assisted.validate(cfg)
    collect.validate(cfg)
    connectors.validate_readers(cfg)
    ticket_ids = {x["id"] for x in cfg.get("sources", []) if x["kind"] == "ticket"}
    for r in cfg.get("rules", []):
        if not isinstance(r.get("tickets"), list) or any(
                t not in ticket_ids and not collect.covers(cfg,t,"ticket") for t in r["tickets"]):
            raise ValueError("Rules must bind to an explicit list of configured ticket IDs")
        targets = r.get("targets", [])
        if not isinstance(targets, list) or len(targets) > 20 or not all(
                isinstance(t, str) and re.fullmatch(r"repo(?:@[a-z][a-z0-9_-]{0,47})?/[^#\n]{1,300}#[\w$]{1,200}", t) for t in targets):
            raise ValueError("Write rule targets as repo/path.py#function")
        check = r.get("check")
        if check is not None and not (isinstance(check, dict) and set(check) == {"target","variable","operator","expected","quote"}
                and check["target"] in targets and type(check["expected"]) is int
                and check["operator"] in (">=","<=","<",">","==","!=") and isinstance(check["variable"],str)
                and isinstance(check["quote"],str) and check["quote"]):
            raise ValueError("A rule check needs one of its targets, a variable, operator, whole number and quote")
        links = r.get("checks", [])
        if not isinstance(links, list) or len(links) > 10 or not all(
                isinstance(c, dict) and set(c) == {"at", "operator", "value", "unit", "code_unit", "quote"} and isinstance(c["at"], str)
                and re.fullmatch(r"repo(?:@[a-z][a-z0-9_-]{0,47})?/[^#\n]{1,300}#[^\n]{1,300}", c["at"]) and type(c["value"]) in (int, float)
                and c["operator"] in ("", ">=", "<=", "<", ">", "!=") and all(isinstance(c[k], str) and len(c[k]) <= 400 for k in ("unit", "code_unit", "quote")) for c in links):
            raise ValueError("A linked number needs its place, sign, value, units and quote")
        if (r["source"] not in {x["id"] for x in cfg.get("sources", []) if x["kind"] in ("policy", "doc")}
                and not collect.covers(cfg,r["source"],"policy")):
            raise ValueError("Unknown policy source")
        # Without code or a ticket, a rule that a person approved on the review screen is matched by its words.
        if not (r["field"] and r["owner"] and (r["tickets"] or targets or r.get("approved_by")) and
                re.fullmatch("[0-9a-f]{64}", r["sha256"]) and
                dt.date.fromisoformat(r["from"]) < dt.date.fromisoformat(r["until"])):
            raise ValueError("Rule needs an owner, digest, field, scope and valid interval")
        if "section" in r and not (isinstance(r["section"],str) and len(r["section"])<=500):
            raise ValueError("Name one section of the policy source")
        if not isinstance(r.get("scope",{}),dict) or not all(
                isinstance(v,str) and v for v in r.get("scope",{}).values()):
            raise ValueError("Scope values must be nonempty strings")
    if "access_file" in cfg:
        grant_path = file.parent / cfg["access_file"]
        if grant_path.is_symlink() or any(grant_path.resolve().is_relative_to(r) for r in roots):
            raise ValueError("Keep access grants outside all indexed roots")
        grant = json.loads(grant_path.read_text("utf-8"))
        allowed = grant.get("sources")
        deadline = grant.get("expires")
        if (not isinstance(cfg.get("principal"), str) or not cfg["principal"]
                or grant.get("principal") != cfg["principal"]
                or not isinstance(allowed, list) or not ids.issubset(allowed)
                or type(deadline) is not int or not time.time() < deadline <= 253402300799):
            raise ValueError("Missing or expired operator grant")
        cfg["_grant"] = digest(grant)
        cfg["_expires"] = deadline
    elif "principal" in cfg or "_expires" in cfg or "_grant" in cfg:
        raise ValueError("Configure an access_file for this principal")
    return cfg


@contextmanager
def locked(path):
    """One writer at a time across programs, so that a check and the save that follows it belong together."""
    folder = Path.home()/".agentnet"/"locks"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(folder/digest(str(Path(path).resolve()))[:24], "a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def connect(path):
    folder = Path(path).resolve().parent / ".agentnet"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink():
        raise ValueError("Refusing symlinked state directory")
    file = folder / (digest(str(Path(path).resolve()))[:16]+".sqlite")
    if file.is_symlink():
        raise ValueError("Refusing symlinked database")
    db = sqlite3.connect(file, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA secure_delete=ON")
    db.executescript(SCHEMA)
    return db


def state(db):
    return {k:json.loads(v) for k,v in db.execute("SELECT k,v FROM state")}


def put(db, k, value):
    db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (k,canonical(value)))


def governed_tickets(cfg):
    """Tickets that a person selected, directly or by binding a reviewed rule to them."""
    return ({s["id"] for s in cfg.get("sources",[]) if s["kind"]=="ticket"}
            | {t for r in cfg.get("rules",[]) for t in r["tickets"]})


def governing(db, versions, rule):
    """Current digest and bounded text of the record, or named section, that a rule reviewed."""
    origin = "src/"+rule["source"]
    if "section" not in rule:
        rows = db.execute("SELECT body FROM node WHERE origin=? ORDER BY rowid LIMIT 2",(origin,)).fetchall()
        return versions.get(origin), rows[0][0] if len(rows)==1 else None
    found = db.execute("SELECT ordinal,last,size,sha FROM section WHERE origin=? AND path=?",
                       (origin,rule["section"])).fetchone()
    if not found or origin not in versions:
        return None, None
    if found["size"]>6000:
        return found["sha"], None
    parts = db.execute("SELECT body FROM section WHERE origin=? AND ordinal BETWEEN ? AND ? ORDER BY ordinal",
                       (origin,found["ordinal"],found["last"]))
    return found["sha"], "\n".join(p[0] for p in parts).rstrip()


def store_sections(db, records, batch, changed, removed):
    """Replace sections of changed records and report what moved for review."""
    delta = dict(added=0,changed=0,removed=0)
    for origin in sorted(changed | removed):
        before = dict(db.execute("SELECT path,sha FROM section WHERE origin=?",(origin,)).fetchall())
        db.execute("DELETE FROM section WHERE origin=?",(origin,))
        db.execute("DELETE FROM fact WHERE origin=?",(origin,))
        found = documents.sections(batch[origin][0]) if origin in records and origin in batch else []
        db.executemany("""INSERT INTO section(origin,ordinal,last,path,level,line,size,sha,body)
                          VALUES(:origin,:ordinal,:last,:path,:level,:line,:size,:sha,:body)""",
                       [dict(s,origin=origin) for s in found])
        if origin in records and records[origin]["kind"] in ("policy","doc"):
            db.executemany("INSERT INTO fact VALUES(?,?,?,?,?)",[(origin,s["ordinal"],f["id"],f["kind"],canonical(f))
                           for s in found for f in facts.find(s["body"])])
        after = {s["path"]:s["sha"] for s in found}
        delta["added"] += len(after.keys()-before.keys())
        delta["removed"] += len(before.keys()-after.keys())
        delta["changed"] += sum(before[k]!=after[k] for k in before.keys() & after.keys())
    return delta


def made():
    """Identify the code that reads files into the index. Another version may leave parts of it empty."""
    return digest([__version__, scan.REVISION, links.REVISION, documents.REVISION, facts.REVISION, redact.REVISION])


def require_fresh(db, cfg):
    st = state(db)
    if st.get("ready") and st.get("made") != made():
        raise ValueError("Another version of AgentNet read this project. Run agentnet sync once to read it again.")
    if not st.get("ready") or time.time() >= st["expires"] or st["stamp"] != inventory(cfg)[2]:
        raise ValueError("Index unavailable or stale. Operator must run sync.")
    return st


def remote_binding(cfg):
    """Identify what was fetched, so a local refresh never answers for records it has not read."""
    return digest([cfg.get("collections", []), [s for s in cfg.get("sources", []) if "provider" in s],
                   documents.REVISION, __version__])


def retained(db, origin, revision):
    """Rebuild a fetched record from the index, or fail when it is not byte for byte the same."""
    for query in ("SELECT body FROM node WHERE origin=? LIMIT 2", "SELECT body FROM section WHERE origin=? ORDER BY ordinal"):
        rows = [r[0] for r in db.execute(query, (origin,))]
        for text in ("\n".join(rows), "".join(rows)):
            if rows and digest(text.encode()) == revision:
                return text
    raise ValueError("A connected record must be read again. Run sync.")


def gather(cfg, files, getter, db, old, validators, checkpoints, started, notes, local=False, cleaned=None):
    batch = {}
    # Cleaning a file is slow, so a file with the same content keeps its earlier result.
    cleaned = {} if cleaned is None else cleaned
    usable = old.get("cleaning") == redact.REVISION
    known = {r[0]: (r[1], r[2]) for r in db.execute("SELECT origin,rev,text FROM cleaned")} if usable else {}
    verified = set()
    actions = {} if local else feeds.plan(cfg,old,getter or connectors.request,started,checkpoints,verified)
    for origin,path in files.items():
        raw = path.read_bytes()
        if origin.startswith("src/") and path.suffix.lower() in documents.CONVERTED:
            # Bind review to extracted text. Layout-only edits do not need a new approval.
            text, found = documents.convert(path.name, raw)
            if found:
                notes[origin[4:]] = found
            raw = text.encode()
        else:
            text = raw.decode("utf-8", errors="replace")
        if origin.startswith("src/"):
            if SENSITIVE_PATTERN.search(text) or "\x00" in text:
                raise ValueError("Record looks sensitive or binary")
        else:
            rev = digest(raw)
            if origin in known and known[origin][0] == rev:
                cleaned[origin] = (rev, text := known[origin][1])
            elif not usable or origin in known or old.get("versions", {}).get(origin) != rev:
                before, text = text, None if "\x00" in text else redact.clean(path.name, text)
                if text != before:
                    cleaned[origin] = (rev, text)
            if text is None:
                continue
        batch[origin] = (text, digest(raw))
    for s in cfg.get("sources", []):
        if "_text" in s:
            # A rule that the team shares, as in the last commit.
            batch["src/"+s["id"]] = (s["_text"], digest(s["_text"].encode()))
        elif "provider" in s and local:
            key = "src/" + s["id"]
            if key in old["versions"]:
                batch[key] = (retained(db, key, old["versions"][key]), old["versions"][key])
                if old.get("notes", {}).get(s["id"]):
                    notes[s["id"]] = old["notes"][s["id"]]
        elif "provider" in s:
            action = actions.get(s["id"])
            if action == "deleted":
                continue
            if action == "reuse":
                key = "src/" + s["id"]
                prior = db.execute("SELECT body FROM node WHERE origin=? LIMIT 2", (key,)).fetchall()
                if len(prior) == 1 and digest(prior[0][0].encode()) == old["versions"][key]:
                    batch[key] = (prior[0][0], old["versions"][key])
                    if old.get("notes", {}).get(s["id"]):
                        notes[s["id"]] = old["notes"][s["id"]]
                    continue
            tag = old.get("validators", {}).get(s["id"]) if not action else None
            previous = None
            if tag and old.get("ready") and old.get("grant") == cfg.get("_grant"):
                rows = db.execute("SELECT body,rev FROM node WHERE origin=? LIMIT 2",
                                  ("src/" + s["id"],)).fetchall()
                if len(rows) == 1 and digest(rows[0][0].encode()) == rows[0][1]:
                    previous = [*tag, *rows[0]]
            found = []
            text, rev = connectors.fetch(s, getter, previous=previous, validators=validators,
                                         verified=verified, notes=found)
            if previous and [text, rev] == previous[2:] and not found:
                found = old.get("notes", {}).get(s["id"], [])
            if found:
                notes[s["id"]] = found
            if SENSITIVE_PATTERN.search(text):
                raise ValueError("Remote record looks sensitive")
            batch["src/"+s["id"]] = (text,rev)
    return batch


def record_commits(db, cfg, refs):
    """Which functions each ticket's commits changed. A commit never changes, so it is read once."""
    known = dict(db.execute("SELECT sha,data FROM past"))
    db.execute("DELETE FROM past")
    db.executemany("INSERT INTO past VALUES(?,?,?)", [
        (sha, canonical(found), known.get(sha) or canonical(touched(cfg["_root"], sha, paths))) for sha, (found, paths) in refs.items()])


def rebuild(db, cfg, batch, old, changed_model):
    records = {"src/"+s["id"]:s for s in cfg.get("sources",[])}
    if changed_model:
        # Everything is read again. Emptying the tables is far quicker than removing each record from the text index.
        for table in ("node", "ft", "full_unit", "syntax_unit", "unit", "words", "outline"):
            db.execute("DELETE FROM " + table)
    changed = {k for k in batch if changed_model or batch[k][1] != old.get(k)}
    removed = old.keys() - batch.keys()
    for origin in sorted(changed | removed) if not changed_model else ():
        for key, in db.execute("SELECT id FROM node WHERE origin=?", (origin,)).fetchall():
            db.execute("DELETE FROM full_unit WHERE id=?", (key,))
            db.execute("DELETE FROM ft WHERE id=?", (key,))
        db.execute("DELETE FROM node WHERE origin=?", (origin,))
        retrieve.forget(db, origin)
        db.execute("DELETE FROM syntax_unit WHERE origin=?", (origin,))
    # Validate dimensions against retained vectors as well as newly inserted batches.
    existing = db.execute("SELECT length(vec) FROM node LIMIT 1").fetchone()
    dim = existing[0] if existing else None
    pending = []

    def flush():
        nonlocal dim
        if not pending:
            return
        texts = [record[2] + " " + record[3] for record in pending]
        for record, value in zip(pending, vectors(texts, cfg), strict=True):
            if dim is None:
                dim = len(value)
            if len(value) != dim:
                raise ValueError("Inconsistent embedding dimensions. Pin a new model revision.")
            node_id, _, name, chunk, *_ = record
            db.execute("INSERT INTO node VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (*record, *quantize(value)))
            db.execute("INSERT INTO ft VALUES(?,?,?)",
                       (node_id, " ".join(terms(name)), " ".join(terms(chunk))))
        pending.clear()

    for origin in sorted(changed):
        text, rev = batch[origin]
        if origin.startswith("git/"):
            parts = [("change",origin[4:16],1,text)]
        elif origin in records:
            spec = records[origin]
            parts = [(spec["kind"], spec["id"], 1, text)]
        else:
            if cfg.get("parser") == "tree-sitter" and origin.endswith(syntax.EXTENSIONS):
                parts, unit = syntax.extract(origin, text)
                db.execute("INSERT INTO syntax_unit VALUES(?,?)", (origin, canonical(unit)))
            else:
                parts = list(parse(origin, text))
        parts = list(parts)
        kind = records[origin]["kind"] if origin in records else parts[0][0] if len(parts) == 1 else ""
        if not origin.startswith("git/"):
            retrieve.store(db, origin, retrieve.units(origin, kind, records, documents.sections(text) if origin in records or kind == "doc" else (), parts))
        for kind, name, line, content in parts:
            key = origin if origin in records else f"{origin}:{line}#{name}"
            if kind in ("symbol","test") and 1800<len(content)<=10000:
                db.execute("INSERT OR REPLACE INTO full_unit VALUES(?,?)",(key,content))
            for j, chunk in enumerate(split_text(content)):
                node_id = key if not j else f"{key}/{j}~part"
                pending.append((node_id,kind,name,chunk,origin,line,rev))
                if len(pending) == 32:
                    flush()
    flush()
    if changed or removed:
        db.execute("DELETE FROM edge")
        nodes = list(db.execute("SELECT id,kind,name,body,origin FROM node"))
        parsed = {p: json.loads(data) for p, data in db.execute("SELECT * FROM syntax_unit")}
        python = links.python_links(db, batch, db.execute("SELECT id,kind,name,body,origin,line FROM node").fetchall(), True)
        db.executemany("INSERT OR IGNORE INTO edge VALUES(?,?,?)",edges(nodes, parsed, [x[:3] for x in python if x[4] >= .7 and x[1] in ("possible_call", "reads_config_key")]))
        symbols = db.execute("SELECT id,kind,name,body,origin,line FROM node")
        if cfg.get("parser") == "tree-sitter":
            keys = {(p, line, name): key for key, _, name, _, p, line in symbols if not key.endswith("~part")}
            db.executemany("INSERT OR IGNORE INTO edge VALUES(?,?,?)", syntax.resolve(parsed, keys))
        else:
            db.executemany("INSERT OR IGNORE INTO edge VALUES(?,?,?)", dependencies(batch, symbols))
        db.executemany("INSERT OR IGNORE INTO edge VALUES(?,?,?)", collect.links(db))
    moved = store_sections(db,records,batch,changed,removed)
    if changed or removed:
        retrieve.connect_all(db, python, batch)
    return len(changed),len(removed),moved


def sync(path, getter=None, local=False):
    """Refresh the index. With local, read only files on this computer and keep fetched records and their deadline."""
    with closing(connect(path)) as db:
        def permitted(current):
            until = current.get("local_until")
            if until is not None and time.time()>=until:
                raise ValueError("Local access suspended or expired. Operator must renew access.")
            return until
        before = state(db)
        permitted(before)
        # Long reads finish first. The current index stays readable until its own deadline.
        staged = None if local else collect.prepare(db, config(path), before, getter)
        started = time.time()
        db.execute("BEGIN IMMEDIATE")
        old = state(db)
        deadline = permitted(old)
        writer_id = time.time_ns()
        if local:
            # One transaction. Readers keep the previous index until this commits, and a failure changes nothing.
            cfg = config(path)
            distant = connectors.remote(cfg)
            if old.get("ready") and started < old["expires"] and old.get("made") == made() and old["stamp"] == inventory(cfg)[2]:
                # Another agent refreshed while this one waited.
                db.rollback()
                return dict(snapshot=old["snapshot"], changed=0)
            if "permission_seconds" in cfg or "access_file" in cfg or (distant and (
                    not old.get("ready") or started >= old["expires"] or old.get("remote") != remote_binding(cfg))):
                raise ValueError("Connected records must be read again. Run sync.")
            staged = collect.keep(cfg, old)
        else:
            if old.get("writer") != staged["writer"]:
                raise ValueError("Another refresh took precedence")
            # Mark invalid before any external reads. A crash requires a new sync.
            put(db,"ready",False)
            put(db,"writer",writer_id)
            db.commit()
            cfg = config(path)
            if digest(cfg.get("collections",[])) != staged["config"]:
                raise ValueError("Connected collections changed during sync. Retry.")
        head, files, stamp = inventory(cfg)
        validators, checkpoints, notes, cleaned = {}, {}, {}, {}
        try:
            batch = gather(cfg, files, getter, db, old, validators, checkpoints, started, notes, local, cleaned)
        except Exception:
            if "permission_seconds" in cfg:
                # Do not leave searchable records or cached answers after authorization fails.
                db.execute("BEGIN IMMEDIATE")
                if state(db)["writer"] == writer_id:
                    for table in ("ft", "node", "edge", "cleaned", "link", "unit", "words", "outline", "past", "cache", "handoff", "endpoint", "section", "fact", "full_unit", "syntax_unit", "decisions", "memory", "receipts", "outcomes"):
                        db.execute("DELETE FROM " + table)
                    db.execute("DELETE FROM state WHERE k NOT IN ('writer', 'ready', 'local_until')")
                db.commit()
            raise
        model = digest([__version__, scan.REVISION, links.REVISION, documents.REVISION, facts.REVISION, cfg.get("parser"), cfg["provider"], cfg.get("_encoder_sha"),
                        cfg.get("embedding_port"), cfg.get("model"), cfg.get("document_prefix"),
                        [(s["id"],s["kind"]) for s in cfg.get("sources",[])],
                        [(s["id"],s.get("kind")) for s in cfg.get("collections",[])]])
        if not local:
            db.execute("BEGIN IMMEDIATE")
            if state(db)["writer"] != writer_id:
                raise ValueError("Another refresh took precedence")
        gathered = {"src/"+r[0] for r in db.execute("SELECT id FROM item")}
        specs, collected, found, report, marks = collect.apply(db, cfg, staged)
        if local:
            report, validators, checkpoints = old.get("collected", {}), old.get("validators", {}), old.get("feeds", {})
            started = old["synced"] if distant else started
        batch.update(collected)
        notes.update(found)
        # Collected records join retrieval. Only the manifest decides what governs.
        wide = dict(cfg, sources=cfg.get("sources",[])+specs)
        if (head["main"] if isinstance(head, dict) else head) != "folder":
            refs = {}
            batch.update(history(wide, batch, refs))
            record_commits(db, cfg, refs)
        versions = {k:v[1] for k,v in batch.items()}
        changed,removed,sections = rebuild(db,wide,batch,old.get("versions",{}),model!=old.get("model"))
        db.execute("DELETE FROM cleaned")
        db.executemany("INSERT INTO cleaned VALUES(?,?,?)", [(k, *v) for k, v in cleaned.items()])
        skipped = sorted(k.partition("/")[2] for k, v in cleaned.items() if v[1] is None)
        from .topology import reconcile
        reconciliation=reconcile(db,batch)
        if inventory(config(path))[2] != stamp:
            raise ValueError("Sources changed during sync. Retry.")
        expires = started + cfg.get("fresh_seconds",900) if connectors.remote(cfg) else 1e20
        expires = min(expires, old["expires"] if local and distant else 1e20, cfg.get("_expires", 1e20))
        if deadline is not None:
            expires = min(expires,deadline)
        access = None
        if "permission_seconds" in cfg:
            expires = min(expires, started + cfg["permission_seconds"])
            access = dict(checked_at=started, expires=expires,
                          verified_records=sum("provider" in s for s in cfg["sources"]))
        if time.time() >= expires:
            raise ValueError("Remote freshness window expired before sync completed")
        snapshot = digest([{k:v for k,v in cfg.items() if k not in ("_root","_base","root","_shared","_unreadable","_waiting")},
                           head, versions])[:24]
        if old.get("snapshot") != snapshot or "access_file" in cfg or connectors.remote(cfg):
            db.execute("DELETE FROM handoff")
        if old.get("snapshot") != snapshot:
            db.execute("DELETE FROM cache")
        domain = temporal.record(db, cfg, snapshot, versions, started, old.get("decision_scope"))
        if checkpoints and "permission_seconds" not in cfg:
            expires = min(expires, min(v["full_at"] for v in checkpoints.values()) + cfg.get("fresh_seconds",900))
            if time.time() >= expires:
                raise ValueError("Reconciliation deadline reached. Run sync again.")
        from .anticipate import domain as learning_scope
        learning = learning_scope(cfg)
        if learning!=old.get("learning_scope"):
            db.execute("DELETE FROM outcomes")
            db.execute("DELETE FROM receipts")
            put(db,"learning_generation",str(writer_id))
        put(db,"learning_scope",learning)
        domain_memory = memory.scope(cfg)
        if not domain_memory or domain_memory != old.get("memory_scope"):
            db.execute("DELETE FROM memory")
            put(db,"memory_generation",str(writer_id))
        meta = dict(made=made(), cleaning=redact.REVISION, skipped=len(skipped), remote=remote_binding(cfg), notes=notes, collections=marks, collected=report,reconciliation=reconciliation,memory_scope=domain_memory, feeds=checkpoints, decision_scope=domain, access=access, validators=validators, grant=cfg.get("_grant"), head=head, snapshot=snapshot, stamp=stamp, versions=versions,
                    provider=cfg["provider"], encoder_digest=cfg.get("_encoder_sha"),
                    model=model, expires=expires, ready=True, synced=started)
        for k,v in meta.items():
            put(db,k,v)
        db.commit()
        exposed = [k for k, v in old.get("collected", {}).items() if "Invalid header value" in str(v.get("error"))]
        if exposed:
            # Earlier versions stored the text of this error, which repeats the malformed token. Rewrite the file.
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            db.execute("VACUUM")
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        bulk = {"src/"+s["id"] for s in specs}
        return dict(**({"replace_token": exposed} if exposed else {}), collections=report,reconciliation=reconciliation,feed_pages=sum(c["pages"] for c in checkpoints.values()),
                    deleted_records=sorted(k for k in old.get("versions",{}) if k.startswith("src/") and k not in versions and k not in gathered),
                    access=access,snapshot=snapshot,sections=sections,notes={k:v for k,v in notes.items() if "src/"+k not in bulk},provider=cfg["provider"],head=head,changed=changed,removed=removed,
                    indexed=len(versions),**({"skipped":dict(reason="may hold a secret",total=len(skipped),files=skipped[:20])} if skipped else {}),nodes=db.execute("SELECT COUNT(*) FROM node").fetchone()[0],
                    edges=db.execute("SELECT COUNT(*) FROM edge").fetchone()[0],
                    records={k:v for k,v in versions.items() if k.startswith("src/") and k not in bulk})
