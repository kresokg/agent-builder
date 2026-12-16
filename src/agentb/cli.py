"""agentb command line: new, validate, list, run, chat, trace."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from . import __version__
from .config import load_agent
from .engine import AgentSession, format_input
from .templates import TEMPLATES, render_template
from .trace import summarize

DIM, BOLD, RED, GREEN, YELLOW, CYAN, RESET = "\033[2m", "\033[1m", "\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[0m"
if not sys.stdout.isatty():
    DIM = BOLD = RED = GREEN = YELLOW = CYAN = RESET = ""


def _print_event(kind: str, data: dict[str, Any], quiet: bool) -> None:
    if kind == "assistant_text":
        print(f"\n{BOLD}{data['text']}{RESET}")
    elif kind == "error":
        print(f"{RED}{data['message']}{RESET}", file=sys.stderr)
    elif quiet:
        return
    elif kind == "start":
        tools = ", ".join(data["tools"]) or "none"
        print(f"{DIM}agent {data['agent']} on {data['model']} | tools: {tools}{RESET}")
    elif kind == "tool_call":
        colour = GREEN if data["decision"] == "allow" else RED
        print(f"{CYAN}> {data['name']}{RESET} {DIM}{format_input(data['input'])}{RESET} {colour}[{data['decision']}]{RESET}")
    elif kind == "tool_result":
        first = data["output"].strip().splitlines()[:3]
        prefix = f"{RED}  error:{RESET} " if data["is_error"] else f"{DIM}  "
        print(prefix + " | ".join(first)[:200] + RESET)
    elif kind == "turn":
        print(f"{DIM}  turn {data['turn']} · {data['stop_reason']} · ${data['cost_usd']:.4f}{RESET}")


def _make_approver(auto_yes: bool):
    async def approve(name: str, args: dict[str, Any]) -> bool:
        if auto_yes:
            return True
        if not sys.stdin.isatty():
            return False
        answer = await asyncio.to_thread(input, f"{YELLOW}Allow {name}({json.dumps(args)})? [y/N] {RESET}")
        return answer.strip().lower() in {"y", "yes"}

    return approve


def _load_or_exit(path: str):
    try:
        return load_agent(path)
    except FileNotFoundError:
        sys.exit(f"agentb: no such file: {path}")
    except ValidationError as e:
        lines = [f"  {'.'.join(str(p) for p in err['loc']) or '(root)'}: {err['msg']}" for err in e.errors()]
        sys.exit(f"agentb: {path} is not a valid agent:\n" + "\n".join(lines))
    except (ValueError, yaml.YAMLError) as e:
        sys.exit(f"agentb: {path}: {e}")


# ----------------------------------------------------------------------------- commands


def cmd_new(args) -> int:
    out = Path(args.output or f"{args.name}.yaml")
    if out.exists() and not args.force:
        sys.exit(f"agentb: {out} already exists (use --force to overwrite)")
    out.write_text(render_template(args.template, args.name))
    print(f"Created {out} from the '{args.template}' template.")
    print(f"Try it:  agentb run {out} \"what files are in this folder?\"")
    return 0


def cmd_validate(args) -> int:
    cfg = _load_or_exit(args.file)
    print(f"{GREEN}ok{RESET} {cfg.name}: model={cfg.model}, tools={cfg.tools or '[]'}, "
          f"mcp_servers={[s.name for s in cfg.mcp_servers] or '[]'}, workspace={cfg.workspace_path}")
    return 0


def cmd_list(args) -> int:
    found = 0
    for path in sorted(Path(args.dir).rglob("*.y*ml")):
        if any(part.startswith(".") for part in path.parts):
            continue
        try:
            raw = yaml.safe_load(path.read_text())
        except yaml.YAMLError:
            continue
        if isinstance(raw, dict) and "instructions" in raw and "name" in raw:
            found += 1
            print(f"{BOLD}{raw['name']:<24}{RESET} {path}  {DIM}{raw.get('description', '')}{RESET}")
    if not found:
        print("No agents found. Create one with: agentb new my-agent")
    return 0


async def _run(args) -> int:
    cfg = _load_or_exit(args.file)
    if args.model:
        cfg.model = args.model
    session = AgentSession(cfg, approver=_make_approver(args.yes), on_event=lambda k, d: _print_event(k, d, args.quiet))
    async with session:
        result = await session.send(args.task)
    print(f"\n{DIM}status={result.status} turns={result.turns} cost=${result.cost_usd:.4f} trace={result.trace_path}{RESET}")
    return 0 if result.status == "done" else 1


async def _chat(args) -> int:
    cfg = _load_or_exit(args.file)
    print(f"{DIM}Chatting with {cfg.name}. Type 'exit' or press Ctrl-D to quit.{RESET}")
    session = AgentSession(cfg, approver=_make_approver(args.yes), on_event=lambda k, d: _print_event(k, d, args.quiet))
    async with session:
        while True:
            try:
                text = await asyncio.to_thread(input, f"\n{BOLD}you>{RESET} ")
            except EOFError:
                break
            if text.strip().lower() in {"exit", "quit"}:
                break
            if not text.strip():
                continue
            result = await session.send(text)
            if result.status != "done":
                print(f"{YELLOW}stopped: {result.status}{RESET}")
    print(f"{DIM}total cost ${session.total_cost:.4f} · trace {session.trace.path if session.trace else '-'}{RESET}")
    return 0


def cmd_trace(args) -> int:
    if args.file:
        path = Path(args.file)
    else:
        traces = sorted(Path(args.dir).rglob(".agentb/traces/*.jsonl"), key=lambda p: p.stat().st_mtime)
        if not traces:
            sys.exit("agentb: no traces found; run an agent first")
        path = traces[-1]
    print(f"{DIM}{path}{RESET}")
    print(summarize(path))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agentb", description="Build, run and inspect agents defined in YAML.")
    p.add_argument("--version", action="version", version=f"agentb {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("new", help="create an agent YAML from a template")
    s.add_argument("name")
    s.add_argument("-t", "--template", choices=sorted(TEMPLATES), default="assistant")
    s.add_argument("-o", "--output")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("validate", help="check an agent YAML for errors")
    s.add_argument("file")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("list", help="list agent YAML files under a folder")
    s.add_argument("dir", nargs="?", default=".")
    s.set_defaults(func=cmd_list)

    for name, fn, helptext in (("run", _run, "run an agent on one task"), ("chat", _chat, "chat with an agent")):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("file")
        if name == "run":
            s.add_argument("task")
            s.add_argument("--model", help="override the model from the YAML")
        s.add_argument("-y", "--yes", action="store_true", help="approve every 'ask' tool call without prompting")
        s.add_argument("-q", "--quiet", action="store_true", help="only print the agent's replies")
        s.set_defaults(func=lambda a, fn=fn: asyncio.run(fn(a)))

    s = sub.add_parser("trace", help="show a run's trace (latest by default)")
    s.add_argument("file", nargs="?")
    s.add_argument("--dir", default=".")
    s.set_defaults(func=cmd_trace)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
