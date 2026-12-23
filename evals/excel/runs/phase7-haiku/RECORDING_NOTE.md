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

## Audit loop 1 (checker tightened, re-scored)

QA audit Q7-2 found an H07 false positive (no probe changed Rates!B4, so a formula hard-coding the 25,000-tier
rate passed); Q7-3 found H08 rejected valid percent formats such as `0.000%`. Both checkers were fixed and this run
was re-scored with `scripts/rescore_run.py`: every stored `out.xlsx` matched its recorded sha256, and no score
changed against the previous re-score (all 108 records still 1.0, 0 unsupported checks). No recorded H07 output
hard-codes a rate.
