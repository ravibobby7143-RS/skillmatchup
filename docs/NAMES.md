# The name: skillmatchup

Checked **2026-12-22**, phase 8, and again on the day of the rename.

Method (no account data sent, only the names):
- `github` = HTTP status of `https://github.com/<name>` (404 = no user or organisation with that name).
- `pypi` = HTTP status of `https://pypi.org/pypi/<name>/json` (404 = no PyPI project). The hyphenated spelling was
  checked too, because PyPI refuses names that differ only by `-`/`_`/`.`.
- `npm` = HTTP status of `https://registry.npmjs.org/<name>` (404 = unpublished).
- `repos` = GitHub repository search `<name> in:name`, total_count, with the closest matches read by hand.
- Trademarks were **not** checked (USPTO/EUIPO); do that before you commit to a name.

**skillmatchup** rechecked 2026-12-23: still free. [GitHub](https://github.com/skillmatchup) 404,
[PyPI](https://pypi.org/project/skillmatchup/) 404 (also `skill-matchup` and TestPyPI),
[npm](https://www.npmjs.com/package/skillmatchup) 404 (also `skill-matchup`), and 0 GitHub repositories with that name.
`skillrival` and `upskill-radar` were free that day too. A free name is not reserved: anyone can take it.

**Decision, 2026-12-23: `skillmatchup`.** The former working name was SkillRadar.
[changchangidea-oss/SkillRadar](https://github.com/changchangidea-oss/SkillRadar) is another project, in the same field
and with that name; [zhiyuzi/Skillradar](https://github.com/zhiyuzi/Skillradar) is a skill search. This project has
nothing to do with either.

**Why not SkillRadar:** `github.com/skillradar` exists (200) and 101 repositories use the name. PyPI and npm
were free (404), but the GitHub name and the crowded search results rule it out.

## Recommendation: **skillmatchup**

It is free everywhere checked, no repository uses the name, and it says what sets the tool apart: your skill
against a candidate, same tasks, deterministic checks, and only a proven winner can replace it. The CLI would be
`skillmatchup check`.

## Five available names

| Rank | Name | github | pypi (`name` / hyphenated) | npm | repos | Notes |
|---|---|---|---|---|---|---|
| 1 | **skillmatchup** | [404](https://github.com/skillmatchup) | [404](https://pypi.org/project/skillmatchup/) / 404 | [404](https://www.npmjs.com/package/skillmatchup) | 0 | no collisions at all; head-to-head framing |
| 2 | **skillrival** | [404](https://github.com/skillrival) | [404](https://pypi.org/project/skillrival/) / 404 | [404](https://www.npmjs.com/package/skillrival) | 1 | one empty, undescribed repo |
| 3 | **upskill-radar** | [404](https://github.com/upskill-radar) | [404](https://pypi.org/project/upskill-radar/) / `upskillradar` 404 | [404](https://www.npmjs.com/package/upskill-radar) | 1 | keeps "radar"; hyphen in the CLI name |
| 4 | **skilloracle** | [404](https://github.com/skilloracle) | [404](https://pypi.org/project/skilloracle/) / 404 | [404](https://www.npmjs.com/package/skilloracle) | 2 | two unrelated student repos; "oracle" overpromises |
| 5 | **skillsweep** | [404](https://github.com/skillsweep) | [404](https://pypi.org/project/skillsweep/) / 404 | [404](https://www.npmjs.com/package/skillsweep) | 3 | unrelated (minesweeper clones); sounds like deletion, which the tool never does automatically |

Link targets show the free status on the check date: the GitHub and PyPI links return 404 and the npm page shows
"not found". After a rename, the same links become the new project's pages.

## Checked and rejected

| Name | Why |
|---|---|
| skillsonar | free on GitHub/PyPI/npm, but `0xCydral/skillsonar` and `hamodywe/skillsonar` are agent-skill tools already (same domain: confusing); `github.com/skill-sonar` exists |
| betterskill, skilldelta | free, but 13 / 17 same-name repositories |
| skillvet, skillwarden | npm package taken |
| skillsieve | GitHub user taken |
| skillprobe, skillgauge, skillcheckup | PyPI project taken |
| skillscout, skillwatch | taken on GitHub and npm (skillwatch also on PyPI) |

## What the rename touched

The package, the command, the `SKILLMATCHUP_*` environment variables, the state folder `~/.skillmatchup`, the scheduled
job, the documents, the demo and the pictures. Nobody had used an earlier version, so there is no fallback to the old
names. Recorded evidence of earlier runs still shows the former name.
