"""Add documents and connect collections to a private manifest. List sections a rule can bind to."""
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import re
import tempfile
import time

from . import collect, documents
from .scan import SENSITIVE_PATTERN
from .store import config, connect, locked, require_fresh

TEXT = {".md", ".txt"}


def read(path):
    """Return indexed text and parser notes for one file, as the next sync would."""
    raw = path.read_bytes()
    if path.suffix.lower() in documents.CONVERTED:
        return documents.convert(path.name, raw)
    if path.suffix.lower() not in TEXT:
        old = {".doc": "Word (.docx)", ".odt": "Word (.docx)", ".rtf": "Word (.docx)", ".pages": "Word (.docx)", ".ppt": "PDF", ".pptx": "PDF", ".xls": "PDF", ".xlsx": "PDF"}.get(path.suffix.lower())
        raise ValueError("Supported files are Markdown (.md), text (.txt), HTML (.html), Word (.docx) and PDF (.pdf)"+(f". Save this one as {old} first" if old else ""))
    if len(raw) > documents.MAX_TEXT or b"\0" in raw:
        raise ValueError("Oversize or binary text file")
    return raw.decode("utf-8", errors="replace"), []


def outline(text):
    return [dict(section=s["path"], level=s["level"], line=s["line"], characters=s["size"], sha256=s["sha"])
            for s in documents.sections(text)]


def save(path, raw, document):
    """Validate the complete manifest, then replace the trusted one in a single step."""
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".agentnet-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(document, indent=2, ensure_ascii=False)+"\n")
        config(temporary)
        os.chmod(temporary, path.stat().st_mode & 0o777)
        with locked(path):
            if path.read_bytes() != raw:
                raise ValueError("Manifest changed. Try again")
            os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def add(path, file, name=None, kind="doc", preview=False):
    path, file = Path(path).resolve(), Path(file)
    if file.is_symlink() or not file.is_file():
        raise ValueError(f"No file found at {file}" if not file.exists() else "Choose a regular file")
    file = file.resolve()
    name = name or re.sub(r"\W+", "-", file.stem).strip("-")
    text, notes = read(file)
    if not text.strip():
        raise ValueError("No readable text in document")
    if SENSITIVE_PATTERN.search(text):
        raise ValueError("Document looks sensitive")
    result = dict(id=name, kind=kind, notes=notes, sections=outline(text), added=False)
    raw = path.read_bytes()
    cfg = config(path)
    if any(s["id"] == name for s in cfg.get("sources", [])):
        raise ValueError("That source ID is already in use. Choose another with --id")
    if any("path" in s and (path.parent/s["path"]).resolve() == file for s in cfg.get("sources", [])):
        raise ValueError("That file is already in the manifest")
    if preview:
        return result
    document = json.loads(raw)
    where = os.path.relpath(file, path.parent) if file.is_relative_to(path.parent) else str(file)
    document.setdefault("sources", []).append(dict(id=name, kind=kind, path=Path(where).as_posix()))
    save(path, raw, document)
    return dict(result, added=True, next="Run sync. A policy still needs a reviewed rule before it governs a ticket.")


def listing(path, source):
    """Sections of an indexed record, with the digest to copy into a reviewed rule."""
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        state = require_fresh(db, config(path))
        origin = "src/"+source
        if origin not in state["versions"]:
            raise ValueError("Unknown source ID")
        rows = db.execute("SELECT path,line,size,sha FROM section WHERE origin=? ORDER BY ordinal", (origin,))
        return dict(snapshot=state["snapshot"], id=source, **collect.details(db, source), sha256=state["versions"][origin],
                    notes=state.get("notes", {}).get(source, []),
                    sections=[dict(section=r["path"], line=r["line"], characters=r["size"], sha256=r["sha"],
                                   bindable=r["size"] <= 6000) for r in rows])


def collect_only(path, spec):
    """Check the settings of one connection against this project without reading or saving anything."""
    cfg = config(path)
    collect.validate(dict(cfg, collections=[*(s for s in cfg.get("collections", []) if s["id"] != spec["id"]), spec]))


def connect_collection(path, spec, preview=False, getter=None):
    """Read the collection once before saving it, so that mistakes surface now and not at sync time."""
    path = Path(path).resolve()
    raw = path.read_bytes()
    document = json.loads(raw)
    document.setdefault("collections", []).append(spec)
    cfg = config(path)
    collect.validate(dict(cfg, collections=document["collections"]))
    changed, _, _, status = collect.pull(spec, None, {}, getter or collect.connectors.request, time.time())
    kinds, skipped = Counter(v["kind"] for v in changed), Counter(v["skipped"] for v in changed if v["skipped"])
    result = dict(id=spec["id"], provider=spec["provider"], items=len(changed), kinds=dict(kinds), skipped=dict(skipped),
                  sample=[dict(id=v["id"], title=v["title"]) for v in changed[:5]], requests=status["requests"], added=False)
    if preview:
        return result
    save(path, raw, document)
    return dict(result, added=True, next="Run sync. Connected records support discovery. A reviewed rule still decides what governs.")


def disconnect(path, name):
    """Forget one connection. Its pages leave the index on the next sync."""
    path = Path(path).resolve()
    raw = path.read_bytes()
    document, cfg = json.loads(raw), config(path)
    kept = [s for s in document.get("collections", []) if s["id"] != name]
    if len(kept) == len(document.get("collections", [])):
        raise ValueError("No connection with that name")
    spec = next(s for s in cfg["collections"] if s["id"] == name)
    bound = sorted({r["field"] for r in cfg.get("rules", []) if r["source"].startswith(name+"-") or any(
        collect.covers(dict(cfg, collections=[spec]), t, "ticket") for t in r["tickets"])})
    if bound:
        raise ValueError("These approved rules still need this connection: "+", ".join(bound[:8]))
    document["collections"] = kept
    save(path, raw, document)
    return dict(id=name, removed=True, next="Run sync to remove its pages from the index.")
