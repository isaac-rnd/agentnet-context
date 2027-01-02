"""Keep whole spaces, projects and repositories in sync without trusting them as policy."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import http.client
import json
import math
import os
import re
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from . import connectors
from .connectors import Notice, RemoteError
from .documents import MAX_TEXT, REVISION, address, from_adf, from_html
from .features import canonical, digest
from .scan import SENSITIVE_PATTERN

SCHEMA = """
CREATE TABLE IF NOT EXISTS item(collection TEXT, remote TEXT, id TEXT, kind TEXT, version TEXT,
 title TEXT, url TEXT, body TEXT, rev TEXT, refs TEXT, notes TEXT, skipped TEXT,
 PRIMARY KEY(collection,remote));
CREATE INDEX IF NOT EXISTS item_id ON item(id);
"""
NEEDS = {"confluence": ("space",), "jira": ("project",), "github": ("owner", "repo"),
         "gitlab": ("project",), "guru": ("collection",), "bitbucket": ("owner", "repo")}
OPTIONAL = {"confluence": {"tenant", "cloud_id", "kind"}, "jira": {"tenant", "cloud_id", "jql"}, "github": set(),
            "gitlab": {"host"}, "guru": {"kind"}, "bitbucket": set()}
COMMON = {"id", "provider", "auth_env", "limit", "reconcile_seconds"}
LIMIT, CEILING, KEEP = 2000, 20000, 86400
OVERLAP = timedelta(minutes=5)


def validate(cfg):
    """Reject ambiguous names early. Errors here are operator mistakes, not remote failures."""
    specs = cfg.get("collections", [])
    if not isinstance(specs, list):
        raise Notice("collections must be a list")
    if specs and ("permission_seconds" in cfg or "access_file" in cfg):
        raise Notice("Collections need a single-user index without access_file or permission_seconds")
    names, sources = set(), {s["id"].casefold() for s in cfg.get("sources", [])}
    projects = [s.get("project") for s in specs if s.get("provider") == "jira"]
    if len(projects) != len(set(projects)):
        raise Notice("Connect each Jira project once")
    for s in specs:
        provider, name = s.get("provider"), s.get("id")
        if provider not in NEEDS:
            raise Notice("Collections support " + ", ".join(sorted(NEEDS)))
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z]\w{0,31}", name) or name.casefold() in names | sources:
            raise Notice("Give each collection a unique short name of letters, digits and underscores")
        names.add(name.casefold())
        unknown = s.keys()-COMMON-set(NEEDS[provider])-OPTIONAL[provider]
        if unknown or any(not str(s.get(k, "")).strip() for k in NEEDS[provider]):
            raise Notice(f"{name} needs {', '.join(NEEDS[provider])}" if not unknown else f"Unknown setting {min(unknown)} in {name}")
        if provider == "jira" and not re.fullmatch(r"[A-Z][A-Z0-9_]{1,31}", s["project"]):
            raise Notice("Use a Jira project key such as OPS")
        if provider != "jira" and name in projects:
            raise Notice("A collection name must differ from connected Jira project keys")
        if "jql" in s and (not isinstance(s["jql"], str) or len(s["jql"]) > 500 or re.search(r"(?i)\border\s+by\b", s["jql"])):
            raise Notice("Use a short JQL filter without ORDER BY")
        if s.get("kind", "doc") not in ("doc", "policy"):
            raise Notice("Collected pages can be doc or policy")
        if type(s.get("limit", LIMIT)) is not int or not 1 <= s.get("limit", LIMIT) <= CEILING:
            raise Notice(f"limit must be 1..{CEILING}")
        if type(s.get("reconcile_seconds", KEEP)) is not int or not 300 <= s.get("reconcile_seconds", KEEP) <= 604800:
            raise Notice("reconcile_seconds must be 300..604800")
        if provider in ("confluence", "jira", "guru") and not s.get("auth_env"):
            raise Notice(f"{name} needs auth_env")
        base(s)


def covers(cfg, name, kind):
    """Could this ID come from a connected collection? The digest that a person pinned still decides."""
    for s in cfg.get("collections", []):
        if kind == "ticket":
            pattern = {"jira": re.escape(str(s.get("project")))+r"-\d+", "github": re.escape(s["id"])+r"-\d+",
                       "gitlab": re.escape(s["id"])+r"-\d+"}.get(s["provider"])
        else:
            pattern = re.escape(s["id"])+r"-[\w-]+" if s["provider"] in ("confluence", "guru") else None
        if pattern and re.fullmatch(pattern, name):
            return True
    return False


def base(spec):
    """Host and path prefix. Hosts come from the trusted manifest, never from a response."""
    provider = spec["provider"]
    if provider in ("confluence", "jira"):
        host, path = connectors.atlassian(spec)
        return host, path + ("/wiki/api/v2" if provider == "confluence" else "/rest/api/3")
    if provider == "gitlab":
        host = spec.get("host", "gitlab.com")
        if not isinstance(host, str) or not re.fullmatch(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}", host):
            raise Notice("Use a plain GitLab host name")
        return host, f"/api/v4/projects/{quote(str(spec['project']), safe='')}"
    if provider in ("github", "bitbucket"):
        for k in ("owner", "repo"):
            if not re.fullmatch(r"(?!\.+$)[\w.-]{1,100}", str(spec[k])):
                raise Notice("Invalid repository")
        if provider == "bitbucket":
            return "api.bitbucket.org", f"/2.0/repositories/{spec['owner']}/{spec['repo']}"
        return "api.github.com", f"/repos/{spec['owner']}/{spec['repo']}"
    return "api.getguru.com", "/api/v1"


def stamp(text):
    value = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def iso(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Source:
    """One connected collection. Every request goes to a fixed host and a path built here."""
    def __init__(self, spec, getter):
        self.spec, self.host, self.path = spec, *base(spec)
        self.headers = {"Accept": "application/json", "User-Agent": "AgentNet-Context/1.5",
                        **connectors.VERSION.get(spec["provider"], {})}
        if spec.get("auth_env"):
            self.headers["Authorization"] = connectors.credential(spec["auth_env"])
        self.getter, self.limit, self.calls = getter, spec.get("limit", LIMIT), 0
        self.site = f"https://{spec['tenant']}.atlassian.net" if spec.get("tenant") else ""

    def get(self, path, **params):
        self.calls += 1
        query = "?" + urlencode(params, doseq=True) if params else ""
        reply = self.getter(self.host, self.path + path + query, dict(self.headers))
        if reply is None:
            raise Notice("Unexpected empty response")
        return reply

    def bounded(self, count):
        if count > self.limit:
            raise Notice(f"{self.spec['id']} has more than {self.limit} items. Raise its limit or narrow it")

    def entry(self, remote, name, version, title, kind, url="", text=None, refs=(), notes=()):
        return dict(remote=str(remote), id=name, version=str(version), title=" ".join(str(title or "").split())[:300],
                    kind=kind, url=address(url), text=text, refs=list(dict.fromkeys(refs)), notes=list(notes))

    def keyset(self, path, build, begin, clock, **params):
        """Page by time. Numbered pages shift when items change during a long read."""
        size, page, found, trips = 50, 1, {}, 0
        # GitHub answers with no items when this is earlier than 1970-01-01T08:00:00Z.
        begin = begin or datetime(1980, 1, 1, tzinfo=timezone.utc)
        while True:
            trips += 1
            if trips > 3*self.limit/size + 20:
                raise Notice("Pagination did not finish")
            rows = self.get(path, per_page=size, page=page, **{clock: iso(begin)}, **params)
            for row in rows:
                item = build(row)
                found[item["remote"]] = item
            self.bounded(len(found))
            if len(rows) < size:
                return found
            # Step back one second so that items sharing a timestamp are not skipped.
            last = stamp(rows[-1]["updated_at"]) - timedelta(seconds=1)
            begin, page = (last, 1) if last > begin else (begin, page+1)


class Confluence(Source):
    delta = False

    def list(self, since):
        space, cursor, found, seen = self.space_id(), None, {}, set()
        self.space = space
        while True:
            reply = self.get(f"/spaces/{space}/pages", status="current", limit=250, **({"cursor": cursor} if cursor else {}))
            for p in reply["results"]:
                found[str(p["id"])] = self.page(p)
            self.bounded(len(found))
            link = (reply.get("_links") or {}).get("next")
            if not link:
                return found
            # Reuse only the cursor. Never follow a URL from a response.
            cursor = (parse_qs(urlsplit(link).query).get("cursor") or [""])[0]
            if not cursor or cursor in seen:
                raise Notice("Pagination did not finish")
            seen.add(cursor)

    def space_id(self):
        space = str(self.spec["space"])
        if space.isdigit():
            return space
        spaces = self.get("/spaces", keys=space)["results"]
        if len(spaces) != 1:
            raise RemoteError(404)
        return str(spaces[0]["id"])

    def page(self, p):
        link = (p.get("_links") or {}).get("webui", "")
        return self.entry(p["id"], f"{self.spec['id']}-{p['id']}", p["version"]["number"], p.get("title"),
                          self.spec.get("kind", "doc"), self.site+"/wiki"+link if self.site and link else "")

    def load(self, item):
        p = self.get(f"/pages/{quote(item['remote'], safe='')}", **{"body-format": "storage"})
        page = from_html(p["body"]["storage"]["value"])
        refs = [f"page:{v}" if k == "page" else f"title:{v.casefold()}" for k, v, space in page.links
                if not space or space == str(self.spec["space"])]
        return dict(self.page(p), text=f"{p.get('title', '')}\n{page.text()}".strip(), refs=refs, notes=page.notes())

    def exists(self, item):
        p = self.get(f"/pages/{quote(item['remote'], safe='')}")
        return p.get("status", "current") == "current" and str(p.get("spaceId", self.space)) == self.space


class Jira(Source):
    delta = True
    FIELDS = "summary,description,updated,status,issuelinks,parent"

    def list(self, since):
        jql = f'project = "{self.spec["project"]}"'
        if self.spec.get("jql"):
            jql += f" AND ({self.spec['jql']})"
        if since:
            # Relative minutes avoid the time zone of the Jira account.
            jql += f" AND updated >= -{max(1, math.ceil((datetime.now(timezone.utc)-since).total_seconds()/60))}m"
        after, found, seen = None, {}, set()
        while True:
            try:
                reply = self.get("/search/jql", jql=jql+" ORDER BY created ASC", maxResults=50, fields=self.FIELDS,
                                 **({"nextPageToken": after} if after else {}))
            except RemoteError as error:
                # A project that this token cannot see makes the query invalid instead of empty.
                if error.status == 400:
                    self.visible()
                raise
            issues = reply.get("issues") or []
            for issue in issues:
                item = self.issue(issue)
                found[item["remote"]] = item
            self.bounded(len(found))
            after = reply.get("nextPageToken")
            if not after or reply.get("isLast") is True:
                if not found:
                    self.visible()
                return found
            if after in seen:
                raise Notice("Pagination did not finish")
            seen.add(after)

    def visible(self):
        """Jira treats a bad token as an anonymous reader, so an empty answer proves nothing."""
        self.get(f"/project/{quote(self.spec['project'], safe='')}")

    def issue(self, issue):
        fields, key = issue["fields"], issue["key"]
        page = from_adf(fields.get("description") or "")
        refs = [f"id:{fields['parent']['key']}"] if fields.get("parent") else []
        for link in fields.get("issuelinks") or []:
            refs.extend(f"id:{link[side]['key']}" for side in ("inwardIssue", "outwardIssue") if link.get(side))
        status = (fields.get("status") or {}).get("name")
        text = "\n".join(x for x in (f"{key} {fields.get('summary') or ''}", f"Status: {status}" if status else "", page.text()) if x)
        return self.entry(issue["id"], key, fields["updated"], fields.get("summary"), "ticket",
                          f"{self.site}/browse/{key}" if self.site else "", text, refs, page.notes())

    def exists(self, item):
        issue = self.get(f"/issue/{quote(item['remote'], safe='')}", fields="updated")
        if issue["key"] != item["id"] or not self.spec.get("jql"):
            return issue["key"] == item["id"]
        # Still present in the project, but it may have left the configured filter.
        reply = self.get("/search/jql", jql=f"key = {item['id']} AND ({self.spec['jql']})", maxResults=1, fields="updated")
        return bool(reply.get("issues"))


def numbered(spec, text):
    """Resolve #12 and !34 inside one repository."""
    found = [f"id:{spec['id']}-{n}" for n in re.findall(r"(?<![\w/&#])#(\d{1,9})\b", text)]
    return found + [f"id:{spec['id']}-mr-{n}" for n in re.findall(r"(?<![\w/&!])!(\d{1,9})\b", text)]


class GitHub(Source):
    delta = True

    def list(self, since):
        return self.keyset("/issues", self.issue, since, "since", state="all", sort="updated", direction="asc")

    def issue(self, row):
        pull = "pull_request" in row
        text = "\n".join(x for x in (row["title"], f"Status: {row['state']}", (row.get("body") or "").replace("\r\n", "\n").strip()) if x)
        return self.entry(row["number"], f"{self.spec['id']}-{row['number']}", row["updated_at"], row["title"],
                          "change" if pull else "ticket", row.get("html_url", ""), text, numbered(self.spec, row.get("body") or ""))

    def exists(self, item):
        return str(self.get(f"/issues/{item['remote']}")["number"]) == item["remote"]


class GitLab(Source):
    delta = True

    def list(self, since):
        order = dict(order_by="updated_at", sort="asc")
        found = self.keyset("/issues", lambda r: self.row(r, "issue"), since, "updated_after", **order)
        found |= self.keyset("/merge_requests", lambda r: self.row(r, "mr"), since, "updated_after", state="all", **order)
        try:
            wikis = self.get("/wikis", with_content=1)
        except RemoteError as error:
            if error.status not in (403, 404):
                raise
            wikis = []
        self.wikis = set()
        for w in wikis:
            name = re.sub(r"[^\w]+", "-", w["slug"]).strip("-") or "home"
            text = f"{w['title']}\n{w.get('content') or ''}".strip()
            item = self.entry("wiki:"+w["slug"], f"{self.spec['id']}-wiki-{name}", digest(text.encode()), w["title"], "doc",
                              text=text, refs=numbered(self.spec, text))
            found[item["remote"]] = item
            self.wikis.add(item["remote"])
        self.bounded(len(found))
        return found

    def row(self, r, kind):
        text = "\n".join(x for x in (r["title"], f"Status: {r['state']}", (r.get("description") or "").strip()) if x)
        name = f"{self.spec['id']}-{r['iid']}" if kind == "issue" else f"{self.spec['id']}-mr-{r['iid']}"
        return self.entry(f"{kind}:{r['iid']}", name, r["updated_at"], r["title"], "ticket" if kind == "issue" else "change",
                          r.get("web_url", ""), text, numbered(self.spec, r.get("description") or ""))

    def exists(self, item):
        kind, _, number = item["remote"].partition(":")
        if kind == "wiki":
            return False
        return str(self.get(f"/{'issues' if kind == 'issue' else 'merge_requests'}/{number}")["iid"]) == number


class Guru(Source):
    delta = False

    def list(self, since):
        after, found, seen, wanted = None, {}, set(), str(self.spec["collection"])
        while True:
            rows = self.get("/search/query", **({"token": after} if after else {}))
            for card in rows:
                group = card.get("collection") or {}
                if wanted in (str(group.get("id")), str(group.get("name"))):
                    found[str(card["id"])] = self.card(card)
            self.bounded(len(found))
            after = getattr(rows, "following", None)
            if not after:
                return found
            if after in seen:
                raise Notice("Pagination did not finish")
            seen.add(after)

    def card(self, card):
        page, title = from_html(card.get("content") or ""), card.get("preferredPhrase") or card.get("title") or ""
        state = str(card.get("verificationState") or "UNKNOWN")
        # State is part of the reviewed text, so a card that loses verification pauses its rule.
        text = f"{title}\nVerification: {state}\n{page.text()}".strip()
        notes = page.notes() + ([] if state == "TRUSTED" else ["Guru does not show this card as verified"])
        return self.entry(card["id"], f"{self.spec['id']}-{re.sub(r'[^A-Za-z0-9]+', '-', str(card['id'])).strip('-')}",
                          digest([card.get("lastModified"), text]), title, self.spec.get("kind", "doc"), text=text, notes=notes)

    def exists(self, item):
        group = self.get(f"/cards/{quote(item['remote'], safe='')}").get("collection") or {}
        return str(self.spec["collection"]) in (str(group.get("id")), str(group.get("name")))


class Bitbucket(Source):
    """Pull requests. Bitbucket Cloud no longer has issues or wikis in its API."""
    delta = True
    FIELDS = ",".join("values."+k for k in ("id", "title", "description", "state", "updated_on", "links.html.href"))

    def list(self, since):
        begin, found, trips = since or datetime(1980, 1, 1, tzinfo=timezone.utc), {}, 0
        while True:
            trips += 1
            if trips > 3*self.limit/50 + 20:
                raise Notice("Pagination did not finish")
            page = 1
            while True:
                rows = self.get("/pullrequests", state=["OPEN", "MERGED", "DECLINED", "SUPERSEDED"], pagelen=50, page=page,
                                sort="updated_on", q=f"updated_on >= {iso(begin)}", fields=self.FIELDS)["values"]
                for row in rows:
                    item = self.change(row)
                    found[item["remote"]] = item
                self.bounded(len(found))
                if len(rows) < 50:
                    return found
                last = stamp(rows[-1]["updated_on"]) - timedelta(seconds=1)
                if last > begin:
                    begin = last
                    break
                page += 1

    def change(self, row):
        body = (row.get("description") or "").replace("\r\n", "\n").strip()
        text = "\n".join(x for x in (row["title"], f"Status: {row['state']}", body) if x)
        return self.entry(row["id"], f"{self.spec['id']}-pr-{row['id']}", row["updated_on"], row["title"], "change",
                          ((row.get("links") or {}).get("html") or {}).get("href", ""), text)

    def exists(self, item):
        return str(self.get(f"/pullrequests/{item['remote']}")["id"]) == item["remote"]


TYPES = dict(bitbucket=Bitbucket, confluence=Confluence, jira=Jira, github=GitHub, gitlab=GitLab, guru=Guru)
GONE = (301, 302, 307, 308, 401, 403, 404, 410)


def checked(item):
    """Quarantine one unsafe item instead of stopping the whole workspace."""
    text, reason = item["text"], None
    if SENSITIVE_PATTERN.search(text) or "\0" in text:
        reason = "sensitive"
    elif len(text) > MAX_TEXT:
        reason = "oversize"
    elif not text:
        reason = "empty"
    return dict(item, text=None if reason else text, rev=None if reason else digest(text.encode()), skipped=reason)


def pull(spec, prior, known, getter, now):
    """Return changed items, confirmed deletions and a checkpoint. Raises without side effects."""
    source = TYPES[spec["provider"]](spec, getter)
    full = not prior or now - prior["full_at"] >= spec.get("reconcile_seconds", KEEP)
    since = None if full or not source.delta else datetime.fromtimestamp(prior["synced"], timezone.utc) - OVERLAP
    listed = source.list(since)
    pending = 0
    fresh = [v for k, v in listed.items() if full or k not in known or known[k]["version"] != v["version"]]
    missing = []
    if since is None:
        missing = [k for k in known if k not in listed]
    elif spec["provider"] == "gitlab":
        missing = [k for k in known if k.startswith("wiki:") and k not in source.wikis]
    if spec["provider"] == "confluence":
        # Unchanged pages were read by this parser already.
        fresh = [v for v in fresh if v["remote"] not in known or known[v["remote"]]["version"] != v["version"]]
        read, problem = load_all(source, fresh)
        if problem:
            # Keep what was read. Unread pages still differ by version, so the next sync continues there.
            missing = []
        missing.extend(v["remote"] for v, x in read if x is None and v["remote"] in known)
        pending, fresh = len(fresh)-len(read), [x for _, x in read if x]
    removed, uncertain = [], 0
    for n, key in enumerate(missing):
        # A listing that ends early looks like mass deletion. Ask about each item first.
        if n >= 200 and not uncertain:
            removed.extend(missing[n:])
            break
        if n >= 200:
            uncertain += len(missing)-n
            break
        try:
            present = source.exists(known[key])
        except RemoteError as error:
            if error.limited or error.status not in GONE or error.status == 401:
                # The listing worked, so one refused check proves nothing about this item.
                uncertain += len(missing)-n
                break
            present = False
        if present:
            uncertain += 1
        else:
            removed.append(key)
    source.bounded(len(known.keys()-set(removed) | listed.keys()))
    changed = [checked(v) for v in fresh]
    status = dict(status="partial" if uncertain or pending else "ok", full=full, requests=source.calls)
    if pending:
        status.update(pending=pending, error=str(problem)[:200] if isinstance(problem, Notice) else type(problem).__name__)
    if uncertain:
        status["unlisted"] = uncertain
    return changed, removed, dict(synced=now, full_at=now if full else prior["full_at"]), status


def load_all(source, items):
    """Read bodies four at a time. Stop at the first failure but keep finished reads."""
    done, problem = [], None
    with ThreadPoolExecutor(4) as pool:
        jobs = [(item, pool.submit(loaded, source, item)) for item in items]
        for item, job in jobs:
            try:
                if problem is None or job.done() and not job.cancelled():
                    done.append((item, job.result()))
            except (ValueError, OSError, http.client.HTTPException) as error:
                problem = problem or error
                for _, other in jobs:
                    other.cancel()
    if problem and not done:
        raise problem
    return done, problem


def loaded(source, item):
    try:
        return source.load(item)
    except RemoteError as error:
        # Deleted or restricted between the listing and this read.
        if error.status in (403, 404, 410) and not error.limited:
            return None
        raise


def prepare(db, cfg, old, getter=None, now=None):
    """Fetch every collection while readers keep using the current index. Nothing is written here."""
    getter, now = getter or connectors.request, now or time.time()
    staged = {}
    for spec in cfg.get("collections", []):
        name = spec["id"]
        # A new token, filter or parser starts from an empty copy.
        held = connectors.SESSION.get(spec.get("auth_env")) or os.environ.get(spec.get("auth_env") or "", "")
        binding = digest([{k: v for k, v in spec.items() if k not in ("limit", "reconcile_seconds")}, held, REVISION])
        prior = old.get("collections", {}).get(name)
        reset = not prior or prior["binding"] != binding
        prior = None if reset else prior
        known = {} if reset else {r["remote"]: dict(r) for r in db.execute(
            "SELECT remote,id,version FROM item WHERE collection=?", (name,))}
        try:
            changed, removed, mark, status = pull(spec, prior, known, getter, now)
            staged[name] = dict(binding=binding, reset=reset, changed=changed, removed=removed, mark=mark, status=status)
        except (ValueError, OSError, http.client.HTTPException, KeyError, TypeError, AttributeError) as error:
            lost = isinstance(error, RemoteError) and not error.limited and error.status in (401, 403, 404, 410)
            reason = str(error) if isinstance(error, Notice) else f"Unexpected response ({type(error).__name__})"
            expired = bool(prior) and now - prior["synced"] >= KEEP
            drop = reset or lost or expired
            staged[name] = dict(binding=binding, reset=drop, changed=[], removed=[], mark=None if drop else prior,
                                status=dict(status="lost" if lost else "failed" if drop else "stale", error=reason[:200],
                                            **({} if drop else dict(age_seconds=int(now-prior["synced"])))))
    return dict(writer=old.get("writer"), config=digest(cfg.get("collections", [])), sets=staged)


def keep(cfg, old):
    """Stage no change at all, for a refresh that only reads local files."""
    marks = old.get("collections", {})
    return dict(sets={s["id"]: dict(binding=marks.get(s["id"], {}).get("binding"), reset=False, changed=[], removed=[],
                                    mark=marks.get(s["id"]), status={}) for s in cfg.get("collections", [])})


def apply(db, cfg, staged):
    """Commit staged items inside the index transaction. Return specs, text, notes and a report."""
    report, marks = {}, {}
    names = [s["id"] for s in cfg.get("collections", [])]
    for name, in db.execute("SELECT DISTINCT collection FROM item").fetchall():
        if name not in names:
            db.execute("DELETE FROM item WHERE collection=?", (name,))
    for name in names:
        part = staged["sets"][name]
        before = {r["remote"]: r["rev"] for r in db.execute("SELECT remote,rev FROM item WHERE collection=?", (name,))}
        if part["reset"]:
            db.execute("DELETE FROM item WHERE collection=?", (name,))
        db.executemany("DELETE FROM item WHERE collection=? AND remote=?", [(name, k) for k in part["removed"]])
        db.executemany("INSERT OR REPLACE INTO item VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", [
            (name, v["remote"], v["id"], v["kind"], v["version"], v["title"], v["url"], v["text"], v["rev"],
             canonical(v["refs"]), canonical(v["notes"]), v["skipped"]) for v in part["changed"]])
        after = {r["remote"]: r["rev"] for r in db.execute("SELECT remote,rev FROM item WHERE collection=?", (name,))}
        skipped = {}
        for r in db.execute("SELECT id,skipped FROM item WHERE collection=? AND skipped IS NOT NULL ORDER BY id LIMIT 50", (name,)):
            skipped.setdefault(r["skipped"], []).append(r["id"])
        report[name] = dict(part["status"], items=len(after), added=len(after.keys()-before.keys()),
                            removed=len(before.keys()-after.keys()),
                            changed=sum(before[k] != after[k] for k in before.keys() & after.keys()),
                            **({"skipped": skipped} if skipped else {}))
        if part["mark"]:
            marks[name] = dict({k: part["mark"][k] for k in ("synced", "full_at")}, binding=part["binding"])
    # An explicitly selected record wins over the same record found in a collection.
    chosen = {s["id"] for s in cfg.get("sources", [])}
    specs, batch, notes = [], {}, {}
    for r in db.execute("SELECT id,kind,body,rev,notes FROM item WHERE body IS NOT NULL ORDER BY collection,remote"):
        if r["id"] in chosen or "src/"+r["id"] in batch:
            continue
        specs.append(dict(id=r["id"], kind=r["kind"], collected=True))
        batch["src/"+r["id"]] = (r["body"], r["rev"])
        if r["notes"] != "[]":
            notes[r["id"]] = json.loads(r["notes"])
    return specs, batch, notes, report, marks


def place(url):
    """One form for every address of the same record, so a renamed page or a pull request opened as an issue still matches."""
    parts = urlsplit(url)
    page = re.search(r"/pages/(\d+)", parts.path)
    path = "/pages/"+page[1] if page else parts.path.rstrip("/").replace("/pull/", "/issues/")
    return (parts.hostname or "").casefold()+path


def links(db):
    """Edges between collected records: page links, issue links, #12 references and addresses of records in any connected service."""
    by_name, out = {}, set()
    rows = db.execute("SELECT collection,remote,id,title,refs,url,body FROM item WHERE body IS NOT NULL").fetchall()
    places = {place(r["url"]): r["id"] for r in rows if r["url"]}
    for r in rows:
        by_name["id", "", r["id"]] = r["id"]
        by_name["page", r["collection"], r["remote"]] = r["id"]
        by_name.setdefault(("title", r["collection"], r["title"].casefold()), r["id"])
    for r in rows:
        for ref in json.loads(r["refs"]):
            kind, _, value = ref.partition(":")
            target = by_name.get((kind, "" if kind == "id" else r["collection"], value))
            if target and target != r["id"]:
                out.add(("src/"+r["id"], "links_to", "src/"+target))
        for url in re.findall(r"https?://[^\s<>()\[\]\"'`|]{4,500}", r["body"]):
            target = places.get(place(address(url.rstrip(".,;:!?")) or url))
            if target and target != r["id"]:
                out.add(("src/"+r["id"], "links_to", "src/"+target))
    return sorted(out)


def tickets(db, names):
    """Requested tickets and changes that arrived through a collection."""
    return {n for n in names if db.execute(
        "SELECT 1 FROM item WHERE id=? AND kind IN ('ticket','change') AND body IS NOT NULL LIMIT 1", (n,)).fetchone()}


def details(db, name):
    row = db.execute("SELECT title,url,collection FROM item WHERE id=? AND body IS NOT NULL LIMIT 1", (name,)).fetchone()
    return {k: row[k] for k in ("title", "url", "collection") if row[k]} if row else {}


def status(path):
    """What is connected and how fresh it is. Names and counts only."""
    from .store import config, connect, state
    with closing(connect(path)) as db:
        db.execute("BEGIN")
        st, cfg = state(db), config(path)
        now = time.time()
        report = {k: dict(v, error="The token was malformed. Run sync, then create a new token") if "Invalid header" in str(v.get("error")) else v
                  for k, v in st.get("collected", {}).items()}
        return dict(ready=bool(st.get("ready")) and now < st["expires"], collections=[dict(
            id=s["id"], provider=s["provider"], **report.get(s["id"], {"status": "not synced"}),
            **({"synced_seconds_ago": int(now-st["collections"][s["id"]]["synced"])} if s["id"] in st.get("collections", {}) else {}))
            for s in cfg.get("collections", [])])
