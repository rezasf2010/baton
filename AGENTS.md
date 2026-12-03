# Rules for agents in this repo

- Build what `SPEC.md` says. Do only the part you are asked for, fully, then stop.
- Do not commit or touch `.git`. The build script checks your work and commits it.
- No network. The packages in the spec are in the local uv cache: `uv add NAME` and `uv sync` work offline. Do not add other packages.
- Before you stop, these must pass:
  - `uv sync`
  - `uv run ruff check .`
  - `uv run pytest -q`
  - `uv build`
  - `bash scripts/scan.sh` (from part 0 on)
- Each part adds at least 5 tests. Tests use fakes and temp dirs only: no network, no real Telegram, no real engines, no writes outside the temp dir.
- No real data anywhere. Use `example.com`, `203.0.113.x`, chat ID `123456789`, the name "Alex", home `/home/alex`. No tokens, even fake ones that look real.
- Keep `.gitignore` up to date (`.venv/`, caches, `dist/`).
- Short, plain English in docs and comments.
