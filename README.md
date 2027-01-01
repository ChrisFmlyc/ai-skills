# ai-skills

Personal Claude Code marketplace for managing and deploying skills across work and personal environments.

This repository is a [Claude Code plugin marketplace](https://docs.claude.com/en/docs/claude-code/plugins) — it bundles plugins (collections of skills, agents, commands, and hooks) so they can be installed in any Claude Code environment with a single command.

> **Agents:** see [`AGENTS.md`](./AGENTS.md) for the maintenance rules and the per-platform install procedure you should follow when a human asks you to deploy these skills.

## What's in here

| Plugin | Description |
|--------|-------------|
| [`codereview`](./plugins/codereview) | Code review helpers — `/codereview:fix` works a block of findings, one subagent each; `/codereview:loop` drives a GitHub PR or GitLab MR into the default branch to zero outstanding findings. On GitLab, a Wiz Code false positive is recorded in the repo's `.wiz` file. |
| [`tracing`](./plugins/tracing) | PostHog observability, drop-in and validated. `/tracing:aitrace` wires native PostHog AI tracing (`$ai_*`) into a Mastra app — connector, users/sessions, errors, confirmed landing. `/tracing:oteltrace` instruments any app in any language with OpenTelemetry logs, distributed traces and liveness metrics to PostHog, governed by a bundled OpenTelemetry standard. |
| [`repo`](./plugins/repo) | Repo lifecycle on GitHub or GitLab: bootstrap (`/repo:init`), create branch (`/repo:newbranch`), validate (`/repo:branch`, backed by a hook that blocks commits on `main` and badly named branches before they run), clean up a PR title and body, then pass them through `/unslop` (`/repo:pr`), sync after merge and clear away finished worktrees (`/repo:sync`). |

## Install (humans — Claude Code)

Claude Code is the primary target. Add the marketplace once, then install whichever plugins you want:

```
/plugin marketplace add ChrisFmlyc/ai-skills
/plugin install codereview@ai-skills
```

Restart Claude Code so new slash commands register. After install, `/codereview:fix` and `/codereview:loop` are available.

## Update

```
/plugin marketplace update ai-skills
/plugin update codereview@ai-skills
```

## Uninstall

```
/plugin uninstall codereview@ai-skills
/plugin marketplace remove ai-skills
```

## Other platforms

The plugins also install whole in Codex and the Claude Agent SDK, and as single skills in Claude Desktop and Cursor, with a different procedure on each and the plugin-install rule in `AGENTS.md` § Deployment deciding which skills need the whole plugin. Ask your agent: *"Install the ai-skills `<plugin>` plugin"* and it will read [`AGENTS.md`](./AGENTS.md) and follow the right procedure for the platform it's running on.

## Repository layout

```
ai-skills/
├── .claude-plugin/
│   └── marketplace.json        # marketplace manifest (registers each plugin)
├── plugins/
│   └── <plugin>/
│       ├── .claude-plugin/
│       │   └── plugin.json     # plugin manifest
│       ├── README.md
│       └── skills/
│           └── <skill>/
│               └── SKILL.md    # skill body with YAML frontmatter
├── AGENTS.md                   # instructions for agents
└── README.md
```

Each plugin follows the skill-creator `SKILL.md` layout, so individual skill files are portable to any agent that understands the format.
