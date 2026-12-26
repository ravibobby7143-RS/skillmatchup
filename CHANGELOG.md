# Changelog

What changes for people who use SkillMatchup. The detailed development log, with every audit finding, is
[docs/CHANGELOG.md](docs/CHANGELOG.md). Versions follow [Semantic Versioning](https://semver.org).

## 0.1.3 (2026-12-26)

[Release notes](docs/releases/v0.1.3.md).

### Added

- `find "<goal>"`: searches skills.sh and GitHub for a skill that does what you describe, ranks by how well it covers the goal
  and by the rubric, and compares it with what you have. It shows the words before they are sent, and leaves out addresses,
  paths, file names and long numbers.
- `find --pick <number>`: the steps to take one result: read and pin its files, dry-run, apply, roll back. Each step asks.
  A result that was changed, blocked or gone since the search is refused.
- The agent skill answers "find me a skill for ...".

### Changed

- A topic in your own words also counts the singular and plural of its words: "sql queries" now fits a skill that says "SQL query".

## 0.1.2 (2026-12-26)

[Release notes](docs/releases/v0.1.2.md).

### Added

- Warnings about copies and fakes in the digest: publishers whose repository is gone, names and texts of far more installed
  skills, nearly equal install counts. `watch list` shows those of the best skill, and `check` names an installed skill
  whose repository is gone. A skill that says what it is adapted from is not called a fake.
- Every finding of a digest says where it comes from (`provenance:`).
- Skills that tell your agent to install from outside GitHub and the package registries are blocked and named once.

### Changed

- A better skill among the older search results is now told once instead of only appearing in `watch list`. The first digests
  after the update can therefore tell a few that were kept quiet.

### Fixed

- Skills in a `.trash` folder no longer count as installed.
- `sox-testing` is finance work, not coding: "test" in a name counts only in the context of software. Names such as
  `code_review` and `unitTest` are read word by word.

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
