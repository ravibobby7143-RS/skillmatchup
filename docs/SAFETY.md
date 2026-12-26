# Safety model

What SkillMatchup does so that looking for a better skill never harms the ones you have. The attacks it was designed
against are in the [threat model](THREAT_MODEL.md); how to report a problem is in the [security policy](../SECURITY.md).

## Safety rails

- Dry-run before any change; `apply` refuses without a stored plan and refuses if anything changed since.
- Replaced skills are **moved to quarantine**, never deleted. Rollback is one command.
- **Deny by default.** `apply` refuses any candidate you have not pinned with `skillmatchup trust add` (exact tree
  hash; any byte change voids it). A clean scan never allows anything.
- Candidate files are copied, **never executed** by SkillMatchup; every file is treated as code-carrying and listed
  in the plan, and `apply` copies nothing else.
- An **advisory, fail-closed, heuristic** static scan reads the bytes of every file of a candidate (including
  `.venv`/`node_modules`/`__pycache__`, UTF-16 scripts, and images/fonts/documents through their strings, PNG
  text chunks and zip entries) and blocks critical/high findings from evals and install: download-then-run in any
  form, remote exec, encoded payloads, credential reads, prompt injection, install hooks, secrets, persistence,
  symlinks, shell lines hidden in binaries, bundled assets referenced from a shell/interpreter context, and any
  file it cannot read. A static scan can still be evaded; see [THREAT_MODEL](THREAT_MODEL.md) T1 residual.
- `REPLACE` plans must cite an eval report (decision REPLACE, no missing required capability, not blocked,
  candidate files hash-identical to what was evaluated). Anything else is an explicit, labelled manual override.
- `find` asks before every search and shows the words; its yes is not remembered and allows nothing else. It installs nothing:
  the steps after your pick are the same pin, dry-run plan and apply as always, each with its own question.
- All network access goes through one module with per-service one-time consent; `--offline` uses cache only.
  The digest re-reads your **installed** skills' sources (new versions, archived) only after `digest --allow-upstream-check`
  (it sends those repo names to GitHub). `gate --online` additionally runs pip-audit (sends package names to
  PyPI); a release verdict requires it.
- Live evals run `claude -p` whose only tool is a wrapper that executes every command under the macOS
  `sandbox-exec` deny-default profile: no network, no home directory or keychain, empty environment, writes only
  in the temp work dir (escape tests in `tests/test_sandbox.py`). The claude CLI itself is outside the sandbox
  (it needs network + your login). A PreToolUse hook additionally refuses any command that is not the wrapper
  followed by plain/single-quoted words (the matcher and the hook are enforced by the claude CLI; the
  recorded live runs show commands being refused, but not by which of the two). Inside the sandbox only Python + openpyxl is available: no
  network, pandas, uv or LibreOffice, so a skill's own recalc tooling cannot run. Without a sandbox (non-macOS) an untrusted skill's live eval is
  refused, and skills you pinned run **unsandboxed** (`trusted-unsandboxed`, recorded per run) — see
  [THREAT_MODEL](THREAT_MODEL.md) T7.
- `suggest` proposes and never adds by itself. It looks at projects only when you name a folder, prints topics and counts
  but no names, stores nothing about them, and has no way to the network. After you approved topics there, a digest searches
  those on your watchlist and no others.
- The agent skill is a text file with instructions. Your agent follows it with your agent's permissions, so keep its
  permission prompts on; the rails above hold whatever the agent does.
- An optional GitHub login is read when it is needed, sent to `api.github.com` only and never stored
  ([GitHub login](GITHUB_LOGIN.md)).

## What it cannot do

- Prove that a skill is safe. Read every file before you pin one.
- Judge what a skill does after you installed it: your agent runs it with your rights.
