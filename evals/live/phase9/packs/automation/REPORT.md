# Automation head-to-head — run `automation`

Model `haiku`, 3 trials × 4 tasks per skill. Deterministic checks only (no LLM grading). Recommendation is **dry-run**.

| Skill | Comparable total /75 | Static (comparable) /35 | Correctness (mean ± sd) | Full-pass | Reliability | Env-blocked | Refused | Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | Missing required |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [sql-queries](https://github.com/anthropics/knowledge-work-plugins/tree/main/data/skills/sql-queries) | 71.0 | 31.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 99585 ± 58884 | 35.2 ± 23.9 | False | - |
| [csv-analysis](https://github.com/totto2727-dotfiles/agents/tree/main/plugins/totto2727/skills/csv-analysis) | 75.0 | 35.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 67251 ± 35366 | 32.8 ± 26.6 | False | - |

## Per-task correctness (mean ± sd, full-pass rate)

| Task | sql-queries | csv-analysis |
|---|---|---|
| A01_sql_report | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| A02_cron_next_runs | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| A03_log_rollup | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| A04_messy_join | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |

## Rubric components (points / max, evidence)

**sql-queries**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/automation/scans/sql-queries.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 6.0/10 — ~2782 tokens vs median 1670 [<scratch>/contest/sql-queries/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/sql-queries/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/automation/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/automation/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/automation/results.json]
- time: 5.0/5 —  [<scratch>/runs/automation/results.json]

**csv-analysis**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/automation/scans/csv-analysis.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 10.0/10 — ~559 tokens vs median 1670 [<scratch>/contest/csv-analysis/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/csv-analysis/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/automation/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/automation/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/automation/results.json]
- time: 5.0/5 —  [<scratch>/runs/automation/results.json]

## Gap check (eval evidence dominates text claims)

- **sql-queries**: browser=MISSING, schedule=COVERED, steps=COVERED*, sql=COVERED*  (* = required)
- **csv-analysis**: browser=MISSING, schedule=COVERED, steps=COVERED*, sql=COVERED*  (* = required)

## Decisions

- csv-analysis vs sql-queries: **INCONCLUSIVE** — tie: identical correctness on all 12 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)

> **Ceiling effect:** every skill scored 1.00 on every task, so these tasks do not discriminate on correctness for this model. Differences above are efficiency (tokens/time) and static rubric only — not evidence that one skill produces better results.

## Can these tasks separate the skills?

Discriminating tasks: **0 / 4** — NO task separates any pair of skills: in every (task, trial) all scored contestants got identical correctness, so this suite cannot justify a REPLACE.

Tasks that separate skills beyond trial noise: **0 / 4** (over >= 3 paired trials: |mean diff| >= 0.05 and > 2 x SE).

| Task | Any difference in some trial? | Separates beyond noise? |
|---|---|---|
| A01_sql_report | no | no |
| A02_cron_next_runs | no | no |
| A03_log_rollup | no | no |
| A04_messy_join | no | no |

Unknown facts (license, maintenance, popularity) are shown as n/a and excluded from EVERY contestant's totals above (out of 75, not 100), from the decisions and from the ranking - an unknown fact is never scored as 0.

**Recommendation:** no change — keep sql-queries; no candidate showed better correctness with evidence (best case: INCONCLUSIVE, tie: identical correctness on all 12 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)). Next: add tasks that discriminate between these skills, or re-run with a weaker model; efficiency/static differences alone never trigger a replace.
