import os
import subprocess
from pathlib import Path

import pytest

from brainkit.config import load_config


def test_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert load_config().log_level == "INFO"


def test_default_config_path(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".config/brainkit/config.toml"
    path.parent.mkdir(parents=True)
    path.write_text('log_level = "debug"')
    assert load_config().log_level == "DEBUG"


@pytest.mark.parametrize(
    "content", ["[invalid", "extra = 1", "log_level = 1", 'log_level = "verbose"']
)
def test_invalid_settings(tmp_path, content):
    path = tmp_path / "config.toml"
    path.write_text(content)
    with pytest.raises(ValueError):
        load_config(path)


def test_cli(tmp_path):
    result = subprocess.run(
        ["brainkit", "check-config"],
        cwd=tmp_path,
        check=True,
        env={**os.environ, "HOME": str(tmp_path)},
        text=True,
        capture_output=True,
    )
    assert result.stdout.strip() == "Configuration is valid."


def test_cli_missing_explicit_config(tmp_path):
    result = subprocess.run(
        ["brainkit", "--config", "missing", "check-config"],
        check=False,
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 1
    assert "missing" in result.stderr


def test_scan_checks_worktree_and_index(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    deny = tmp_path / "deny"
    deny.write_text("private phrase\n")
    script = Path(__file__).resolve().parents[1] / "scripts/scan.sh"
    env = {**os.environ, "BRAINKIT_DENYLIST": str(deny), "TMPDIR": str(tmp_path)}
    note = repo / "new file"
    note.write_text("private phrase")
    assert subprocess.run([script], cwd=repo, env=env, check=False).returncode != 0
    subprocess.run(["git", "add", "--", note.name], cwd=repo, check=True)
    note.write_text("safe")
    assert (
        subprocess.run([script, "--staged"], cwd=repo, env=env, check=False).returncode
        != 0
    )
    subprocess.run([script], cwd=repo, env=env, check=True)
