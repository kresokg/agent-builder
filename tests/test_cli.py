import subprocess
import sys
from pathlib import Path

from agentb.cli import main
from agentb.config import load_agent

ROOT = Path(__file__).parent.parent


def test_new_then_validate(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["new", "my-bot", "-t", "coder"]) == 0
    assert load_agent(tmp_path / "my-bot.yaml").tools == ["list_dir", "read_file", "write_file", "shell"]
    assert main(["validate", "my-bot.yaml"]) == 0
    assert "ok" in capsys.readouterr().out


def test_validate_reports_errors(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "bad.yaml").write_text("name: Bad Name\ninstructions: x\n")
    proc = subprocess.run([sys.executable, "-m", "agentb.cli", "validate", "bad.yaml"], capture_output=True, text=True)
    assert proc.returncode != 0 and "name" in proc.stderr


def test_list_finds_examples(capsys):
    assert main(["list", str(ROOT / "examples")]) == 0
    out = capsys.readouterr().out
    assert "hello" in out and "repo-explainer" in out
