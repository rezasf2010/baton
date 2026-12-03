"""Convene the three engines and record their deliberation."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from brainkit.engines import COMMANDS, CliEngine, Engine


@dataclass
class Outcome:
    verdict: str | None
    skipped: list[str]
    transcript: Path


def ask(engine, prompt, root):
    try:
        result = engine.run(prompt, [], root, 300)
        if result.limit_hit:
            return None, "usage limit"
        if result.text.strip():
            return result.text, None
        return None, "empty answer"
    except Exception as exc:  # noqa: BLE001
        # A broken adapter must not stop the other members.
        return None, type(exc).__name__


def convene(
    question: str, root: Path, engines: dict[str, Engine] | None = None
) -> Outcome:
    if not question.strip():
        raise ValueError("Give the council a question.")
    if engines is None:
        engines = {name: CliEngine(name) for name in COMMANDS}
    active = dict(engines)
    notes = [f"# Council\n\n## Question\n\n{question}"]
    skipped = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for stage, instruction in (
            ("Opening answers", "Give your independent answer."),
            (
                "Debate",
                "Review the opening answers. Address disagreements and revise your view.",
            ),
        ):
            if not active:
                break
            prompt = "\n\n".join([*notes, instruction])
            futures = {
                name: pool.submit(ask, engine, prompt, root)
                for name, engine in active.items()
            }
            notes.append(f"## {stage}")
            for name, future in futures.items():
                answer, error = future.result()
                if error:
                    skipped.append(name)
                    del active[name]
                notes.append(f"### {name}\n\n{answer or f'Skipped ({error}).'}")

    prompt = "\n\n".join(
        [*notes, "As chair, write the final verdict and explain your reasoning."]
    )
    notes.append("## Verdict")
    verdict = None
    for name, engine in active.items():
        verdict, error = ask(engine, prompt, root)
        if verdict:
            notes.append(f"### Chair — {name}\n\n{verdict}")
            break
        skipped.append(name)
        notes.append(f"### {name}\n\nSkipped as chair ({error}).")
    if verdict is None:
        notes.append("No member could write a verdict.")
    folder = root / "councils"
    folder.mkdir(exist_ok=True)
    transcript = folder / f"{uuid4().hex}.md"
    transcript.write_text("\n\n".join(notes) + "\n", encoding="utf-8")
    return Outcome(verdict, skipped, transcript)
