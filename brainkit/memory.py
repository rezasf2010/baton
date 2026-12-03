"""Markdown memory and its searchable message archive."""

import fcntl
import re
import sqlite3
import subprocess
from contextlib import closing, contextmanager

RULES = "# Memory rules\n\nKeep notes in Markdown. Record decisions in decisions.md.\n"
LAYOUT = {
    "CLAUDE.md": RULES,
    "AGENTS.md": RULES,
    "me.md": "# About me\n",
    "areas/index.md": "# Areas\n",
    "decisions.md": "# Decisions\n",
}


class Memory:
    def __init__(self, root):
        self.root = root.expanduser().resolve()
        self.local = self.root / ".brainkit"
        self.local.mkdir(parents=True, exist_ok=True)

    def git(self, *args):
        result = subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True, check=False
        )
        if result.returncode:
            raise ValueError(f"Memory git {args[0]} failed: {result.stderr.strip()}")
        return result.stdout

    @contextmanager
    def run(self):
        with (self.local / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not (self.root / ".git").exists():
                self.git("init", "-q")
            for name, body in LAYOUT.items():
                path = self.root / name
                path.parent.mkdir(exist_ok=True)
                if not path.exists():
                    path.write_text(body)
            ignore = self.root / ".gitignore"
            existing = ignore.read_text() if ignore.exists() else ""
            if "/.brainkit/" not in existing.splitlines():
                ignore.write_text(existing.rstrip("\n") + "\n/.brainkit/\n")
            yield
            self.git("add", "-A")
            if self.git("diff", "--cached", "--name-only"):
                self.git(
                    "-c",
                    "user.name=Brain Kit",
                    "-c",
                    "user.email=brainkit@example.com",
                    "commit",
                    "-qm",
                    "Update Markdown memory",
                )
            if "origin" in self.git("remote").splitlines():
                self.git("push", "origin", "HEAD")

    def new_area(self, slug):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", slug):
            raise ValueError("Use a lowercase area slug, up to 64 characters")
        folder = self.root / "areas" / slug
        folder.mkdir(exist_ok=True)
        note = folder / "area.md"
        if not note.exists():
            note.write_text(f"# {slug}\n")
        index = folder.parent / "index.md"
        entry = f"- [{slug}]({slug}/area.md)"
        content = index.read_text()
        if entry not in content.splitlines():
            index.write_text(content.rstrip() + "\n\n" + entry + "\n")

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.local / "archive.sqlite3")) as db, db:
            fresh = not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='words'"
            ).fetchone()
            db.execute(
                "CREATE TABLE IF NOT EXISTS messages "
                "(id INTEGER PRIMARY KEY, source TEXT UNIQUE, body TEXT NOT NULL)"
            )
            db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body)")
            if fresh:
                folder = self.root / "messages"
                for note in sorted(folder.glob("*/*/*.md")):
                    source = note.relative_to(folder).with_suffix("").as_posix()
                    self.index(db, source, note.read_text())
            yield db

    def record(self, chat, message_id, direction, body):
        source = f"{int(chat)}/{direction}/{int(message_id)}"
        note = self.root / "messages" / (source + ".md")
        note.parent.mkdir(parents=True, exist_ok=True)
        with self.database() as db:
            note.write_text(body)
            self.index(db, source, body)

    @staticmethod
    def index(db, source, body):
        row = db.execute(
            "INSERT INTO messages(source,body) VALUES (?,?) "
            "ON CONFLICT(source) DO UPDATE SET body=excluded.body "
            "RETURNING id",
            (source, body),
        ).fetchone()
        db.execute("DELETE FROM words WHERE rowid=?", row)
        db.execute("INSERT INTO words(rowid,body) VALUES (?,?)", (*row, body))

    def import_inbox(self, inbox, chat):
        for note in inbox.expanduser().glob("*.md"):
            if note.stem.isascii() and note.stem.isdecimal():
                target = self.root / "messages" / str(chat) / "in" / note.name
                if not target.exists():
                    self.record(chat, note.stem, "in", note.read_text())

    def search(self, query):
        with self.database() as db:
            return db.execute(
                "SELECT rowid, snippet(words,0,'','',' … ',16) FROM words "
                "WHERE words MATCH ? ORDER BY rank,rowid",
                (query,),
            ).fetchall()

    def show(self, number):
        with self.database() as db:
            row = db.execute(
                "SELECT body FROM messages WHERE id=?", (number,)
            ).fetchone()
        if row is None:
            raise ValueError("Message not found")
        return row[0]
