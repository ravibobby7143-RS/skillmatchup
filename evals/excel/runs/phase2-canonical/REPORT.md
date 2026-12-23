# Excel head-to-head — run `phase2-canonical`

Model `sonnet`, 2 trials × 10 tasks per skill. Deterministic checks only (no LLM grading). Recommendation is **dry-run**.

| Skill | Comparable total /100 | Static (comparable) /60 | Correctness (mean ± sd) | Full-pass | Reliability | Env-blocked | Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | Missing required |
|---|---|---|---|---|---|---|---|---|---|---|---|
| current_xlsx (installed: ~/.claude/skills/synced/*/xlsx (anthropics/skills skills/xlsx)) | 80.0 | 40.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 234624 ± 68481 | 33.1 ± 38.9 | False | - |
| [paulrberg_spreadsheets](https://github.com/paulrberg/agent-skills/tree/main/skills/spreadsheets) | 88.3 | 50.53 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 303702 ± 51413 | 42.3 ± 38.6 | False | - |
| [office_xlsx_manipulation](https://github.com/claude-office-skills/skills/tree/main/xlsx-manipulation) | 89.65 | 49.65 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 195231 ± 44143 | 23.7 ± 38.7 | False | - |

## Per-task correctness (mean ± sd, full-pass rate)

| Task | current_xlsx | paulrberg_spreadsheets | office_xlsx_manipulation |
|---|---|---|---|
| T01_total_row | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T02_preserve_formulas | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T03_margin_column | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T04_formatting | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T05_csv_import | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T06_sumif_summary | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T07_fix_div0 | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T08_keep_validation | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T09_bar_chart | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| T10_named_range | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |

## Rubric components (points / max, evidence)

**current_xlsx**
- security: 5/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 1, 'low': 5} - 0 findings does NOT mean safe; this run was recorded before the phase-6 sandbox existed (the agent ran unsandboxed) [evals/excel/runs/phase2-canonical/scans/current_xlsx.json]
- maintenance: 9.0/12 — last commit 2026-11-16 [https://github.com/anthropics/skills/commits/main/skills/xlsx]
- token_efficiency: 10.0/10 — ~2646 tokens vs median 2646 [https://raw.githubusercontent.com/anthropics/skills/main/skills/xlsx/SKILL.md]
- spec_quality: 8.0/10 —  [https://raw.githubusercontent.com/anthropics/skills/main/skills/xlsx/SKILL.md]
- popularity: 8.0/8 — stars=210191 installs=221950 [https://github.com/anthropics/skills]
- license: 0.0/5 — None [https://github.com/anthropics/skills/blob/main/skills/xlsx/LICENSE.txt]
- correctness: 25.0/25 —  [evals\excel\runs\phase2-canonical\results.json]
- reliability: 5.0/5 —  [evals\excel\runs\phase2-canonical\results.json]
- token_cost: 5.0/5 —  [evals\excel\runs\phase2-canonical\results.json]
- time: 5.0/5 —  [evals\excel\runs\phase2-canonical\results.json]

**paulrberg_spreadsheets**
- security: 12/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 3} - 0 findings does NOT mean safe; this run was recorded before the phase-6 sandbox existed (the agent ran unsandboxed) [evals/excel/runs/phase2-canonical/scans/paulrberg_spreadsheets.json]
- maintenance: 12.0/12 — last commit 2026-12-14 [https://github.com/paulrberg/agent-skills/commits/main/skills/spreadsheets]
- token_efficiency: 10.0/10 — ~1583 tokens vs median 2646 [https://raw.githubusercontent.com/paulrberg/agent-skills/main/skills/spreadsheets/SKILL.md]
- spec_quality: 5.0/10 —  [https://raw.githubusercontent.com/paulrberg/agent-skills/main/skills/spreadsheets/SKILL.md]
- popularity: 6.53/8 — stars=108 installs=284 [https://github.com/paulrberg/agent-skills]
- license: 5.0/5 — MIT [https://github.com/paulrberg/agent-skills/blob/main/LICENSE]
- correctness: 25.0/25 —  [evals\excel\runs\phase2-canonical\results.json]
- reliability: 5.0/5 —  [evals\excel\runs\phase2-canonical\results.json]
- token_cost: 3.86/5 —  [evals\excel\runs\phase2-canonical\results.json]
- time: 3.91/5 —  [evals\excel\runs\phase2-canonical\results.json]

**office_xlsx_manipulation**
- security: 14/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 1} - 0 findings does NOT mean safe; this run was recorded before the phase-6 sandbox existed (the agent ran unsandboxed) [evals/excel/runs/phase2-canonical/scans/office_xlsx_manipulation.json]
- maintenance: 3.0/12 — last commit 2026-01-30 [https://github.com/claude-office-skills/skills/commits/main/xlsx-manipulation]
- token_efficiency: 9.65/10 — ~2741 tokens vs median 2646 [https://raw.githubusercontent.com/claude-office-skills/skills/main/xlsx-manipulation/SKILL.md]
- spec_quality: 10.0/10 —  [https://raw.githubusercontent.com/claude-office-skills/skills/main/xlsx-manipulation/SKILL.md]
- popularity: 8.0/8 — stars=625 installs=7419 [https://github.com/claude-office-skills/skills]
- license: 5.0/5 — MIT [https://github.com/claude-office-skills/skills/blob/main/LICENSE]
- correctness: 25.0/25 —  [evals\excel\runs\phase2-canonical\results.json]
- reliability: 5.0/5 —  [evals\excel\runs\phase2-canonical\results.json]
- token_cost: 5.0/5 —  [evals\excel\runs\phase2-canonical\results.json]
- time: 5.0/5 —  [evals\excel\runs\phase2-canonical\results.json]

## Gap check (eval evidence dominates text claims)

- **current_xlsx**: read_write_xlsx=COVERED*, formulas=COVERED*, preserve_existing=COVERED*, formatting=COVERED*, charts=COVERED, recalc=COVERED, csv_tsv=COVERED, data_validation_cf=COVERED  (* = required)
- **paulrberg_spreadsheets**: read_write_xlsx=COVERED*, formulas=COVERED*, preserve_existing=COVERED*, formatting=COVERED*, charts=COVERED, recalc=COVERED, csv_tsv=COVERED, data_validation_cf=COVERED  (* = required)
- **office_xlsx_manipulation**: read_write_xlsx=COVERED*, formulas=COVERED*, preserve_existing=COVERED*, formatting=COVERED*, charts=COVERED, recalc=MISSING, csv_tsv=COVERED, data_validation_cf=COVERED  (* = required)

## Decisions

- paulrberg_spreadsheets vs current_xlsx: **INCONCLUSIVE** — tie: identical correctness on all 20 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)
- office_xlsx_manipulation vs current_xlsx: **INCONCLUSIVE** — tie: identical correctness on all 20 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)

> **Ceiling effect:** every skill scored 1.00 on every task, so these tasks do not discriminate on correctness for this model. Differences above are efficiency (tokens/time) and static rubric only — not evidence that one skill produces better spreadsheets.

## Can these tasks separate the skills?

Discriminating tasks: **0 / 10** — NO task separates any pair of skills: in every (task, trial) all scored contestants got identical correctness, so this suite cannot justify a REPLACE (decisions are INCONCLUSIVE).

| Task | Any difference between contestants? |
|---|---|
| T01_total_row | no |
| T02_preserve_formulas | no |
| T03_margin_column | no |
| T04_formatting | no |
| T05_csv_import | no |
| T06_sumif_summary | no |
| T07_fix_div0 | no |
| T08_keep_validation | no |
| T09_bar_chart | no |
| T10_named_range | no |

## Recording provenance

Recording provenance (disclosed in loop 5; corrects a false loop-4 CHANGELOG claim):

- 9 of 10 tasks (all except T05) were recorded when the candidate skill directories hashed
  `paulrberg_spreadsheets` = `4d821971…`, `office_xlsx_manipulation` = `0db8e06e…` (`skill_hashes.json` as committed in
  `eba9e0a`). Those directories then also contained SkillRadar's own generated `scan.json`.
- T05 was re-recorded live in audit loop 2 (`rerecorded.json`), when the hashes were `fbaff439…` / `6897e40c…`.
- `skill_hashes.json` holds the loop-2 values (`fbaff439…` / `6897e40c…`), i.e. it was written at the T05
  re-record, NOT when the other 9 tasks were recorded. Loop 2 compared the two trees and found SkillRadar's
  `scan.json` to be the only difference, but that comparison is not reproducible from this repository alone.
  `current_xlsx` is `de998e89…` throughout.

**Recommendation:** no change — keep current_xlsx; no candidate showed better correctness with evidence (best case: INCONCLUSIVE, tie: identical correctness on all 20 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)). Next: add tasks that discriminate between these skills, or re-run with a weaker model; efficiency/static differences alone never trigger a replace.
