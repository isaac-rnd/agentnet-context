"""One private page in the browser for sources, context, rules, notes and agents.

It listens on this computer only. The address printed in the terminal works once: the page exchanges its key for a
secret that only that page holds. Tokens typed here stay in memory and are never returned, logged or saved.
"""
from base64 import b64encode
import getpass
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import tempfile
from threading import Lock, Thread
import time
from urllib.parse import parse_qs, unquote, urlsplit
import webbrowser

from . import agents, collect, connectors, context, discover, documents, intake, linking, notes, review, rulebook
from .connectors import Notice
from .features import canonical
from .store import config, connect, state, sync

LARGEST = 8_000_000
# A token entered here must use a new, recognisable name, so that it can never replace PATH or another secret.
TOKEN = re.compile(r"[A-Z][A-Z0-9_]{0,40}_AUTH")
AGENT_SHELLS = ("CLAUDECODE", "CODEX_SANDBOX", "COPILOT_AGENT_SESSION_ID", "AI_AGENT")


class Busy(ValueError):
    """Another step is still running."""


def person():
    """Approving is a human step. This stops accidents, not a program that is determined to imitate a person."""
    if not (sys.stdin.isatty() and sys.stderr.isatty()) or any(os.environ.get(k) for k in AGENT_SHELLS):
        raise ValueError("Approval is a human step. Start this from your own terminal, outside an agent")


class App:
    def __init__(self, path, who, getter=None):
        self.path, self.who, self.getter = Path(path).resolve(), who, getter or connectors.request
        self.lock, self.job, self.last, self.previewed, self.review = Lock(), None, None, {}, None
        self.changed, self.approved = 0., 0
        self.root = Path(config(self.path)["_root"])

    # ---------- reading again
    def start(self, kind, work):
        with self.lock:
            if self.job:
                raise Busy("AgentNet is still reading. Try again when it has finished")
            self.job = job = dict(kind=kind, source="", requests=0, began=time.time())

        def run():
            try:
                work(job)
                self.last = dict(ok=True, kind=kind, at=time.time())
            except Exception as error:
                self.last = dict(ok=False, kind=kind, at=time.time(), error=explain(error)[1])
            finally:
                # Applying approvals keeps the open list, so that a person can go on with the next one.
                self.review, self.job = self.review if kind == "rules" else None, None
        Thread(target=run, daemon=True).start()
        return dict(job=kind)

    def read(self, local=False):
        bases = {collect.base(s): s["id"] for s in config(self.path).get("collections", [])}

        def work(job):
            def counted(host, path, headers):
                job["requests"] += 1
                job["source"] = next((name for (h, p), name in bases.items() if h == host and path.startswith(p)), job["source"])
                return self.getter(host, path, headers)
            if local:
                try:
                    return sync(self.path, local=True)
                except ValueError:
                    pass
            return sync(self.path, counted)
        return self.start("rules" if local else "read", work)

    def idle(self):
        if self.job:
            raise Busy("AgentNet is still reading. Try again when it has finished")

    def tend(self):
        """Apply approvals once a person pauses, and keep connected pages fresh while the page is open."""
        if self.job:
            return
        if self.changed and time.time()-self.changed > 1.5:
            self.changed = 0.
            self.read(local=True)
            return
        cfg = config(self.path)
        names = {s["auth_env"] for s in cfg.get("sources", [])+cfg.get("collections", []) if s.get("auth_env")}
        if not connectors.remote(cfg) or not all(self.held(n) for n in names):
            return
        with connect(self.path) as db:
            st = state(db)
        if st.get("ready") and time.time() > st["expires"]-120 and (not self.last or time.time()-self.last["at"] > 60):
            self.read()

    def held(self, name):
        return "this session" if name in connectors.SESSION else "environment" if os.environ.get(name, "").strip() else ""

    # ---------- what the page asks for
    def status(self, query=None, body=None):
        db = connect(self.path)
        try:
            st = state(db)
            count = lambda sql: db.execute(sql).fetchone()[0]
            suggested = count("SELECT count(*) FROM inbox WHERE answer='' AND who='agent'")
            size = dict(functions=count("SELECT count(*) FROM unit WHERE kind='symbol'"), tests=count("SELECT count(*) FROM unit WHERE kind='test'"),
                        sections=count("SELECT count(*) FROM section"), links=count("SELECT count(*) FROM link"))
        finally:
            db.close()
        job = self.job
        return dict(project=self.root.name, reviewer=self.who, ready=bool(st.get("ready")) and time.time() < st["expires"], size=size, last=self.last, skipped=st.get("skipped", 0), suggested=suggested,
                    job=dict(kind=job["kind"], source=job["source"], requests=job["requests"], seconds=int(time.time()-job["began"])) if job else None)

    def sources(self, query=None, body=None):
        cfg, found = config(self.path), collect.status(self.path)
        names = sorted({s["auth_env"] for s in cfg.get("sources", [])+cfg.get("collections", []) if s.get("auth_env")})
        place = {s["id"]: s for s in cfg.get("collections", [])}
        where = lambda s: " / ".join(str(s[k]) for k in ("owner", "repo", "space", "project", "collection") if s.get(k))
        return dict(connections=[dict(c, where=where(place[c["id"]])) for c in found["collections"]],
                    files=[dict(id=s["id"], kind=s["kind"], name=Path(s["path"]).name, copy=Path(s["path"]).parts[:1] == ("documents",)) for s in cfg.get("sources", []) if "path" in s and not s["id"].startswith(rulebook.SOURCE)],
                    records=[dict(id=s["id"], provider=s["provider"]) for s in cfg.get("sources", []) if "provider" in s],
                    tokens=[dict(name=n, where=self.held(n)) for n in names])

    def token(self, query, body):
        name, secret, email = body["name"], body["token"], body.get("email") or ""
        if not TOKEN.fullmatch(name):
            raise Notice("End the name with _AUTH and use capital letters, such as ATLAS_AUTH")
        if os.environ.get(name):
            raise Notice(f"{name} is already set in your terminal")
        if not isinstance(secret, str) or not re.fullmatch(r"[!-~]{4,4000}", secret) or not re.fullmatch(r"[!-9;-~]{0,200}", email):
            raise Notice("Paste the token on one line, without spaces")
        connectors.SESSION[name] = "Basic "+b64encode(f"{email}:{secret}".encode()).decode() if email else "Bearer "+secret
        return dict(name=name, where="this session")

    def spec(self, body):
        """Only known settings with plain values. The rest is checked by the connector itself."""
        given = body["settings"]
        allowed = {"provider", "auth_env", "limit", "host", "tenant", "cloud_id", "space", "project", "owner", "repo", "collection", "id"}
        if not isinstance(given, dict) or not set(given) <= allowed or given.get("provider") not in collect.TYPES:
            raise Notice("Choose one of the listed services")
        return {k: v for k, v in given.items() if v not in ("", None)}

    def choices(self, query, body):
        rows, complete = discover.choices(self.spec(body), self.getter)
        return dict(choices=rows, complete=complete)

    def preview(self, query, body):
        self.idle()
        spec = self.spec(body)
        found = intake.connect_collection(self.path, spec, True, self.getter)
        ticket = secrets.token_hex(8)
        self.previewed = {ticket: (time.time(), spec)}
        return dict(found, ticket=ticket)

    def connect(self, query, body):
        """Only what this page previewed a moment ago can be connected."""
        self.idle()
        at, spec = self.previewed.pop(body["ticket"], (0, None))
        if not spec or time.time()-at > 600:
            raise Notice("Look at the preview again before connecting")
        raw = self.path.read_bytes()
        document = json.loads(raw)
        document.setdefault("collections", []).append(spec)
        intake.save(self.path, raw, document)
        return dict(id=spec["id"], **self.read())

    def disconnect(self, query, body):
        self.idle()
        return dict(intake.disconnect(self.path, body["id"]), **self.read())

    def files(self, query, body, name=""):
        """Keep a private copy of a dropped file, because a browser gives its content and not its place."""
        self.idle()
        stem, suffix = Path(name.replace("\\", "/")).stem, Path(name.replace("\\", "/")).suffix.lower()
        key = re.sub(r"[^\w]+", "-", stem).strip("-_")[:60]
        if suffix not in {*documents.CONVERTED, *intake.TEXT} or not key:
            raise Notice("Drop a Word (.docx), PDF, HTML, Markdown or text file. Save older Word files as .docx, and slides or sheets as PDF")
        folder = self.path.parent/"documents"
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink():
            raise Notice("The documents folder must be a regular folder")
        # policy.docx and policy.html are two sources. A browser user cannot choose an ID.
        sources = config(self.path).get("sources", [])
        mine = next((s["id"] for s in sources if "path" in s and (self.path.parent/s["path"]).resolve() == (folder/(key+suffix)).resolve()), None)
        stem, used = key, {s["id"].casefold() for s in sources}
        for n in range(1, 50):
            if mine or key.casefold() not in used:
                break
            key = f"{stem}-{suffix[1:]}" + (f"-{n}" if n > 1 else "")
            mine = next((s["id"] for s in sources if "path" in s and (self.path.parent/s["path"]).resolve() == (folder/(key+suffix)).resolve()), None)
        handle, temporary = tempfile.mkstemp(dir=folder, prefix=".new-", suffix=suffix)
        target = folder/(key+suffix)
        try:
            with os.fdopen(handle, "wb") as f:
                f.write(body)
            again = any("path" in s and (self.path.parent/s["path"]).resolve() == target.resolve() for s in config(self.path).get("sources", []))
            if again:
                text, _ = intake.read(Path(temporary))
                if not text.strip() or intake.SENSITIVE_PATTERN.search(text):
                    raise Notice("This file has no readable text, or looks like it holds a password")
                os.replace(temporary, target)
                return dict(id=key, replaced=True, **self.read())
            found = intake.add(self.path, Path(temporary), key, "doc", preview=True)
            os.replace(temporary, target)
            try:
                intake.add(self.path, target, key)
            except ValueError:
                target.unlink(missing_ok=True)
                raise
        finally:
            Path(temporary).unlink(missing_ok=True)
        return dict(id=key, replaced=False, sections=len(found["sections"]), notes=found["notes"], **self.read())

    def again(self, query, body):
        return self.read()

    def picture(self, query, body=None):
        one = lambda k: (query.get(k) or [""])[0]
        return context.picture(self.path, one("focus") or None, one("q"))

    def record(self, query, body=None):
        return context.record(self.path, (query.get("id") or [""])[0])

    def rules(self, query=None, body=None):
        cfg = config(self.path)
        if self.review is None and not self.job:
            self.review = review.Session(self.path, self.who)
        db = connect(self.path)
        try:
            rows = context.rules(db, cfg, state(db))
        finally:
            db.close()
        view = self.review.view() if self.review else dict(proposals=[], waiting=0)
        return dict(view, rules=rows)

    def decide(self, query, body):
        self.idle()
        if not self.review:
            raise Notice("The list changed. Open Rules again")
        before = self.review.approved
        done = self.review.decide(body)
        if self.review.approved > before:
            self.changed = time.time()
            self.approved += 1
            print(f"  Approved by {self.who}: {body.get('field')}", file=sys.stderr, flush=True)
        return done

    def link(self, query, body):
        self.idle()
        if not self.review:
            raise Notice("The list changed. Open Rules again")
        done = self.review.link(body)
        if done["done"] == "right":
            self.changed = time.time()
            self.approved += 1
            print(f"  Linked by {self.who}", file=sys.stderr, flush=True)
        return done

    def number(self, query, body):
        self.idle()
        if not self.review:
            raise Notice("The list changed. Open Rules again")
        return self.review.number(body)

    def numbers(self, query, body=None):
        """Places in the code that a person may mean for one sentence."""
        one = lambda k: (query.get(k) or [""])[0]
        quote = one("quote")[:linking.LONG]
        found = linking.numbers(quote)
        if not found:
            raise Notice("This sentence holds no number")
        page = float(one("number") or found[0])
        return dict(numbers=sorted(set(found)), places=linking.likely(self.path, quote, page, one("q")[:120]))

    def withdraw(self, query, body):
        self.idle()
        done = review.withdraw(self.path, body.get("source"), body.get("section"), body["name"])
        self.approved += 1
        print(f"  Withdrawn by {self.who}: {done['withdrawn']}", file=sys.stderr, flush=True)
        return dict(done, **self.read())

    def share(self, query, body):
        """Write a rule into the repository, or remove it there. The page asks first, because every reader of the repository will see it."""
        self.idle()
        done = rulebook.unshare(self.path, body["name"]) if body.get("stop") is True else rulebook.share(self.path, body["name"], body.get("private") is True)
        self.changed = time.time()
        print(f"  {'Shared' if 'shared' in done else 'No longer shared'} by {self.who}: {body['name']}", file=sys.stderr, flush=True)
        return done

    def whatif(self, query, body=None):
        value = float((query.get("value") or [""])[0])
        return rulebook.whatif(self.path, (query.get("name") or [""])[0], int(value) if value.is_integer() else value)

    def book(self, query=None, body=None):
        return dict(name=f"{self.root.name}-rulebook.html", html=rulebook.page(self.path))

    def notes(self, query=None, body=None):
        return notes.listing(self.path)

    def agents(self, query=None, body=None):
        if not body:
            return agents.manage("status", (), self.root)
        self.idle()
        if body.get("client") not in agents.NAMES:
            raise Notice("Choose Claude Code, Codex or GitHub Copilot")
        return agents.manage("add", [body["client"]], self.root)


READ = {"state": App.status, "sources": App.sources, "context": App.picture, "record": App.record, "rules": App.rules, "numbers": App.numbers, "whatif": App.whatif, "rulebook": App.book, "notes": App.notes, "agents": App.agents}
WRITE = {"token": App.token, "choices": App.choices, "preview": App.preview, "connect": App.connect, "disconnect": App.disconnect, "sync": App.again,
         "decide": App.decide, "link": App.link, "number": App.number, "withdraw": App.withdraw, "share": App.share, "agents": App.agents}


def explain(error):
    """Status and words for one failure. Text of an unknown error may quote a token or a page, so only its type is shown."""
    if isinstance(error, Busy):
        return 409, str(error)
    if isinstance(error, sqlite3.OperationalError):
        return 503, "The index is busy. Try again in a moment"
    if isinstance(error, (ConnectionError, TimeoutError, OSError)) and not isinstance(error, FileNotFoundError):
        return 400, "The service could not be reached. Check the connection and the name"
    if isinstance(error, ValueError) and type(error).__module__.startswith("agentnet") or type(error) is ValueError and not re.search(r"invalid literal|Invalid header|codec|JSON", str(error)):
        return 400, str(error)[:300]
    return 400, f"Unexpected answer ({type(error).__name__})"


def page(nonce):
    read = lambda name: files("agentnet").joinpath(name).read_text("utf8")
    return read("app.html").replace("/*REVIEW*/", read("review.js")).replace("@NONCE@", nonce).encode()


def serve(app, port=0):
    """Return a running server and a function that makes a new one-time address."""
    held = dict(link=None, secret=None)

    def address():
        # A new address ends the earlier page, so a copied one stops working.
        held.update(link=secrets.token_urlsafe(24), secret=None)
        return f"http://127.0.0.1:{server.server_port}/#{held['link']}"

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(20)

        def log_message(self, *args):
            pass

        def reply(self, status, body, kind="application/json", nonce=""):
            self.send_response(status)
            script = f"script-src 'nonce-{nonce}'; " if nonce else ""
            for name, value in {"Content-Type": kind+"; charset=utf-8", "Content-Length": str(len(body)), "Cache-Control": "no-store",
                                "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                                "Cross-Origin-Resource-Policy": "same-origin",
                                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "+script+
                                                           "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"}.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def refuse(self, status=403, text="Open the address printed in your terminal"):
            self.close_connection = True
            self.reply(status, canonical(dict(error=text)).encode())

        def local(self):
            """The exact host stops another site from reaching this page through a rebound name."""
            here = f"127.0.0.1:{self.server.server_port}"
            return (self.headers.get("Host") == here and self.headers.get("Origin", "http://"+here) == "http://"+here
                    and self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none"))

        def knows(self, kind):
            given = self.headers.get("X-AgentNet-Key", "")
            return bool(held[kind]) and hmac.compare_digest(given.encode(), held[kind].encode())

        def answer(self, work, *args):
            try:
                return self.reply(200, canonical(work(app, *args)).encode())
            except (KeyError, TypeError, AttributeError):
                return self.refuse(400, "Unexpected request")
            except Exception as error:
                return self.refuse(*explain(error))

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/" and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}":
                nonce = secrets.token_urlsafe(16)
                return self.reply(200, page(nonce), "text/html", nonce)
            work = READ.get(url.path.removeprefix("/api/"))
            if not work or not url.path.startswith("/api/") or not self.local() or not self.knows("secret"):
                return self.refuse()
            self.answer(work, parse_qs(url.query))

        def do_POST(self):
            name, size = urlsplit(self.path).path.removeprefix("/api/"), self.headers.get("Content-Length", "")
            if not self.path.startswith("/api/") or not self.local():
                return self.refuse()
            if name == "open":
                if not self.knows("link"):
                    return self.refuse(403, "This address was already used. Press Enter in your terminal for a new one")
                held.update(link=None, secret=secrets.token_urlsafe(32))
                return self.reply(200, canonical(dict(secret=held["secret"])).encode())
            if not self.knows("secret"):
                return self.refuse()
            if not re.fullmatch(r"\d{1,7}", size) or int(size) > (LARGEST if name == "files" else 60_000):
                return self.refuse(413, "This is too large. A file can be up to 8 MB")
            body = self.rfile.read(int(size))
            if name == "files":
                return self.answer(App.files, {}, body, unquote(self.headers.get("X-File-Name", ""))[:300])
            if name == "finish":
                self.reply(200, b'{"done":true}')
                return Thread(target=self.server.shutdown, daemon=True).start()
            if name not in WRITE or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.refuse(400, "Unexpected request")
            try:
                body = json.loads(body)
            except ValueError:
                return self.refuse(400, "Unexpected request")
            self.answer(WRITE[name], {}, body)

    class Server(ThreadingHTTPServer):
        daemon_threads = True

    server = Server(("127.0.0.1", port), Handler)
    return server, address


def show(address):
    """Open the browser through a private file, because program arguments are visible to other users of this computer."""
    handle, name = tempfile.mkstemp(prefix="agentnet-", suffix=".html")
    with os.fdopen(handle, "w") as f:
        f.write(f'<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>AgentNet</title><meta http-equiv="refresh" content="0;url={address}"><p>Opening AgentNet.')
    webbrowser.open(Path(name).as_uri())

    def forget():
        time.sleep(20)
        Path(name).unlink(missing_ok=True)
    Thread(target=forget, daemon=True).start()
    return name


def run(path, who=None, browser=True, port=0):
    person()
    app = App(path, who or getpass.getuser())
    server, address = serve(app, port)
    opened = []
    print(f"AgentNet is open at\n  {(first := address())}\nThis address works once. Press Enter here for a new one, or Ctrl+C to close AgentNet.", file=sys.stderr, flush=True)
    if browser:
        opened.append(show(first))

    def listen():
        for _ in sys.stdin:
            print(f"  {address()}", file=sys.stderr, flush=True)

    def tend():
        while True:
            time.sleep(1)
            try:
                app.tend()
            except Exception:
                time.sleep(5)
    for work in (listen, tend):
        Thread(target=work, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        for name in opened:
            Path(name).unlink(missing_ok=True)
        connectors.SESSION.clear()
    if app.changed:
        sync(path, local=True)
    return dict(approved=app.approved, closed=True)
