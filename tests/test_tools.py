import pytest

from agentb.config import AgentConfig
from agentb.tools import ToolError, builtin_tools


def make(tmp_path, **perms):
    cfg = AgentConfig(
        name="t", instructions="x", tools=["read_file", "write_file", "list_dir", "shell", "http_get"],
        permissions=perms, workspace=str(tmp_path),
    )
    return builtin_tools(cfg)


async def test_read_and_list_inside_workspace(tmp_path):
    (tmp_path / "a.txt").write_text("hello")
    (tmp_path / "sub").mkdir()
    tools = make(tmp_path)
    assert await tools["read_file"].run({"path": "a.txt"}) == "hello"
    assert (await tools["list_dir"].run({})).splitlines() == ["sub/", "a.txt"]


async def test_path_escape_is_denied(tmp_path):
    tools = make(tmp_path)
    with pytest.raises(ToolError, match="read denied"):
        await tools["read_file"].run({"path": "../../etc/passwd"})


async def test_writes_need_write_paths(tmp_path):
    tools = make(tmp_path)
    with pytest.raises(ToolError, match="write denied"):
        await tools["write_file"].run({"path": "x.txt", "content": "no"})
    tools = make(tmp_path, write_paths=["out"])
    await tools["write_file"].run({"path": "out/deep/x.txt", "content": "yes"})
    assert (tmp_path / "out/deep/x.txt").read_text() == "yes"
    with pytest.raises(ToolError):
        await tools["write_file"].run({"path": "outside.txt", "content": "no"})


async def test_shell_runs_in_workspace(tmp_path):
    out = await make(tmp_path)["shell"].run({"command": "pwd"})
    assert out.startswith("exit code 0") and str(tmp_path.resolve()) in out


async def test_shell_timeout(tmp_path):
    with pytest.raises(ToolError, match="timed out"):
        await make(tmp_path)["shell"].run({"command": "sleep 5", "timeout_seconds": 1})


async def test_http_get_blocks_unlisted_hosts(tmp_path):
    tools = make(tmp_path, allowed_hosts=["example.com"])
    with pytest.raises(ToolError, match="network denied"):
        await tools["http_get"].run({"url": "https://evil.test/"})
    with pytest.raises(ToolError, match="network denied"):
        await tools["http_get"].run({"url": "https://example.com.evil.test/"})
    with pytest.raises(ToolError, match="only http"):
        await tools["http_get"].run({"url": "file:///etc/passwd"})


def test_only_requested_tools_are_exposed(tmp_path):
    cfg = AgentConfig(name="t", instructions="x", tools=["read_file"], workspace=str(tmp_path))
    assert list(builtin_tools(cfg)) == ["read_file"]


@pytest.mark.parametrize("private", [".env", ".env.local", ".git/config", ".agentb/traces/run.jsonl"])
async def test_private_files_stay_private(tmp_path, private):
    tools = make(tmp_path, write_paths=["."])
    with pytest.raises(ToolError, match="private"):
        await tools["read_file"].run({"path": private})
    with pytest.raises(ToolError, match="private"):
        await tools["write_file"].run({"path": private, "content": "x"})


async def test_symlink_cannot_grant_access_outside_workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "out").symlink_to(tmp_path, target_is_directory=True)
    tools = make(root, write_paths=["out"])
    with pytest.raises(ToolError, match="write denied"):
        await tools["write_file"].run({"path": "out/file", "content": "x"})


async def test_http_get_stops_redirects(tmp_path, monkeypatch):
    import urllib.request
    from email.message import Message
    from io import BytesIO

    def redirect(self, req):
        headers = Message()
        headers["Location"] = "https://other.test/"
        return self.parent.error("https", req, BytesIO(), 302, "Found", headers)

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", redirect)
    tools = make(tmp_path, allowed_hosts=["example.com"])
    with pytest.raises(ToolError, match="redirects"):
        await tools["http_get"].run({"url": "https://example.com/"})
