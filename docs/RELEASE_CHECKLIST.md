# Release checklist

For v0.1.0, and as a pattern for the next one.

- [ ] `uv run skillmatchup gate --phase all --online` says PASS, with G0.5 pip-audit PASS (not SKIP).
- [ ] The demo, the README check and the export proof were recorded on this code (the gate checks it).
- [ ] No machine data: `evals/machine/` is git-ignored; `scripts/export_public.sh` finds no identifier or secret.
- [ ] Third-party skills are not in this repository; reports link to their sources. Keep it that way.
- [ ] README claims match the latest recorded runs; date in `CHANGELOG.md` and `docs/releases/`.
- [ ] CI passes on Linux, macOS and Windows with Python 3.11 to 3.14 on the commit that gets the tag.
- [ ] Tag, GitHub release with the notes from `docs/releases/`, install from the public address in a clean home folder.
- [ ] PyPI: raise `version` in `pyproject.toml` first; a version can be used only once there. Run the workflow `release`
      without `publish`: it builds and checks only. Publishing the GitHub release then puts the packages on PyPI
      (Trusted Publishing, no token). The code must be that of the version's tag.
- [ ] `uv tool install skillmatchup` and `pipx install skillmatchup` work in a clean home folder.
