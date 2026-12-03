from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brainkit.cli import main
from brainkit.engines import CliEngine, Result
from brainkit.memory import Memory
from brainkit.runner import Runner
from brainkit.telegram import Bridge


@pytest.fixture
def setup(tmp_path):
    memory = Memory(tmp_path / "memory")
    bridge = Bridge(Mock(), 123456789, tmp_path / "inbox", memory)
    bridge.bot.call.return_value = {"message_id": 20}
    engines = {name: Mock() for name in ("claude", "codex", "gemini")}
    for engine in engines.values():
        engine.run.return_value = Result("Hello Alex")
    runner = Runner(bridge, "ask", engines, lambda: 100)
    with memory.run():
        memory.new_area("work")
        (memory.root / "areas/work/area.md").write_text("Work notes")
        (bridge.state / "topic-work").write_text("7")
        memory.record(bridge.chat, 1, "out", "Previous reply")
        message = {
            "message_id": 2,
            "message_thread_id": 7,
            "text": "Question",
            "chat": {"id": bridge.chat},
        }
        bridge.save(message)
        runner.enqueue(message)
        runner.enqueue(message)
    return runner


def test_context_and_single_run(setup):
    setup.tick()
    setup.tick()
    prompt, tools, cwd, timeout = setup.engines["claude"].run.call_args.args
    assert tools == [] and cwd == setup.memory.root and timeout > 0
    for phrase in ("Memory rules", "Work notes", "Previous reply", "Question"):
        assert phrase in prompt
    setup.engines["claude"].run.assert_called_once()
    assert setup.bridge.bot.call.call_args.kwargs["message_thread_id"] == 7


def test_auto_order(setup):
    setup.mode = "auto"
    for name in ("claude", "codex"):
        setup.engines[name].run.return_value = Result("", limit_hit=True, reset_at=200)
    setup.tick()
    for engine in setup.engines.values():
        engine.run.assert_called_once()


def test_owner_switch(setup):
    setup.engines["claude"].run.return_value = Result("", limit_hit=True, reset_at=200)
    setup.tick()
    setup.tick()
    setup.engines["codex"].run.assert_not_called()
    assert "/switch 1" in setup.bridge.bot.call.call_args.kwargs["text"]
    setup.enqueue({"message_id": 3, "text": "/switch 1"})
    setup.tick()
    setup.engines["codex"].run.assert_called_once()


def test_resume_after_restart(setup):
    setup.engines["claude"].run.side_effect = [
        Result("", limit_hit=True, reset_at=200),
        Result("Ready"),
    ]
    setup.tick()
    restarted = Runner(setup.bridge, "ask", setup.engines, lambda: 201)
    restarted.tick()
    assert setup.bridge.bot.call.call_args.kwargs["text"] == "Ready"


@pytest.mark.parametrize(
    ("name", "detail"),
    [
        ("claude", "You've hit your session limit"),
        ("codex", "usage_limit_reached"),
        ("gemini", "RESOURCE_EXHAUSTED"),
    ],
)
def test_cli_limit(name, detail, tmp_path, monkeypatch):
    def run(argv, **kwargs):
        assert argv[0] == name and kwargs["cwd"] == tmp_path
        return SimpleNamespace(stdout="", stderr=detail + " retry in 2m", returncode=1)

    monkeypatch.setattr("brainkit.engines.subprocess.run", run)
    monkeypatch.setattr("brainkit.engines.time.time", lambda: 100)
    result = CliEngine(name).run("question", [], tmp_path, 10)
    assert result.limit_hit and result.reset_at == 220


def test_manual_ledger(tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text(f'memory_dir = "{tmp_path / "memory"}"')
    args = ["--config", str(config), "job"]
    for command in (
        ["plan", "Review"],
        ["start", "1"],
        ["done", "1", "Reviewed", "--actor", "Alex"],
        ["show", "1"],
    ):
        assert main(args + command) == 0
    output = capsys.readouterr().out
    assert "[done] Review" in output and "Alex: Reviewed" in output
