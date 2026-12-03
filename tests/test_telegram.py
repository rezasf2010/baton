import json
from pathlib import Path

import pytest

from brainkit.cli import main
from brainkit.telegram import ApiError, Bot, Bridge, messages


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    answers = json.loads((Path(__file__).parent / "fixtures/telegram.json").read_text())
    calls = []
    bot = Bot("placeholder")

    def request(path, data=None):
        if data is None:
            assert path.endswith("/documents/agenda.txt")
            return b"Agenda contents"
        method = path.split("/")[-1]
        fields = json.loads(data)
        calls.append((method, fields))
        result = answers[method]
        if method == "getUpdates":
            result = {
                **result,
                "result": [
                    u for u in result["result"] if u["update_id"] >= fields["offset"]
                ],
            }
        return json.dumps(result).encode()

    monkeypatch.setattr(bot, "_request", request)
    return Bridge(bot, 123456789, tmp_path), calls


def test_owner_filter_and_notes(bridge):
    listener, calls = bridge
    listener.poll()
    assert (listener.inbox / "2.md").read_text() == "From Alex\n"
    assert not (listener.inbox / "1.md").exists()
    assert [data["file_id"] for method, data in calls if method == "getFile"] == [
        "document"
    ]


def test_attachment_and_topic(bridge):
    listener, _ = bridge
    listener.poll()
    note = (listener.inbox / "3.md").read_text()
    assert "Telegram topic: 7" in note and "Agenda" in note
    (attachment,) = (listener.inbox / "files").iterdir()
    assert f"(files/{attachment.name})" in note
    assert attachment.read_bytes() == b"Agenda contents"


def test_restart_offset(bridge):
    listener, calls = bridge
    listener.poll()
    Bridge(listener.bot, listener.chat, listener.inbox).poll()
    assert calls[-1] == (
        "getUpdates",
        {"offset": 13, "timeout": 50, "allowed_updates": ["message"]},
    )


def test_failed_download_retried(bridge, monkeypatch):
    listener, _ = bridge

    def fail(_):
        raise ApiError(503)

    with monkeypatch.context() as patch:
        patch.setattr(listener.bot, "download", fail)
        with pytest.raises(ApiError):
            listener.poll()
    assert (listener.state / "offset").read_text() == "12"
    listener.poll()
    assert (listener.inbox / "3.md").exists()


def test_split_and_escape():
    chunks = list(messages("A<&\n```python\n" + "😀" * 2047 + "<\n```"))
    assert chunks == [
        "A&lt;&amp;\n<pre>" + "😀" * 2046 + "</pre>",
        "<pre>😀&lt;\n</pre>",
    ]
    assert list(messages("a" * 4096)) == ["a" * 4096]


def test_area_reused_after_restart(bridge):
    listener, calls = bridge
    listener.send("First", "work")
    Bridge(listener.bot, listener.chat, listener.inbox).send("<Next>", "work")
    assert [method for method, _ in calls] == [
        "createForumTopic",
        "sendMessage",
        "sendMessage",
    ]
    assert calls[-1][1] == {
        "text": "&lt;Next&gt;",
        "chat_id": listener.chat,
        "parse_mode": "HTML",
        "message_thread_id": 7,
    }


def test_cli_send(bridge, monkeypatch):
    listener, calls = bridge
    monkeypatch.setenv("HOME", str(listener.inbox))
    config = listener.inbox / "config.toml"
    config.write_text(f'owner_chat_id = 123456789\ninbox = "{listener.inbox}"')
    monkeypatch.setenv("BRAINKIT_TELEGRAM_TOKEN", "placeholder")
    monkeypatch.setattr("brainkit.cli.Bot", lambda _: listener.bot)
    assert main(["--config", str(config), "send", "Hello"]) == 0
    assert calls[-1][0] == "sendMessage"
    assert "message_thread_id" not in calls[-1][1]
