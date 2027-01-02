# Set up AgentNet

Four short steps. At the end, your coding agent can look up the rules your business approved.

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

## 2. Connect a document

```sh
agentnet app
```

A page opens in your browser. Drop in a document that holds a business rule, such as a policy or a specification. You can also [connect Confluence, Jira, GitHub, GitLab, Guru or Bitbucket](connectors.md#connect-a-whole-space-or-project) there.

![Before you connect a source, the app shows what it will read](app-sources.png)

Do you prefer the terminal? `agentnet add FILE` adds a document and `agentnet sync` reads it.

No document at hand? Save this as `delivery-policy.md`, outside your project, and add it:

```md
# Delivery policy

## Express orders

Express orders must alert at 45 minutes of delay.

Owner: Operations
```

## 3. Approve a rule

Open **Rules** in the app. For each suggestion:

1. Read what the document says.
2. Tick the code that the rule is about. If no code fits, enter a ticket number, or approve it without code.
3. Check the owner and the dates.
4. Choose **Approve rule**, or **Not a rule** to dismiss it.

Your decisions are applied a few seconds after the last one. Choose **Close** when you are done.

Without the app, `agentnet review` opens only this step.

![The approval screen](review-screen.png)

## 4. Ask your agent

Restart your agent in the project. Then describe a change in your own words:

> Customers hear about late express orders too late. Please fix it.

The agent decides when to ask AgentNet. If it doesn't, say "check AgentNet first". To see the same information yourself, run:

```sh
agentnet assist "Customers hear about late express orders too late"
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
| `clarify` in an answer | AgentNet needs a decision. Read the question it asks. Often a rule's text changed and needs a new review |
| The agent never uses AgentNet | Restart it, run `agentnet agents`, then ask it to "check AgentNet first" |
| A new file is missing | Run `git add` on it. AgentNet only reads files that Git tracks |
| A PDF is refused | It may be a scan without text. Run text recognition (OCR) on it first |

Still stuck? [Open an issue](https://github.com/isaac-rnd/agentnet-context/issues). Leave out private text and passwords.

## Next

- [Connect sources, approve rules and leave notes](connectors.md)
- [Advanced setup](advanced-setup.md): VS Code, access limits and manual configuration
