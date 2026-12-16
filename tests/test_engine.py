import json
from pathlib import Path

from agentb.config import AgentConfig
from agentb.engine import AgentSession, run_once
from fakes import FakeClient, Response, Text, ToolUse, Usage

EXAMPLES = Path(__file__).parent.parent / "examples"


def cfg(tmp_path, **kw):
    base = dict(name="t", instructions="Be helpful.", tools=["list_dir", "write_file"], workspace=str(tmp_path))
    base.update(kw)
    return AgentConfig(**base)


async def allow(_n, _i):
    return True


async def test_simple_answer(tmp_path):
    client = FakeClient([Response([Text("Hi there")], "end_turn")])
    result = await run_once(cfg(tmp_path), "hello", client=client)
    assert result.status == "done" and result.final_text == "Hi there" and result.turns == 1
    req = client.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["thinking"] == {"type": "adaptive"}
    assert req["fallbacks"] == "default" and req["betas"] == ["server-side-fallback-2026-07-01"]
    assert {t["name"] for t in req["tools"]} == {"list_dir", "write_file"}
    assert "Be helpful." in req["system"]


async def test_tool_loop_and_trace(tmp_path):
    (tmp_path / "notes.txt").write_text("x")
    client = FakeClient([
        Response([Text("Looking."), ToolUse("list_dir", {})], "tool_use"),
        Response([Text("There is notes.txt")], "end_turn"),
    ])
    c = cfg(tmp_path, permissions={"tools": {"list_dir": "allow"}})
    result = await run_once(c, "what's here?", client=client)
    assert result.status == "done" and result.turns == 2
    tool_result = client.requests[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and "notes.txt" in tool_result["content"]
    assert tool_result["is_error"] is False
    events = [json.loads(line)["kind"] for line in result.trace_path.read_text().splitlines()]
    assert events[0] == "start" and events[-1] == "end"
    assert {"tool_call", "tool_result", "turn", "assistant_text"} <= set(events)
    assert result.cost_usd > 0


async def test_ask_permission_denied_by_default(tmp_path):
    client = FakeClient([
        Response([ToolUse("write_file", {"path": "a", "content": "b"})], "tool_use"),
        Response([Text("ok, I couldn't write")], "end_turn"),
    ])
    c = cfg(tmp_path, permissions={"write_paths": ["."]})  # write_file defaults to ask
    result = await run_once(c, "write", client=client)
    tr = client.requests[1]["messages"][-1]["content"][0]
    assert tr["is_error"] and "permission denied" in tr["content"]
    assert not (tmp_path / "a").exists()
    assert result.status == "done"


async def test_ask_permission_approved(tmp_path):
    client = FakeClient([
        Response([ToolUse("write_file", {"path": "a.txt", "content": "b"})], "tool_use"),
        Response([Text("done")], "end_turn"),
    ])
    c = cfg(tmp_path, permissions={"write_paths": ["."]})
    await run_once(c, "write", client=client, approver=allow)
    assert (tmp_path / "a.txt").read_text() == "b"


async def test_unknown_tool_and_missing_args_become_errors(tmp_path):
    client = FakeClient([
        Response([ToolUse("teleport", {}, id="t1"), ToolUse("write_file", {"path": "x"}, id="t2")], "tool_use"),
        Response([Text("sorry")], "end_turn"),
    ])
    c = cfg(tmp_path, permissions={"tools": {"*": "allow"}, "write_paths": ["."]})
    await run_once(c, "go", client=client)
    results = client.requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]  # all results in one message
    assert "unknown tool" in results[0]["content"]
    assert "missing required" in results[1]["content"]


async def test_turn_budget_stops_loop(tmp_path):
    loop = [Response([ToolUse("list_dir", {}, id=f"t{i}")], "tool_use") for i in range(5)]
    c = cfg(tmp_path, permissions={"tools": {"list_dir": "allow"}}, budget={"max_turns": 3})
    result = await run_once(c, "loop forever", client=FakeClient(loop))
    assert result.status == "budget_turns" and result.turns == 3


async def test_usd_budget_stops_loop(tmp_path):
    pricey = Usage(input_tokens=0, output_tokens=100_000)  # $2 on Opus 5.5
    loop = [Response([ToolUse("list_dir", {}, id=f"t{i}")], "tool_use", usage=pricey) for i in range(3)]
    c = cfg(tmp_path, permissions={"tools": {"list_dir": "allow"}}, budget={"max_usd": 1.0})
    result = await run_once(c, "spend", client=FakeClient(loop))
    assert result.status == "budget_usd" and result.turns == 1


async def test_refusal_and_max_tokens(tmp_path):
    r = await run_once(cfg(tmp_path), "x", client=FakeClient([Response([], "refusal")]))
    assert r.status == "refused"
    r = await run_once(cfg(tmp_path), "x", client=FakeClient([Response([Text("cut")], "max_tokens")]))
    assert r.status == "max_tokens"


async def test_chat_keeps_history(tmp_path):
    client = FakeClient([Response([Text("one")], "end_turn"), Response([Text("two")], "end_turn")])
    async with AgentSession(cfg(tmp_path), client=client) as s:
        await s.send("first")
        await s.send("second")
    roles = [m["role"] for m in client.requests[1]["messages"]]
    assert roles == ["user", "assistant", "user"]


async def test_send_after_budget_stop_merges_into_tool_results(tmp_path):
    client = FakeClient([
        Response([ToolUse("list_dir", {})], "tool_use"),
        Response([Text("resumed")], "end_turn"),
    ])
    c = cfg(tmp_path, permissions={"tools": {"list_dir": "allow"}}, budget={"max_turns": 1})
    async with AgentSession(c, client=client) as s:
        assert (await s.send("go")).status == "budget_turns"
        assert (await s.send("continue")).status == "done"
    last = client.requests[1]["messages"][-1]
    assert last["role"] == "user" and last["content"][-1] == {"type": "text", "text": "continue"}


async def test_no_fallbacks_for_models_without_support(tmp_path):
    client = FakeClient([Response([Text("hi")], "end_turn", model="claude-haiku-5-5")])
    await run_once(cfg(tmp_path, model="claude-haiku-5-5"), "x", client=client)
    assert "fallbacks" not in client.requests[0]


async def test_hello_example_end_to_end_with_real_mcp_server(tmp_path):
    """Walking skeleton: YAML -> agent loop -> real MCP server over stdio -> trace."""
    from agentb.config import load_agent

    agent = load_agent(EXAMPLES / "hello.yaml")
    client = FakeClient([
        Response([ToolUse("clock__add", {"a": 2, "b": 3})], "tool_use"),
        Response([Text("2 + 3 = 5")], "end_turn"),
    ])
    result = await run_once(agent, "add 2 and 3", client=client, trace_dir=tmp_path)
    assert result.status == "done"
    tool_names = {t["name"] for t in client.requests[0]["tools"]}
    assert {"list_dir", "clock__now", "clock__add"} <= tool_names
    tr = client.requests[1]["messages"][-1]["content"][0]
    assert tr["is_error"] is False and tr["content"].strip() in {"5", "5.0"}
