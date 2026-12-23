Recorded 2026-12-21 on macOS with `claude` 2.1.352 (Homebrew), model sonnet, `--suite hard --trials 3`, every run in
`sandbox` mode (sandbox-exec deny-default profile, guard hook). Skills pinned with `skillradar trust add` after file
review: current_xlsx = installed desktop `xlsx` (tree 5370015d…), paulrberg_spreadsheets = paulrberg/agent-skills @
cdc459c7 (tree 64377f71…), office_xlsx_manipulation = claude-office-skills/skills @ 9c4c7d5c (tree cdc80c30…).
Two earlier attempts failed 54/54 with `no_credential` (runner forwarded the host app session's variables, then
lacked USER for the keychain login); both fixed in runners.child_env before this run. Result: ceiling - every skill
1.0 on every task; decisions INCONCLUSIVE (tie never REPLACE).
