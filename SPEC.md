# Brain Kit: spec

Goal: an installable, open-source-ready "second brain" agent that runs on one small Linux server. You talk to it on Telegram. It keeps its memory as markdown files in a git repo. It runs on the AI subscriptions the owner already pays for (Claude Code, Codex, Gemini) and falls back from one to the next at a usage limit. It can ask a "council" of models for hard questions.

Write all code new, from this spec.

## Privacy rules (hard)

- No real data in code, examples, docs or tests. Use `example.com`, `203.0.113.x`, chat ID `123456789`, the name "Alex", home `/home/alex`.
- A secret and personal-data scan runs in CI and in a local script (`scripts/scan.sh`) before each commit: gitleaks (or a built-in regex check if gitleaks is missing) plus an optional deny-list file whose path comes from the environment variable `BRAINKIT_DENYLIST` (one word or phrase per line). The deny list is never in the repo. Any hit fails the scan.

## Stack and rules

- Python 3.12+, standard library first. Allowed dependencies: `httpx`, `pydantic`, `typer`, `pytest` (dev), `ruff` (dev). Use `uv` (`pyproject.toml`, `uv.lock`). No web framework, no database server (SQLite for the message archive).
- One package `brainkit/`, one CLI `brainkit` with subcommands. Config in `~/.config/brainkit/config.toml`; secrets only from the environment or a file with mode 0600, never in the repo.
- systemd user units (or system units with a dedicated user) made by `brainkit install`. Works on Ubuntu 24.04+ (amd64 and arm64).
- Engines are called as CLIs (`claude -p`, `codex exec`, `gemini`), each behind one interface `Engine.run(prompt, tools, cwd, timeout) -> Result(text, usage, limit_hit, reset_at)`. Tests use a fake engine.
- Safe by default: the agent's commands go through an allow-list gate (argv list, no shell). Engines run with read-only or workspace-write sandboxes only.
- Plain English docs, short sentences.

## Parts (one task each, in this order)

0. **Scaffold**: package, CLI skeleton, config loader, logging, `pytest`, `ruff`, CI (GitHub Actions: lint, test, secret scan), `README.md`, `LICENSE` (MIT), `SECURITY.md`, `scripts/scan.sh`.
1. **Telegram bridge**: long-polling listener (Bot API), only the owner's chat ID is accepted, messages and files saved as inbox notes, `send` command with Telegram-safe markup (code blocks as `<pre>`), message split at 4096 characters, forum topics (one topic per area). Tests with recorded fake API answers.
2. **Markdown memory**: repo layout (`CLAUDE.md`/`AGENTS.md` rules, `me.md`, `areas/<slug>/area.md`, `areas/index.md`, `decisions.md`), `brainkit area new SLUG`, SQLite full-text archive of every message (`brainkit memory search|show`), git commit and push after each run.
3. **Runner and engine fallback**: one run per message (or batch), prompt built from rules + area + last messages, engines in a set order (Claude, then Codex, then Gemini), limit detection from each CLI's output, "ask the owner before switching" mode or auto mode, resume after the reset time. Job ledger: plan, steps, who did what (`brainkit job plan|start|done|show`).
4. **Command gate**: allow-list of commands (JSON), argv only, path rules for reads and writes, no network for local tools unless listed, every call logged. Tests that `rm`, shell strings, `..` paths and unlisted tools are refused.
5. **Council**: ask 3 engines in parallel, one debate round, a chair writes the verdict; a failed member is skipped and named. Transcript saved to `councils/`.
6. **Scheduler and install**: `brainkit install` (user, units, timers for a morning and an evening review), `brainkit install --dry-run` (lists what it would do, changes nothing), `brainkit doctor` (checks logins, units, disk, last run), `brainkit uninstall`. A `docs/` guide: install in 15 minutes, add a topic, add a tool, how fallback works, threat model.

Later (not now): web chat API (OpenAI-compatible), media tools, a hosted version.

## Acceptance for each part

- `uv run ruff check .`, `uv run pytest` and `scripts/scan.sh` pass. No network in tests.
- The part has a section in `README.md` or `docs/` and at least 5 new tests.
- After part 6: `brainkit install --dry-run` lists what it would do, and a fake-engine end-to-end test goes from a Telegram note to a sent reply and a git commit (in a temp dir).
