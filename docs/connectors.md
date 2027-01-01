# Documents, rules and notes

This page follows the order you will use: **add documents, approve rules, leave notes.** Run every command inside your project. If you haven't installed AgentNet yet, [start here](start.md).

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
| PDF | The text on each page | Table columns, and scans without text |

Crossed-out and hidden text is left out, and AgentNet tells you when that happens. A file can be up to 8 MB. PowerPoint and Excel are not supported.

When you edit the file, run `agentnet sync` again.

## Connect a whole space or project

Do this once for each service. There are three steps.

**1. Create a read-only access token** in the service, and put it in an environment variable. AgentNet saves the variable's name, never the token.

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

For **Guru**, use the first example with your Guru email and token, and name the variable `GURU_AUTH`.

These lines are for macOS and Linux. They last until you close the terminal.

**2. Connect it.** The name in capitals, such as `DOCS`, is your choice. It becomes the start of each page's ID.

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
```

Add `--preview` to count what would be read without connecting it.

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

**Keep it fresh.** Connected pages expire after 15 minutes. Leave this running in the terminal where you set the token:

```sh
agentnet watch
```

Each source holds up to 2,000 items. Raise this with `--limit`, up to 20,000. Pages that look like they contain passwords are skipped.

Deleted or newly restricted Jira, GitHub and GitLab items can stay for up to a day. If that matters to you, [shorten the interval](advanced-sources.md#check-for-deleted-items-more-often).

## Find and approve rules

```sh
agentnet review
```

A page opens in your browser. Each suggestion shows:

- what the document says, in its own words, with the reason and owner if it names them
- the code it may be about, and why AgentNet thinks so
- other pages that give a different number
- the number in the document next to the number in the code, when both are clear

Read the exact text, tick the code it is about, and choose **Approve rule**. Choose **Not a rule** to dismiss a suggestion. Choose **Finish** to apply your decisions.

![The approval screen](review-screen.png)

**What approval means**

- You approve the whole section of the document, not only the sentence shown.
- Your name and the date are saved with the rule. Use `agentnet review --name "Your Name"` to set the name.
- Tickets, chat messages and pull requests can help to find code, but cannot become rules.

**What happens later**

- If the approved section changes, the rule pauses and comes back to this screen. Changes elsewhere in the document don't matter.
- A dismissed suggestion stays hidden until its text changes.
- When your agent works on that code, it gets the rule and a check. `match` means the numbers agree, and `drift` means they don't. The check compares one number. It doesn't prove that the rest of the code is right, so keep running your tests.

### How good are the suggestions?

AgentNet finds rules by looking for patterns in the wording. It doesn't use an AI model for this.

We tested it on 476 lines from 59 pages of a public company handbook:

| | AgentNet | Simple keyword search |
|---|---|---|
| Suggestions that were really rules | 69% | 54% |
| Rules that were found | 60% | 42% |

So expect to dismiss about 3 in 10 suggestions. If a page has no suggestions, it may still contain rules. The same author wrote the finder and labelled the test, so treat these numbers as a first estimate. You can [run the test yourself](../tools/eval_rules.py).

### Who can approve?

Only a person at the computer. The screen needs a terminal and a one-time key, and agents have no tool for approving. Any program running under your account could still edit AgentNet's files, so don't treat this as protection against someone with access to your computer.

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

GitLab was tested with live public projects during development. The automated tests for all five services use simulated ones. Before you rely on a source, use `--preview` and compare the sample with the original.

## Advanced

[Advanced sources](advanced-sources.md) covers single records, SharePoint, Teams, Slack and Bitbucket, editing the project file by hand, access limits and background refresh.
