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
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from threading import Lock, Thread
from urllib.parse import parse_qs

from .features import canonical
from .intake import save
from .proposals import bare, build_rule, propose, slug
from .store import config, connect, require_fresh, sync
from . import linking, notes, rulebook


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
        with closing(connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            for card in self.cards.values():
                linking.guess(db, cfg, card["checks"], card["source"])
            db.commit()
        self.waiting = found["waiting"]
        self.known = sorted({s["id"] for s in cfg.get("sources", []) if s["kind"] == "ticket"})

    def view(self):
        today = date.today()
        with closing(connect(self.path)) as db:
            db.execute("BEGIN")
            cfg = config(self.path)
            links = linking.waiting(db, cfg)
            place = lambda x: (x["source"], x["section"])
            rules = {(r["source"], r.get("section") or ""): r["field"] for r in cfg.get("rules", [])}
            shown = {place(c) for c in self.cards.values()}
            for x in links:
                if place(x) not in rules and place(x) not in shown:
                    card = bare(db, cfg, *place(x))
                    self.cards[card["id"]] = card
                    self.waiting += 1
                    shown.add(place(x))
            for card in self.cards.values():
                card["numbered"] = linking.numbered(db, card["source"], card["section"])
        return dict(reviewer=self.who, units=linking.UNITS, numbers=[dict(x, rule=rules[place(x)]) for x in links if place(x) in rules and place(x) not in shown],
                    waiting=self.waiting, today=today.isoformat(), until=today.replace(year=today.year+1, day=min(today.day, 28)).isoformat(),
                    tickets=self.known, proposals=[dict(c, links=[x for x in links if place(x) == (c["source"], c["section"])], field=slug(c["section"] or c.get("title") or c["source"])) for c in self.cards.values()])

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
                    rule = build_rule(card, request, self.who, links=linking.waiting(db, config(self.path), card["source"], card["section"]), db=db)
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
                    for x in request.get("links") or []:
                        linking.answer(db, x["id"], "right")
                    db.commit()
                    rulebook.refresh(self.path, rule["field"])
                    self.approved += 1
                    if text:
                        notes.write(self.path, config(self.path), text, self.who, dict(source=rule["source"], section=rule["section"], sha256=rule["sha256"]),
                                    request.get("share") is True)
                    for number in keep:
                        notes.change(self.path, number, True, self.who, reviewed=True)
            del self.cards[card["id"]]
            self.waiting -= 1
            return dict(done=request["action"], left=len(self.cards))


    def link(self, request):
        """Answer one suggested number. `right` adds it to the approved rule of that section."""
        if not isinstance(request, dict) or request.get("answer") not in ("right", "wrong") or not isinstance(request.get("id"), str):
            raise ValueError("Unknown answer")
        with self.lock, closing(connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            cfg = config(self.path)
            found = next((x for x in linking.waiting(db, cfg) if x["id"] == request["id"]), None)
            if not found:
                raise ValueError("This suggestion was already answered, or the page or code changed. Reload the page")
            if request["answer"] == "right":
                raw = self.path.read_bytes()
                document = json.loads(raw)
                rule = next((r for r in document.get("rules", []) if (r["source"], r.get("section")) == (found["source"], found["section"])), None)
                if not rule:
                    raise ValueError("Approve the rule first")
                team = next((r for r in cfg["rules"] if r["field"] == rule["field"] and r["source"] == rule["source"]), None)
                if team and rule["field"] in cfg["_shared"]:
                    # A colleague may have changed the shared rule since. Start from that one.
                    rule.update({k: team[k] for k in ("checks", "owner", "approved_by", "approved_at", "from", "until", "targets") if k in team})
                # A place that no longer exists is replaced by the new one for the same sentence.
                kept = [c for c in rule.get("checks", []) if c["quote"] != found["quote"] or not linking.measure(cfg, c).get("lost")]
                rule["checks"] = [*kept, linking.approved_check(found, request.get("unit") or "")]
                targets = [*rule.get("targets", []), *(t for t in linking.functions(db, found) if t not in rule.get("targets", []))]
                if targets:
                    rule["targets"] = targets[:20]
                # The older check of the same sentence is replaced by the linked number.
                if rule.get("check", {}).get("quote") == found["quote"]:
                    del rule["check"]
                save(self.path, raw, document)
                rulebook.refresh(self.path, rule["field"])
                self.approved += 1
            linking.answer(db, request["id"], request["answer"])
            db.commit()
            return dict(done=request["answer"])

    def number(self, request):
        """A person points at the number in the code."""
        done = linking.suggest(self.path, [request], self.who)[0]
        if done["status"] == "refused":
            raise ValueError(done["reason"])
        return done

    def withdraw(self, request):
        return withdraw(self.path, request.get("source"), request.get("section"), request.get("name"))


def withdraw(path, source, section, name):
    """Take back one approved rule. Its page and its notes stay."""
    raw = path.read_bytes()
    document = json.loads(raw)
    rules = document.get("rules", [])
    shared = (Path(config(path)["_root"])/rulebook.FOLDER/f"{name}.md").is_file()
    if shared and not any(r["field"] == name for r in rules):
        # A colleague approved it. Taking it back means removing the file that the team shares.
        return dict(withdrawn=name, **rulebook.unshare(path, name))
    hit = [r for r in rules if r["field"] == name and (source is None or (r["source"], r.get("section") or "") == (source, section or ""))]
    if len(hit) != 1:
        raise ValueError("No approved rule with this name" if not hit else "Several rules have this name. Withdraw it in agentnet app")
    document["rules"] = [r for r in rules if r is not hit[0]]
    save(path, raw, document)
    with closing(connect(path)) as db:
        # Its numbers wait for a person again, so that a later approval does not start from nothing.
        db.execute("UPDATE inbox SET answer='' WHERE answer='right' AND source=? AND section=?", (hit[0]["source"], hit[0].get("section", "")))
        db.commit()
    return dict(withdrawn=name, **(rulebook.unshare(path, name) if shared else {}), source=hit[0]["source"], section=hit[0].get("section", ""))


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
            if self.path.startswith("/api/numbers?") and self.trusted():
                query = parse_qs(self.path.partition("?")[2])
                one = lambda k: (query.get(k) or [""])[0]
                try:
                    found = linking.numbers(one("quote")[:linking.LONG])
                    result = dict(numbers=sorted(set(found)), places=linking.likely(session.path, one("quote")[:linking.LONG], float(one("number") or found[0]), one("q")[:120]))
                    return self.reply(200, canonical(result).encode())
                except (ValueError, IndexError):
                    return self.reply(400, b'{"error":"This sentence holds no number"}')
            self.reply(403, b'{"error":"Open the address printed in your terminal"}')

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if self.path not in ("/api/decide", "/api/link", "/api/number", "/api/finish") or not self.trusted():
                return self.reply(403, b'{"error":"Open the address printed in your terminal"}')
            if not re.fullmatch(r"\d{1,5}", size) or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.reply(400, b'{"error":"Unexpected request"}')
            body = self.rfile.read(int(size))
            if self.path == "/api/finish":
                self.reply(200, b'{"done":"finish"}')
                return Thread(target=self.server.shutdown, daemon=True).start()
            try:
                result, status = {"/api/decide": session.decide, "/api/link": session.link, "/api/number": session.number}[self.path](json.loads(body)), 200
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
