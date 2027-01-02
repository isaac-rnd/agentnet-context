"""Incremental refresh plan for explicitly selected records. All state commits with the index."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlencode, urlsplit

from . import connectors
from .documents import REVISION
from .features import digest


def validate(spec):
    if "incremental" not in spec:
        return
    if type(spec["incremental"]) is not bool:
        raise ValueError("incremental must be boolean")
    if not spec["incremental"]:
        return
    if spec.get("provider") not in ("sharepoint", "github", "github_pr"):
        raise ValueError("Incremental feeds support SharePoint items and GitHub issues or PRs")
    if spec["kind"] not in ("doc", "discussion", "change"):
        raise ValueError("Keep tickets and governing policies on direct reads")
    if spec["provider"] == "sharepoint" and not spec.get("auth_env"):
        raise ValueError("A SharePoint feed needs auth_env")


def checked_link(url, base):
    if not isinstance(url, str) or len(url) > 8192 or any(ord(c) <= 32 for c in url):
        raise ValueError("Invalid delta URL")
    link = urlsplit(url)
    if (link.scheme != "https" or link.netloc != "graph.microsoft.com" or link.fragment
            or unquote(link.path) != unquote(base) or not link.query):
        raise ValueError("Delta link left the configured list")
    # Never forward the provider-controlled authority or path.
    return base + "?" + link.query


def sharepoint(base, previous, get):
    path = previous or base
    changes, seen = {}, set()
    for page in range(1, 101):
        if path in seen:
            raise ValueError("Repeated delta page")
        seen.add(path)
        response = get(path)
        if not isinstance(response, dict) or not isinstance(response.get("value"), list):
            raise ValueError("Invalid list response")
        for row in response["value"]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                raise ValueError("Missing list item ID")
            changes[row["id"]] = "deleted" in row or "@removed" in row
        nxt, end = response.get("@odata.nextLink"), response.get("@odata.deltaLink")
        if bool(nxt) == bool(end):
            raise ValueError("Incomplete delta sequence")
        path = checked_link(nxt or end, base)
        if end:
            return changes, path, page
    raise ValueError("Too many delta pages")


def github(base, previous, get):
    changes = {}
    newest = previous
    params = dict(state="all", sort="updated", direction="asc", per_page=100)
    if previous:
        stamp = datetime.fromisoformat(previous)
        params["since"] = (stamp - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    for page in range(1, 101):
        rows = get(base + "?" + urlencode(dict(params, page=page)))
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Invalid issue page")
        for row in rows:
            if type(row.get("number")) is not int:
                raise ValueError("Missing issue number")
            changes[str(row["number"])] = False
            stamp = datetime.fromisoformat(row["updated_at"])
            if stamp.tzinfo is None:
                raise ValueError("Missing timestamp offset")
            stamp = stamp.astimezone(timezone.utc).isoformat()
            newest = max(newest or stamp, stamp)
        if len(rows) < 100:
            return changes, newest, page
    raise ValueError("Issue reconciliation exceeds page limit")


def plan(cfg, old, getter, started, output, verified):
    groups = defaultdict(list)
    for spec in cfg.get("sources", []):
        if not spec.get("incremental"):
            continue
        host, path = connectors.endpoint(spec)
        if host == "graph.microsoft.com":
            base = path.split("/items/")[0] + "/items/delta"
        else:
            base = path.rsplit("/", 2)[0] + "/issues"
        groups[host, base, spec.get("auth_env")].append(spec)
    decisions = {}
    for (host, base, auth), selected in groups.items():
        headers = {"Accept":"application/json", "User-Agent":"AgentNet-Context/0.8"}
        if auth:
            headers["Authorization"] = connectors.credential(auth)
        if "permission_seconds" in cfg:
            connectors.verify_reader(selected[0], getter, headers, verified)
        binding = digest([host, base, headers, selected, cfg.get("_grant"), REVISION])
        prior = old.get("feeds", {}).get(binding, {}) if old.get("ready") else {}
        full = (not prior or started - prior["full_at"] >= cfg.get("fresh_seconds",900)
                or "permission_seconds" in cfg)
        previous = None if full else prior.get("cursor")
        fetch = sharepoint if host == "graph.microsoft.com" else github
        changed, cursor, pages = fetch(base, previous, lambda path: getter(host, path, dict(headers)))
        output[binding] = dict(cursor=cursor, full_at=started if full else prior["full_at"], pages=pages)
        for spec in selected:
            identifier = str(spec["item"] if fetch == sharepoint else spec["number"])
            if changed.get(identifier) or (full and identifier not in changed):
                action = "deleted"
            elif identifier in changed or full:
                action = "read"
            else:
                action = "reuse" if "src/"+spec["id"] in old["versions"] else "deleted"
            decisions[spec["id"]] = action
    return decisions
