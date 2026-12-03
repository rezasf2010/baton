"""Read local, non-secret settings."""

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    log_level: str = "INFO"
    owner_chat_id: int | None = None
    inbox: Path = Path("~/brainkit/inbox")
    memory_dir: Path = Path("~/brainkit/memory")
    fallback_mode: str = "ask"


def load_config(path: Path | None = None) -> Config:
    default_path = Path.home() / ".config" / "brainkit" / "config.toml"
    try:
        with (path or default_path).open("rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        if path is None:
            return Config()
        raise
    except tomllib.TOMLDecodeError:
        raise ValueError("Invalid TOML in configuration") from None
    if data.keys() - {"log_level", "owner_chat_id", "inbox", "memory_dir", "fallback_mode"}:
        raise ValueError("Unknown configuration setting")
    level = data.get("log_level", "INFO")
    if not isinstance(level, str) or level.upper() not in (
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    ):
        raise ValueError("Invalid log_level")
    owner = data.get("owner_chat_id")
    if owner is not None and (type(owner) is not int or owner == 0):
        raise ValueError("owner_chat_id must be a nonzero integer")
    inbox = data.get("inbox", "~/brainkit/inbox")
    if not isinstance(inbox, str) or not inbox.strip():
        raise ValueError("inbox must be a path")
    memory = data.get("memory_dir", "~/brainkit/memory")
    if not isinstance(memory, str) or not memory.strip():
        raise ValueError("memory_dir must be a path")
    mode = data.get("fallback_mode", "ask")
    if mode not in ("ask", "auto"):
        raise ValueError("fallback_mode must be ask or auto")
    return Config(level.upper(), owner, Path(inbox), Path(memory), mode)
