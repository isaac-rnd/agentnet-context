"""Read-only, operator-selected records. No URLs or credentials from repository text."""
from base64 import b64encode
import http.client
import json
import os
import random
import re
import ssl
import time
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from urllib.request import getproxies, proxy_bypass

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


class Notice(ValueError):
    """A message written here. Only these are stored or shown, because other errors can quote a token or a page."""


def credential(name):
    """Read a token from the environment. http.client would repeat a malformed value in its error text."""
    value = SESSION.get(name) or os.environ.get(name, "")
    if not value.strip():
        raise Notice(f"Set {name} first")
    if not re.fullmatch(r"(?i:Basic|Bearer|Token) [!-~]{4,8000}", value):
        raise Notice(f"{name} must hold Basic or Bearer, one space and the credential, on one line")
    return value


# Tokens typed into the local app. They stay in this process, so child programs never inherit them.
SESSION = {}


class RemoteError(Notice):
    """An HTTP failure with enough detail to tell lost access from a temporary limit."""
    def __init__(self, status, limited=False, wait=None):
        self.status, self.limited, self.wait = status, limited or status == 429, wait
        hint = (f"Rate limit reached. Try again in {wait} seconds" if self.limited and wait else
                {401: "The access token was not accepted. Check it, and how the variable was set", 403: "The token works but may not read this. Check its permissions",
                 404: "Nothing was found there, or the token may not see it. Check the name and permissions",
                 301: "It was moved or renamed. Connect it under its new name"}.get(status))
        super().__init__(f"Remote HTTP {status}" + (f". {hint}" if hint else ""))


def remote(cfg):
    return bool(cfg.get("collections")) or any("provider" in s for s in cfg.get("sources", []))


def atlassian(spec):
    """Site host for classic tokens, or the gateway that scoped tokens require."""
    if "cloud_id" in spec:
        if not isinstance(spec["cloud_id"], str) or not re.fullmatch("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", spec["cloud_id"]):
            raise Notice("Use the Atlassian cloud ID, a lowercase UUID")
        product = "confluence" if spec["provider"] == "confluence" else "jira"
        return "api.atlassian.com", f"/ex/{product}/{spec['cloud_id']}"
    tenant = spec.get("tenant")
    if not isinstance(tenant, str) or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", tenant):
        raise Notice("Give the name of your Atlassian site. For example.atlassian.net, that is example")
    return tenant + ".atlassian.net", ""


# Without this header GitHub moves callers to a newer version when an old one retires.
VERSION = dict.fromkeys(("github", "github_pr"), {"X-GitHub-Api-Version": "2022-11-28"})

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
            raise Notice("Set permission_seconds to enable upstream checks")
        return
    seconds = cfg["permission_seconds"]
    if type(seconds) is not int or not 1 <= seconds <= 900 or not remote:
        raise Notice("Set permission_seconds to 1..900 with at least one remote record")
    readers = {}
    for s in remote:
        expected = s.get("upstream_id")
        if (s["provider"] not in IDENTITY or not s.get("auth_env") or
                not isinstance(expected, str) or not expected.strip()):
            raise Notice("Every remote record needs an identity-capable provider, upstream_id and auth_env")
        host = endpoint(s)[0]
        if readers.setdefault(host, expected) != expected:
            raise Notice("Use a single delegated reader per host")


def verify_reader(spec, getter, headers, verified):
    host = endpoint(spec)[0]
    route, field = IDENTITY[spec["provider"]]
    key = (host, route, spec["upstream_id"], digest(headers))
    if key not in verified:
        info = getter(host, route, dict(headers))
        if (not isinstance(info, dict) or type(info.get(field)) not in (str, int)
                or str(info[field]) != spec["upstream_id"] or info.get("active") is False):
            raise Notice("Delegated reader could not be verified")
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
            raise Notice("Invalid record identifier")
        path = path.replace("{"+key+"}", quote(value, safe=""))
    if provider == "slack":
        params.update(channel=spec["channel"], ts=spec["ts"])
        if cursor:
            params["cursor"] = cursor
    return host, path + ("?" + urlencode(params) if params else "")


class RemoteRecord(dict):
    """Transport metadata stays separate from provider-controlled JSON fields."""
    facts = None


class RemoteList(list):
    """A page of results and the opaque token for the next one."""
    following = facts = None


FACTS = dict(limit=("X-RateLimit-Limit", "RateLimit-Limit"), remaining=("X-RateLimit-Remaining", "RateLimit-Remaining"),
             scopes=("X-OAuth-Scopes",), expires=("GitHub-Authentication-Token-Expiration",), api_version=("X-GitHub-Api-Version-Selected",))


def noted(res):
    """Quota, scopes and expiry for the connection check. Short plain values only."""
    found = {k: next((v for n in names if isinstance(v := res.getheader(n), str)), "") for k, names in FACTS.items()}
    return {k: v for k, v in found.items() if re.fullmatch(r"[\w:., +-]{1,200}", v)}


LISTS = re.compile(r"/(issues|merge_requests|wikis|repos|collections|projects|query)$")
TRIES, LONGEST = 3, 60
# Seconds that one request may spend waiting in total. An agent that waits for an answer gets less.
PATIENCE = 60


def listing(host, path):
    """Endpoints that answer with a JSON array."""
    return host != "slack.com" and bool(LISTS.search(path.split("?")[0]))


def connection(host):
    """Honor the operator's HTTPS proxy. The tunnel keeps headers hidden from it."""
    address = "" if proxy_bypass(host) else getproxies().get("https", "").strip()
    if not address:
        return http.client.HTTPSConnection(host, timeout=30)
    proxy = urlsplit(address if "://" in address else "http://"+address)
    # Only a plain HTTP proxy is supported. Anything else would send its password or skip the proxy silently.
    if proxy.scheme != "http" or not proxy.hostname:
        raise Notice("Set HTTPS_PROXY to an address that starts with http://")
    conn = http.client.HTTPSConnection(proxy.hostname, proxy.port or 80, timeout=30)
    login = f"{unquote(proxy.username)}:{unquote(proxy.password or '')}" if proxy.username else ""
    conn.set_tunnel(host, 443, {"Proxy-Authorization": "Basic "+b64encode(login.encode()).decode()} if login else {})
    return conn


def refused(res, attempt):
    """Classify one error response. Returns an error with the seconds to wait when it is temporary."""
    status, header = res.status, lambda name: str(res.getheader(name) or "")
    wait, spent = header("Retry-After"), header("X-RateLimit-Remaining") == "0" or header("RateLimit-Remaining") == "0"
    limited = status == 429 or status == 403 and (wait.isdigit() or spent)
    if status == 403 and not limited:
        # GitHub may report a secondary limit only in the message.
        limited = b"rate limit" in res.read(20_000).lower()
        wait = "60" if limited else ""
    if not limited and status not in (500, 502, 503, 504):
        return RemoteError(status)
    reset = header("X-RateLimit-Reset")
    if wait.isdigit():
        seconds = int(wait)
    elif limited and spent and reset.isdigit():
        seconds = max(1, int(reset)-int(time.time()))
    else:
        seconds = 2**attempt
    return RemoteError(status, limited, seconds)


def request(host, path, headers):
    waited = 0
    for attempt in range(TRIES):
        last = attempt == TRIES-1
        conn = connection(host)
        try:
            try:
                conn.request("GET", path, headers=headers)
                res = conn.getresponse()
            except ssl.SSLCertVerificationError:
                # Python counts this as a ValueError and as an OSError. Trying again cannot help.
                raise Notice("The service's certificate could not be verified. On a company network, set SSL_CERT_FILE to your company's certificate file") from None
            except ValueError as error:
                raise error if isinstance(error, Notice) else Notice("The request could not be sent. Check the token's format") from None
            except (OSError, http.client.HTTPException):
                if last or waited + 2**attempt > PATIENCE:
                    raise
                waited += 2**attempt
                time.sleep(2**attempt)
                continue
            if res.status == 304 and "If-None-Match" in headers:
                return None
            if re.search("FAILED|DENIED", str(res.getheader("X-Seraph-LoginReason") or "").upper()):
                # Jira Cloud answers 200 with no issues when a token is wrong or expired.
                raise RemoteError(401)
            if res.status != 200:
                error = refused(res, attempt)
                if last or error.wait is None or error.wait > LONGEST or waited + error.wait > PATIENCE:
                    raise error
                waited += error.wait
                time.sleep(error.wait + random.random())
                continue
            many = listing(host, path)
            cap = 16_000_000 if many or "/search/jql?" in path else 4_000_000
            body = res.read(cap+1)
            if len(body) > cap:
                raise Notice("Oversize remote response")
            payload = json.loads(body)
            if isinstance(payload, list) != many and not isinstance(payload, dict):
                raise Notice("Unexpected response shape")
            if isinstance(payload, list):
                rows = RemoteList(payload)
                rows.facts = noted(res)
                link = re.search(r'<([^<>]{1,2000})>;\s*rel="?next', res.getheader("Link") or "")
                if link:
                    rows.following = (parse_qs(urlsplit(link[1]).query).get("token") or [None])[0]
                return rows
            item = RemoteRecord(payload)
            item.facts = noted(res)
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
            raise Notice("Deleted message")
        body = item["body"]
        # Plain messages are not markup. Parsing "a<b" as HTML would drop the rest of the sentence.
        text = body["content"] or "" if body.get("contentType") == "text" else extract(from_html(body["content"] or ""), notes)
    elif p == "sharepoint":
        text = "\n\n".join(extract(from_html(str(item["fields"][k])), notes) for k in spec["fields"]
                           if item["fields"].get(k) not in (None, ""))
    elif p == "guru":
        text = extract(from_html(item["content"]), notes)
    else:
        raise Notice("Unsupported record")
    return (title + "\n" + text).strip()


def fetch(spec, getter=None, *, previous=None, validators=None, verified=None, notes=None):
    getter = getter or request
    p = spec["provider"]
    headers = {"Accept": "application/json", "User-Agent": "AgentNet-Context/0.8", **VERSION.get(p, {})}
    if spec.get("auth_env"):
        headers["Authorization"] = credential(spec["auth_env"])
    elif p not in ("github", "github_pr", "gitlab", "bitbucket"):
        raise Notice("Missing auth_env for private source")
    if "upstream_id" in spec:
        if not headers.get("Authorization", "").strip():
            raise Notice("Delegated credentials are required")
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
                raise Notice("Unexpected empty response")
            validators[spec["id"]] = previous[:2]
            return previous[2], previous[3]
        if conditional and getattr(item, "etag", None):
            validators[spec["id"]] = [binding, item.etag]
        if p != "slack":
            chunks.append(normalize(spec, item, notes))
            break
        if not item.get("ok"):
            code = re.sub(r"[^a-z_]", "", str(item.get("error")))[:40]
            raise Notice(f"Slack API error {code}".strip())
        chunks.extend(m["text"] for m in item["messages"])
        cursor = item.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            if item.get("has_more"):
                raise Notice("Incomplete thread")
            break
    else:
        raise Notice("Slack thread exceeds page limit")
    text = "\n".join(chunks).strip()
    if not text or len(text) > 120_000:
        raise Notice("Missing or oversize source content")
    return text, digest(text.encode())
