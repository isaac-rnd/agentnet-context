# Set up AgentNet

Six short steps. At the end, your coding agent can look up the rules your business approved.

**You need**

- Python 3.11 or newer
- Git
- A project in a Git repository with at least one commit
- Claude Code, Codex or GitHub Copilot CLI, if you want to connect an agent

## 1. Install

Download AgentNet to a folder **outside** your project, then run the installer. Replace the path with your own project.

```sh
git clone https://github.com/isaac-rnd/agentnet-context.git
cd agentnet-context
python install.py /path/to/your/project --agents
```

If `python` is not found, use `python3`, or `py` on Windows.

The installer:

1. Creates a private folder, `.agentnet`, in your home folder. Your project's files are not changed.
2. Reads the files that Git tracks in your project.
3. Connects each agent it finds: Claude Code, Codex or GitHub Copilot CLI.

Leave out `--agents` if you don't want to connect an agent yet.

It then tells you how many functions, tests and pages it found. AgentNet reads functions in Python, JavaScript, TypeScript, Java, Go and Rust. With another language, rules from your documents still work.

**Check that it works.** Go to your project and run:

```sh
cd /path/to/your/project
agentnet agents
```

You should see `connected` next to your agents. If the `agentnet` command is not found, run the `export PATH` line that the installer printed.

## 2. Start with one document

Choose a document that holds a business rule, such as a policy or a specification. It can be a Word, PDF, HTML, Markdown or text file.

```sh
agentnet start path/to/policy.docx
```

AgentNet reads the document, connects your agents, and tells you how many sentences hold a number.

No document at hand? Save this as `refund-policy.md`, outside your project, and change the numbers to fit your code:

```md
# Refund policy

## Refund window

Customers must request a refund within 14 days.

Owner: Finance
```

You can [connect Confluence, Jira, GitHub, GitLab, Guru or Bitbucket](connectors.md#connect-a-whole-space-or-project) later.

## 3. Let your agent find the numbers

Restart your agent in the project and say:

> Link our rules to the code.

Your agent searches the code for the number that belongs to each sentence. AgentNet then checks, without AI, that the sentence is really on the page and the number is really on that line. It compares the two by itself.

Your agent's model reads these sentences and parts of your code.

**No agent?** Go on to the next step. You can choose each number yourself.

## 4. Approve what is right

```sh
agentnet app
```

Open **Rules**. For each suggestion:

1. Read what the document says.
2. Look at **The number in the code**. Tick it if it is the right one, or choose **Wrong number**. Without a suggestion, open **Choose the number yourself** and search.
3. If the code does not say its unit, choose it. For example, the code may count in seconds.
4. Check the owner and the dates.
5. Choose **Approve rule**, or **Not a rule** to dismiss it.

![The page says at most 14 days, the code says 30 days](app-link.png)

If the two numbers differ, your approval means that the page is right and the code must change. If the page is wrong, correct the page first.

Your decisions are applied a few seconds after the last one. Choose **Close** when you are done.

## 5. Compare them at any time

```sh
agentnet check
```

| Result | Meaning |
|---|---|
| agrees | The code has the approved number |
| DIFFERS | The code has another number. You see both, and who owns the rule |
| not checked | The number moved, the page changed, or the approval ended. The answer says what to do |

This check uses no AI. It compares numbers, so keep your tests and reviews.

**Tell Claude Code at once.** With this command, Claude Code hears it right after an edit that leaves an approved number:

```sh
agentnet agents add claude --check-edits
```

It adds one entry to `.claude/settings.local.json` in your project. `agentnet agents remove claude` takes it out again.

## 6. Work as usual

Describe a change to your agent in your own words:

> Customers complain about our refunds. Please look into it.

The agent decides when to ask AgentNet. If it doesn't, say "check AgentNet first". To see the same information yourself, run:

```sh
agentnet assist "Customers complain about our refunds"
```

The answer shows the rule, who approved it, and whether the code agrees with the approved number. If a page may hold a rule that nobody has approved, the answer names the page.

## Connect Claude Code, Codex and Copilot

If you used `--agents`, this is already done. These commands let you change it later:

| Command | What it does |
|---|---|
| `agentnet agents` | Shows which agents are connected |
| `agentnet agents add` | Connects every agent it finds |
| `agentnet agents add codex` | Connects only the one you name: `claude`, `codex` or `copilot` |
| `agentnet agents add --preview` | Shows the commands without running them |
| `agentnet agents remove` | Disconnects them |

- **Your settings are safe.** AgentNet uses each agent's own command to add itself. It leaves your other connections alone.
- **Other projects are not affected.** Codex and Copilot keep one list for the whole computer, but AgentNet stays silent in projects you have not set up.
- **Your edits are picked up automatically.** AgentNet reads changed files again before each answer. New files count once you `git add` them.
- **Connected pages need refreshing.** Pages from Confluence, Jira and similar services expire after 15 minutes. Keep `agentnet watch` running in a terminal while you work, or run `agentnet sync`.

This was tested with the command-line versions of all three agents on Linux. Desktop apps and editor extensions have not been tested. For VS Code, see [advanced setup](advanced-setup.md#install-the-vs-code-extension).

## Add another project

You only install once. For each new project:

```sh
cd /path/to/another/project
agentnet onboard .
agentnet agents add
```

## Update

Download the latest version and run the installer again. Your rules, notes and settings are kept.

```sh
cd agentnet-context
git pull
python install.py /path/to/your/project --agents
```

Then restart your agents. An agent that is still open keeps using the old version.

Some updates change how documents are read. In that case, AgentNet asks you to review the affected rules again. If you see `Another version of AgentNet read this project`, run `agentnet sync` once.

## Remove

Disconnect your agents first. Then delete the `.agentnet` folder in your home folder. **This also deletes your approved rules and private notes.**

```sh
agentnet agents remove
```

If `.local/bin/agentnet` exists in your home folder, delete that too.

## If something goes wrong

| What you see | What to do |
|---|---|
| `agentnet: command not found` | Run the `export PATH` line that the installer printed, or open a new terminal |
| `No project is set up here` | Go to your project folder, then run `agentnet onboard .` |
| `Index unavailable or stale` | Run `agentnet sync` |
| `Approval is a human step` | Run the command in your own terminal, not inside an agent |
| A connected service does not work | Run `agentnet doctor`. It tests each step and says what to change |
| Jira or Confluence answers `404` for everything | The site may be asleep or the product switched off. Open it once in your browser, then try again |
| The browser says the address was already used | Each address works once. Stop `agentnet app` with Ctrl+C and start it again |
| No suggestions on the approval screen | Run `agentnet sync` first. If there are still none, check that the page states a clear rule, such as "must" or "within 14 days" |
| The agent says a link was refused | Read the reason in its answer. Often the sentence was not copied exactly |
| `The linked number is no longer there` | The code was renamed or moved. Open Rules in `agentnet app` and link the number again |
| `clarify` in an answer | AgentNet needs a decision. Read the question it asks. Often a rule's text changed and needs a new review |
| The agent never uses AgentNet | Restart it, run `agentnet agents`, then ask it to "check AgentNet first" |
| A new file is missing | Run `git add` on it. AgentNet only reads files that Git tracks |
| A PDF is refused | It may be a scan without text. Run text recognition (OCR) on it first |

Still stuck? [Open an issue](https://github.com/isaac-rnd/agentnet-context/issues). Leave out private text and passwords.

## Next

- [Share rules with your team](team.md) and see them in every pull request
- [Connect sources, approve rules and leave notes](connectors.md)
- [Advanced setup](advanced-setup.md): VS Code, access limits and manual configuration
