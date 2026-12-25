# Contributing

1. Setup: install [uv](https://docs.astral.sh/uv/), then `uv sync` (Python 3.11+, openpyxl and the dev tools).
   Before a pull request, this must pass on your system; CI runs it on Linux, macOS and Windows:
   `uv run ruff check . && uv run mypy && uv run pytest -q`.
   Tests never use the network or your real files: `tests/conftest.py` gives every test its own
   `SKILLMATCHUP_HOME` and fake user home, and the live `claude` runner is stubbed. Do not add a test that needs
   either. Report security problems privately, as described in [SECURITY.md](SECURITY.md).
2. Acceptance criteria live in `docs/ACCEPTANCE.md` and are **frozen per phase**. Never weaken one to
   make a gate pass; if a criterion is wrong, open an issue and record the change and reason in
   `docs/CHANGELOG.md`.
3. Every new check, rule or rubric component needs a positive and a negative test.
4. All HTTP goes through `skillmatchup.netguard` (gate G0.7). No `eval`/`exec`/`shell=True` (gate G0.6).
5. SkillMatchup must never delete user files or execute candidate code. PRs that add either are rejected.
6. Every command SkillMatchup prints must run when pasted (build it with `invoke.prog()` and `shlex.quote`), and
   any name or path it shows goes through `invoke.safe()`. Add a test that pastes the printed sequence
   (see `tests/test_phase8.py::_paste`).

## The full gate (maintainers)

You do not need this for a pull request. `uv run skillmatchup gate --phase all --online` is the release check. It passes only on
a Mac, because it needs the sandbox, and only after the recordings were made again: it fails when `src`, the tests, the
scripts or the README changed since. After such a change, commit and run, in this order:

1. `bash scripts/demo.sh > evals/demo/demo-output.txt` (under 5 minutes)
2. `uv run python scripts/check_readme.py evals/live/phase11/readme.json --schedule` (installs the scheduled job for a
   moment and removes it)
3. `uv run python scripts/prove_export.py <new folder outside any repository> evals/live/phase11/export.json`

4. `uv run python scripts/prove_skill.py evals/live/phase13/skill.json` (needs Node and the `claude` CLI; asks a real
   agent six short questions)

Once per checkout, also `uv run skillmatchup hygiene --out evals/machine/hygiene.json`: check P3.5 reads this report of
your own computer, which git ignores, and needs one installed skill in it. `--online` runs pip-audit, which sends package
names and versions to PyPI. A failing nested check (P6.9, P7.8 to P13.8) shows the deepest cause.

Every command in a README code block must work. The pictures are recorded with `scripts/record_demo.py` and drawn with
`scripts/render_demo.py`.

## Adding a category

Add a `Category` to `src/skillmatchup/gap.py` with search queries, a word-boundary relevance filter, and
capabilities (mark the ones a replacement must not lose as `required`). Add tests in `tests/test_rubric_gap.py`.

## Adding eval tasks

Add a `Task` to `src/skillmatchup/evals/tasks.py` with a deterministic fixture builder, a prompt, checks
covering >= 3 families, and a reference solution. `tests/test_checks.py` automatically asserts the
reference passes and a known-bad output fails. The other packs live in `src/skillmatchup/evals/packs/`: a task there also
needs an entry in `NAIVE`, `ALT` (another correct answer) and `UNTOUCHED`, and `tests/test_phase9.py` checks all four.
Run produced code only through `packs/common.py::run_code` (it refuses without a sandbox). Prefer tasks that *discriminate*: the Phase 2 run showed
ceiling effects with a strong model.

## Auditors

Each phase is reviewed by four independent read-only auditors (architect, security, QA/eval, product);
verdicts live in `audits/phaseN/<auditor>.json` and are part of the gate.
