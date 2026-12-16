"""Run the engine against the real SDK with a mocked HTTP transport.

This checks that the request we build serialises the way the SDK expects and that
real response objects (not the test fakes) flow through the loop.
"""

import json

import anthropic
import httpx2 as httpx

from agentb.config import AgentConfig
from agentb.engine import run_once


def _message(content, stop_reason):
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 50, "output_tokens": 10},
    }


async def test_real_sdk_round_trip(tmp_path):
    (tmp_path / "f.txt").write_text("x")
    sent = []
    replies = [
        _message([{"type": "thinking", "thinking": "", "signature": "sig"},
                  {"type": "tool_use", "id": "toolu_1", "name": "list_dir", "input": {}}], "tool_use"),
        _message([{"type": "text", "text": "Found f.txt"}], "end_turn"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request, json.loads(request.content)))
        return httpx.Response(200, json=replies[len(sent) - 1])

    client = anthropic.AsyncAnthropic(api_key="test", http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    cfg = AgentConfig(name="w", instructions="x", tools=["list_dir"], workspace=str(tmp_path),
                      permissions={"tools": {"list_dir": "allow"}})
    result = await run_once(cfg, "what's here", client=client, trace_dir=tmp_path / "tr")

    assert result.status == "done" and result.final_text == "Found f.txt"
    req, body = sent[0]
    assert req.url.path == "/v1/messages"
    assert "server-side-fallback-2026-07-01" in req.headers["anthropic-beta"]
    assert body["fallbacks"] == "default"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "high"}
    assert body["cache_control"] == {"type": "ephemeral"}
    # second request replays the thinking block unchanged and returns the tool result
    _, body2 = sent[1]
    assistant = body2["messages"][1]["content"]
    assert assistant[0] == {"type": "thinking", "thinking": "", "signature": "sig"}
    assert body2["messages"][2]["content"][0]["tool_use_id"] == "toolu_1"
