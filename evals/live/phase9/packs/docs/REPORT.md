# Docs head-to-head — run `docs`

Model `haiku`, 3 trials × 4 tasks per skill. Deterministic checks only (no LLM grading). Recommendation is **dry-run**.

| Skill | Comparable total /75 | Static (comparable) /35 | Correctness (mean ± sd) | Full-pass | Reliability | Env-blocked | Refused | Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | Missing required |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [docx](https://github.com/anthropics/skills/tree/main/skills/docx) | 60.89 | 20.89 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 96821 ± 26245 | 24.5 ± 6.8 | False | - |
| [word-document](https://github.com/practicalswan/agentic-skills/tree/main/word-document) | 71.66 | 32.0 | 1.000 ± 0.000 | 100% | 100% | 0 | 0 | 0 | 93475 ± 30125 | 26.3 ± 9.9 | False | - |

## Per-task correctness (mean ± sd, full-pass rate)

| Task | docx | word-document |
|---|---|---|
| D01_fill_template | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| D02_pdf_invoice | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| D03_accept_changes | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| D04_table_to_csv | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |

## Rubric components (points / max, evidence)

**docx**
- security: 5/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 1, 'low': 5} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/docs/scans/docx.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 7.89/10 — ~2324 tokens vs median 1834 [<scratch>/contest/docx/SKILL.md]
- spec_quality: 8.0/10 —  [<scratch>/contest/docx/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/docs/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/docs/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/docs/results.json]
- time: 5.0/5 —  [<scratch>/runs/docs/results.json]

**word-document**
- security: 14/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 1} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/docs/scans/word-document.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 10.0/10 — ~1344 tokens vs median 1834 [<scratch>/contest/word-document/SKILL.md]
- spec_quality: 8.0/10 —  [<scratch>/contest/word-document/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 25.0/25 —  [<scratch>/runs/docs/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/docs/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/docs/results.json]
- time: 4.66/5 —  [<scratch>/runs/docs/results.json]

## Gap check (eval evidence dominates text claims)

- **docx**: extract=COVERED*, edit=COVERED*, create=COVERED, tables=COVERED, tracked_changes=COVERED  (* = required)
- **word-document**: extract=COVERED*, edit=COVERED*, create=COVERED, tables=COVERED, tracked_changes=COVERED  (* = required)

## Decisions

- word-document vs docx: **INCONCLUSIVE** — tie: identical correctness on all 12 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)

> **Ceiling effect:** every skill scored 1.00 on every task, so these tasks do not discriminate on correctness for this model. Differences above are efficiency (tokens/time) and static rubric only — not evidence that one skill produces better results.

## Can these tasks separate the skills?

Discriminating tasks: **0 / 4** — NO task separates any pair of skills: in every (task, trial) all scored contestants got identical correctness, so this suite cannot justify a REPLACE.

Tasks that separate skills beyond trial noise: **0 / 4** (over >= 3 paired trials: |mean diff| >= 0.05 and > 2 x SE).

| Task | Any difference in some trial? | Separates beyond noise? |
|---|---|---|
| D01_fill_template | no | no |
| D02_pdf_invoice | no | no |
| D03_accept_changes | no | no |
| D04_table_to_csv | no | no |

Unknown facts (license, maintenance, popularity) are shown as n/a and excluded from EVERY contestant's totals above (out of 75, not 100), from the decisions and from the ranking - an unknown fact is never scored as 0.

**Recommendation:** no change — keep docx; no candidate showed better correctness with evidence (best case: INCONCLUSIVE, tie: identical correctness on all 12 paired runs - these tasks do not separate the two skills, so there is no evidence either way; keep the installed skill and add discriminating tasks before any replace (a tie never becomes REPLACE)). Next: add tasks that discriminate between these skills, or re-run with a weaker model; efficiency/static differences alone never trigger a replace.
