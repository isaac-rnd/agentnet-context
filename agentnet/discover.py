"""List what a token can read, so that a person picks from a list. Names only, nothing is stored."""
from urllib.parse import parse_qs, quote, urlsplit

from . import collect, connectors
from .connectors import Notice
from .features import canonical

CAP = 500


def reader(spec, getter=None):
    """Requests for one service. Hosts are fixed here or come from the trusted settings."""
    provider, getter = spec["provider"], getter or connectors.request
    if provider in ("confluence", "jira"):
        host, path = connectors.atlassian(spec)
        path += "/wiki/api/v2" if provider == "confluence" else "/rest/api/3"
    elif provider == "gitlab":
        host, path = collect.base(dict(spec, project="0"))[0], "/api/v4"
    else:
        host, path = {"github": ("api.github.com", ""), "guru": ("api.getguru.com", "/api/v1"), "bitbucket": ("api.bitbucket.org", "/2.0"),
                      "slack": ("slack.com", "/api"), "teams": ("graph.microsoft.com", "/v1.0"), "sharepoint": ("graph.microsoft.com", "/v1.0")}[provider]
    headers = {"Accept": "application/json", "User-Agent": "AgentNet-Context/1.5", **connectors.VERSION.get(provider, {})}
    if spec.get("auth_env"):
        headers["Authorization"] = connectors.credential(spec["auth_env"])

    def get(route, **params):
        reply = getter(host, path+route+("?"+collect.urlencode(params, doseq=True) if params else ""), dict(headers))
        if provider == "slack" and not reply.get("ok"):
            raise Notice("Slack API error " + "".join(c for c in str(reply.get("error")) if c.isalpha() or c == "_")[:40])
        return reply
    return get


def after(link, name):
    """Take one opaque value from a next link. The link itself is never followed."""
    return (parse_qs(urlsplit(link or "").query).get(name) or [None])[0]


def pages(get, route, rows, following, cut, **params):
    """Read a list to its end. `cut` receives a mark when entries are left unread."""
    out, seen, more = [], set(), {}
    while True:
        if len(out) >= CAP:
            cut.append(route)
            break
        reply = get(route, **params, **more)
        out.extend(reply if isinstance(reply, list) else reply.get(rows) or [])
        more = following(reply) or {}
        mark = canonical(more)
        if not more:
            break
        if mark in seen:
            cut.append(route)
            break
        seen.add(mark)
    return out


def numbered(size):
    at = [1]

    def step(reply):
        at[0] += 1
        return {"page": at[0]} if len(reply) == size else None
    return step


def cursor(name, pick):
    """Continue with one named token for as long as the service gives one."""
    return lambda reply: {name: value} if (value := pick(reply)) else None


def choices(spec, getter=None):
    """Return (rows, complete). Each row holds the settings that `connect` needs."""
    get, provider, cut = reader(spec, getter), spec["provider"], []

    def one(reply):
        """A list that this tool reads in one request."""
        if reply.get("@odata.nextLink"):
            cut.append("more")
        return reply["value"]
    row = lambda name, detail="", **settings: dict(name=" ".join(str(name).split())[:120], detail=" ".join(str(detail or "").split())[:80], settings=settings)
    if provider == "confluence":
        found = [row(s.get("name") or s["key"], "personal space" if s["key"].startswith("~") else s["key"], space=s["key"]) for s in pages(
            get, "/spaces", "results", cursor("cursor", lambda r: after((r.get("_links") or {}).get("next"), "cursor")), cut, limit=250, status="current")]
        # A team looks for its own space first.
        found.sort(key=lambda r: r["settings"]["space"].startswith("~"))
    elif provider == "jira":
        found = [row(p["name"], p["key"], project=p["key"]) for p in pages(
            get, "/project/search", "values", lambda r: None if r.get("isLast", True) or not r.get("values") else {"startAt": r["startAt"]+len(r["values"])}, cut,
            maxResults=50, orderBy="key")]
    elif provider == "github":
        found = [row(r["full_name"], "private" if r.get("private") else "public", owner=r["owner"]["login"], repo=r["name"]) for r in pages(
            get, "/user/repos", "", numbered(100), cut, per_page=100, sort="pushed") if r.get("has_issues", True)]
    elif provider == "gitlab":
        found = [row(p["path_with_namespace"], p.get("visibility"), project=p["path_with_namespace"]) for p in pages(
            get, "/projects", "", numbered(100), cut, per_page=100, membership="true", simple="true", archived="false", order_by="last_activity_at")]
    elif provider == "guru":
        found = [row(c["name"], collection=c["id"]) for c in get("/collections")]
    elif provider == "bitbucket":
        follow = cursor("page", lambda r: after(r.get("next"), "page"))
        spaces = [w["workspace"]["slug"] for w in pages(get, "/user/workspaces", "values", follow, cut, pagelen=100)]
        found = [row(r["full_name"], "private" if r.get("is_private") else "public", owner=w, repo=r["slug"]) for w in spaces for r in pages(
            get, f"/repositories/{quote(w, safe='')}", "values", follow, cut, pagelen=100, role="member", sort="-updated_on")]
    elif provider == "slack":
        found = [row("#"+c["name"], "private" if c.get("is_private") else "public", channel=c["id"]) for c in pages(
            get, "/users.conversations", "channels", cursor("cursor", lambda r: (r.get("response_metadata") or {}).get("next_cursor")), cut,
            types="public_channel,private_channel", exclude_archived="true", limit=200)]
    elif provider == "teams":
        found = [row(f"{t['displayName']} / {c['displayName']}", c.get("membershipType"), team=t["id"], channel=c["id"])
                 for t in one(get("/me/joinedTeams")) for c in one(get(f"/teams/{quote(t['id'], safe='')}/channels"))]
    else:
        found = [row(s.get("displayName") or s["name"], urlsplit(s.get("webUrl") or "").path, site=s["id"]) for s in one(get("/sites", search="*"))]
    return found[:CAP], not cut and len(found) <= CAP
