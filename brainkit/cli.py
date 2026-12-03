"""Brain Kit command line entry point."""

import argparse
import logging
import os
import sqlite3
from importlib.metadata import version
from pathlib import Path

from brainkit import scheduler
from brainkit.config import load_config
from brainkit.council import convene
from brainkit.gate import run_command
from brainkit.memory import Memory
from brainkit.runner import Ledger, Runner
from brainkit.telegram import ApiError, Bot, Bridge


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="brainkit")
    parser.add_argument("--version", action="version", version=version("brainkit"))
    parser.add_argument("--config", type=Path, help="read settings from this TOML file")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-config", help="validate local settings")
    commands.add_parser("listen", help="save Telegram updates to the inbox")
    commands.add_parser("install").add_argument("--dry-run", action="store_true")
    commands.add_parser("uninstall")
    commands.add_parser("doctor")
    commands.add_parser("review").add_argument("period", choices=scheduler.TIMES)
    council = commands.add_parser("council", help="ask the three engines a question")
    council.add_argument("question")
    tool = commands.add_parser("tool", help="run an approved local command")
    tool.add_argument("argv", nargs=argparse.REMAINDER)
    send = commands.add_parser("send", help="send a Telegram message")
    send.add_argument("text")
    send.add_argument("--area", help="send to this area's forum topic")
    area = commands.add_parser("area").add_subparsers(dest="action", required=True)
    area.add_parser("new").add_argument("slug")
    memory = commands.add_parser("memory").add_subparsers(dest="action", required=True)
    memory.add_parser("search").add_argument("query")
    memory.add_parser("show").add_argument("id", type=int)
    job = commands.add_parser("job").add_subparsers(dest="action", required=True)
    job.add_parser("plan").add_argument("text")
    job.add_parser("show").add_argument("id", type=int)
    for action in ("start", "done"):
        step = job.add_parser(action)
        step.add_argument("id", type=int)
        step.add_argument("detail", nargs="?", default="")
        step.add_argument("--actor", default="owner")
    args = parser.parse_args(argv)
    try:
        if args.command in ("install", "uninstall"):
            scheduler.manage(args.config, remove=args.command == "uninstall", dry=getattr(args, "dry_run", False))
            return 0
        config = load_config(args.config)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"brainkit: {exc}\n")
    logging.basicConfig(
        level=config.log_level, format="%(levelname)s %(name)s %(message)s"
    )
    logging.getLogger(__name__).debug("Loaded configuration")
    if args.command == "check-config":
        print("Configuration is valid.")
        return 0
    token = os.environ.get("BRAINKIT_TELEGRAM_TOKEN")
    if args.command in ("send", "listen") and (
        not token or config.owner_chat_id is None
    ):
        parser.exit(1, "Set owner_chat_id and BRAINKIT_TELEGRAM_TOKEN first.\n")
    try:
        if args.command == "doctor":
            return scheduler.doctor(config.memory_dir)
        if args.command == "review" and config.owner_chat_id is None:
            raise ValueError("Set owner_chat_id first")
        if args.command == "tool":
            settings = args.config.parent if args.config else Path.home() / ".config/brainkit"
            return run_command(
                args.argv, config.memory_dir, settings / "commands.json",
                settings / "commands.jsonl",
            )
        memory = Memory(config.memory_dir)
        with memory.run():
            if config.owner_chat_id is not None:
                memory.import_inbox(config.inbox, config.owner_chat_id)
            if args.command == "review":
                scheduler.queue_review(memory, config.owner_chat_id, args.period)
                return 0
            if args.command == "council":
                outcome = convene(args.question, memory.root)
                if outcome.skipped:
                    print("Skipped:", ", ".join(outcome.skipped))
                print(outcome.verdict or "No member could write a verdict.")
                print("Transcript:", outcome.transcript)
                return 0 if outcome.verdict else 1
            if args.command == "job":
                with memory.database() as db:
                    ledger = Ledger(db)
                    if args.action == "plan":
                        print(ledger.plan(args.text))
                    elif args.action == "show":
                        print(ledger.show(args.id))
                    else:
                        ledger.change(args.id, args.action, args.actor, args.detail)
                return 0
            if args.command == "area":
                memory.new_area(args.slug)
                return 0
            if args.command == "memory":
                if args.action == "show":
                    print(memory.show(args.id))
                else:
                    for number, snippet in memory.search(args.query):
                        print(f"{number}\t{snippet.strip()}")
                return 0
        bridge = Bridge(Bot(token), config.owner_chat_id, config.inbox, memory)
        if args.command == "listen":
            bridge.runner = Runner(bridge, config.fallback_mode)
            bridge.listen()
        else:
            bridge.send(args.text, args.area)
    except (ApiError, ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"brainkit: {exc}\n")
    except KeyboardInterrupt:
        return 0
    return 0
