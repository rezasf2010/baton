import subprocess

import pytest

from brainkit.cli import main
from brainkit.memory import Memory
from brainkit.telegram import Bridge


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "memory")


def test_area_preserves_notes(memory):
    with memory.run():
        memory.new_area("work")
        note = memory.root / "areas/work/area.md"
        note.write_text("Alex")
        memory.new_area("work")
    assert note.read_text() == "Alex"
    assert (memory.root / "areas/index.md").read_text().count("(work/area.md)") == 1
    for name in ("AGENTS.md", "CLAUDE.md", "decisions.md", "me.md"):
        assert (memory.root / name).stat().st_size


def test_invalid_slug(memory):
    with pytest.raises(ValueError), memory.run():
        memory.new_area("../escape")


def test_archive_retry(memory):
    with memory.run():
        memory.record(123456789, 2, "in", "agenda")
        number, _ = memory.search("agenda")[0]
        memory.record(123456789, 2, "in", "meeting")
    assert memory.search("agenda") == []
    assert memory.search("meeting") == [(number, "meeting")]
    assert memory.show(number) == "meeting"


def test_cli_import_search_show(tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text(
        f'inbox="{tmp_path}"\nmemory_dir="{tmp_path}/memory"\nowner_chat_id=123456789'
    )
    (tmp_path / "7.md").write_text("Meeting with Alex")
    args = ["--config", str(config)]
    assert main(args + ["area", "new", "work"]) == 0
    assert main(args + ["memory", "search", "meeting"]) == 0
    number = capsys.readouterr().out.split("\t")[0]
    assert main(args + ["memory", "show", number]) == 0
    assert capsys.readouterr().out.strip() == "Meeting with Alex"


def test_push_and_clone(tmp_path, memory):
    remote = tmp_path / "remote"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True)
    with memory.run():
        memory.git("remote", "add", "origin", str(remote))
        memory.record(123456789, 2, "in", "Agenda")
    clone = tmp_path / "clone"
    subprocess.run(
        [
            "git",
            "clone",
            "-b",
            memory.git("branch", "--show-current").strip(),
            str(remote),
            str(clone),
        ],
        check=True,
    )
    assert not (clone / ".brainkit").exists()
    assert Memory(clone).search("Agenda")[0][1] == "Agenda"


def test_bridge_archives_owner_and_sends(tmp_path, memory):
    class Bot:
        def call(self, method, **fields):
            if method == "sendMessage":
                return {"message_id": 5}
            return [
                {
                    "update_id": i,
                    "message": {"message_id": i, "chat": {"id": chat}, "text": body},
                }
                for i, chat, body in [(1, 0, "Ignored"), (2, 123456789, "Question")]
            ]

    bridge = Bridge(Bot(), 123456789, tmp_path / "inbox", memory)
    bridge.poll()
    bridge.send("<Answer>")
    assert memory.search("Ignored") == []
    assert memory.search("Question")[0][1] == "Question"
    assert memory.search("Answer")[0][1] == "<Answer>"
