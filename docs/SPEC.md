# agentb spec (v0.1)

One agent is one YAML file. Everything the agent can see or do is declared there,
so a file can be reviewed like code before it runs.

## Agent file

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `name` | slug | required | Lowercase letters, digits and dashes. Used in traces. |
| `description` | string | `""` | One line shown by `agentb list`. |
| `model` | string | `claude-opus-5-5` | A supported model ID. |
| `effort` | `low`…`max` | `high` | How hard the model thinks. Lower is cheaper and faster. |
| `instructions` | string | required | The system prompt. |
| `tools` | list | `[]` | Builtin tools: `read_file`, `write_file`, `list_dir`, `shell`, `http_get`. |
| `mcp_servers` | list | `[]` | Local MCP servers over stdio (see below). |
| `permissions` | object | ask for everything | What runs without asking (see below). |
| `budget` | object | 25 turns, $1.00 | Hard stops for one task. |
| `workspace` | path | `.` | Folder the file and shell tools work in, relative to the YAML file. |

Strings may use `${VAR}` or `${VAR:-default}`. Values come from the environment, then
from a `.env` file next to the YAML or in the current folder. Unknown fields are errors,
so typos fail fast.

### MCP servers

```yaml
mcp_servers:
  - name: github            # tools appear as github__<tool>
    command: npx
    args: ["-y", "@modelcontextprotocol/server-github"]
    env: { GITHUB_TOKEN: "${GITHUB_TOKEN}" }
    include: [search_issues, get_issue]   # optional allow-list of the server's tools
```

Servers start in the folder that holds the YAML file. `command: python` uses the same
interpreter as agentb. Pass required credentials explicitly through `env`.

### Permissions

```yaml
permissions:
  tools:                # allow | ask | deny, most specific match wins
    read_file: allow
    github__*: allow     # every tool from one MCP server
    github__create_issue: ask
    "*": ask             # fallback; the default is ask
  read_paths: ["."]     # file tools can read here (write_paths are readable too)
  write_paths: ["out"]  # file tools can write only here; empty means no writes
  allowed_hosts: ["docs.python.org"]   # http_get reaches only these (and their subdomains)
```

`ask` prompts in the terminal. In non-interactive runs `ask` becomes `deny`, unless you pass `--yes`.
A denied call returns an error to the model, which then tries another way.

The HTTP tool rejects redirects. Built-in file tools block `.env` files, `.git`
and `.agentb` directories, including their contents. These rules do not limit shell
commands or MCP servers.

Path checks resolve symlinks and `..` first, so `../../etc/passwd` is denied. In v0.1 the
`shell` tool runs with your user's rights inside the workspace. Keep it on `ask` until
the sandbox lands in step 2.

### Budget

```yaml
budget:
  max_turns: 25            # model calls per task
  max_usd: 1.00            # estimated spend per session, from token usage
  max_tokens_per_turn: 16000
```

## CLI

| Command | What it does |
| --- | --- |
| `agentb new NAME [-t assistant\|coder\|researcher]` | Write `NAME.yaml` from a template. |
| `agentb validate FILE` | Check a file and print what the agent will get. |
| `agentb list [DIR]` | Find agent files under a folder. |
| `agentb run FILE "task" [-y] [-q] [--model M]` | Run one task. Exit code 0 means it finished. |
| `agentb chat FILE [-y]` | Multi-turn chat that keeps its history. |
| `agentb trace [FILE] [--dir DIR]` | Pretty-print a trace (the latest by default). |

## Traces

Each session writes `.agentb/traces/<utc-stamp>-<name>.jsonl` in the workspace. There is one
JSON event per line: `start`, `user`, `assistant_text`, `tool_call` (with the permission
decision), `tool_result`, `turn` (stop reason, usage and cost), `error`, `end`.

## How a run works

1. Load the YAML, expand `${VAR}`s and validate.
2. Start the MCP servers and collect their tools with the builtins.
3. Call the model with adaptive thinking, the chosen effort, prompt caching and server-side
   refusal fallbacks where the model supports them.
4. For each tool call, check permissions, run the allowed calls in parallel, and send all
   the results back in one message.
5. Repeat until the model stops calling tools, refuses, or a budget runs out.

## Coming in later steps

- **Step 2:** `agentb create "<description>"` drafts an agent and its evals. Also an `evals/` folder per agent with `agentb eval`, a shell sandbox, keychain secrets, and five tested templates.
- **Step 3:** `agentb serve`, a local web builder and playground.
- **Step 4:** triggers (cron, webhooks, file watch), Docker and HTTP export, and `agentb improve`.
