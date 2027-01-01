# Business knowledge and selected records

## Start with local files

See [the complete example](../examples/agentnet.json). Keep the trusted manifest outside the indexed repository. Paths are relative to the manifest. Each source has an operator-assigned unique id and one kind from ticket, policy, change, discussion or doc. Use letters, digits, underscores and hyphens. Use the same IDs that appear in real documents and commit subjects.

1. Add the ticket and policy records with an empty rules list. Run sync. Note the SHA-256 of each normalized record in the records output.
2. Run suggest with the ticket ID. Review the policy, effective dates, scope, owner and code references. Verify the current source with its owner independently. A policy label alone confers no authority.
3. Add one rule per approved field with the reviewed sha256, owner, tickets, source, field, from and until. Run sync again. Keep the local registry under human change control. A digest pins content but does not authenticate an approver.
4. Run brief. Supply exact scope values as JSON strings. A rule without scope is global to its linked tickets. A missing scope value or overlapping rules for the same field triggers clarification. Distinct fields are included together. Contradictions within prose or across unrelated fields need human review.
5. An edited policy will stop resolving until its new digest is reviewed. Effective intervals include the first date and exclude the last. CLI --as-of selects a policy date against the current index. It does not reconstruct a historical repository. MCP uses the server's local calendar date.

## Add your own files

Preview a file, then add it to the private manifest. The command validates the whole manifest before replacing it. It never approves a policy.

```sh
agentnet -c ../agentnet-private/project.json add "Delivery policy.docx" --id SLA-3 --kind policy --preview
agentnet -c ../agentnet-private/project.json add "Delivery policy.docx" --id SLA-3 --kind policy
agentnet -c ../agentnet-private/project.json sync
```

| Format | What is kept | Check yourself |
| --- | --- | --- |
| .md, .txt | The original text | Struck-through Markdown stays visible as written |
| .html | Headings, lists, tables with spanned cells, links, code | Text hidden by an external stylesheet |
| .docx | Headings, lists, tables, footnotes, accepted insertions | Headers, footers and images are not read |
| .pdf | Text per page | Tables lose their columns. Strikethrough cannot be detected |

Read the notes in the output. They report struck-through, hidden and deleted passages that were left out, and pages without text. A scanned PDF is refused until you run OCR. Files are limited to 8 MB and 120,000 characters of text. PowerPoint and Excel are not supported.

PDF needs one optional package. Use `python -m pip install ".[files]"`.

## Bind a rule to one section

A record over about 1,800 characters cannot govern as a whole. List its sections, have the policy owner review one, and copy its name and digest into the rule.

```sh
agentnet -c ../agentnet-private/project.json sections SLA-3
```

```json
{"source":"SLA-3","section":"Delivery policy > Express orders","sha256":"REVIEWED_SECTION_DIGEST","tickets":["OPS-12"],"field":"alert_time","owner":"Operations","from":"2026-01-01","until":"2027-01-01"}
```

A section includes its subsections, up to 6,000 characters. Edits elsewhere in the document leave the rule in force. An edit inside the section, or a renamed heading, pauses it until someone reviews it again. The rule does not include text from parent sections, so check whether an introduction limits who it applies to.

## Connect a whole space or project

Put the full Authorization header in an environment variable, preview, then connect. The command reads the collection once and counts it before changing the manifest.

```sh
agentnet -c ../agentnet-private/project.json connect confluence DOCS --tenant example --space ENG --auth-env ATLAS_AUTH --preview
agentnet -c ../agentnet-private/project.json connect confluence DOCS --tenant example --space ENG --auth-env ATLAS_AUTH
agentnet -c ../agentnet-private/project.json connect jira TRACK --tenant example --project OPS --auth-env ATLAS_AUTH
agentnet -c ../agentnet-private/project.json sync
agentnet -c ../agentnet-private/project.json connections
```

| Provider | Settings | Record IDs | What a later sync reads |
| --- | --- | --- | --- |
| Confluence Cloud | tenant or cloud_id, space key or ID | DOCS-12345 | The page list, then each page whose version changed |
| Jira Cloud | tenant or cloud_id, project, optional jql | OPS-12 | Issues updated since the last sync |
| GitHub | owner, repo | SHOP-12 for issues and pull requests | Items updated since the last sync |
| GitLab | project, optional host for a self-managed server | LAB-12, LAB-mr-12, LAB-wiki-page | Items updated since the last sync, and all wiki pages |
| Guru | collection name or ID | CARDS-id | All cards, comparing each one |

Page links, Jira links and parents, and references such as #12 become graph edges. The name you choose is the prefix of each record ID.

**Connected records support discovery. They never govern by themselves.** To let a Confluence or Guru page govern, [approve one of its sections](#find-and-approve-rules). Rules can name connected Jira, GitHub and GitLab tickets. An edit to the reviewed section, a Guru card that loses verification, or a deleted page pauses the rule.

**What each status means**

| Status | Meaning |
| --- | --- |
| ok | Complete as of this sync |
| partial | Some pages are still to be read, or the provider's list left out items that still exist. The next sync continues |
| stale | The provider could not be read. The last copy is kept for up to 24 hours |
| lost | The provider refused access. All data from this collection was removed |
| failed | No usable copy. Read the error |

Deleted Confluence pages, Guru cards and GitLab wiki pages leave at the next sync. Deleted Jira, GitHub and GitLab issues leave at the daily full comparison. Set `reconcile_seconds` from 300 to 604800 in the manifest to change that interval. Restricting an issue has the same delay, so use a short interval for sensitive projects.

Items that look sensitive, exceed 120,000 characters or have no text are set aside and listed under skipped. Each collection holds up to 2,000 items unless you raise `--limit`, to a maximum of 20,000.

Collections need a single-user index. They cannot be combined with access_file, permission_seconds, handovers, decision notes or learning. [Team notes](#write-a-reason-down-once) do work with them. Run `watch` to keep the index fresh, because reads stop when remote data is older than `fresh_seconds`.

**Tested so far.** GitLab was read live from public projects, including issues, merge requests, wikis and an incremental sync. Confluence, Jira, GitHub and Guru were tested against simulated services. Run `--preview` and compare the sample with the original before relying on them.

## Find and approve rules

After a sync, list what was found, then open the approval screen from your own terminal.

```sh
agentnet -c ../agentnet-private/project.json rules
agentnet -c ../agentnet-private/project.json review --name "Maya Okafor"
```

For each section the screen shows the rules, reasons, owners and dates it contains, always as exact quotes. It suggests the code the rule may govern and says why. It also shows other pages with similar wording and a different number. When a rule has one whole number and a Python function compares one variable with a whole number, the two are shown side by side.

Approving pins the complete section, not just the quoted sentence. Choose the code, the ticket, or both. Your name and the date are recorded in the manifest. The rules apply after you choose Finish.

- **Ask without a ticket.** A question that leads to governed code returns the rule, its owner and a check. `match` means the number agrees. `drift` means it does not. The check compares one number and proves nothing else about the behavior.
- **Edits pause the rule.** The section returns to the screen marked as changed. Other approvals are untouched.
- **Dismissed sections stay hidden** until their text changes. Deleting the local index forgets them.

**How good are the proposals?** Patterns find them. No language model is used. On 476 hand-labelled lines from 59 pages of a public company handbook that the finder had not been tuned on, 69% of its proposals were rules (95% interval 58 to 78) and it found 60% of the rules (49 to 69). The earlier keyword search reached 54% and 42%. One person wrote the labels and the finder together, so treat this as a first estimate. Some fixes were made afterwards. Run `python tools/eval_rules.py` to score the current version. Expect to dismiss about three in ten proposals, and do not assume that a page without proposals has no rules.

Suggested code needs the same care. On 260 rule sections from unrelated company pages, three were wrongly linked to a code base they had nothing to do with.

**The screen is for people.** It listens on your computer only, needs a one-time key, and refuses to start without a terminal. There is no MCP tool for approving. A program that runs with your account could still edit the manifest, so keep the manifest under your own change control.

## Write a reason down once

Some knowledge is not a rule and is not on any page, such as why a number was chosen. Save it as a note, and every later session gets it when the work touches that rule, function or ticket.

```sh
agentnet -p . notes add "The courier needs 15 minutes to reroute a van." --rule alert_time
agentnet -p . notes add "A night job calls this by name." --code shop/dispatch.py#signal_delay
agentnet -p . notes
```

You can also leave a note on the approval screen while you approve a rule.

- **Private or shared.** A note is private to your computer by default, in a file beside the manifest. Add `--share` to save it in `.agentnet-notes.jsonl` in your repository. Commit that file, and teammates who use AgentNet get the note too. Your name is saved with it. Shared notes stay in Git history after you remove them.
- **Notes outlast the index.** Syncing, connecting another source or rebuilding the index does not touch them.
- **A note never overrides a rule.** It is delivered separately, marked as background, with its author and date.
- **When a rule's text changes, its notes are held back.** The agent is only told how many need a look. Confirm them on the approval screen, or with `agentnet -p . notes keep ID`. Delete one with `notes remove ID`.
- **When a function changes, its notes stay** and are marked as written for earlier code. If the function is renamed, `agentnet notes` shows that it was not found.
- **Notes are for people to write.** The command needs a terminal, and there is no MCP tool for it. This stops an agent from saving its own guess through AgentNet. A program that runs with your account could still edit the files.

A note holds up to 600 characters and a file up to 500 notes. Do not write secrets in notes. A filter rejects common patterns but cannot catch everything. Workspaces with an access grant do not support notes.

## Remote adapters

The following are sample entries in the sources array. Replace all placeholders with your own authorized resources. Start with one. A local config can combine both local and remote entries. An unreachable selected record invalidates the refresh for the entire workspace.

```json
[
  {"id":"RET-42","kind":"ticket","provider":"jira","tenant":"example","issue":"RET-42","auth_env":"ATLAS_AUTH"},
  {"id":"POL-9","kind":"policy","provider":"confluence","tenant":"example","page":"12345","auth_env":"ATLAS_AUTH"},
  {"id":"GH-9","kind":"ticket","provider":"github","owner":"example","repo":"shop","number":9,"auth_env":"GH_AUTH"},
  {"id":"PR-17","kind":"change","provider":"github_pr","owner":"example","repo":"shop","number":17,"auth_env":"GH_AUTH"},
  {"id":"BB-8","kind":"change","provider":"bitbucket","owner":"example","repo":"shop","number":8,"auth_env":"BB_AUTH"},
  {"id":"MR-2","kind":"change","provider":"gitlab","project":1234,"number":2,"auth_env":"GL_AUTH"},
  {"id":"SP-1","kind":"doc","provider":"sharepoint","site":"site-id","list":"list-id","item":"1","fields":["Title","Description"],"auth_env":"MS_AUTH"},
  {"id":"GC-5","kind":"doc","provider":"guru","card":"card-id","auth_env":"GURU_AUTH"},
  {"id":"TM-3","kind":"discussion","provider":"teams","team":"team-id","channel":"channel-id","message":"message-id","auth_env":"MS_AUTH"},
  {"id":"SL-7","kind":"discussion","provider":"slack","channel":"C1234","ts":"1234567890.000001","auth_env":"SLACK_AUTH"}
]
```

auth_env is the **name** of an environment variable holding the entire Authorization header value, including its scheme, such as Bearer or Basic. Use the correct scheme for the provider and the minimum read access. Inject credentials into the sync process only. Never put secrets into the JSON, commands, examples or repository. Public GitHub, GitLab and Bitbucket resources may omit auth_env. Token acquisition and renewal are external.

| Adapter | Selected content and upstream reference |
|---|---|
| GitHub | [Issue](https://docs.github.com/en/rest/issues/issues) or [PR](https://docs.github.com/en/rest/pulls/pulls) title and body. Git checkout provides code. |
| Jira Cloud | [One issue](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issues/), key, summary and text within ADF description. |
| Confluence Cloud | [One page](https://developer.atlassian.com/cloud/confluence/rest/v2/api-group-page/), title and storage format with headings, tables, links, dates and code macros. |
| Bitbucket Cloud | [PR title and description](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-pullrequests/). |
| GitLab.com | [Merge request](https://docs.gitlab.com/api/merge_requests/) using numeric project ID and project-local IID. |
| SharePoint | [List item](https://learn.microsoft.com/en-us/graph/api/listitem-get) via Microsoft Graph, selected fields only. No binary document extraction. |
| Guru | [Single card](https://developer.getguru.com/docs/getting-started) title and content. |
| Teams | [Channel message](https://learn.microsoft.com/en-us/graph/api/chatmessage-get) via Microsoft Graph. |
| Slack | [Selected thread](https://docs.slack.dev/reference/methods/conversations.replies/) including replies. Up to 20 pages of 15 messages. |

The connector contracts were tested with synthetic JSON. No sandbox credentials or live end-to-end verification are included. Some providers require particular account types and grants. Check the actual returned text before approving any rule. HTML normalization may lose structure and tables. Chat providers cannot be designated as policy.

## Refresh

```sh
agentnet -c /private/project.json sync
agentnet -c /private/project.json watch --interval 300
```

Watch checks each selected record and incrementally reindexes changes. Stop with Ctrl+C. Use an interval of at least 30 seconds and a fresh_seconds window larger than the polling interval plus worst-case refresh time. The default window for remote records is 900 seconds. Respect provider limits. The client retries short 429, 502, 503 and 504 responses twice. Longer waits and incomplete threads fail closed. Stop polling and correct repeated failures. No redirects, OAuth flow, tenant-wide crawl, native permission mirror or write API is implemented.

To remove a record, remove the corresponding config entry and rule bindings, then sync. If a previously selected record returns forbidden or missing, reads stop until a valid sync succeeds. The operator must handle local retention and any data already sent to clients.

## Conditional requests

Sync still contacts every remote source. For a single-segment record with a valid ETag, the next sync can send If-None-Match. A 304 reuses the verified local text. A 200 normalizes a new version. Changed credentials, changed source settings, different grants, failed refreshes, multi-segment bodies and paginated Slack threads require full reads. The private database stores the validator and a fingerprint of the specification and request headers. Treat it as sensitive. Providers may ignore conditional requests.

## Operator grants

For a private, single-user index, optionally add `"principal": "dev-a", "access_file": "grant.json"` to the trusted manifest. Keep the grant outside all checkouts and writable only by the operator. Here is a grant for the network example. Replace the expiry with a suitable future Unix timestamp in seconds.

```json
{"principal":"dev-a","sources":["OPS-12","SLA-3","OLD-1"],"expires":1800000000}
```

The grant must cover **every configured record**. Sync and reads, including warm cache hits, stop on a missing grant, an expired deadline, a principal mismatch or a missing source. A changed grant requires sync. This prevents a hidden policy from being silently dropped from a decision. Remove inaccessible records and adjust the corresponding rules in the trusted manifest before rebuilding a smaller index.

The principal is a fixed operator label. It does not authenticate a client. Git checkout access remains an OS responsibility. Use separate directories and OS accounts for different readers. There is no upstream ACL synchronization, and revocation cannot recall previous responses or exports.

## Synchronize a reader's upstream access

For one operator and one private index, opt into delegated access checks with `permission_seconds`. Use a user credential for each configured service. The operator pins the upstream user ID from a trusted account. A service-wide credential can expose more than an individual should see. Never use a shared index to serve multiple users.

```json
{
  "root": "../shop",
  "permission_seconds": 180,
  "sources": [
    {"id": "GH-9", "kind": "ticket", "provider": "github",
     "owner": "example", "repo": "shop", "number": 9,
     "auth_env": "GH_AUTH", "upstream_id": "123456"}
  ]
}
```

Replace the synthetic values. Set the authorization header only in the operator's refresh environment. Start a private refresh process and run the read-only server separately without credentials.

```sh
agentnet -c /private/project.json watch --interval 60
```

In another terminal, check the verified record count and the Unix timestamps under `access` before connecting a client.

```sh
agentnet -c /private/project.json status
```

Each refresh fetches the current account from a fixed provider endpoint. The response must match the configured string ID. AgentNet then makes a full read of each selected record using the same authorization header. This mode disables conditional requests. All remote sources must support the check, and each host must use a single reader.

| Provider | Current account | Pin this field |
|---|---|---|
| GitHub issues and PRs | [Authenticated user](https://docs.github.com/en/rest/users/users#get-the-authenticated-user) | id |
| Jira Cloud | [Myself](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-myself/) | accountId |
| Confluence Cloud | [Current user](https://developer.atlassian.com/cloud/confluence/rest/v1/api-group-users/) | accountId |
| Teams and SharePoint | [Microsoft Graph delegated user](https://learn.microsoft.com/en-us/graph/api/user-get) | id |
| Bitbucket Cloud | [Current user](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-users/) | uuid including braces |
| GitLab.com | [Authenticated user](https://docs.gitlab.com/api/users/) | id |

Slack and Guru are unsupported in this mode. Keep them in a separate operator-approved index. API behavior has been tested with synthetic responses only.

### Expiry and revocation

The access lifetime is 1–900 seconds from refresh start. The shortest of this lifetime, the remote freshness limit and the optional local grant deadline wins. Allow enough time for polling plus a full refresh. Offline reads can continue until that deadline or a failed refresh, whichever comes first.

A failed account check or record read blocks the whole snapshot and clears the index tables and disk result cache. This also applies to transient read failures. Restore the correct grants and run a successful sync to rebuild. Other failures such as invalid configuration also block reads but may leave old data on disk. Exports, prior client responses, OS caches and backups remain outside the revocation boundary.

This verifies effective read access to selected records on a schedule. It does not replicate group membership, authorize each MCP caller, revoke a Git checkout or provide an instantaneous revocation guarantee.

## Background refresh

The operator can run one foreground worker under a service manager. The read-only MCP server stays separate. Start with the synthetic shop and edit a source record in a temporary copy to see a refresh.

```sh
python -m pip install '.[events]'
python -m agentnet -c examples/agentnet.json watch --events --interval 300
```

The worker runs sync at startup, coalesces bursts of local file events and periodically reconciles the full inventory. It watches checkout roots and the parent directories of the manifest, selected files, grant and custom encoder. Use dedicated directories. Restart the watcher after changing root or source paths. Every sync still checks configured remote records and reads local bytes. Extraction and vector updates apply only to changed inputs. Graph edges are recomputed on content changes. Use a shorter interval for stricter permission deadlines.

### Signed GitHub notifications

Use a separate, high-entropy webhook secret per workspace. Set `AGENTNET_WEBHOOK_SECRET` through the operator environment with at least 32 random bytes. Keep it out of the manifest and MCP environment. The webhook listener is off until you specify a port.

```sh
agentnet -c /private/project.json watch --events --github-port 8743 --interval 120
```

The listener binds only to `127.0.0.1`. For hosted GitHub deliveries an operator must provide an authenticated HTTPS forwarding route to `POST /hooks/github` that preserves the original body and headers. Configure JSON delivery and the [GitHub webhook signature](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries). No tunnel is created automatically.

The worker validates the SHA-256 signature over the raw request, accepts up to 1 MB, and schedules a refresh for issues, pull_request and push events. The last 256 accepted body signatures are deduplicated in memory. A 202 response acknowledges scheduling. A 204 means ignored or duplicate. The worker reads only the trusted manifest and never imports webhook content. A push does not pull Git changes. Update the checkout independently. Other providers use periodic refresh. Stop with Ctrl+C.

## Incremental SharePoint and GitHub reads

For selected supporting records, add `"incremental": true`. These example entries belong in the trusted manifest's sources array. Keep tickets and approved policies on direct reads.

```json
[
  {"id":"SP-2","kind":"doc","provider":"sharepoint","site":"site-id","list":"list-id","item":"2","fields":["Title","Summary"],"auth_env":"MS_AUTH","incremental":true},
  {"id":"GH-8","kind":"change","provider":"github_pr","owner":"example","repo":"shop","number":8,"auth_env":"GH_AUTH","incremental":true}
]
```

The first refresh enumerates the containing list or repository. Grant access only where reading that collection is authorized. The engine discards unselected content and fetches selected records through their normal endpoints. It groups requests by host, collection and credential binding. Individual ETags are disabled on these reads.

- [Microsoft Graph list changes](https://learn.microsoft.com/en-us/graph/api/listitem-delta) are consumed through the final delta link. Deleted items leave the index. Continuation links must stay on the configured list and Graph host.
- [GitHub issues and pull requests](https://docs.github.com/en/rest/issues/issues#list-repository-issues) use pages of 100 and an updated-time cursor with one second of overlap. Disappearance is detected on the next full reconciliation. A forbidden direct read blocks the refresh.

Only a successful sync commits the next cursor, index and snapshot together. The CLI reports feed_pages and deleted_records. Broken pagination, loops and more than 100 pages fail closed. A retry after failure enumerates the collection again. Credential or selection changes also force reconciliation. Multi-segment records are reread to preserve exact bytes. The freshness deadline bounds reuse across polls. If it expires, sync again. Delegated permission mode revalidates the collection and live records on every refresh. The provider contracts have been tested with fixtures only.
