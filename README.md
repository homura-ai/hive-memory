# hive-memory

One memory about the user, shared by every coding agent on a machine (Claude Code, Codex, anything that speaks MCP or can run a shell command), in the same shape as Claude web's memory: a profile, preferences, topic files and project ("area") files, linked with `[[name]]`.

This repo is the tool only. The memory itself lives in a separate private folder (`~/hive-memory` by default, mode 700) with its own local git history and no remote.

## Store layout

```
~/hive-memory/
  profile.md          who the user is
  preferences.md      how they want agents to work and talk
  topics/<name>.md    interests and recurring subjects
  areas/<name>.md     projects and ongoing efforts
  DELETED.md          things the user deleted; check, add and import reject matches
```

Each memory file:

```markdown
---
name: food
description: "Food and drink tastes — ..."
aliases: [cooking, restaurants]
---

- One fact per bullet
- Links to other files: see [[schedule]]
```

`name` must equal the file name. Descriptions are what an agent sees in the index, so they should say what is inside.

## Commands

| Command | What it does |
|---|---|
| `hive-memory init` | Create the store (mode 700, git repo, `DELETED.md`). |
| `hive-memory index` | Print one line per file (name, aliases, description), built live from the frontmatter: a cheap way for an agent to see what exists. |
| `hive-memory show <name>…` | Print files by name or alias, plus which files link to them. |
| `hive-memory search <terms>…` | Lines containing every term, case-insensitive. |
| `hive-memory add <name> "<fact>"` | Append a fact and commit. Refuses near-duplicates and deleted items; `--kind topic\|area --desc "…"` creates a new file. |
| `hive-memory edit <name> "<old text>" [--new "<fact>"]` | Replace the one fact containing the old text, or remove it when `--new` is omitted, and commit. |
| `hive-memory commit -m "<why>" <files>…` | After editing (or deleting) memory files by hand: lint them and commit only those files. |
| `hive-memory check` | Lint the whole store: frontmatter, names, broken links, deleted items (errors); likely duplicates (warnings). |
| `hive-memory forget "<phrase>"` | Record a deletion in `DELETED.md` and list lines still matching it. |
| `hive-memory import <export>` | Compare a Claude web memory export (folder or .zip) with the store and print only facts it lacks (with the closest existing fact when there is one), skipping deleted items without echoing them. The zip is read in place, never extracted. |

`HIVE_MEMORY_DIR` overrides the store path.

## MCP server

`hive-memory mcp` serves the same operations over MCP (stdio): tools `index`, `show`, `search`, `add`, `edit`, `forget` and `check`. Each call runs the matching command, so locking, linting and commits behave exactly as in the CLI. `import`, `commit` and `init` stay CLI-only.

```sh
# Claude Code (all projects)
claude mcp add --scope user hive-memory -- ~/.local/bin/hive-memory mcp
# Codex
codex mcp add hive-memory -- ~/.local/bin/hive-memory mcp
```

For Codex, add to the `[mcp_servers.hive-memory]` table in `~/.codex/config.toml`: `default_tools_approval_mode = "approve"` (non-interactive sessions otherwise cancel the calls), and `env_vars = ["T3CODE_THREAD_ID", "CODEX_THREAD_ID"]` so commits record the thread.

## Concurrency and history

Writes (`add`, `edit`, `commit`, `forget`) take an exclusive `flock` on `.git/hive-memory.lock`, so parallel agents queue instead of clobbering each other. `commit` stages and commits only the memory files it is given, and `add` / `edit` refuse a file with uncommitted edits, so one agent never commits another's half-finished edit. Commit messages record the agent, thread and session ids found in the environment (`T3CODE_THREAD_ID`, `CODEX_THREAD_ID`, `CLAUDE_CODE_SESSION_ID`, `AI_AGENT`).

## Install

```sh
git clone https://github.com/homura-ai/hive-memory ~/code/hive-memory
ln -s ~/code/hive-memory/hive-memory ~/.local/bin/hive-memory
hive-memory init
```

Python 3.10+ and git; no other dependencies.

## Tests

```sh
python3 -m unittest test_hive_memory.py
```

The tests use throwaway stores with made-up facts.
