# Evals: your skill against a candidate

A static score says how well a skill's files are made. Only running both skills on the same tasks can show that one is
better, so only an eval can lead to REPLACE.

## Prove: eval packs

`eval run --suite …`: `base` and `hard` (Excel), `docs` (PDF/Word), `coding`, `security`, `design`, `automation`
(automation and data). For every task a test shows that a reference and another correct answer score 1.0 while a naive
answer and the untouched input do not. Code an agent writes is graded only inside the macOS sandbox; elsewhere those
checks are "unsupported" and the result is INCONCLUSIVE.

## What the evidence looks like

Records are kept as they were written: runs before 2026-12-23 show the [former name](NAMES.md) of this tool.

`evals/excel/runs/phase2-canonical/REPORT.md` — installed Anthropic `xlsx` vs two real public
skills, 10 tasks × 2 trials, Claude Sonnet, deterministic checks (formula preservation, values via a
safe formula evaluator, formatting, file integrity). Every rubric point links to its evidence.

Honest result: **all three skills scored 1.00 on all 10 tasks** (Sonnet, and again with Haiku in
`phase2-haiku`): **0 of 10 tasks discriminate**, so both decisions are **INCONCLUSIVE** — there is no evidence
either way, nothing is replaced and the installed skill stays. A tie never becomes REPLACE; differences in
tokens/time and the static rubric never trigger a replace on their own. Discriminating tasks are required before
any REPLACE and are the main open item.

## The hard Excel suite

`eval run --suite hard` runs 12 discriminating tasks (each proven offline to separate a reference from a naive
solution; H07–H12 added in phase 7: approximate-match commission tiers, messy number text, merged-cell flattening,
growing an Excel table, error-free formulas, sorting rows that hold formulas). Both recorded live runs hit a
**ceiling**: `phase6-live` (H01–H06, sonnet) and `phase7-haiku` (all 12 tasks, haiku, 3 real skills × 3 sandboxed
trials = 108 runs): every skill scored 1.0 on every task in every trial, 0/12 tasks separate them, so both
decisions are INCONCLUSIVE and the installed skill stays. They differ only in efficiency (haiku mean tokens
87k / 121k / 69k, seconds 17.6 / 21.8 / 14.4 for current_xlsx / paulrberg_spreadsheets /
office_xlsx_manipulation), which never triggers a replace.

## More evidence

- [Live evidence of phase 9](../evals/live/phase9/README.md): discovery, watch, install and one run per eval pack.
- [Live evidence of phase 10](../evals/live/phase10/README.md): the watchlist with trading and crypto.
- [Live evidence of phase 11](../evals/live/phase11/README.md): the optional GitHub login.
