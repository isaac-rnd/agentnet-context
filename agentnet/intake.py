"""Add local documents to a private manifest and list the sections a rule can bind to."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import tempfile

from . import documents
from .scan import SENSITIVE_PATTERN
from .store import config, connect, require_fresh

TEXT = {".md", ".txt"}


def read(path):
    """Return indexed text and parser notes for one file, as the next sync would."""
    raw = path.read_bytes()
    if path.suffix.lower() in documents.CONVERTED:
        return documents.convert(path.name, raw)
    if path.suffix.lower() not in TEXT:
        raise ValueError("Supported files are .md, .txt, .html, .docx and .pdf")
    if len(raw) > documents.MAX_TEXT or b"\0" in raw:
        raise ValueError("Oversize or binary text file")
    return raw.decode("utf-8", errors="replace"), []


def outline(text):
    return [dict(section=s["path"], line=s["line"], characters=s["size"], sha256=s["sha"])
            for s in documents.sections(text)]


def add(path, file, name=None, kind="doc", preview=False):
    path, file = Path(path).resolve(), Path(file)
    if file.is_symlink() or not file.is_file():
        raise ValueError("Choose a regular file")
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
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".agentnet-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(document, indent=2, ensure_ascii=False)+"\n")
        # Validate the complete manifest before replacing the trusted one.
        config(temporary)
        os.chmod(temporary, path.stat().st_mode & 0o777)
        if path.read_bytes() != raw:
            raise ValueError("Manifest changed. Try again")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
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
        return dict(snapshot=state["snapshot"], id=source, sha256=state["versions"][origin],
                    notes=state.get("notes", {}).get(source, []),
                    sections=[dict(section=r["path"], line=r["line"], characters=r["size"], sha256=r["sha"],
                                   bindable=r["size"] <= 6000) for r in rows])
