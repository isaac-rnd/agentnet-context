# Documents, rules and notes

This page follows the order you will use: **add documents, approve rules, leave notes.** You can do all of it in your browser with `agentnet app`, or with the commands below. Run every command inside your project. If you haven't installed AgentNet yet, [start here](start.md).

## Add your own files

```sh
agentnet add path/to/delivery-policy.docx
agentnet sync
```

Add `--preview` to see what would be read without adding it.

| Type | What AgentNet reads | What it does not read |
| --- | --- | --- |
| Markdown, text | Everything | |
| HTML | Headings, lists, tables, links and code | Styling |
| Word (.docx) | Headings, lists, tables and footnotes | Headers, footers and images |
| PDF | The text, with headings where the type is larger | Table columns, and scans without text |

Crossed-out and hidden text is left out, and AgentNet tells you when that happens. A file can be up to 8 MB. Save older Word files as .docx, and PowerPoint or Excel files as PDF.

In `agentnet app` you can drop several files at once. AgentNet keeps its own copy of each, so drop the file again when it changes.

When you edit the file, run `agentnet sync` again.

## Connect a whole space or project

**In your browser:** run `agentnet app`, choose a service, and paste a token. AgentNet lists what the token can read, and shows what it will read before you connect. It keeps the token in memory until you close the app.

**In the terminal** there are three steps. Do this if you want to keep the pages fresh with `agentnet watch`.

**1. Create a read-only access token** in the service, and put it in an environment variable. AgentNet saves the variable's name, never the token.

| Service | Give the token only this |
|---|---|
| GitHub | A fine-grained token for the repositories you need, with read access to **Issues** and **Pull requests** |
| GitLab | The scope `read_api` |
| Jira | A token without scopes reads whatever you can read. With scopes, choose `read:jira-work` and also pass `--cloud-id` |
| Confluence | The same. With scopes, choose `read:space:confluence` and `read:page:confluence`, and also pass `--cloud-id` |
| Bitbucket | An API token with `read:workspace:bitbucket`, `read:repository:bitbucket` and `read:pullrequest:bitbucket` |
| Guru | A user token. It reads whatever you can read |

To find the cloud ID, open `https://YOUR-SITE.atlassian.net/_edge/tenant_info`.

For **Confluence and Jira**, use your email address and an API token:

```sh
printf "Email: "; read -r EMAIL
printf "API token: "; read -rs ATLAS_KEY
export ATLAS_AUTH="Basic $(printf '%s:%s' "$EMAIL" "$ATLAS_KEY" | base64 | tr -d '\n')"
```

For **GitHub or GitLab**:

```sh
printf "Access token: "; read -rs GIT_KEY
export GIT_AUTH="Bearer $GIT_KEY"
```

For **Guru** and **Bitbucket**, use the first example with the email and token for that service, and name the variable `GURU_AUTH` or `BUCKET_AUTH`.

These lines are for macOS and Linux. They last until you close the terminal.

**2. Connect it.** The name in capitals, such as `DOCS`, is your choice. It becomes the start of each page's ID.

Not sure what to enter? Let AgentNet list what your token can read:

```sh
agentnet connect confluence --tenant example --auth-env ATLAS_AUTH --list
```

```sh
# Confluence: example.atlassian.net, space ENG
agentnet connect confluence DOCS --tenant example --space ENG --auth-env ATLAS_AUTH

# Jira: project OPS
agentnet connect jira TRACK --tenant example --project OPS --auth-env ATLAS_AUTH

# GitHub: issues and pull requests in example/shop
agentnet connect github SHOP --owner example --repo shop --auth-env GIT_AUTH

# GitLab: issues, merge requests and wiki pages in example/shop
agentnet connect gitlab LAB --project example/shop --auth-env GIT_AUTH

# Guru: one collection
agentnet connect guru CARDS --collection "Operations" --auth-env GURU_AUTH

# Bitbucket: pull requests in example/shop
agentnet connect bitbucket PULLS --owner example --repo shop --auth-env BUCKET_AUTH
```

Add `--preview` to count what would be read without connecting it, or `--check` to test every step.

**3. Read it.**

```sh
agentnet sync
agentnet connections
```

The first sync reads everything. Later ones fetch only what changed. `agentnet connections` shows how each source is doing:

| Status | Meaning |
| --- | --- |
| ok | Everything was read |
| partial | There is more to read. Run `agentnet sync` again |
| stale | The service could not be reached. The last copy is kept for up to 24 hours |
| lost | The service refused access, so its pages were removed. Check your token |
| failed | Nothing could be read. The error says why |

If something is wrong, run `agentnet doctor`. It tests the token, the list, the text, a second sync and deleted items for every service. Its report holds no tokens, names or text, so you can share it. To forget a source, run `agentnet disconnect DOCS`.

**Keep it fresh.** Connected pages expire after 15 minutes. Leave this running in the terminal where you set the token:

```sh
agentnet watch
```

Each source holds up to 2,000 items. Raise this with `--limit`, up to 20,000. Pages that look like they contain passwords are skipped.

In your own Python files, AgentNet hides the value of a password or key and keeps the rest. Other files that look like they hold one are left out, and `agentnet sync` names them.

Deleted or newly restricted Jira, GitHub and GitLab items can stay for up to a day. If that matters to you, [shorten the interval](advanced-sources.md#check-for-deleted-items-more-often).

## Find and approve rules

Open **Rules** in `agentnet app`, or run `agentnet review` for this step alone. Each suggestion shows:

- what the document says, in its own words, with the reason and owner if it names them
- the code it may be about, and why AgentNet thinks so
- other pages that give a different number
- **The number in the code**: what the page says, what the code says, and the lines around it

The number comes from your agent, from you, or from similar words. Tick it only if it is the right one. Then read the exact text and choose **Approve rule**. Choose **Not a rule** to dismiss a suggestion.

A rule does not need code. Approve it without code when it is about how people work, or when the code does not exist yet.

![The page says at most 14 days, the code says 30 days](app-link.png)

**Let your agent suggest the numbers.** Say "Link our rules to the code" in Claude Code, Codex or Copilot. AgentNet refuses a suggestion when the sentence is not on the page, the number is not on that line, or the file is a test. At most 20 suggestions can wait for you.

**Add a number later.** In the list of approved rules, choose **Link a number**.

**Take a rule back.** Choose **Withdraw** in the list, or run `agentnet withdraw NAME`. Agents no longer get the rule. The page stays connected.

**What approval means**

- You approve the whole section of the document, not only the sentence shown.
- Your name and the date are saved with the rule. Use `agentnet review --name "Your Name"` to set the name.
- Tickets, chat messages and pull requests can help to find code, but cannot become rules.

**What happens later**

- If the approved section changes, the rule pauses and comes back to this screen. Changes elsewhere in the document don't matter.
- A dismissed suggestion stays hidden until its text changes.
- When your agent works on that code, or asks about the same subject, it gets the rule. If only a few words match, the agent gets the name of the rule as a possible one, not as an instruction. Unrelated requests get no rule.
- For a linked number, it also gets a check. `match` means the numbers agree, and `drift` means they don't. Run `agentnet check` to see all of them yourself.
- If the number is renamed or moved, the check says so and asks you to link it again. It never guesses a new place.

**What the check can read**

- Numbers in Python, JavaScript and TypeScript, and in JSON, TOML, YAML and INI settings files. Numbers inside text count too, such as `'10 years'` or `interval '3 months'`.
- Units: 30 days and 720 hours are the same. So are 20 percent and 0.2, and 50 euros and 5000 cents.
- It can't read numbers in a database, in most SQL, or in Java, Go and Rust.
- It compares the number, not the logic around it. Someone can write a second function that ignores the rule, and the check will not notice.

### How good are the suggestions?

AgentNet finds rules by looking for patterns in the wording. It doesn't use an AI model for this.

We tested it on 476 lines from 59 pages of a public company handbook:

| | AgentNet | Simple keyword search |
|---|---|---|
| Suggestions that were really rules | 69% | 54% |
| Rules that were found | 60% | 42% |

These are the scores of the first run, before we fixed what it got wrong. The script below scores the current version, and is higher because of those fixes.

So expect to dismiss about 3 in 10 suggestions. If a page has no suggestions, it may still contain rules. The same author wrote the finder and labelled the test, so treat these numbers as a first estimate. You can [run the test yourself](../tools/eval_rules.py).

### Who can approve?

Only a person at the computer. The app starts from a terminal and refuses to start inside Claude Code, Codex or Copilot. Its address works once, and agents have no tool for approving. A rule that [your team shares](team.md) counts as it stands in the last commit. Any program running under your account could still edit AgentNet's files, so don't treat this as protection against someone with access to your computer.

## Write a reason down once

Some knowledge isn't a rule and isn't on any page, such as why a number was chosen. Save it as a note. Your agent gets it whenever it works on that rule, function or ticket.

```sh
agentnet notes add "The courier needs 15 minutes to reroute a van." --rule express_orders
agentnet notes add "A night job calls this by name." --code shop/dispatch.py#signal_delay
agentnet notes add "Support raised this twice." --ticket OPS-12
```

The rule's name is the **Short name** on the approval screen. You can also leave a note there while you approve.

| Command | What it does |
|---|---|
| `agentnet notes` | Lists your notes |
| `agentnet notes add "..." --rule NAME --share` | Shares the note with your team |
| `agentnet notes keep ID` | Confirms that a note is still true |
| `agentnet notes remove ID` | Deletes a note |

- **Notes are private unless you share them.** A shared note is saved in `.agentnet-notes.jsonl` in your project. Commit that file, and teammates who use AgentNet get the note too. Your name is saved with it, and it stays in Git history after you remove it.
- **A note never overrides a rule.** Your agent sees it as background.
- **When a rule changes, its notes are held back** until someone confirms that they are still true.
- **Only people can add notes.** Agents have no tool for it.

Don't put passwords in notes. A note can have up to 600 characters.

## What has been tested

| Service | Tested with the real service | |
|---|---|---|
| Confluence | Yes | A space with 11 pages, connected to the code it describes |
| Jira | Yes | A small project with made-up tickets: tables, code, links, and edits between two reads |
| GitHub, GitLab, Bitbucket | Yes | Public repositories, up to 1,139 items |
| Guru | Not with this version | Simulated answers only |
| SharePoint, Teams, Slack | No | Simulated answers only |

The automated tests for all services use simulated answers. Before you rely on a source, run `agentnet doctor`, and compare the preview with the original.

To run the tests against your own account, set `AGENTNET_LIVE_JIRA` or the name of another service to its settings as JSON, and run `python -m unittest tests.test_live`.

## Advanced

[Advanced sources](advanced-sources.md) covers single records, SharePoint, Teams and Slack, editing the project file by hand, access limits and background refresh.
