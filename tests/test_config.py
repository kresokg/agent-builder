import pytest
from pydantic import ValidationError

from agentb.config import AgentConfig, load_agent
from agentb.templates import TEMPLATES, render_template


def write(tmp_path, text):
    p = tmp_path / "agent.yaml"
    p.write_text(text)
    return p


def test_minimal_agent_gets_safe_defaults(tmp_path):
    cfg = load_agent(write(tmp_path, "name: tiny\ninstructions: hi\n"))
    assert cfg.model == "claude-opus-5-5"
    assert cfg.tools == []
    assert cfg.permissions.decision_for("anything") == "ask"
    assert cfg.permissions.write_paths == []
    assert cfg.workspace_path == tmp_path.resolve()


def test_unknown_fields_and_tools_are_rejected(tmp_path):
    with pytest.raises(ValidationError):
        load_agent(write(tmp_path, "name: a\ninstructions: x\ntypo_field: 1\n"))
    with pytest.raises(ValidationError, match="unknown builtin tools"):
        load_agent(write(tmp_path, "name: a\ninstructions: x\ntools: [teleport]\n"))


def test_bad_name_rejected():
    with pytest.raises(ValidationError):
        AgentConfig(name="Has Spaces", instructions="x")


def test_env_expansion_and_dotenv(tmp_path, monkeypatch):
    monkeypatch.delenv("AGENTB_TEST_TOKEN", raising=False)
    (tmp_path / ".env").write_text("AGENTB_TEST_TOKEN=s3cret\n")
    cfg = load_agent(write(tmp_path, """
name: a
instructions: x
mcp_servers:
  - name: gh
    command: run-server
    env: {TOKEN: "${AGENTB_TEST_TOKEN}", MODE: "${AGENTB_UNSET:-fallback}"}
"""))
    assert cfg.mcp_servers[0].env == {"TOKEN": "s3cret", "MODE": "fallback"}


def test_missing_env_var_is_an_error(tmp_path, monkeypatch):
    monkeypatch.delenv("AGENTB_NOPE", raising=False)
    with pytest.raises(ValueError, match="AGENTB_NOPE"):
        load_agent(write(tmp_path, 'name: a\ninstructions: "${AGENTB_NOPE}"\n'))


def test_permission_lookup_order():
    cfg = AgentConfig(name="a", instructions="x", permissions={"tools": {"gh__*": "allow", "gh__delete": "deny", "*": "ask"}})
    p = cfg.permissions
    assert p.decision_for("gh__list") == "allow"
    assert p.decision_for("gh__delete") == "deny"
    assert p.decision_for("shell") == "ask"


@pytest.mark.parametrize("template", sorted(TEMPLATES))
def test_templates_are_valid(tmp_path, template):
    cfg = load_agent(write(tmp_path, render_template(template, "my-agent")))
    assert cfg.name == "my-agent"
