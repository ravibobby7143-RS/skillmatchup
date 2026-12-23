# Excel head-to-head — run `phase7-haiku`

Model `haiku`, 3 trials × 12 tasks per skill. Deterministic checks only (no LLM grading). Recommendation is **dry-run**.

| Skill | Comparable total /75 | Static (comparable) /35 | Correctness (mean ± sd) | Full-pass | Reliability | Env-blocked | Refused | Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | Missing required |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| current_xlsx (~/Library/Application Support/Claude/local-agent-mode-sessions/skills-plugin/<org>/<user>/skills/xlsx) | 63.0 | 23.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 86915 ± 20012 | 17.6 ± 5.2 | False | - |
| paulrberg_spreadsheets (~/.skillradar/candidates/paulrberg_spreadsheets) | 64.63 | 27.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 121129 ± 38028 | 21.8 ± 4.8 | False | - |
| office_xlsx_manipulation (~/.skillradar/candidates/office_xlsx_manipulation) | 73.65 | 33.65 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 68957 ± 16110 | 14.4 ± 4.0 | False | - |

## Per-task correctness (mean ± sd, full-pass rate)

| Task | current_xlsx | paulrberg_spreadsheets | office_xlsx_manipulation |
|---|---|---|---|
| H01_insert_rows_refs | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H02_csv_ids_as_text | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H03_cross_sheet_unordered | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H04_extend_name_validation_cf | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H05_text_dates_us | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H06_edit_styled_sheet | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H07_commission_tiers | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H08_messy_number_text | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H09_unmerge_fill_down | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H10_grow_excel_table | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H11_error_free_formulas | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| H12_sort_rows_with_formulas | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |

## Rubric components (points / max, evidence)

**current_xlsx**
- security: 5/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 1, 'low': 5} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [evals/excel/runs/phase7-haiku/scans/current_xlsx.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 10.0/10 — ~2646 tokens vs median 2646 [~/Library/Application Support/Claude/local-agent-mode-sessions/skills-plugin/<org>/<user>/skills/xlsx/SKILL.md]
- spec_quality: 8.0/10 —  [~/Library/Application Support/Claude/local-agent-mode-sessions/skills-plugin/<org>/<user>/skills/xlsx/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [evals/excel/runs/phase7-haiku/results.json]
- reliability: 5.0/5 —  [evals/excel/runs/phase7-haiku/results.json]
- token_cost: 5.0/5 —  [evals/excel/runs/phase7-haiku/results.json]
- time: 5.0/5 —  [evals/excel/runs/phase7-haiku/results.json]

**paulrberg_spreadsheets**
- security: 12/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 3} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [evals/excel/runs/phase7-haiku/scans/paulrberg_spreadsheets.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 10.0/10 — ~1583 tokens vs median 2646 [~/.skillradar/candidates/paulrberg_spreadsheets/SKILL.md]
- spec_quality: 5.0/10 —  [~/.skillradar/candidates/paulrberg_spreadsheets/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [evals/excel/runs/phase7-haiku/results.json]
- reliability: 5.0/5 —  [evals/excel/runs/phase7-haiku/results.json]
- token_cost: 3.59/5 —  [evals/excel/runs/phase7-haiku/results.json]
- time: 4.04/5 —  [evals/excel/runs/phase7-haiku/results.json]

**office_xlsx_manipulation**
- security: 14/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 1} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [evals/excel/runs/phase7-haiku/scans/office_xlsx_manipulation.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 9.65/10 — ~2741 tokens vs median 2646 [~/.skillradar/candidates/office_xlsx_manipulation/SKILL.md]
- spec_quality: 10.0/10 —  [~/.skillradar/candidates/office_xlsx_manipulation/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [evals/excel/runs/phase7-haiku/results.json]
- reliability: 5.0/5 —  [evals/excel/runs/phase7-haiku/results.json]
- token_cost: 5.0/5 —  [evals/excel/runs/phase7-haiku/results.json]
- time: 5.0/5 —  [evals/excel/runs/phase7-haiku/results.json]

## Gap check (eval evidence dominates text claims)

- **current_xlsx**: read_write_xlsx=COVERED*, formulas=COVERED*, preserve_existing=COVERED*, formatting=COVERED*, charts=COVERED, recalc=COVERED, csv_tsv=COVERED, data_validation_cf=COVERED  (* = required)
- **paulrberg_spreadsheets**: read_write_xlsx=COVERED*, formulas=COVERED*, preserve_existing=COVERED*, formatting=COVERED*, charts=MISSING, recalc=COVERED, csv_tsv=COVERED, data_validation_cf=COVERED  (* = required)
- **office_xlsx_manipulation**: read_write_xlsx=COVERED*, formulas=COVERED*, preserve_existing=COVERED*, formatting=COVERED*, charts=COVERED, recalc=MISSING, csv_tsv=COVERED, data_validation_cf=COVERED  (* = required)

## Decisions

- paulrberg_spreadsheets vs current_xlsx: **INCONCLUSIVE** — tie: identical correctness on all 36 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)
- office_xlsx_manipulation vs current_xlsx: **INCONCLUSIVE** — tie: identical correctness on all 36 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)

> **Ceiling effect:** every skill scored 1.00 on every task, so these tasks do not discriminate on correctness for this model. Differences above are efficiency (tokens/time) and static rubric only — not evidence that one skill produces better spreadsheets.

## Can these tasks separate the skills?

Discriminating tasks: **0 / 12** — NO task separates any pair of skills: in every (task, trial) all scored contestants got identical correctness, so this suite cannot justify a REPLACE.

Tasks that separate skills beyond trial noise: **0 / 12** (over >= 3 paired trials: |mean diff| >= 0.05 and > 2 x SE).

| Task | Any difference in some trial? | Separates beyond noise? |
|---|---|---|
| H01_insert_rows_refs | no | no |
| H02_csv_ids_as_text | no | no |
| H03_cross_sheet_unordered | no | no |
| H04_extend_name_validation_cf | no | no |
| H05_text_dates_us | no | no |
| H06_edit_styled_sheet | no | no |
| H07_commission_tiers | no | no |
| H08_messy_number_text | no | no |
| H09_unmerge_fill_down | no | no |
| H10_grow_excel_table | no | no |
| H11_error_free_formulas | no | no |
| H12_sort_rows_with_formulas | no | no |

Unknown facts (license, maintenance, popularity) are shown as n/a and excluded from EVERY contestant's totals above (out of 75, not 100), from the decisions and from the ranking - an unknown fact is never scored as 0.

## Recording provenance

Recorded 2026-12-21 on macOS with `claude` 2.1.352 (Homebrew), model haiku, `--suite hard` (H01-H12) `--trials 3`,
every run in `sandbox` mode (sandbox-exec deny-default profile, guard hook). Same three pinned skills and tree hashes
as `phase6-live`: current_xlsx = installed desktop `xlsx` (tree 5370015d…), paulrberg_spreadsheets =
paulrberg/agent-skills @ cdc459c7 (tree 64377f71…), office_xlsx_manipulation = claude-office-skills/skills @ 9c4c7d5c
(tree cdc80c30…). 108/108 runs `ok`.
Re-scored offline (no LLM calls, `scripts/rescore_run.py`; every out.xlsx sha256 verified) after two checker fixes
found by inspecting this run: (1) H03 required typed region names, so a live `='Q1 Sales'!A2` that SHOWS the right
region scored wrong (current_xlsx trials 1 and 3, 0.917) - labels are now compared as displayed; (2) the evaluator
lacked `N()`, so three H11 outputs were `unsupported`. The run's original scoring is kept in
`results.recorded.json`. Result: ceiling - every skill 1.0 on every one of the 12 tasks in every trial; 0/12 tasks
separate the skills; decisions INCONCLUSIVE (a tie never becomes REPLACE).

**Recommendation:** no change — keep current_xlsx; no candidate showed better correctness with evidence (best case: INCONCLUSIVE, tie: identical correctness on all 36 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)). Next: add tasks that discriminate between these skills, or re-run with a weaker model; efficiency/static differences alone never trigger a replace.
