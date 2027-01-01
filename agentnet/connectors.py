"""Read-only, operator-selected records. No URLs or credentials from repository text."""
import http.client
import json
import os
import re
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from .documents import REVISION, from_adf, from_html
from .features import digest

# Provider, required path parameters, and optional fixed query. One entry identifies
# one record or thread. Whole spaces and projects are handled in collect.py.
ROUTES = {
    "github": ("api.github.com", "/repos/{owner}/{repo}/issues/{number}", {}),
    "github_pr": ("api.github.com", "/repos/{owner}/{repo}/pulls/{number}", {}),
    "jira": ("", "/rest/api/3/issue/{issue}", {"fields": "summary,description,updated,status"}),
    "confluence": ("", "/wiki/api/v2/pages/{page}", {"body-format": "storage"}),
    "bitbucket": ("api.bitbucket.org", "/2.0/repositories/{owner}/{repo}/pullrequests/{number}", {}),
    "gitlab": ("gitlab.com", "/api/v4/projects/{project}/merge_requests/{number}", {}),
    "guru": ("api.getguru.com", "/api/v1/cards/{card}", {}),
    "sharepoint": ("graph.microsoft.com", "/v1.0/sites/{site}/lists/{list}/items/{item}",
                   {"$expand": "fields"}),
    "teams": ("graph.microsoft.com", "/v1.0/teams/{team}/channels/{channel}/messages/{message}", {}),
    "slack": ("slack.com", "/api/conversations.replies", {"limit": "15"}),
}


class RemoteError(ValueError):
    """An HTTP failure with enough detail to tell lost access from a temporary limit."""
    def __init__(self, status, limited=False):
        super().__init__(f"Remote HTTP {status}")
        self.status, self.limited = status, limited or status == 429


def remote(cfg):
    return bool(cfg.get("collections")) or any("provider" in s for s in cfg.get("sources", []))


def atlassian(spec):
    """Site host for classic tokens, or the gateway that scoped tokens require."""
    if "cloud_id" in spec:
        if not isinstance(spec["cloud_id"], str) or not re.fullmatch("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", spec["cloud_id"]):
            raise ValueError("Use the Atlassian cloud ID, a lowercase UUID")
        product = "confluence" if spec["provider"] == "confluence" else "jira"
        return "api.atlassian.com", f"/ex/{product}/{spec['cloud_id']}"
    tenant = spec.get("tenant")
    if not isinstance(tenant, str) or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", tenant):
        raise ValueError("Invalid Atlassian tenant")
    return tenant + ".atlassian.net", ""


# Bind a private index to delegated readers. Hosts always come from endpoint().
IDENTITY = {
    "github": ("/user", "id"),
    "github_pr": ("/user", "id"),
    "jira": ("/rest/api/3/myself", "accountId"),
    "confluence": ("/wiki/rest/api/user/current", "accountId"),
    "sharepoint": ("/v1.0/me?$select=id", "id"),
    "teams": ("/v1.0/me?$select=id", "id"),
    "bitbucket": ("/2.0/user", "uuid"),
    "gitlab": ("/api/v4/user", "id"),
}


def validate_readers(cfg):
    remote = [s for s in cfg.get("sources", []) if "provider" in s]
    if "permission_seconds" not in cfg:
        if any("upstream_id" in s for s in cfg.get("sources", [])):
            raise ValueError("Set permission_seconds to enable upstream checks")
        return
    seconds = cfg["permission_seconds"]
    if type(seconds) is not int or not 1 <= seconds <= 900 or not remote:
        raise ValueError("Set permission_seconds to 1..900 with at least one remote record")
    readers = {}
    for s in remote:
        expected = s.get("upstream_id")
        if (s["provider"] not in IDENTITY or not s.get("auth_env") or
                not isinstance(expected, str) or not expected.strip()):
            raise ValueError("Every remote record needs an identity-capable provider, upstream_id and auth_env")
        host = endpoint(s)[0]
        if readers.setdefault(host, expected) != expected:
            raise ValueError("Use a single delegated reader per host")


def verify_reader(spec, getter, headers, verified):
    host = endpoint(spec)[0]
    route, field = IDENTITY[spec["provider"]]
    key = (host, route, spec["upstream_id"], digest(headers))
    if key not in verified:
        info = getter(host, route, dict(headers))
        if (not isinstance(info, dict) or type(info.get(field)) not in (str, int)
                or str(info[field]) != spec["upstream_id"] or info.get("active") is False):
            raise ValueError("Delegated reader could not be verified")
        verified.add(key)


def extract(page, notes):
    """Keep parser notes with the record so that a reviewer sees what was left out."""
    if notes is not None:
        notes.extend(page.notes())
    return page.text()


def endpoint(spec, cursor=None):
    provider = spec["provider"]
    host, path, params = ROUTES[provider]
    params = dict(params)
    if not host:
        host, prefix = atlassian(spec)
        path = prefix + path
    for key in re.findall(r"{(\w+)}", path):
        value = str(spec[key])
        if not value or value in (".", "..") or "/" in value or "\\" in value:
            raise ValueError("Invalid record identifier")
        path = path.replace("{"+key+"}", quote(value, safe=""))
    if provider == "slack":
        params.update(channel=spec["channel"], ts=spec["ts"])
        if cursor:
            params["cursor"] = cursor
    return host, path + ("?" + urlencode(params) if params else "")


class RemoteRecord(dict):
    """Transport metadata stays separate from provider-controlled JSON fields."""


class RemoteList(list):
    """A page of results and the opaque token for the next one."""
    following = None


def listing(host, path):
    path = path.split("?")[0]
    return ((host == "api.github.com" and path.endswith("/issues")) or
            (path.startswith("/api/v4/projects/") and path.endswith(("/issues", "/merge_requests", "/wikis"))) or
            (host == "api.getguru.com" and path == "/api/v1/search/query"))


def request(host, path, headers):
    for attempt in range(3):
        conn = http.client.HTTPSConnection(host, timeout=15)
        try:
            conn.request("GET", path, headers=headers)
            res = conn.getresponse()
            if res.status in (429, 502, 503, 504) and attempt < 2:
                delay = res.getheader("Retry-After") or str(2**attempt)
                if delay.isdigit() and int(delay) <= 10:
                    time.sleep(int(delay))
                    continue
            if res.status == 304 and "If-None-Match" in headers:
                return None
            if res.status != 200:
                # Providers also answer 403 when a quota is spent. That is not a loss of access.
                spent = res.status == 403 and (res.getheader("Retry-After") or res.getheader("X-RateLimit-Remaining") == "0")
                raise RemoteError(res.status, bool(spent))
            many = listing(host, path)
            cap = 16_000_000 if many else 4_000_000
            body = res.read(cap+1)
            if len(body) > cap:
                raise ValueError("Oversize remote response")
            payload = json.loads(body)
            if isinstance(payload, list) and many:
                rows = RemoteList(payload)
                link = re.search(r'<([^<>]{1,2000})>;\s*rel="?next', res.getheader("Link") or "")
                if link:
                    rows.following = (parse_qs(urlsplit(link[1]).query).get("token") or [None])[0]
                return rows
            item = RemoteRecord(payload)
            tag = res.getheader("ETag")
            if isinstance(tag, str) and re.fullmatch(r'(?:W/)?"[!#-~]{0,240}"', tag):
                item.etag = tag
            return item
        finally:
            conn.close()


def normalize(spec, item, notes=None):
    p = spec["provider"]
    title = item.get("title", "")
    if p in ("github", "github_pr"):
        text = item["body"] or ""
    elif p in ("gitlab", "bitbucket"):
        text = item["description"] or ""
    elif p == "jira":
        fields = item["fields"]
        title = item["key"] + " " + fields["summary"]
        text = extract(from_adf(fields["description"] or ""), notes)
    elif p == "confluence":
        text = extract(from_html(item["body"]["storage"]["value"]), notes)
    elif p == "teams":
        if item.get("deletedDateTime"):
            raise ValueError("Deleted message")
        text = extract(from_html(item["body"]["content"]), notes)
    elif p == "sharepoint":
        text = "\n\n".join(extract(from_html(str(item["fields"][k])), notes) for k in spec["fields"])
    elif p == "guru":
        text = extract(from_html(item["content"]), notes)
    else:
        raise ValueError("Unsupported record")
    return (title + "\n" + text).strip()


def fetch(spec, getter=None, *, previous=None, validators=None, verified=None, notes=None):
    getter = getter or request
    p = spec["provider"]
    headers = {"Accept": "application/json", "User-Agent": "AgentNet-Context/0.8"}
    if spec.get("auth_env"):
        headers["Authorization"] = os.environ[spec["auth_env"]]
    elif p not in ("github", "github_pr", "gitlab", "bitbucket"):
        raise ValueError("Missing auth_env for private source")
    if "upstream_id" in spec:
        if not headers.get("Authorization", "").strip():
            raise ValueError("Delegated credentials are required")
        verify_reader(spec, getter, headers, verified if verified is not None else set())
        # A successful full read under the pinned identity renews this record's access.
        validators = None
    # Only a complete single-response resource can be revalidated this way.
    conditional = p != "slack" and validators is not None
    # An older parser's text must not survive a 304 response.
    binding = digest([spec, headers, REVISION])
    if conditional and previous and previous[0] == binding:
        headers["If-None-Match"] = previous[1]
    chunks, cursor = [], None
    for _ in range(20):
        host, path = endpoint(spec, cursor)
        item = getter(host, path, headers)
        if item is None:
            if "If-None-Match" not in headers:
                raise ValueError("Unexpected empty response")
            validators[spec["id"]] = previous[:2]
            return previous[2], previous[3]
        if conditional and getattr(item, "etag", None):
            validators[spec["id"]] = [binding, item.etag]
        if p != "slack":
            chunks.append(normalize(spec, item, notes))
            break
        if not item.get("ok"):
            raise ValueError("Slack API error")
        chunks.extend(m["text"] for m in item["messages"])
        cursor = item.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            if item.get("has_more"):
                raise ValueError("Incomplete thread")
            break
    else:
        raise ValueError("Slack thread exceeds page limit")
    text = "\n".join(chunks).strip()
    if not text or len(text) > 120_000:
        raise ValueError("Missing or oversize source content")
    return text, digest(text.encode())
