# Install in 15 minutes

Start with an Ubuntu 24.04 or newer server, Git, Python 3.12+, uv, a Telegram
bot and the three engine CLIs. Sign in to Claude Code, Codex and Gemini
as the Linux user that will run Brain Kit. Use a private, unprivileged account.

No uv yet? Install it with `curl -LsSf https://astral.sh/uv/install.sh | sh`,
then run `source $HOME/.local/bin/env` (or open a new shell) so `uv` is on
your PATH. Python 3.12+ comes with most current distributions; uv can also
fetch one for you.

1. From a permanent checkout, run `uv sync --locked` and `source .venv/bin/activate`.
   Keep this environment in place. The services use its executable.
   The steps below call `brainkit` directly; without the activated
   environment, write `uv run brainkit` instead.
2. Run `install -d -m 700 ~/.config/brainkit`. Create
   `~/.config/brainkit/config.toml` with `owner_chat_id = 123456789`,
   replacing the example ID with your private chat ID. To find it, send
   your bot any message, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser and copy
   `message.chat.id`. Do this before `brainkit listen` runs, because the
   listener consumes the updates.
3. Run `touch ~/.config/brainkit/service.env` and
   `chmod 600 ~/.config/brainkit/service.env`. Edit that file and enter
   `BRAINKIT_TELEGRAM_TOKEN=` followed by your BotFather token.
   For interactive send commands, export the same variable in your shell.
4. Run `brainkit check-config`, then `brainkit install --dry-run`.
   `check-config` validates the file you wrote (it also says "valid" when
   there is no file yet, because every setting is optional). It does not
   read `service.env` or test the token; the first message in step 5 does.
   Run `brainkit install` from your user login session. To keep the user
   manager running after logout, enable lingering with
   `loginctl enable-linger "$USER"` (an administrator may need to do this).
5. Send the bot a message. Run `brainkit doctor` to check engine logins,
   the listener, timers, free disk space and the latest job. The Gemini
   check looks for locally cached OAuth credentials. Inspect listener logs
   with `journalctl --user -u brainkit-listen.service`.

The morning timer queues a priorities review at 08:00 local time. The evening
timer queues a progress review at 20:00. Both catch up after downtime. The
listener sends reviews to the configured chat. Use `systemctl --user
list-timers 'brainkit-*'` to see the next times. Run `brainkit uninstall`
to remove the units. Your settings, inbox and memory stay in place.

## Add a topic

Use a private Telegram forum group as the configured chat. Give the bot
permission to manage topics and receive messages. Run `brainkit area new work`,
then `brainkit send --area work "Meeting notes"`. The first send creates
the topic. Edit `areas/work/area.md` in memory to give replies context.

## Add a tool

Install bubblewrap. Create a `notes` directory inside memory. In
`~/.config/brainkit/commands.json`, add this rule to the JSON object.

```json
{"cat": {"args": [{"read": "notes"}]}}
```

Create `notes/today.md`, then run `brainkit tool cat notes/today.md`.
Each argument needs a matching slot. A read slot exposes its directory.
Grant write access or network access only when the tool needs it.

## How fallback works

Claude answers first. At a usage limit, send the suggested `/switch JOB_ID`
to try Codex, then Gemini. Set `fallback_mode = "auto"` for automatic
switches. The listener retries after the reset time. Reviews use the same
queue and fallback rules as chat messages.

## Threat model

The chat ID controls admission. Every member of the configured group can
submit messages. Treat attachments and model output as untrusted input.
Engine providers receive prompt context, including recent messages.
Local tools run through an argv allow-list and filesystem sandbox. A write
slot grants access to its directory. Keep credentials outside memory and
tool directories. Protect the Linux account, inbox, backups and any Git
remote. Anyone with account access can read private notes and credentials.
