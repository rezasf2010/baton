"""Durable message runs and their job ledger."""

import json
import time

from brainkit.engines import COMMANDS, CliEngine


class Ledger:
    def __init__(self, db):
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY, plan TEXT, state TEXT DEFAULT 'planned',
            source TEXT UNIQUE, thread INTEGER, prompt TEXT, stage INTEGER DEFAULT 0,
            approved INTEGER DEFAULT 0, reply TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS steps (
            job INTEGER, actor TEXT, action TEXT)""")
        db.execute("CREATE TABLE IF NOT EXISTS approvals (source TEXT PRIMARY KEY)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS limits (engine TEXT PRIMARY KEY, until REAL)"
        )

    def plan(self, plan, **fields):
        row = self.db.execute(
            "INSERT INTO jobs(plan,source,thread,prompt) VALUES(?,?,?,?) RETURNING id",
            (plan, fields.get("source"), fields.get("thread"), fields.get("prompt")),
        ).fetchone()
        self.step(row[0], "owner", plan)
        return row[0]

    def step(self, job, actor, action):
        self.db.execute("INSERT INTO steps VALUES(?,?,?)", (job, actor, action))

    def change(self, job, action, actor, detail):
        before, after = {"start": ("planned", "running"), "done": ("running", "done")}[
            action
        ]
        if not self.db.execute(
            "UPDATE jobs SET state=? WHERE id=? AND state=? AND source IS NULL",
            (after, job, before),
        ).rowcount:
            raise ValueError(f"Cannot {action} job {job}")
        self.step(job, actor, detail or action)

    def show(self, job):
        row = self.db.execute(
            "SELECT plan,state FROM jobs WHERE id=?", (job,)
        ).fetchone()
        if not row:
            raise ValueError("Job not found")
        steps = self.db.execute(
            "SELECT actor,action FROM steps WHERE job=? ORDER BY rowid", (job,)
        )
        return "\n".join(
            [f"{job} [{row[1]}] {row[0]}", *(f"{a}: {s}" for a, s in steps)]
        )


class Runner:
    def __init__(self, bridge, mode, engines=None, clock=time.time):
        self.bridge = bridge
        self.memory = bridge.memory
        self.mode = mode
        self.engines = engines or {name: CliEngine(name) for name in COMMANDS}
        self.clock = clock

    def enqueue(self, message):
        source = f"{self.bridge.chat}/in/{int(message['message_id'])}"
        thread = message.get("message_thread_id")
        with self.memory.database() as db:
            ledger = Ledger(db)
            if db.execute("SELECT 1 FROM jobs WHERE source=?", (source,)).fetchone():
                return
            command = message.get("text", "").split()
            if (
                len(command) == 2
                and command[0] == "/switch"
                and command[1].isascii()
                and command[1].isdigit()
            ):
                if not db.execute(
                    "INSERT OR IGNORE INTO approvals VALUES(?)", (source,)
                ).rowcount:
                    return
                if db.execute(
                    "UPDATE jobs SET approved=1,state='planned',reply=NULL WHERE id=? "
                    "AND state IN ('asking','waiting') AND source LIKE ?",
                    (command[1], f"{self.bridge.chat}/in/%"),
                ).rowcount:
                    ledger.step(command[1], "owner", "Approved switch")
                return
            root = self.memory.root
            parts = [(root / name).read_text() for name in ("AGENTS.md", "CLAUDE.md")]
            area = root / "areas/index.md"
            if thread is not None:
                for path in self.bridge.state.glob("topic-*"):
                    if path.read_text().strip() == str(thread):
                        candidate = root / "areas" / path.name[6:] / "area.md"
                        if candidate.exists():
                            area = candidate
                        break
            parts.append(area.read_text())
            rows = db.execute(
                "SELECT source,body FROM messages WHERE source LIKE ? "
                "AND source != ? ORDER BY id DESC LIMIT 10",
                (f"{self.bridge.chat}/%", source),
            ).fetchall()
            parts.extend(f"{key}: {body}" for key, body in reversed(rows))
            parts.append(
                "Current message:\n"
                + db.execute(
                    "SELECT body FROM messages WHERE source=?", (source,)
                ).fetchone()[0]
            )
            ledger.plan(
                f"Answer message {message['message_id']}",
                source=source,
                thread=thread,
                prompt="\n\n".join(parts),
            )

    def tick(self):
        with self.memory.database() as db:
            Ledger(db)
            jobs = db.execute(
                "SELECT id FROM jobs WHERE source LIKE ? AND state "
                "NOT IN ('done','failed') ORDER BY id",
                (f"{self.bridge.chat}/in/%",),
            ).fetchall()
        for (job,) in jobs:
            with self.memory.run(), self.memory.database() as db:
                self.advance(Ledger(db), job)
            with self.memory.database() as db:
                state, reply, thread = db.execute(
                    "SELECT state,reply,thread FROM jobs WHERE id=?", (job,)
                ).fetchone()
            if state in ("asking", "answered", "error"):
                self.bridge.send(reply, thread=thread)
                with self.memory.database() as db:
                    db.execute(
                        "UPDATE jobs SET state=? WHERE id=?",
                        (
                            {
                                "asking": "waiting",
                                "answered": "done",
                                "error": "failed",
                            }[state],
                            job,
                        ),
                    )

    def advance(self, ledger, job):
        db = ledger.db
        state, prompt, index, approved = db.execute(
            "SELECT state,prompt,stage,approved FROM jobs WHERE id=?", (job,)
        ).fetchone()
        if state in ("answered", "error"):
            return
        names = list(COMMANDS)
        while True:
            name = names[index]
            limit = db.execute(
                "SELECT until FROM limits WHERE engine=?", (name,)
            ).fetchone()
            if not limit or limit[0] <= self.clock():
                try:
                    result = self.engines[name].run(prompt, [], self.memory.root, 300)
                except (OSError, ValueError) as exc:
                    ledger.step(job, name, str(exc))
                    db.execute(
                        "UPDATE jobs SET state='error',reply=? WHERE id=?",
                        (f"Job {job} failed on {name}.", job),
                    )
                    return
                if not result.limit_hit:
                    ledger.step(job, name, "Answered " + json.dumps(result.usage))
                    db.execute(
                        "UPDATE jobs SET state='answered',reply=? WHERE id=?",
                        (result.text, job),
                    )
                    return
                until = result.reset_at or self.clock() + 300
                db.execute("INSERT OR REPLACE INTO limits VALUES(?,?)", (name, until))
                ledger.step(job, name, f"Usage limit until {until}")
            if index == len(names) - 1:
                if self.mode == "ask":
                    return
                db.execute(
                    "UPDATE jobs SET stage=0,state='planned',approved=0 WHERE id=?",
                    (job,),
                )
                return
            if self.mode == "ask" and not approved:
                if state not in ("asking", "waiting"):
                    reply = f"{name} is limited. Send /switch {job} to try {names[index + 1]}, or wait for reset."
                    db.execute(
                        "UPDATE jobs SET state='asking',reply=? WHERE id=?",
                        (reply, job),
                    )
                return
            index += 1
            approved = False
            state = "planned"
            db.execute(
                "UPDATE jobs SET stage=?,state='planned',approved=0 WHERE id=?",
                (index, job),
            )
