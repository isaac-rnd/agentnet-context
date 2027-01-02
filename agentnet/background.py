"""Coalesced workspace refreshes. HTTP input may only wake the trusted sync loop."""
from collections import deque
from contextlib import contextmanager
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sys
from threading import Event, Thread
import time

from .features import canonical
from .scan import SKIP, EXTENSIONS
from .store import config, sync


@contextmanager
def listener(port, wake, key):
    if len(key) < 32:
        raise ValueError("Set AGENTNET_WEBHOOK_SECRET to at least 32 random bytes")
    recent = deque(maxlen=256)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/hooks/github":
                return self.send_error(404)
            size = self.headers.get("Content-Length", "")
            if ("Transfer-Encoding" in self.headers or not size.isdecimal() or len(size) > 7
                    or not 0 < int(size) <= 1_000_000):
                return self.send_error(413)
            body = self.rfile.read(int(size))
            signature = "sha256=" + hmac.digest(key, body, "sha256").hex()
            supplied = self.headers.get("X-Hub-Signature-256", "")
            if len(body) != int(size) or not supplied.isascii() or not hmac.compare_digest(signature, supplied):
                return self.send_error(403)
            try:
                obj = json.loads(body)
                if not isinstance(obj, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                return self.send_error(400)
            event = self.headers.get("X-GitHub-Event")
            if signature in recent or event not in ("issues", "pull_request", "push"):
                self.send_response(204)
            else:
                recent.append(signature)
                wake.set()
                self.send_response(202)
            self.end_headers()

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def file_signals(path, cfg, wake, stopped, ready):
    from watchfiles import watch
    base = Path(cfg["_base"])
    roots = [Path(cfg["_root"]), *((base / v).resolve() for v in cfg.get("repositories", {}).values())]
    records = {path.resolve()}
    records.update((base / s["path"]).resolve() for s in cfg.get("sources", []) if "path" in s and "_text" not in s)
    records.update((base / cfg[k]).resolve() for k in ("encoder_file", "access_file") if k in cfg)

    def selected(change, name):
        file = Path(name)
        if file in records:
            return True
        for root in roots:
            if file.is_relative_to(root):
                rel = file.relative_to(root)
                if rel.as_posix() in (".git/HEAD", ".git/index") or rel.as_posix().startswith(".git/refs/heads/"):
                    return True
                return (not set(rel.parts).intersection(SKIP)
                        and (file.suffix.lower() in EXTENSIONS or not file.suffix))
        return False

    directories = set(roots) | {r.parent for r in records}
    minimal = [p for p in directories if not any(a in directories for a in p.parents)]
    try:
        for changes in watch(*minimal, watch_filter=selected, debounce=350, step=75,
                             stop_event=stopped, yield_on_timeout=True, rust_timeout=250):
            ready.set()
            if changes:
                wake.set()
    finally:
        wake.set()


def run(path, interval, events, port, stop=None):
    from contextlib import ExitStack
    if interval < 30:
        raise ValueError("Choose an interval of at least 30 seconds")
    stop = stop or Event()
    wake, ready = Event(), Event()
    cfg = config(path)
    with ExitStack() as stack:
        if port is not None:
            if not 1 <= port <= 65535:
                raise ValueError("Choose a valid webhook port")
            stack.enter_context(listener(port, wake, os.environ.get("AGENTNET_WEBHOOK_SECRET","").encode()))
        if events:
            import watchfiles  # fail early if the optional extra is missing
            watcher = Thread(target=file_signals, args=(path,cfg,wake,stop,ready), daemon=True)
            watcher.start()
            stack.callback(watcher.join, 3)
            stack.callback(stop.set)
            ready.wait(2)
        deadline = 0
        while not stop.is_set():
            if events and not watcher.is_alive():
                raise ValueError("Filesystem watcher stopped. Check directories and restart.")
            if time.monotonic() >= deadline or wake.is_set():
                if wake.is_set():
                    stop.wait(0.3)
                wake.clear()
                if stop.is_set():
                    break
                try:
                    result = sync(path)
                    print(canonical(result), flush=True)
                except Exception as error:
                    print("Refresh failed:", type(error).__name__, file=sys.stderr, flush=True)
                deadline = time.monotonic() + interval
            wake.wait(max(0, min(0.5, deadline - time.monotonic())))
