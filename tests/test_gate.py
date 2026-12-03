import json
import subprocess

import pytest

from brainkit.gate import run_command


@pytest.fixture
def gate(tmp_path, monkeypatch):
    (tmp_path / "notes").mkdir()
    policy = tmp_path / "commands.json"
    policy.write_text(
        json.dumps(
            {
                "cat": {"args": [{"read": "notes"}]},
                "touch": {"args": [{"write": "notes"}], "network": True},
            }
        )
    )
    calls = []

    def fake(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(subprocess, "run", fake)
    audit = tmp_path / "log"
    return lambda argv: run_command(argv, tmp_path, policy, audit), calls, audit


@pytest.mark.parametrize(
    "argv",
    [
        ["rm", "notes/a"],
        "cat notes/a",
        ["cat", "notes/../private"],
        ["unknown"],
        ["cat", "/etc/passwd"],
        ["cat", "other/file"],
        ["cat", "--help"],
        ["cat", "notes/a", "notes/b"],
    ],
)
def test_refusal(gate, argv):
    run, calls, audit = gate
    with pytest.raises(ValueError):
        run(argv)
    assert not calls
    events = [json.loads(line) for line in audit.read_text().splitlines()]
    assert events[0]["argv"] == argv
    assert events[-1]["event"] == "refused"


def test_read_is_local(gate):
    run, calls, audit = gate
    assert run(["cat", "notes/a"]) == 0
    (cmd,) = calls
    assert "--unshare-all" in cmd and "--share-net" not in cmd
    assert cmd[-6] == "--ro-bind"
    assert cmd[-2:] == ["/usr/bin/cat", "/work/arg0/a"]
    assert json.loads(audit.read_text().splitlines()[-1])["status"] == 0


def test_write_and_network_are_explicit(gate):
    run, calls, _ = gate
    run(["touch", "notes/a"])
    (cmd,) = calls
    assert "--share-net" in cmd and cmd[-6] == "--bind"


def test_symlink_escape(gate, tmp_path):
    run, calls, _ = gate
    (tmp_path / "notes/link").symlink_to(tmp_path / "commands.json")
    with pytest.raises(ValueError, match="leaves"):
        run(["cat", "notes/link"])
    assert not calls


def test_cli_uses_policy_beside_config(gate, tmp_path):
    from brainkit.cli import main

    _, calls, _ = gate
    config = tmp_path / "config.toml"
    config.write_text(f'memory_dir = "{tmp_path}"')
    assert main(["--config", str(config), "tool", "cat", "notes/a"]) == 0
    assert calls[0][-1] == "/work/arg0/a"
    assert (tmp_path / "commands.jsonl").is_file()
