# Live evidence, phase 11

| File | Shows | Made by |
|---|---|---|
| `login.json` | the same commands without a login and with the login of `gh`: GitHub's own limit (60 and 5,000 an hour), the hosts asked, and that the token is in no output, file or log | `scripts/prove_login.py` |
| `login_job.json` | a job started by launchd used the login of `gh`: more than 60 requests left, no token in its environment, files or output | `scripts/prove_login_job.py` |
| `readme.json` | every command of the README, run from a clean clone in an empty home folder, with exit codes | `scripts/check_readme.py` |
| `export.json` | the clean public export and its own tests, run inside it | `scripts/prove_export.py` |
| `ci.json` | the last run of the CI matrix, on an earlier version: its commit, date and result per system and Python version | GitHub's own record |

One Mac, 2026-12-23. No token and no account name is recorded.
