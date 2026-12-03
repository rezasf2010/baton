"""Non-interactive subscription CLI adapters."""

import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol


@dataclass
class Result:
    text: str
    usage: dict = field(default_factory=dict)
    limit_hit: bool = False
    reset_at: float | None = None


class Engine(Protocol):
    def run(self, prompt, tools, cwd, timeout) -> Result: ...


COMMANDS = {
    "claude": [
        "claude",
        "-p",
        "--output-format",
        "json",
        "--tools",
        "",
        "--strict-mcp-config",
        "--disable-slash-commands",
    ],
    "codex": ["codex", "exec", "--sandbox", "read-only", "--json", "-"],
    "gemini": [
        "gemini",
        "--sandbox",
        "--approval-mode",
        "plan",
        "-o",
        "json",
        "-p",
        "Answer the request on stdin.",
    ],
}


def reset_time(detail, now):
    epoch = re.search(r'resets?_?at["\s:=]+(\d{10})\b', detail, re.IGNORECASE)
    if epoch:
        return float(epoch[1])
    iso = re.search(
        r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)?", detail
    )
    if iso:
        return datetime.fromisoformat(iso[0]).timestamp()
    duration = re.search(
        r'(?:in|after|retryDelay["\s:]+)\s*((?:\d+\s*(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\s*)+)',
        detail,
        re.IGNORECASE,
    )
    if duration:
        return now + sum(
            int(n) * {"h": 3600, "m": 60, "s": 1}[u.lower()]
            for n, u in re.findall(r"(\d+)\s*([hms])", duration[1], re.IGNORECASE)
        )
    clock = re.search(
        r"(?:resets?|try again)\s+(?:at\s+)?(\d{1,2})(?::(\d\d))?\s*(am|pm)",
        detail,
        re.IGNORECASE,
    )
    if clock:
        hour = int(clock[1]) % 12 + 12 * (clock[3].lower() == "pm")
        instant = datetime.fromtimestamp(now).replace(
            hour=hour, minute=int(clock[2] or 0), second=0, microsecond=0
        )
        if instant.timestamp() <= now:
            instant += timedelta(days=1)
        return instant.timestamp()
    return None


class CliEngine:
    def __init__(self, name):
        self.name = name

    def run(self, prompt, tools, cwd, timeout):
        if tools:
            raise ValueError("Runner tools are disabled")
        try:
            proc = subprocess.run(
                COMMANDS[self.name],
                check=False,
                input=prompt,
                text=True,
                cwd=cwd,
                timeout=timeout,
                capture_output=True,
            )
        except subprocess.TimeoutExpired:
            raise ValueError(f"{self.name} timed out") from None
        events = []
        answer = proc.stdout.strip()
        try:
            events = [json.loads(answer)]
        except ValueError:
            for line in answer.splitlines():
                try:
                    events.append(json.loads(line))
                except ValueError:
                    pass
        if events:
            answer = ""
        usage = {}
        errors = []
        diagnostics = [proc.stderr]
        for event in events:
            if not isinstance(event, dict):
                continue
            if (
                event.get("is_error")
                or event.get("error")
                or event.get("type") == "error"
            ):
                errors.append(json.dumps(event))
            usage = event.get("usage") or event.get("stats") or usage
            item = event.get("item", {})
            if item.get("type") == "agent_message":
                answer = item["text"]
            answer = event.get("result", event.get("response", answer))
        if proc.returncode or not events:
            diagnostics.append(proc.stdout)
        detail = " ".join(errors + diagnostics)
        if re.search(
            r"rate[ _-]?limit|usage[ _-]?limit|quota.{0,40}(?:exceed|exhaust)|resource_exhausted|hit your (?:session |usage )?limit|out of (?:extra )?usage|too many requests|\b429\b",
            detail,
            re.IGNORECASE,
        ):
            return Result("", usage, True, reset_time(detail, time.time()))
        if (
            proc.returncode
            or errors
            or not isinstance(answer, str)
            or not answer.strip()
        ):
            raise ValueError(f"{self.name} failed to produce an answer")
        return Result(answer, usage)
