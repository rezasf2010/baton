from unittest.mock import Mock

import pytest

from brainkit import scheduler
from brainkit.cli import main
from brainkit.engines import Result
from brainkit.memory import Memory
from brainkit.runner import Runner
from brainkit.telegram import Bridge


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    ctl = Mock()
    monkeypatch.setattr(scheduler, "systemctl", ctl)
    return tmp_path, ctl


def test_dry_run(local, capsys):
    home, ctl = local
    assert main(["install", "--dry-run"]) == 0
    output = capsys.readouterr().out
    for name in scheduler.units(None):
        assert name in output
    assert not list(home.iterdir())
    ctl.assert_not_called()


def test_install_uninstall(local):
    home, ctl = local
    config = home / "my settings/config.toml"
    assert main(["--config", str(config), "install"]) == 0
    folder = home / ".config/systemd/user"
    for period, when in scheduler.TIMES.items():
        assert when in (folder / f"brainkit-{period}.timer").read_text()
        unit = (folder / f"brainkit-{period}.service").read_text()
        assert f"review {period}" in unit and str(config) in unit
    ctl.assert_any_call("restart", *scheduler.ACTIVE)
    other = folder / "other.service"
    other.touch()
    assert main(["uninstall"]) == 0
    assert list(folder.iterdir()) == [other]
    ctl.assert_any_call("disable", "--now", *scheduler.ACTIVE)


def test_preserve_unmanaged_unit(local):
    home, ctl = local
    path = home / ".config/systemd/user/brainkit-evening.timer"
    path.parent.mkdir(parents=True)
    path.write_text("local unit")
    with pytest.raises(SystemExit):
        main(["install"])
    assert list(path.parent.iterdir()) == [path]
    ctl.assert_not_called()


def test_secret_mode(local):
    home, ctl = local
    secret = home / ".config/brainkit/service.env"
    secret.parent.mkdir(parents=True)
    secret.touch(mode=0o644)
    secret.chmod(0o644)
    with pytest.raises(SystemExit):
        main(["install"])
    ctl.assert_not_called()


def test_reviews(local):
    home, _ = local
    memory = Memory(home / "memory")
    with memory.run():
        memory.record(123456789, 10, "in", "Finish the report")
        for period in ("morning", "evening", "morning"):
            scheduler.queue_review(memory, 123456789, period)
    with memory.database() as db:
        jobs = db.execute("SELECT plan,prompt FROM jobs ORDER BY id").fetchall()
    assert [plan for plan, _ in jobs] == ["Morning review", "Evening review"]
    assert all("Finish the report" in prompt for _, prompt in jobs)


def test_doctor(local, monkeypatch, capsys):
    home, _ = local
    monkeypatch.setattr(scheduler, "succeeds", lambda argv: False)
    monkeypatch.setattr(scheduler.shutil, "which", lambda name: None)
    assert main(["doctor"]) == 1
    output = capsys.readouterr().out
    for label in (
        "claude login",
        "codex login",
        "gemini login",
        "disk",
        "Last run: none yet",
    ):
        assert label in output
    assert not list(home.iterdir())


def test_telegram_reply_committed(local):
    home, _ = local
    memory = Memory(home / "memory")
    bot = Mock()
    chat = 123456789
    bot.call.side_effect = [
        [
            {
                "update_id": 1,
                "message": {"chat": {"id": chat}, "message_id": 1, "text": "Hi Alex"},
            }
        ],
        {"message_id": 2},
    ]
    bridge = Bridge(bot, chat, home / "inbox", memory)
    engine = Mock()
    engine.run.return_value = Result("Hello Alex")
    bridge.runner = Runner(bridge, "ask", {"claude": engine})
    bridge.poll()
    assert (bridge.inbox / "1.md").read_text().strip() == "Hi Alex"
    assert "Hi Alex" in engine.run.call_args.args[0]
    bot.call.assert_called_with(
        "sendMessage", chat_id=chat, parse_mode="HTML", text="Hello Alex"
    )
    assert memory.git("show", f"HEAD:messages/{chat}/out/2.md") == "Hello Alex"
    assert "Hi Alex" in memory.git("show", f"HEAD:messages/{chat}/in/1.md")
