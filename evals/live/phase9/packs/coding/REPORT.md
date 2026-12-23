# Coding head-to-head — run `coding`

Model `haiku`, 3 trials × 5 tasks per skill. Deterministic checks only (no LLM grading). Recommendation is **dry-run**.

| Skill | Comparable total /75 | Static (comparable) /35 | Correctness (mean ± sd) | Full-pass | Reliability | Env-blocked | Refused | Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | Missing required |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [test-driven-development](https://github.com/obra/superpowers/tree/main/skills/test-driven-development) | 75.0 | 35.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 143601 ± 51612 | 48.5 ± 17.5 | False | - |
| [refactor](https://github.com/github/awesome-copilot/tree/main/skills/refactor) | 72.39 | 32.84 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 157917 ± 133039 | 43.6 ± 29.6 | False | - |

## Per-task correctness (mean ± sd, full-pass rate)

| Task | test-driven-development | refactor |
|---|---|---|
| C01_merge_intervals | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| C02_parse_duration | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| C03_ttl_cache | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| C04_write_tests | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| C05_dependency_order | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |

## Rubric components (points / max, evidence)

**test-driven-development**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/coding/scans/test-driven-development.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 10.0/10 — ~2389 tokens vs median 3300 [<scratch>/contest/test-driven-development/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/test-driven-development/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/coding/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/coding/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/coding/results.json]
- time: 5.0/5 —  [<scratch>/runs/coding/results.json]

**refactor**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/coding/scans/refactor.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 7.84/10 — ~4211 tokens vs median 3300 [<scratch>/contest/refactor/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/refactor/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/coding/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/coding/results.json]
- token_cost: 4.55/5 —  [<scratch>/runs/coding/results.json]
- time: 5.0/5 —  [<scratch>/runs/coding/results.json]

## Gap check (eval evidence dominates text claims)

- **test-driven-development**: review=MISSING, tests=COVERED*, security=MISSING, implement=COVERED*, edge_cases=COVERED  (* = required)
- **refactor**: review=MISSING, tests=COVERED*, security=PARTIAL, implement=COVERED*, edge_cases=COVERED  (* = required)

## Decisions

- refactor vs test-driven-development: **INCONCLUSIVE** — tie: identical correctness on all 15 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)

> **Ceiling effect:** every skill scored 1.00 on every task, so these tasks do not discriminate on correctness for this model. Differences above are efficiency (tokens/time) and static rubric only — not evidence that one skill produces better results.

## Can these tasks separate the skills?

Discriminating tasks: **0 / 5** — NO task separates any pair of skills: in every (task, trial) all scored contestants got identical correctness, so this suite cannot justify a REPLACE.

Tasks that separate skills beyond trial noise: **0 / 5** (over >= 3 paired trials: |mean diff| >= 0.05 and > 2 x SE).

| Task | Any difference in some trial? | Separates beyond noise? |
|---|---|---|
| C01_merge_intervals | no | no |
| C02_parse_duration | no | no |
| C03_ttl_cache | no | no |
| C04_write_tests | no | no |
| C05_dependency_order | no | no |

Unknown facts (license, maintenance, popularity) are shown as n/a and excluded from EVERY contestant's totals above (out of 75, not 100), from the decisions and from the ranking - an unknown fact is never scored as 0.

**Recommendation:** no change — keep test-driven-development; no candidate showed better correctness with evidence (best case: INCONCLUSIVE, tie: identical correctness on all 15 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)). Next: add tasks that discriminate between these skills, or re-run with a weaker model; efficiency/static differences alone never trigger a replace.
