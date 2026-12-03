# Baton (Brain Kit)

**Your second brain keeps working when Claude hits its limit.**

Baton is a self-hosted assistant you talk to on Telegram. It remembers in plain
markdown in your own git repo, and runs on the AI subscriptions you already pay
for. When one hits its usage limit, the job passes to the next, with the plan
and notes intact.

## Why it is different

- **Fallback across subscriptions.** Claude Code first, then Codex, then Gemini. Ask before switching, or switch automatically.
- **Jobs that survive a handoff.** Each job has a plan and a log, so the next model picks up where the last one stopped.
- **Memory you own.** Markdown files in your git repo. Readable, diffable, no lock-in, full-text search.
- **Command gate.** Tools run only from an allow-list, inside a sandbox, with a log of every request.
- **Council.** Ask three models the same hard question; they answer, read each other, and one writes the verdict.
- **Topics and reviews.** One Telegram topic per area of your life, with scheduled reviews.

## What a limit looks like

```text
[telegram] you: summarize this week's notes and draft the plan for Monday
[job 7f3a] plan: 1 read areas  2 summarize  3 draft plan
[claude]   step 1 done, step 2 done
[claude]   usage limit reached, resets 14:00
[baton]    switch job 7f3a to codex?  /switch 7f3a
[codex]    reads plan + notes, continues at step 3
[job 7f3a] done. commit a1c9e2 "Monday plan"
```

## Quick start

You need a Linux server (Ubuntu 24.04 or newer), Git, Python 3.12+,
[uv](https://docs.astral.sh/uv/getting-started/installation/), at least one
signed-in AI CLI (Claude Code, Codex or Gemini CLI) and a Telegram bot from
BotFather.

```sh
git clone https://github.com/rezasf2010/baton.git baton && cd baton
uv sync --locked
uv run brainkit check-config
uv run pytest -q
```

`check-config` says "valid" even before you write a config, because every
setting is optional. Then follow [docs/install.md](docs/install.md) to add
your chat ID and bot token and start the service. The Python package and the
command are still called `brainkit`.

## Honest notes

- A young project by one independent developer, written with a lot of help from AI coding agents. Expect rough edges; issues are welcome.
- It runs AI CLIs on your server with your accounts. Read the code and the command gate before you trust it.
- Free and MIT licensed. The first 5 people who ask get free help to install it, in exchange for blunt feedback: [open a "Free install help" issue](https://github.com/rezasf2010/baton/issues/new?template=free-install-help.yml).

## Build log

The sections below document the kit part by part, in the order it was built.

## Part 0 — Scaffold

Install Python 3.12 or later and uv. From the checkout, run `uv sync --locked`.
Run `uv run brainkit --help` to see the commands.
Use `uv run brainkit check-config` to validate settings.

Brain Kit reads `~/.config/brainkit/config.toml`. The file is optional.
Set `log_level = "DEBUG"` for diagnostic logs on stderr. The default is INFO.
Use `brainkit --config PATH check-config` to check a specific file.

Run `git config core.hooksPath .githooks` in each clone to enable the staged
privacy scan before each commit. Run `scripts/scan.sh` to scan the working
tree, including new files that Git would add. The scan uses gitleaks when
available and a built-in pattern check otherwise. Set `BRAINKIT_DENYLIST`
to a private file outside the repo with one word or phrase per line.

Run `uv run ruff check .`, `uv run pytest -q`, and `uv build` to check a change.

## Part 1 — Telegram bridge

Create a Telegram bot with BotFather. Set its token in the
`BRAINKIT_TELEGRAM_TOKEN` environment variable. Add these settings to your
Brain Kit config, using your own chat ID and inbox path.

```toml
owner_chat_id = 123456789
inbox = "/home/alex/brainkit/inbox"
```

Start a chat with your bot and run `brainkit listen`. Leave it running.
It long-polls Telegram and writes each text or attachment to a numbered
Markdown note. Attachment bytes go in `files/`. Keep the hidden
`.telegram/` directory with the inbox so restarts resume at the saved update.

Run `brainkit send "Hello Alex"` to send a message. For code, pass a
multiline argument with triple backticks on their own lines around the code.
The bridge escapes HTML and splits long messages at Telegram's limit.

For area topics, use a private Telegram forum supergroup as the configured
chat. Give the bot permission to manage topics and receive messages.
Everyone in that chat can contribute inbox notes. Keep its membership private.
Run `brainkit send --area work "Meeting notes"` to create the work topic.
Later sends with the same slug use that topic. Incoming notes record its thread ID.

## Part 2 — Markdown memory

Brain Kit creates a dedicated Git repository at `~/brainkit/memory`. To choose
another directory, set `memory_dir = "/home/alex/brainkit/memory"` in the
config. Use a directory reserved for private memory. Brain Kit commits all
changes there. Keep the config, credentials and Telegram inbox outside it.

Run `brainkit area new work` to create `areas/work/area.md` and link it from
`areas/index.md`. Running it again keeps your notes. Put personal context in
`me.md`, decisions in `decisions.md`, and agent rules in `AGENTS.md` and
`CLAUDE.md`.

Incoming messages and sent chunks are stored under `messages/` by chat,
direction and Telegram ID. Existing numbered inbox notes are imported for
the configured chat. Attachment files stay in the inbox. Use
`brainkit memory search "meeting"` for a full-text search. Each match starts
with a local archive ID. Run `brainkit memory show 1` to read that message.
The SQLite index lives in `.brainkit/` and rebuilds from Markdown on a fresh clone.

To enable pushes, add a private Git remote named `origin` in the memory
repository. Brain Kit commits changes and pushes the current branch after
each completed memory operation. Without an origin it keeps local commits.
If a push fails, the commit stays local. The next run retries the push.

## Part 3 — Runner and engine fallback

Install and sign in to the Claude Code, Codex and Gemini CLIs on the server.
Run `brainkit listen` to process new Telegram messages. Each job reads the
memory rules, its topic's area note (or the area index), and up to ten recent
messages. Replies go back to the same thread.

Claude runs first. At a usage limit, the listener asks in Telegram before
trying Codex, then Gemini. Send the displayed `/switch JOB_ID` to approve
one switch. To switch automatically, set `fallback_mode = "auto"` in the
config. The default is `"ask"`. Keep the listener running to retry after
a reset. When the CLI gives no reset time, the listener retries after five
minutes. Other engine failures end the job and send a notice.

Jobs, pending replies and engine reset times are saved in the memory repo's
local `.brainkit/` database. To track a manual job, run these commands with
the ID printed by the first command.

```sh
brainkit job plan "Review the work area"
brainkit job start 1 "Read the area note" --actor Alex
brainkit job done 1 "Recorded the decision" --actor Alex
brainkit job show 1
```

Use `job show` for Telegram jobs too. It lists the plan, state and steps.

## Command gate

Run an approved local tool with `brainkit tool cat notes/today.md`.
Install the Linux bubblewrap utility at `/usr/bin/bwrap`. The gate fails closed
if the sandbox cannot start. Put `commands.json` beside your config file.

```json
{
  "cat": {"args": [{"read": "notes"}]},
  "cp": {"args": [{"read": "notes"}, {"write": "exports"}]}
}
```

Create the listed directories under the configured memory directory first.
Each argument must match its slot in order. A string slot matches literal text.
A path slot exposes its whole directory inside the sandbox. Read mounts are
read-only. Write mounts allow reads and writes. Keep the policy and log outside
these directories. Approve trusted programs from `/usr/bin` and fixed options.
Tools can read the system runtime under `/usr`. Each gets a private network
namespace unless its rule sets `"network": true`. The gate records requests,
decisions and exit codes in `commands.jsonl` beside the policy. Arguments are
logged, so keep secrets out of them.

## Council

Run `brainkit council "Which project should Alex start first, and why?"`.
Claude, Codex and Gemini answer in parallel. Each available member then
reads the opening answers and responds once. Claude chairs by default.
If it fails, the next available member writes the verdict.

The command prints the verdict, names any skipped members and shows the
transcript path under `councils/` in your memory repo. If every member
fails, it still saves the transcript and exits with status 1.

## Part 6 — Scheduler and install

[Install Brain Kit, schedule reviews and check service health](docs/install.md).
