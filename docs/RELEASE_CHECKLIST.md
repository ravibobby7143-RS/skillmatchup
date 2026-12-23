# Release checklist

For v0.1.0, and as a pattern for the next one.

- [ ] `uv run skillmatchup gate --phase all --online` says PASS, with G0.5 pip-audit PASS (not SKIP).
- [ ] The demo, the README check and the export proof were recorded on this code (the gate checks it).
- [ ] No machine data: `evals/machine/` is git-ignored; `scripts/export_public.sh` finds no identifier or secret.
- [ ] Third-party skills are not in this repository; reports link to their sources. Keep it that way.
- [ ] README claims match the latest recorded runs; date in `CHANGELOG.md` and `docs/releases/`.
- [ ] CI passes on Linux, macOS and Windows with Python 3.11 to 3.14 on the commit that gets the tag.
- [ ] Tag, GitHub release with the notes from `docs/releases/`, install from the public address in a clean home folder.
- [ ] PyPI: not yet; needs the owner's yes and the owner's own login ([publish plan](PUBLISH_PLAN.md)).
