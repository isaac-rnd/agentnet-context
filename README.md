# AgentNet Context

[![Validation](https://github.com/isaac-rnd/agentnet-context/actions/workflows/test.yml/badge.svg)](https://github.com/isaac-rnd/agentnet-context/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)

**Your coding agent can read your code. AgentNet tells it what the business approved.**

Your policy says late express orders must trigger an alert at 45 minutes. The code says 60. An agent that only sees the code can't know that.

With AgentNet, you ask in your own words: *"Customers hear about late express orders too late."* Your agent gets the approved rule, who owns it, and the exact line of code that disagrees.

It works with **Claude Code, Codex and GitHub Copilot CLI**. It runs on your computer and is free and open source.

## Get started

You need Python 3.11 or newer, Git, and a project with at least one commit.

**1. Install it and connect your agents**

```sh
git clone https://github.com/isaac-rnd/agentnet-context.git
cd agentnet-context
python install.py /path/to/your/project --agents
```

On some computers the command is `python3`. The installer finds the agents you have and connects them. It then prints your next steps.

**2. Add a document**

Go to your project and add a policy, a specification or any page that holds business rules.

```sh
cd /path/to/your/project
agentnet add path/to/delivery-policy.docx
agentnet sync
```

**3. Approve a rule**

```sh
agentnet review
```

A page opens in your browser. It shows the rules AgentNet found, in the document's own words, next to the code they may affect. Nothing counts as a rule until you approve it.

![The approval screen. The page says at least 45, the code says at least 60.](docs/review-screen.png)

**4. Ask your agent**

Restart your agent in the project and describe the change as you would to a colleague. There is no special command to learn.

> Customers hear about late express orders too late. Please fix it.

To see what your agent would be told, run `agentnet assist "your question"`.

Something not working? See the [setup guide](docs/start.md#if-something-goes-wrong).

## What you can add

| Source | How |
|---|---|
| Markdown, text, HTML, Word and PDF files | `agentnet add FILE` |
| Confluence, Jira, GitHub, GitLab and Guru | `agentnet connect`. [See an example for each](docs/connectors.md#connect-a-whole-space-or-project) |
| A reason that isn't written down anywhere | `agentnet notes add "..." --rule NAME` |

## Good to know

- **You stay in control.** AgentNet only suggests rules. A person approves each one, and agents have no tool for it.
- **Rules stay current.** If the approved text changes, the rule pauses until someone reviews it again.
- **Check the suggestions.** In our test, about 3 in 10 suggestions were not rules, and some real rules were missed. [How we measured](docs/connectors.md#how-good-are-the-suggestions).
- **Your agent's model sees what AgentNet returns.** That includes your rules and parts of your documents, so only add what you may share with it.
- **This is a preview for one person per computer.** Don't use it as a shared server.

## Learn more

- [Set up AgentNet](docs/start.md): every step in detail, updates and removal
- [Documents, rules and notes](docs/connectors.md): connect sources, approve rules, leave notes
- [Demos and advanced features](docs/examples.md): try it without a project, check patches, compare results
- [How it works, privacy and limits](docs/architecture.md)
- [What's new](CHANGELOG.md) · [Website](https://isaac-rnd.github.io/agentnet-context/)

## Contribute

Ideas, questions and fixes are welcome. Start with the [contributing guide](docs/contributing.md) or [open an issue](https://github.com/isaac-rnd/agentnet-context/issues).

AgentNet is the project's working name. It is independent of other projects with similar names. Code and examples are licensed under [Apache-2.0](LICENSE).
