# AgentNet Context

[![Validation](https://github.com/isaac-rnd/agentnet-context/actions/workflows/test.yml/badge.svg)](https://github.com/isaac-rnd/agentnet-context/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)

**Your coding agent can read your code. AgentNet tells it what the business approved.**

Your policy says customers can return an order within 14 days. The code says 30. An agent that only sees the code can't know that.

AgentNet connects your pages, tickets, pull requests, notes, code and tests on your computer, and your agent asks it over MCP. You ask in your own words: *"Customers complain about our refunds."* Your agent gets the approved rule, who owns it, the line of code that disagrees, and the tests that use it.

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

**2. Start with one document**

Go to your project and give AgentNet a policy, a specification or any page that holds business rules.

```sh
cd /path/to/your/project
agentnet start path/to/policy.docx
```

**3. Let your agent find the numbers**

Restart your agent in the project and say:

> Link our rules to the code.

Your agent looks for the line in the code that carries out each rule. AgentNet checks that the sentence and the number really exist. Then it waits for you.

**4. Approve what is right**

```sh
agentnet app
```

Open **Rules**. You see the sentence, the line of code and both numbers. Nothing counts until you approve it. Without an agent, you can choose the number yourself.

![The page says at most 14 days, the code says 30 days. You decide whether this is the right number.](docs/app-link.png)

**5. Keep them together**

```sh
agentnet check
```

```text
DIFFERS      refund_window
    Approved: 14 days   “Customers must request a refund within 14 days.”
    Code:     30 days   shop/returns.py line 1
    Owner:    Finance
```

This check uses no AI. It gives the same answer every time, and you can run it as often as you like.

**Then work as usual**

Describe a change to your agent as you would to a colleague. It gets the rules that belong to the request.

> Customers complain about our refunds. Please look into it.

To see what your agent would be told, run `agentnet assist "your question"`.

**See why things belong together**

Open **Context** in the app and choose a function, page or ticket. Every link says where it comes from. A solid line was found in your code or documents. A dashed line is a suggestion.

![The function low_battery, linked to a page, two tickets, a change, a test and two functions](docs/app-context.png)

**Share it with your team**

Choose **Share** next to a rule. It becomes a readable file in your repository, and [one small workflow file](docs/team.md#3-show-it-in-every-pull-request) shows in every pull request when a change leaves an approved number:

| Approved | Before | Now | Where |
|---|---|---|---|
| 14 days | 14 days | 30 days | `shop/returns.py:1` |

Something not working? See the [setup guide](docs/start.md#if-something-goes-wrong).

## What you can add

| Source | How |
|---|---|
| Markdown, text, HTML, Word and PDF files | `agentnet app`, or `agentnet add FILE` |
| A whole Confluence space, Jira project or Guru collection, or a GitHub, GitLab or Bitbucket repository | `agentnet app`, or `agentnet connect`. [See an example for each](docs/connectors.md#connect-a-whole-space-or-project) |
| One Slack thread, Teams message or SharePoint list item | [The project file](docs/advanced-sources.md) |
| Your code | Nothing to do. Functions are read in Python, JavaScript, TypeScript, Java, Go and Rust, and other files as text |
| A reason that isn't written down anywhere | `agentnet notes add "..." --rule NAME` |

## Good to know

- **You stay in control.** AgentNet only suggests rules. A person approves each one, and agents have no tool for it.
- **Your agent suggests, you approve.** In a test with 60 rules for six business applications, two models found the right line for 48 and 44 of the 48 rules that exist in the code. One suggestion was wrong, so check what you approve. [How we measured](docs/evaluation.md#can-an-agent-find-the-number).
- **The check compares numbers.** It does not understand everything around them, and it can be worked around. Keep your tests and reviews.
- **Rules stay current.** If the approved text changes, the rule pauses until someone reviews it again.
- **Check the suggestions.** In our test, about 3 in 10 suggestions were not rules, and some real rules were missed. [How we measured](docs/connectors.md#how-good-are-the-suggestions).
- **It finds the right place more often, but not always.** For 867 real changes in four open-source projects, the answer named a function that the maintainers then edited in 364 cases. The version before did so in 158. [How we measured](docs/evaluation.md#real-change-requests).
- **We don't claim lower cost yet.** The [benchmark](docs/benchmark.md) that can show it is ready, but has not been run with a real model.
- **Your agent's model sees what AgentNet returns.** That includes your rules and parts of your documents, so only add what you may share with it.
- **This is a preview for one person per computer.** Don't use it as a shared server.

## Learn more

- [Set up AgentNet](docs/start.md): every step in detail, updates and removal
- [Documents, rules and notes](docs/connectors.md): connect sources, approve rules, leave notes
- [Share rules with your team](docs/team.md): files in the repository, pull requests, a page for everyone
- [Demos and advanced features](docs/examples.md): try it without a project, check patches, compare results
- [How it works, privacy and limits](docs/architecture.md)
- [What's new](CHANGELOG.md) · [Website](https://isaac-rnd.github.io/agentnet-context/)

## Contribute

Ideas, questions and fixes are welcome. Start with the [contributing guide](docs/contributing.md) or [open an issue](https://github.com/isaac-rnd/agentnet-context/issues).

AgentNet is the project's working name. It is independent of other projects with similar names. Code and examples are licensed under [Apache-2.0](LICENSE).
