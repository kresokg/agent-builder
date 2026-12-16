"""Builtin tools. Each tool is a JSON schema plus an async function that returns text.

Path arguments are resolved inside the agent's workspace and checked against the
permission paths, so a tool call can't read or write outside what the YAML allows.
"""

from __future__ import annotations

import asyncio
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config import AgentConfig

MAX_OUTPUT_CHARS = 50_000


class ToolError(Exception):
    """A tool failed in a way the model should see and can recover from."""


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    run: Callable[[dict[str, Any]], Awaitable[str]]

    def to_api(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[:MAX_OUTPUT_CHARS] + f"\n... [truncated {len(text) - MAX_OUTPUT_CHARS} chars]"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ToolError("network denied: redirects are disabled")


def _private_name(name: str) -> bool:
    name = name.casefold()
    return name in {".env", ".git", ".agentb"} or name.startswith(".env.")


class PathGuard:
    def __init__(self, cfg: AgentConfig):
        self.root = cfg.workspace_path
        self.read_roots = [(self.root / p).resolve() for p in cfg.permissions.read_paths]
        self.write_roots = [(self.root / p).resolve() for p in cfg.permissions.write_paths]

    def _resolve(self, rel: str, action: str) -> Path:
        raw = self.root / rel
        p = raw.resolve()
        if not p.is_relative_to(self.root):
            raise ToolError(f"{action} denied: path outside the workspace")
        if any(_private_name(part) for part in (*Path(rel).parts, *p.relative_to(self.root).parts)):
            raise ToolError("access denied: private workspace file")
        return p

    @staticmethod
    def _inside(p: Path, roots: list[Path]) -> bool:
        return any(p == r or r in p.parents for r in roots)

    def readable(self, rel: str) -> Path:
        p = self._resolve(rel, "read")
        if not self._inside(p, self.read_roots + self.write_roots):
            raise ToolError(f"read denied: '{rel}' is outside the allowed read_paths")
        return p

    def writable(self, rel: str) -> Path:
        p = self._resolve(rel, "write")
        if not self._inside(p, self.write_roots):
            raise ToolError(f"write denied: '{rel}' is outside the allowed write_paths")
        return p


def builtin_tools(cfg: AgentConfig) -> dict[str, Tool]:
    guard = PathGuard(cfg)
    hosts = {h.lower() for h in cfg.permissions.allowed_hosts}

    async def read_file(args: dict[str, Any]) -> str:
        p = guard.readable(args["path"])
        if not p.is_file():
            raise ToolError(f"no such file: {args['path']}")
        with p.open(errors="replace") as stream:
            return _truncate(stream.read(MAX_OUTPUT_CHARS + 1))

    async def write_file(args: dict[str, Any]) -> str:
        p = guard.writable(args["path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(args["content"])
        return f"wrote {len(args['content'])} chars to {args['path']}"

    async def list_dir(args: dict[str, Any]) -> str:
        p = guard.readable(args.get("path", "."))
        if not p.is_dir():
            raise ToolError(f"not a directory: {args.get('path', '.')}")
        entries = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name))
        lines = [f"{e.name}/" if e.is_dir() else e.name for e in entries if not _private_name(e.name) and e.name not in {".venv", "__pycache__"}]
        return "\n".join(lines[:500]) or "(empty)"

    async def shell(args: dict[str, Any]) -> str:
        timeout = min(int(args.get("timeout_seconds", 60)), 600)
        proc = await asyncio.create_subprocess_shell(
            args["command"],
            cwd=guard.root,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise ToolError(f"command timed out after {timeout}s")
        text = out.decode(errors="replace")
        return _truncate(f"exit code {proc.returncode}\n{text}")

    async def http_get(args: dict[str, Any]) -> str:
        url = args["url"]
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise ToolError("only http and https URLs are allowed")
        host = (parsed.hostname or "").lower()
        if not re.fullmatch(r"[a-zA-Z0-9._-]+(?::[0-9]{1,5})?", parsed.netloc):
            raise ToolError("network denied: invalid host")
        if not any(host == h or host.endswith("." + h) for h in hosts):
            raise ToolError(f"network denied: '{host}' is not in permissions.allowed_hosts")

        def fetch() -> str:
            req = urllib.request.Request(url, headers={"User-Agent": "agentb/0.1"})
            opener = urllib.request.build_opener(_NoRedirect())
            with opener.open(req, timeout=30) as resp:
                return resp.read(2_000_000).decode(errors="replace")

        return _truncate(await asyncio.to_thread(fetch))

    all_tools = {
        "read_file": Tool(
            "read_file",
            "Read a UTF-8 text file from the workspace. Paths are relative to the workspace root.",
            {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False},
            read_file,
        ),
        "write_file": Tool(
            "write_file",
            "Create or overwrite a text file in the workspace. Parent folders are created as needed.",
            {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
                "additionalProperties": False,
            },
            write_file,
        ),
        "list_dir": Tool(
            "list_dir",
            "List a directory in the workspace. Folders end with '/'.",
            {"type": "object", "properties": {"path": {"type": "string", "default": "."}}, "additionalProperties": False},
            list_dir,
        ),
        "shell": Tool(
            "shell",
            "Run a shell command with the workspace as the working directory. Returns the exit code and combined output.",
            {
                "type": "object",
                "properties": {"command": {"type": "string"}, "timeout_seconds": {"type": "integer", "default": 60}},
                "required": ["command"],
                "additionalProperties": False,
            },
            shell,
        ),
        "http_get": Tool(
            "http_get",
            "Fetch a URL over HTTP(S) and return the response body as text. Only allowed hosts can be reached.",
            {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"], "additionalProperties": False},
            http_get,
        ),
    }
    return {name: all_tools[name] for name in cfg.tools}
