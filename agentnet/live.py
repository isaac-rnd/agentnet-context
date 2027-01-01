"""Find the project for a folder and keep its index current while an agent works."""
from contextlib import closing
import os
from pathlib import Path
import subprocess
import time

from .connectors import remote
from .onboard import workspace
from .scan import git
from .store import config, connect, require_fresh, state, sync

PAUSE = 30
_failed = {}


def locate(folder="."):
    """Return (root, manifest, notice) for an onboarded checkout, or None."""
    try:
        root, path = workspace(folder)
        if path.is_file():
            return root, path, ""
        # A linked worktree can use the rules of its main checkout.
        common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())
        if common.name == ".git" and common.parent.resolve() != root:
            main, path = workspace(common.parent)
            if path.is_file():
                return main, path, (f" This folder is a linked worktree. Rules are current, but code excerpts, lines and checks describe the main "
                                    f"checkout at {main}. Read files here before editing, and do not expect a check to change after your edit.")
    except (ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def ensure(path):
    """Make the index current before an answer.

    Local edits are read again without any network access. Connected pages are fetched only when they
    expired and every credential is present, because a sync without a credential would drop them.
    """
    cfg, problem = config(path), "Another refresh is running. Try again in a moment."
    for attempt in range(12):
        try:
            with closing(connect(path)) as db:
                require_fresh(db, cfg)
                return
        except ValueError:
            pass
        with closing(connect(path)) as db:
            st = state(db)
        until = st.get("local_until")
        if until is not None and time.time() >= until:
            raise ValueError("Access to this project was suspended by its operator.")
        if remote(cfg) and (not st.get("ready") or time.time() >= st["expires"]):
            # A sync that is running marks the index unavailable, so give it time first.
            if st.get("expires", 0) > time.time() and attempt < 10:
                time.sleep(.5)
                continue
            names = {s["auth_env"] for s in cfg.get("sources", [])+cfg.get("collections", []) if s.get("auth_env")}
            again = f"Connected pages are out of date. Ask the user to run: agentnet -p {cfg['_root']} sync"
            if not all(os.environ.get(n) for n in names) or time.monotonic()-_failed.get(path, -PAUSE) < PAUSE:
                raise ValueError(again)
            try:
                sync(path)
            except Exception:
                _failed[path] = time.monotonic()
                raise ValueError(again) from None
            continue
        try:
            sync(path, local=True)
        except ValueError as error:
            problem = str(error)
            time.sleep(.2)
        cfg = config(path)
    raise ValueError(problem)
