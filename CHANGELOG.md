# Changelog

What changes for people who use SkillMatchup. The detailed development log, with every audit finding, is
[docs/CHANGELOG.md](docs/CHANGELOG.md). Versions follow [Semantic Versioning](https://semver.org).

## 0.1.0 (2026-12-24)

First public version ([release notes](docs/releases/v0.1.0.md)). Until then the project was called SkillRadar.

### Added

- `check`: one report of what to update, replace, remove or review.
- `watch` and `digest`: topics you follow, with or without a skill for them; silent when nothing changed.
- `schedule`: daily or weekly on macOS and Windows, with a notification on macOS.
- `discover`: skills from skills.sh and GitHub, ranked by a published rubric.
- `eval`: your skill against a candidate on the same tasks, sandboxed on macOS.
- `trust`, `plan`, `apply`, `rollback`: reviewed, reversible changes.
- `auth`: an optional GitHub login for a higher request limit.
- MIT license.
- On PyPI: `uv tool install skillmatchup` or `pipx install skillmatchup`. The code is that of the tag `v0.1.0`.
