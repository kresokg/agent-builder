"""Starter templates for `agentb new`."""

from __future__ import annotations

TEMPLATES: dict[str, str] = {
    "assistant": """\
name: {name}
description: A general helper that can read files in this folder.
effort: medium

instructions: |
  You are a concise, careful assistant. Answer the user's question directly.
  Use the tools to look at files before making claims about them.

tools: [list_dir, read_file]

permissions:
  tools:
    list_dir: allow
    read_file: allow
    "*": ask
  read_paths: ["."]

budget:
  max_turns: 15
  max_usd: 0.50
""",
    "coder": """\
name: {name}
description: Reads, edits and tests code in this folder.
effort: high

instructions: |
  You are a senior software engineer working in the current repository.
  Read the relevant code before changing it, keep changes small, and run the
  tests after editing. Finish with a short summary of what you changed.

tools: [list_dir, read_file, write_file, shell]

permissions:
  tools:
    list_dir: allow
    read_file: allow
    write_file: ask
    shell: ask
  read_paths: ["."]
  write_paths: ["."]

budget:
  max_turns: 40
  max_usd: 2.00
""",
    "researcher": """\
name: {name}
description: Fetches pages from allowed sites and writes a short brief.
effort: high

instructions: |
  You research a question using the http_get tool on the allowed sites only.
  Cite the URL for every fact. Write the final brief to notes/brief.md.

tools: [http_get, write_file]

permissions:
  tools:
    http_get: allow
    write_file: allow
  write_paths: ["notes"]
  allowed_hosts: ["en.wikipedia.org", "docs.python.org"]

budget:
  max_turns: 20
  max_usd: 1.00
""",
}


def render_template(template: str, name: str) -> str:
    return TEMPLATES[template].format(name=name)
