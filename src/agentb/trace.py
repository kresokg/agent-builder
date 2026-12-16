"""Every run writes a JSONL trace: one event per line, so it can be tailed, grepped or replayed."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class Trace:
    def __init__(self, agent: str, directory: Path):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / f"{stamp}-{agent}.jsonl"
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        self._fh = os.fdopen(fd, "w", encoding="utf-8")
        self._t0 = time.monotonic()
        self.events: list[dict[str, Any]] = []

    def log(self, kind: str, **data: Any) -> None:
        event = {"t": round(time.monotonic() - self._t0, 3), "kind": kind, **data}
        self.events.append(event)
        self._fh.write(json.dumps(event, default=str) + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def summarize(path: Path) -> str:
    lines = []
    for raw in path.read_text().splitlines():
        e = json.loads(raw)
        k = e["kind"]
        if k == "start":
            lines.append(f"[{e['t']:>7}s] start  agent={e['agent']} model={e['model']}")
        elif k == "user":
            lines.append(f"[{e['t']:>7}s] user   {e['text'][:200]}")
        elif k == "assistant_text":
            lines.append(f"[{e['t']:>7}s] agent  {e['text'][:200]}")
        elif k == "tool_call":
            lines.append(f"[{e['t']:>7}s] tool   {e['name']}({json.dumps(e['input'])[:150]}) -> {e['decision']}")
        elif k == "tool_result":
            flag = "ERROR " if e.get("is_error") else ""
            lines.append(f"[{e['t']:>7}s] result {flag}{e['output'][:150]!r}")
        elif k == "turn":
            lines.append(f"[{e['t']:>7}s] turn   #{e['turn']} stop={e['stop_reason']} cost=${e['cost_usd']:.4f}")
        elif k == "error":
            lines.append(f"[{e['t']:>7}s] error  {e['message'][:200]}")
        elif k == "end":
            lines.append(f"[{e['t']:>7}s] end    status={e['status']} turns={e['turns']} total=${e['total_cost_usd']:.4f}")
    return "\n".join(lines)
