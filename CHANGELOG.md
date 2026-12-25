# Changelog

What changes for people who use SkillMatchup. The detailed development log, with every audit finding, is
[docs/CHANGELOG.md](docs/CHANGELOG.md). Versions follow [Semantic Versioning](https://semver.org).

## 0.1.1 (2026-12-25)

[Release notes](docs/releases/v0.1.1.md).

### Added

- An agent skill: ask your agent whether your skills are outdated or whether there is a better one. One step:
  `npx skills add ravibobby7143-RS/skillmatchup -g`. It looks first and changes nothing without your approval.
- `suggest`: proposes topics to watch from the skills you have, with the evidence, and adds only what you approve.
  `--projects <folder>` also looks at your projects, on this computer only.
- `digest --peek`: what a digest would tell, without network and without counting it as told.
- The setting `watch.from_skills`. An approval through `suggest` turns it off: then only watchlist topics are searched.

### Changed

- `watch list` and `schedule --status` also name the folder and commit of the best skill's downloaded
  copy, and `watch add --allow-network` says which other topics are searched.
- With a damaged `config.json` a digest searches nothing and says so, instead of falling back to the defaults.

Otherwise nothing changes for an existing setup until you use `suggest`.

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
