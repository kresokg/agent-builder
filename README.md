# agentb

Describe an agent in one YAML file, then run it, watch every step and keep it on a budget.

```bash
pip install -e .            # Python 3.11+
# Set ANTHROPIC_API_KEY in your environment or a local .env file.

agentb new helper           # writes helper.yaml
agentb run helper.yaml "What's in this folder?"
agentb trace                # see every step of the last run
```

## What you get in v0.1

- **One file per agent.** It holds the model, instructions, tools, MCP servers, permissions and budget. Unknown fields are errors.
- **MCP built in.** Any stdio MCP server plugs in with three lines, and its tools show up as `server__tool`.
- **Permissions that hold.** Each tool is set to `allow`, `ask` or `deny`. File tools are fenced to the paths you list, and `http_get` reaches only the hosts you list.
- **Budgets.** Runs stop at a maximum number of turns or a dollar amount, and every turn reports its cost.
- **Traces.** Every run writes a JSONL log of model turns, tool calls, permission decisions and costs.
- **Model options.** Runs use adaptive thinking, effort control, prompt caching and server-side refusal fallbacks.

## Example

```yaml
name: hello
effort: low
instructions: |
  You are a friendly demo agent. Use the clock tools for anything about time.
tools: [list_dir]
mcp_servers:
  - name: clock
    command: python
    args: ["mcp_servers/clock_server.py"]
permissions:
  tools: { list_dir: allow, clock__*: allow, "*": deny }
budget: { max_turns: 6, max_usd: 0.10 }
```

```bash
agentb run examples/hello.yaml "What time is it in Zagreb?"
```

More examples are in [`examples/`](examples/), and the full format is in [`docs/SPEC.md`](docs/SPEC.md).

## Security

Review agent files and local `.env` files before running them. MCP servers start
immediately and shell commands run with your account's permissions. Neither runs in
a sandbox. Only enable trusted servers and inspect commands before approving them.
Keep secrets outside the workspace. Tool output goes to the model, and local traces
can contain prompts, file contents and tool arguments.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
```

The tests run offline. A scripted fake client drives the loop, a mocked HTTP transport
checks the real SDK's wire format, and the `hello` example talks to a real MCP server
over stdio.

## Roadmap

1. ✅ Spec, CLI and walking skeleton (this release)
2. Eval-first engine: `agentb create "<description>"`, `agentb eval`, shell sandbox, tested templates
3. Web builder and playground (`agentb serve`)
4. Triggers, Docker and HTTP export, and `agentb improve`
