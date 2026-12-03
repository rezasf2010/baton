from threading import Barrier

import pytest

from brainkit import council
from brainkit.cli import main
from brainkit.engines import Result


class Member:
    def __init__(self, name, barrier=None, failure=None):
        self.name = name
        self.calls = []
        self.barrier = barrier
        self.failure = failure

    def run(self, prompt, tools, cwd, timeout):
        assert tools == [] and cwd.is_dir() and timeout > 0
        self.calls.append(prompt)
        turn = len(self.calls)
        if self.barrier and turn == 1:
            self.barrier.wait(timeout=5)
        if self.failure == turn:
            if turn == 1:
                return Result("", limit_hit=True)
            raise RuntimeError()
        return Result(f"{self.name} answer {turn}")


def members(**failures):
    return {name: Member(name, failure=failures.get(name)) for name in council.COMMANDS}


def test_independent_parallel_opening(tmp_path):
    engines = members()
    barrier = Barrier(3)
    for engine in engines.values():
        engine.barrier = barrier
    result = council.convene("Question?", tmp_path, engines)
    assert result.skipped == []
    for engine in engines.values():
        assert "Question?" in engine.calls[0]
        assert "answer 1" not in engine.calls[0]


def test_one_debate_and_informed_verdict(tmp_path):
    engines = members()
    result = council.convene("Question?", tmp_path, engines)
    assert [len(m.calls) for m in engines.values()] == [3, 2, 2]
    for name in engines:
        for engine in engines.values():
            assert f"{name} answer 1" in engine.calls[1]
        assert f"{name} answer 2" in engines["claude"].calls[2]
    assert result.verdict == "claude answer 3"


@pytest.mark.parametrize("turn", [1, 2, 3])
def test_failed_member_is_named_and_skipped(tmp_path, turn):
    engines = members(claude=turn)
    result = council.convene("Question?", tmp_path, engines)
    assert len(engines["claude"].calls) == turn
    assert result.skipped == ["claude"]
    assert result.verdict == "codex answer 3"
    assert "### claude\n\nSkipped" in result.transcript.read_text()


def test_transcripts_preserve_each_run(tmp_path):
    paths = [
        council.convene("Question?", tmp_path, members()).transcript for _ in range(2)
    ]
    assert paths[0] != paths[1]
    for path in paths:
        assert path.parent == tmp_path / "councils"
        content = path.read_text()
        for text in (
            "Question?",
            "claude answer 1",
            "codex answer 2",
            "claude answer 3",
        ):
            assert text in content


def test_cli_all_failed(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.toml"
    config.write_text(f'memory_dir = "{tmp_path / "memory"}"')
    monkeypatch.setattr(council, "CliEngine", lambda name: Member(name, failure=1))
    assert main(["--config", str(config), "council", "Question?"]) == 1
    output = capsys.readouterr().out
    (path,) = (tmp_path / "memory/councils").glob("*.md")
    assert str(path) in output
    assert "Skipped: claude, codex, gemini" in output
    assert "No member could write a verdict." in path.read_text()
