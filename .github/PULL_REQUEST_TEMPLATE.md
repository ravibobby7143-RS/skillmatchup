## What and why



## Checks

- [ ] `uv run ruff check . && uv run mypy && uv run pytest -q` passes
- [ ] A new rule or fix has a test that fails without it
- [ ] No test uses the network or real user files
- [ ] Nothing deletes user files, runs candidate code or adds a request without consent
- [ ] Docs and `CHANGELOG.md` say what changed for users
- [ ] No private skill names, home-folder paths or tokens
