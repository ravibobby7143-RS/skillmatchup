Recording provenance (disclosed in loop 5; corrects a false loop-4 CHANGELOG claim):

- 9 of 10 tasks (all except T05) were recorded when the candidate skill directories hashed
  `paulrberg_spreadsheets` = `4d821971…`, `office_xlsx_manipulation` = `0db8e06e…` (`skill_hashes.json` as committed in
  `7f04658`). Those directories then also contained SkillRadar's own generated `scan.json`.
- T05 was re-recorded live in audit loop 2 (`rerecorded.json`), when the hashes were `fbaff439…` / `6897e40c…`.
- `skill_hashes.json` holds the loop-2 values (`fbaff439…` / `6897e40c…`), i.e. it was written at the T05
  re-record, NOT when the other 9 tasks were recorded. Loop 2 compared the two trees and found SkillRadar's
  `scan.json` to be the only difference, but that comparison is not reproducible from this repository alone.
  `current_xlsx` is `de998e89…` throughout.
