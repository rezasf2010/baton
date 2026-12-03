"""Scan the working tree or the staged files before a commit."""

import argparse
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged", action="store_true")
    staged = parser.parse_args().staged
    deny_path = os.environ.get("BRAINKIT_DENYLIST")
    phrases = [] if not deny_path else Path(deny_path).read_bytes().splitlines()
    os.chdir(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n")))
    args = [] if staged else ["--others", "--exclude-standard"]
    names = git("ls-files", "--cached", "-z", *args).split(b"\0")
    pattern = re.compile(
        rb"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|AKIA[A-Z0-9]{16}|"
        rb"gh[pousr]_[A-Za-z0-9]{30,}|[0-9]{6,12}:[\w-]{30,}|sk-[\w-]{20,}|"
        rb"""(?im:^\s*(?:api[_-]?key|password|secret|token)\s*[:=]\s*["']?[\w/+.-]{8,})"""
    )
    gitleaks = shutil.which("gitleaks")
    with tempfile.TemporaryDirectory() as directory:
        for name in filter(None, names):
            path = Path(os.fsdecode(name))
            if staged:
                data = git("show", f":{path}")
            elif path.is_symlink():
                data = os.fsencode(os.readlink(path))
            elif path.is_file():
                data = path.read_bytes()
            else:
                continue
            if any(phrase and phrase in data for phrase in phrases) or (
                not gitleaks and pattern.search(data)
            ):
                raise SystemExit("Privacy scan found a match")
            if gitleaks:
                dest = Path(directory) / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
        if gitleaks:
            subprocess.run(
                [gitleaks, "detect", "--no-git", "--redact", "--source", directory],
                check=True,
            )


if __name__ == "__main__":
    main()
