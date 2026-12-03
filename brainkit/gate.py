"""Run owner-approved local tools inside a Linux mount and network namespace."""

import json
import re
import subprocess
from pathlib import Path


def relative(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError("Expected a relative path")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise ValueError("Expected a path below the workspace")
    return path


def sandbox(argv, rules, workspace):
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(a, str) for a in argv)
    ):
        raise ValueError("Expected an argv list")
    name, *args = argv
    if not re.fullmatch(r"[a-zA-Z0-9_+-]+", name) or name == "rm":
        raise ValueError("Command refused")
    if not isinstance(rules, dict) or name not in rules:
        raise ValueError("Command is not listed")
    rule = rules[name]
    if not isinstance(rule, dict) or rule.keys() - {"args", "network"}:
        raise ValueError("Invalid command rule")
    pattern = rule.get("args")
    network = rule.get("network", False)
    if (
        type(network) is not bool
        or not isinstance(pattern, list)
        or len(pattern) != len(args)
    ):
        raise ValueError("Arguments or network rule refused")

    cmd = ["/usr/bin/bwrap", "--die-with-parent", "--new-session", "--unshare-all"]
    if network:
        cmd.append("--share-net")
    cmd.extend(["--ro-bind", "/usr", "/usr"])
    for name_in_usr in ("bin", "lib", "lib64"):
        if (Path("/usr") / name_in_usr).exists():
            cmd.extend(["--symlink", f"usr/{name_in_usr}", f"/{name_in_usr}"])
    cmd.extend(["--dir", "/work", "--chdir", "/work"])
    operands = []
    for index, (arg, slot) in enumerate(zip(args, pattern, strict=True)):
        if ".." in Path(arg).parts:
            raise ValueError("Parent paths are refused")
        if isinstance(slot, str) and slot == arg:
            operands.append(arg)
            continue
        if not isinstance(slot, dict) or len(slot) != 1:
            raise ValueError("Argument refused")
        mode, directory = next(iter(slot.items()))
        root = workspace / relative(directory)
        if mode not in ("read", "write") or root.resolve() != root or not root.is_dir():
            raise ValueError("Invalid path rule")
        child = relative(arg).relative_to(relative(directory))
        if not (root / child).resolve().is_relative_to(root):
            raise ValueError("Path leaves the listed directory")
        if not child.parts:
            raise ValueError("Expected a file within the listed directory")
        mount = f"/work/arg{index}"
        cmd.extend(["--ro-bind" if mode == "read" else "--bind", str(root), mount])
        operands.append(str(Path(mount) / child))
    return [*cmd, "--", f"/usr/bin/{name}", *operands]


def run_command(argv, workspace, policy, audit):
    audit.parent.mkdir(parents=True, exist_ok=True)
    with audit.open("a", encoding="utf-8") as log:

        def record(event, **fields):
            print(json.dumps({"event": event, **fields}), file=log, flush=True)

        record("request", argv=argv)
        try:
            rules = json.loads(policy.read_text())
            cmd = sandbox(argv, rules, workspace.expanduser().resolve())
            record("allowed", tool=argv[0])
            result = subprocess.run(
                cmd, check=False, stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin"}
            )
        except (ValueError, OSError) as exc:
            record("refused", reason=str(exc))
            raise
        record("exit", status=result.returncode)
        return result.returncode
