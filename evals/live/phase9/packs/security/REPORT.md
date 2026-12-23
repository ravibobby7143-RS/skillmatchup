# Security head-to-head — run `security`

Model `haiku`, 3 trials × 4 tasks per skill. Deterministic checks only (no LLM grading). Recommendation is **dry-run**.

| Skill | Comparable total /75 | Static (comparable) /35 | Correctness (mean ± sd) | Full-pass | Reliability | Env-blocked | Refused | Unsupported checks | Tokens incl. cache reads (mean ± sd) | Seconds (mean ± sd) | Blocked | Missing required |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| [code-review](https://github.com/anthropics/knowledge-work-plugins/tree/main/engineering/skills/code-review) | 73.27 | 35.0 | 0.931 ± 0.241 | 92% | 100% | 0 | 0 | 0 | 58148 ± 33633 | 20.4 ± 13.7 | False | - |
| [security-threat-model](https://github.com/tech-leads-club/agent-skills/tree/main/packages/skills-catalog/skills/(security)/security-threat-model) | 70.75 | 33.25 | 0.993 ± 0.024 | 92% | 100% | 0 | 0 | 0 | 79936 ± 51663 | 25.3 ± 19.9 | False | - |

## Per-task correctness (mean ± sd, full-pass rate)

| Task | code-review | security-threat-model |
|---|---|---|
| S01_find_vulnerabilities | 0.72 ± 0.48 (67%) | 0.97 ± 0.05 (67%) |
| S02_fix_path_traversal | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| S03_match_advisories | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |
| S04_secrets_triage | 1.00 ± 0.00 (100%) | 1.00 ± 0.00 (100%) |

## Rubric components (points / max, evidence)

**code-review**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/security/scans/code-review.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 10.0/10 — ~920 tokens vs median 1167 [<scratch>/contest/code-review/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/code-review/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 23.27/25 —  [<scratch>/runs/security/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/security/results.json]
- token_cost: 5.0/5 —  [<scratch>/runs/security/results.json]
- time: 5.0/5 —  [<scratch>/runs/security/results.json]

**security-threat-model**
- security: 15/15 — ADVISORY heuristic scan {'critical': 0, 'high': 0, 'medium': 0, 'low': 0} - 0 findings does NOT mean safe; untrusted code is denied/sandboxed regardless [<scratch>/runs/security/scans/security-threat-model.json]
- maintenance: n/a/12 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- token_efficiency: 8.25/10 — ~1415 tokens vs median 1167 [<scratch>/contest/security-threat-model/SKILL.md]
- spec_quality: 10.0/10 —  [<scratch>/contest/security-threat-model/SKILL.md]
- popularity: n/a/8 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- license: n/a/5 — n/a - unknown (no facts for this skill; pass --facts or run discover) - excluded [n/a]
- correctness: 24.83/25 —  [<scratch>/runs/security/results.json]
- reliability: 5.0/5 —  [<scratch>/runs/security/results.json]
- token_cost: 3.64/5 —  [<scratch>/runs/security/results.json]
- time: 4.03/5 —  [<scratch>/runs/security/results.json]

## Gap check (eval evidence dominates text claims)

- **code-review**: find_vulns=COVERED*, fix=COVERED*, dependencies=COVERED, secrets=COVERED  (* = required)
- **security-threat-model**: find_vulns=COVERED*, fix=COVERED*, dependencies=COVERED, secrets=COVERED  (* = required)

## Decisions

- security-threat-model vs code-review: **INCONCLUSIVE** — paired correctness diff +0.062 within threshold 0.171 = max(2·SE, pooled sd), n=12

## Can these tasks separate the skills?

Discriminating tasks: **1 / 4** — tasks separate the skills.

Tasks that separate skills beyond trial noise: **0 / 4** (over >= 3 paired trials: |mean diff| >= 0.05 and > 2 x SE).

| Task | Any difference in some trial? | Separates beyond noise? |
|---|---|---|
| S01_find_vulnerabilities | yes | no |
| S02_fix_path_traversal | no | no |
| S03_match_advisories | no | no |
| S04_secrets_triage | no | no |

Unknown facts (license, maintenance, popularity) are shown as n/a and excluded from EVERY contestant's totals above (out of 75, not 100), from the decisions and from the ranking - an unknown fact is never scored as 0.

**Recommendation:** no change — keep code-review; no candidate showed better correctness with evidence (best case: INCONCLUSIVE, paired correctness diff +0.062 within threshold 0.171 = max(2·SE, pooled sd), n=12). Next: add tasks that discriminate between these skills, or re-run with a weaker model; efficiency/static differences alone never trigger a replace.
