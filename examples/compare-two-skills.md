# From a finding to a tested replacement

Say `discover excel` found a candidate and you have a skill called `xlsx`. Names in `<...>` are yours to fill in.

1. **Read it.** The scan is advisory: it can flag a danger, it cannot rule one out.
   `skillmatchup scan ~/.skillmatchup/candidates/<candidate>`
2. **Pin what you read.** One changed byte and the pin no longer counts.
   `skillmatchup trust add ~/.skillmatchup/candidates/<candidate> --source <url>`
3. **Run both on the same tasks.** This sends both skills and the test files to Anthropic through your `claude` CLI, and
   uses your plan or credits: by default 40 Claude runs (2 skills, 10 tasks, 2 trials); `--trials 1` halves it. Without
   `--yes` it asks, every time. On Linux and Windows only Excel, document and design tasks can lead to a decision.
   `skillmatchup eval run --run-dir ~/.skillmatchup/runs/first --skill current=<your skill folder> --skill cand=<candidate folder>`
4. **Read the decision.** KEEP, REPLACE or INCONCLUSIVE. A tie is INCONCLUSIVE.
   `skillmatchup eval report --run-dir ~/.skillmatchup/runs/first`
5. **Only after REPLACE:** run `skillmatchup check`. It prints the `trust add`, `plan`, `apply` and `rollback` commands.
   `plan` changes nothing; `apply` prints the `rollback` command with its id, in case you change your mind.

All options: [docs/COMMANDS.md](../docs/COMMANDS.md).
