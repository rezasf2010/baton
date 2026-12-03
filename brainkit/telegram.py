"""Telegram Bot API transport and inbox."""

import fcntl
import html
import json
import logging
import re
import time
from contextlib import nullcontext
from http.client import HTTPException
from itertools import chain
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class ApiError(Exception):
    def __init__(self, status=0, retry_after=3):
        super().__init__(f"Telegram request failed (status {status})")
        self.retryable = status in (0, 429) or status >= 500
        self.delay = retry_after


class Bot:
    def __init__(self, token):
        self.base = "https://api.telegram.org/"
        self.token = token

    def _request(self, path, data=None):
        request = Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}
        )
        try:
            with urlopen(request, timeout=65) as response:
                return response.read()
        except HTTPError as exc:
            delay = 3
            if exc.code == 429:
                try:
                    delay = int(json.load(exc)["parameters"]["retry_after"])
                except (ValueError, KeyError, TypeError):
                    pass
            raise ApiError(exc.code, delay) from None
        except (OSError, HTTPException):
            raise ApiError() from None

    def call(self, method, **fields):
        body = self._request(f"bot{self.token}/{method}", json.dumps(fields).encode())
        result = json.loads(body)
        if not result["ok"]:
            raise ApiError(result.get("error_code", 0))
        return result["result"]

    def download(self, file_id):
        path = self.call("getFile", file_id=file_id)["file_path"]
        return self._request(f"file/bot{self.token}/{path}")


def atomic_write(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def messages(text):
    """Escape user text and balance pre tags within each Telegram message."""
    chunk = []
    size = 0
    code = False
    for line in text.splitlines(keepends=True):
        if re.fullmatch(r"```[\w+.#-]*", line.strip()):
            if size and code:
                chunk.append("</pre>")
            code = not code
            if size and code:
                chunk.append("<pre>")
            continue
        for char in line:
            width = 2 if ord(char) > 0xFFFF else 1
            if size + width > 4096:
                yield "".join(chunk) + ("</pre>" if code else "")
                chunk = []
                size = 0
            if not size and code:
                chunk.append("<pre>")
            chunk.append(html.escape(char, quote=False))
            size += width
    if size:
        yield "".join(chunk) + ("</pre>" if code else "")


class Bridge:
    def __init__(self, bot, chat, inbox, memory=None):
        self.runner = None
        self.memory = memory
        self.bot = bot
        self.chat = chat
        self.inbox = inbox.expanduser()
        self.state = self.inbox / ".telegram" / str(chat)
        self.state.mkdir(parents=True, exist_ok=True)

    def topic(self, area):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", area):
            raise ValueError("Use a lowercase area slug, up to 64 characters")
        path = self.state / f"topic-{area}"
        with (self.state / "topics.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not path.exists():
                topic = self.bot.call("createForumTopic", chat_id=self.chat, name=area)
                atomic_write(path, str(topic["message_thread_id"]).encode())
            return int(path.read_text())

    def send(self, text, area=None, *, thread=None):
        chunks = iter(messages(text))
        first = next(chunks, None)
        if first is None:
            raise ValueError("Message is empty")
        fields = {"chat_id": self.chat, "parse_mode": "HTML"}
        if thread is not None:
            fields["message_thread_id"] = thread
        if area:
            fields["message_thread_id"] = self.topic(area)
        for chunk in chain([first], chunks):
            result = self.bot.call("sendMessage", text=chunk, **fields)
            if self.memory:
                body = html.unescape(chunk.replace("<pre>", "").replace("</pre>", ""))
                with self.memory.run():
                    self.memory.record(self.chat, result["message_id"], "out", body)

    def save(self, message):
        if message.get("chat", {}).get("id") != self.chat:
            return
        stem = str(int(message["message_id"]))
        lines = []
        if "message_thread_id" in message:
            lines.append(f"Telegram topic: {int(message['message_thread_id'])}\n")
        for kind in (
            "document",
            "photo",
            "video",
            "audio",
            "voice",
            "animation",
            "video_note",
            "sticker",
        ):
            item = message.get(kind)
            if not item:
                continue
            if kind == "photo":
                item = item[-1]
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", item.get("file_name") or kind)[:100]
            name = f"{stem}-{name}"
            folder = self.inbox / "files"
            folder.mkdir(exist_ok=True)
            atomic_write(folder / name, self.bot.download(item["file_id"]))
            lines.append(f"[Attachment](files/{name})\n")
            break
        lines.append(message.get("text") or message.get("caption") or "")
        if self.memory:
            self.memory.record(
                self.chat, stem, "in", "\n".join(lines) or json.dumps(message)
            )
        if any(lines):
            atomic_write(self.inbox / f"{stem}.md", ("\n".join(lines) + "\n").encode())

    def poll(self):
        if self.runner:
            self.runner.tick()
        checkpoint = self.state / "offset"
        offset = int(checkpoint.read_text()) if checkpoint.exists() else 0
        updates = self.bot.call(
            "getUpdates", offset=offset, timeout=50, allowed_updates=["message"]
        )
        for update in updates:
            message = update.get("message", {})
            with (
                self.memory.run()
                if self.memory and message.get("chat", {}).get("id") == self.chat
                else nullcontext()
            ):
                self.save(message)
                if self.runner and message.get("chat", {}).get("id") == self.chat:
                    self.runner.enqueue(message)
            atomic_write(checkpoint, str(update["update_id"] + 1).encode())
        if self.runner and updates:
            self.runner.tick()

    def listen(self):
        with (self.state / "listener.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Another listener is running") from None
            while True:
                try:
                    self.poll()
                except ApiError as exc:
                    if not exc.retryable:
                        raise
                    logging.getLogger(__name__).warning("%s. Retrying.", exc)
                    time.sleep(exc.delay)
