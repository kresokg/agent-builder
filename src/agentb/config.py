"""Agent definition: one YAML file per agent, validated with pydantic."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DEFAULT_MODEL = "claude-opus-5-5"
BUILTIN_TOOLS = ("read_file", "write_file", "list_dir", "shell", "http_get")

Decision = Literal["allow", "ask", "deny"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MCPServerConfig(_Strict):
    """A local MCP server started over stdio. Its tools appear as `<name>__<tool>`."""

    name: str
    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    # Restrict which of the server's tools the agent may see. Empty = all.
    include: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name_ok(cls, v: str) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", v):
            raise ValueError("MCP server name must be 1-32 chars of letters, digits, _ or -")
        return v


class Permissions(_Strict):
    """What the agent may do without asking. Anything not listed defaults to `ask`."""

    # Per-tool decisions; keys are tool names (builtin or `<server>__<tool>`), `*` is the fallback.
    tools: dict[str, Decision] = Field(default_factory=lambda: {"*": "ask"})
    # Paths (relative to the workspace) that file tools may touch. Writes outside are denied.
    read_paths: list[str] = Field(default_factory=lambda: ["."])
    write_paths: list[str] = Field(default_factory=list)
    # Hosts http_get may reach. Empty = no network.
    allowed_hosts: list[str] = Field(default_factory=list)

    def decision_for(self, tool: str) -> Decision:
        if tool in self.tools:
            return self.tools[tool]
        server = tool.split("__", 1)[0] + "__*" if "__" in tool else None
        if server and server in self.tools:
            return self.tools[server]
        return self.tools.get("*", "ask")


class Budget(_Strict):
    max_turns: int = Field(default=25, ge=1, le=500)
    max_usd: float = Field(default=1.0, gt=0)
    max_tokens_per_turn: int = Field(default=16000, ge=256, le=128000)


class AgentConfig(_Strict):
    name: str
    description: str = ""
    model: str = DEFAULT_MODEL
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "high"
    instructions: str
    tools: list[str] = Field(default_factory=list)
    mcp_servers: list[MCPServerConfig] = Field(default_factory=list)
    permissions: Permissions = Field(default_factory=Permissions)
    budget: Budget = Field(default_factory=Budget)
    # Where file and shell tools operate. Relative paths resolve against the YAML file.
    workspace: str = "."

    # Set by the loader, not by users.
    source_path: Path | None = Field(default=None, exclude=True)

    @field_validator("name")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", v):
            raise ValueError("name must be lowercase letters, digits and dashes (e.g. 'pr-reviewer')")
        return v

    @field_validator("tools")
    @classmethod
    def _known_tools(cls, v: list[str]) -> list[str]:
        unknown = [t for t in v if t not in BUILTIN_TOOLS]
        if unknown:
            raise ValueError(f"unknown builtin tools {unknown}; choose from {list(BUILTIN_TOOLS)}")
        return v

    @model_validator(mode="after")
    def _unique_servers(self) -> "AgentConfig":
        names = [s.name for s in self.mcp_servers]
        if len(names) != len(set(names)):
            raise ValueError("mcp_servers names must be unique")
        return self

    @property
    def workspace_path(self) -> Path:
        base = self.source_path.parent if self.source_path else Path.cwd()
        return (base / self.workspace).resolve()


_ENV_RE = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


def _expand_env(value):
    """Expand ${VAR} and ${VAR:-default} in strings so secrets stay out of YAML files."""
    if isinstance(value, str):
        def sub(m: re.Match) -> str:
            var, default = m.group(1), m.group(2)
            if var in os.environ:
                return os.environ[var]
            if default is not None:
                return default
            raise ValueError(f"environment variable ${{{var}}} is not set")
        return _ENV_RE.sub(sub, value)
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    return value


def load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, existing env wins."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def load_agent(path: str | Path) -> AgentConfig:
    path = Path(path).resolve()
    load_dotenv(path.parent / ".env")
    load_dotenv(Path.cwd() / ".env")
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a YAML mapping at the top level")
    cfg = AgentConfig.model_validate(_expand_env(raw))
    cfg.source_path = path
    return cfg
