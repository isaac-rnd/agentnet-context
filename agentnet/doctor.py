"""Check one live connection end to end. The report holds counts and outcomes, never tokens, names or text."""
import http.client
import time

from . import collect, connectors, discover
from .connectors import Notice

SCHEME = dict(confluence="Basic or Bearer", jira="Basic or Bearer", guru="Basic", bitbucket="Basic or Bearer")
GHOST = {"confluence": "1", "jira": "1", "github": "999999999", "gitlab": "issue:999999999", "guru": "00000000-0000-4000-8000-000000000000",
         "bitbucket": "999999999"}


def examine(spec, getter=None):
    """Run every check in order. A failed step explains itself and stops those that depend on it."""
    getter, report, pace = getter or connectors.request, [], []

    def watched(host, path, headers):
        begun = time.monotonic()
        try:
            reply = getter(host, path, headers)
        finally:
            pace.append(time.monotonic()-begun)
        facts.update(getattr(reply, "facts", None) or {})
        return reply

    def check(name, work):
        begun = len(pace)
        try:
            outcome, detail = "ok", work()
        except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError, AttributeError) as error:
            # Only fixed messages of our own, a status code or the name of the exception.
            outcome = "failed"
            detail = str(error)[:200] if isinstance(error, Notice) else type(error).__name__
        report.append(dict(check=name, result=outcome, detail=detail, requests=len(pace)-begun))
        return outcome == "ok"

    facts, provider, state = {}, spec["provider"], {}

    def token():
        if not spec.get("auth_env"):
            return "No token. Public data only"
        wanted = SCHEME.get(provider, "Bearer").split(" or ")
        if connectors.credential(spec["auth_env"]).split()[0].title() not in wanted:
            raise Notice(f"This service needs {' or '.join(wanted)} before the credential")
        return "Present, and the format is right"

    def choose():
        rows, complete = discover.choices(spec, watched)
        picked = all(any(str(r["settings"].get(k)).casefold() == str(spec[k]).casefold() for r in rows) for k in collect.NEEDS.get(provider, ()))
        return f"{len(rows)}{'' if complete else '+'} to choose from" + ("" if picked else ". The selected one is not among them")

    def read():
        state["changed"], _, state["mark"], status = collect.pull(spec, None, {}, watched, time.time())
        if not state["changed"]:
            raise Notice("Nothing was listed. It is empty, or the token may not see its items")
        return f"{len(state['changed'])} items, {status['status']}"

    def parse():
        rows = state["changed"]
        texts = [r for r in rows if r["text"]]
        if not texts:
            raise Notice("No item had readable text")
        skipped = {k: sum(r["skipped"] == k for r in rows) for k in ("sensitive", "oversize", "empty")}
        return dict(readable=len(texts), typical_characters=sorted(len(r["text"]) for r in texts)[len(texts)//2],
                    with_links=sum(bool(r["refs"]) for r in rows), with_notes=sum(bool(r["notes"]) for r in rows), **skipped)

    def delta():
        known = {r["remote"]: dict(remote=r["remote"], id=r["id"], version=r["version"]) for r in state["changed"]}
        changed, removed, _, status = collect.pull(spec, state["mark"], known, watched, time.time())
        return f"{len(changed)} changed and {len(removed)} removed in {status['requests']} requests"

    def deletion():
        source, first = collect.TYPES[provider](spec, watched), state["changed"][0]
        if provider == "confluence":
            source.space = str(source.space_id())
        if not source.exists(dict(remote=first["remote"], id=first["id"])) and not first["remote"].startswith("wiki:"):
            raise Notice("An existing item was reported as missing")
        try:
            gone = not source.exists(dict(remote=GHOST[provider], id="X-0"))
        except connectors.RemoteError as error:
            gone = error.status in collect.GONE and not error.limited
        if not gone:
            raise Notice("A missing item was reported as present")
        return "Existing and missing items are told apart"

    good = check("token", token)
    if good and spec.get("auth_env"):
        check("choices", choose)
    if good and check("listing", read):
        check("parsing", parse)
        check("second sync", delta)
        check("deletion", deletion)
    wide = [s for s in (x.strip() for x in facts.get("scopes", "").split(",")) if s and not s.startswith("read:")]
    return dict(provider=provider, ok=all(r["result"] == "ok" for r in report), checks=report,
                requests=len(pace), slowest_seconds=round(max(pace, default=0), 1), **({"service": facts} if facts else {}),
                **({"warning": f"This token can also change things ({', '.join(wide)}). AgentNet only reads. Use a fine-grained token with read access"} if wide else {}))
