"""A local screen where a person approves or dismisses proposed rules.

It listens on loopback only, needs a one-time key and must be started from a terminal. There is no
MCP tool for it, so a connected agent cannot approve its own rules through AgentNet.
"""
from contextlib import closing
from datetime import date, datetime, timezone
import getpass
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import re
import secrets
import sqlite3
import sys
from threading import Lock, Thread

from .features import canonical
from .intake import save
from .proposals import build_rule, propose, slug
from .store import config, connect, require_fresh, sync
from . import notes


class Session:
    """Proposals are fixed when the screen opens. Each decision rechecks the stored section first."""
    def __init__(self, path, who, limit=100):
        from pathlib import Path
        if not isinstance(who, str) or not 2 <= len(who.strip()) <= 80 or "\n" in who:
            raise ValueError("Give the reviewer's name with --name")
        self.path, self.who, self.lock, self.approved = Path(path).resolve(), who.strip(), Lock(), 0
        with closing(connect(self.path)) as db:
            db.execute("BEGIN")
            cfg = config(self.path)
            if "access_file" in cfg:
                raise ValueError("Review rules in the workspace without an access grant")
            require_fresh(db, cfg)
            found = propose(db, cfg, limit)
            # A changed rule brings back the notes that were written for its earlier text.
            held, _ = notes.load(self.path, cfg)
            for card in found["proposals"]:
                card["notes"] = [{k: n[k] for k in ("id", "text", "by", "at")} for n in held if card.get("changed") and
                                 (n["about"].get("source"), n["about"].get("section")) == (card["source"], card["section"])]
        self.cards = {c["id"]: c for c in found["proposals"]}
        self.waiting = found["waiting"]
        self.known = sorted({s["id"] for s in cfg.get("sources", []) if s["kind"] == "ticket"})

    def view(self):
        today = date.today()
        return dict(reviewer=self.who, waiting=self.waiting, today=today.isoformat(), until=today.replace(year=today.year+1, day=min(today.day, 28)).isoformat(),
                    tickets=self.known, proposals=[dict(c, field=slug(c["section"] or c.get("title") or c["source"])) for c in self.cards.values()])

    def decide(self, request):
        if not isinstance(request, dict) or request.get("action") not in ("approve", "dismiss"):
            raise ValueError("Unknown action")
        with self.lock:
            card = self.cards.get(request.get("id"))
            if not card:
                raise ValueError("Already decided. Reload the page")
            with closing(connect(self.path)) as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT sha FROM section WHERE origin=? AND path=?", ("src/"+card["source"], card["section"])).fetchone()
                if not row or row[0] != card["sha256"]:
                    raise ValueError("This section changed after the screen opened. Start the review again")
                if request["action"] == "dismiss":
                    db.execute("INSERT OR REPLACE INTO verdict VALUES(?,?,?)", (card["id"], self.who, datetime.now(timezone.utc).isoformat()))
                    db.commit()
                else:
                    rule = build_rule(card, request, self.who)
                    text, keep = request.get("note") or "", request.get("keep") or []
                    if text:
                        text, _ = notes.check(text, self.who)
                    if not isinstance(keep, list) or not set(map(str, keep)) <= {n["id"] for n in card["notes"]}:
                        raise ValueError("Choose notes from this page")
                    raw = self.path.read_bytes()
                    document = json.loads(raw)
                    rules = document.setdefault("rules", [])
                    # A new review of the same section replaces the paused rule.
                    same = [r for r in rules if (r["source"], r.get("section")) == (rule["source"], rule["section"])]
                    if same and not card.get("changed"):
                        raise ValueError("This section already has a rule")
                    rules[:] = [r for r in rules if r not in same]
                    if any(r["field"] == rule["field"] and (set(r["tickets"]) & set(rule["tickets"]) or
                           set(r.get("targets", [])) & set(rule.get("targets", []))) for r in rules):
                        raise ValueError("Another rule with this name already covers the same code or ticket. Choose another name")
                    rules.append(rule)
                    save(self.path, raw, document)
                    self.approved += 1
                    if text:
                        notes.write(self.path, config(self.path), text, self.who, dict(source=rule["source"], section=rule["section"], sha256=rule["sha256"]),
                                    request.get("share") is True)
                    for number in keep:
                        notes.change(self.path, number, True, self.who, reviewed=True)
            del self.cards[card["id"]]
            self.waiting -= 1
            return dict(done=request["action"], left=len(self.cards))


def serve(session, port=0):
    """Return a running server and its private address."""
    key = secrets.token_urlsafe(24)
    read = lambda name: files("agentnet").joinpath(name).read_text("utf8")
    page = read("review.html").replace("/*REVIEW*/", read("review.js")).encode()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *args):
            pass

        def reply(self, status, body, kind="application/json"):
            self.send_response(status)
            for name, value in {"Content-Type": kind+"; charset=utf-8", "Content-Length": str(len(body)), "Cache-Control": "no-store",
                                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                                           "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def trusted(self):
            # The host check stops another site from reaching this screen through a rebound name.
            host = self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
            return host and hmac.compare_digest(self.headers.get("X-AgentNet-Key", "").encode(), key.encode())

        def do_GET(self):
            if self.path == "/" and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}":
                return self.reply(200, page, "text/html")
            if self.path == "/api/review" and self.trusted():
                return self.reply(200, canonical(session.view()).encode())
            self.reply(403, b'{"error":"Open the address printed in your terminal"}')

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if self.path not in ("/api/decide", "/api/finish") or not self.trusted():
                return self.reply(403, b'{"error":"Open the address printed in your terminal"}')
            if not re.fullmatch(r"\d{1,5}", size) or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.reply(400, b'{"error":"Unexpected request"}')
            body = self.rfile.read(int(size))
            if self.path == "/api/finish":
                self.reply(200, b'{"done":"finish"}')
                return Thread(target=self.server.shutdown, daemon=True).start()
            try:
                result, status = session.decide(json.loads(body)), 200
            except (ValueError, TypeError, KeyError) as error:
                result, status = dict(error=str(error) if isinstance(error, ValueError) else "Unexpected request"), 400
            except sqlite3.OperationalError:
                result, status = dict(error="The index is busy. Try again in a moment"), 503
            self.reply(status, canonical(result).encode())

    # One idle browser connection must not block the next request.
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    # The key stays in the fragment, which browsers never send to a server.
    return server, f"http://127.0.0.1:{server.server_port}/#{key}"


def run(path, who=None, browser=True, port=0):
    from .app import person, show
    person()
    session = Session(path, who or getpass.getuser())
    if not session.cards:
        return dict(approved=0, waiting=0, next="Nothing to review. Add or connect documents, then run sync.")
    server, address = serve(session, port)
    print(f"Review {len(session.cards)} proposals at\n  {address}\nPress Ctrl+C or choose Finish when you are done.", file=sys.stderr, flush=True)
    if browser:
        show(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    result = dict(approved=session.approved, left=len(session.cards))
    if session.approved:
        result["snapshot"] = sync(path)["snapshot"]
    return result
