# Design head-to-head — run `design`

Model `haiku`, 3 trials × 4 tasks per skill. Deterministic checks only (no LLM grading). Recommendation is **dry-run**.

| Skill | Comparable total /75 | Static (comparable) /35 | Correctness (mean ± sd) | Full-pass | Reliability | Env-blocked | Refused | Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | Missing required |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [frontend-design](https://github.com/anthropics/skills/tree/main/skills/frontend-design) | 71.11 | 31.11 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 60324 ± 29737 | 21.7 ± 9.1 | False | - |
| [web-design-guidelines](https://github.com/vercel-labs/agent-skills/tree/main/skills/web-design-guidelines) | 75.0 | 35.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 47633 ± 16969 | 19.6 ± 7.2 | False | - |

## Per-task correctness (mean ± sd, full-pass rate)

| Task | frontend-design | web-design-guidelines |
|---|---|---|
| F01_accessible_form | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| F02_css_tokens | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| F03_contrast_palette | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| F04_data_table | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |

## Rubric components (points / max, evidence)

**frontend-design**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/design/scans/frontend-design.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 6.11/10 — ~2341 tokens vs median 1430 [<scratch>/contest/frontend-design/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/frontend-design/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/design/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/design/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/design/results.json]
- time: 5.0/5 —  [<scratch>/runs/design/results.json]

**web-design-guidelines**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/design/scans/web-design-guidelines.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 10.0/10 — ~520 tokens vs median 1430 [<scratch>/contest/web-design-guidelines/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/web-design-guidelines/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/design/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/design/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/design/results.json]
- time: 5.0/5 —  [<scratch>/runs/design/results.json]

## Gap check (eval evidence dominates text claims)

- **frontend-design**: ui=COVERED*, accessibility=COVERED, tokens=COVERED, html_css=COVERED  (* = required)
- **web-design-guidelines**: ui=COVERED*, accessibility=COVERED, tokens=COVERED, html_css=COVERED  (* = required)

## Decisions

- web-design-guidelines vs frontend-design: **INCONCLUSIVE** — tie: identical correctness on all 12 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)

> **Ceiling effect:** every skill scored 1.00 on every task, so these tasks do not discriminate on correctness for this model. Differences above are efficiency (tokens/time) and static rubric only — not evidence that one skill produces better results.

## Can these tasks separate the skills?

Discriminating tasks: **0 / 4** — NO task separates any pair of skills: in every (task, trial) all scored contestants got identical correctness, so this suite cannot justify a REPLACE.

Tasks that separate skills beyond trial noise: **0 / 4** (over >= 3 paired trials: |mean diff| >= 0.05 and > 2 x SE).

| Task | Any difference in some trial? | Separates beyond noise? |
|---|---|---|
| F01_accessible_form | no | no |
| F02_css_tokens | no | no |
| F03_contrast_palette | no | no |
| F04_data_table | no | no |

Unknown facts (license, maintenance, popularity) are shown as n/a and excluded from EVERY contestant's totals above (out of 75, not 100), from the decisions and from the ranking - an unknown fact is never scored as 0.

**Recommendation:** no change — keep frontend-design; no candidate showed better correctness with evidence (best case: INCONCLUSIVE, tie: identical correctness on all 12 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)). Next: add tasks that discriminate between these skills, or re-run with a weaker model; efficiency/static differences alone never trigger a replace.
