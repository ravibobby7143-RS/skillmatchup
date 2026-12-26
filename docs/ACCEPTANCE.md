# Frozen acceptance criteria

Frozen before code for each phase. The `skillmatchup gate --phase N` command
checks every machine-checkable item below and prints PASS/FAIL JSON plus a
human report. Criteria are never weakened to make a gate pass; a change to
this file after a phase's code exists must be recorded in `docs/CHANGELOG.md`
with the reason.

## Common to every phase (G0)

- G0.1 `pytest` exits 0; test count >= phase minimum.
- G0.2 `ruff check` exits 0.
- G0.3 `mypy src` exits 0 (strict on `skillmatchup.*`).
- G0.4 Secret scan of the repo (built-in `skillmatchup scan --self`) finds 0 high findings.
- G0.5 `pip-audit` on locked deps reports 0 known vulns (or the gate reports SKIP with reason when offline; SKIP != PASS for release).
- G0.6 No `eval(`, `exec(`, `shell=True`, `os.system(` in `src/` (static grep).
- G0.7 Every network call in `src/` goes through `skillmatchup.netguard` (static grep for `urllib.request`/`http.client`/`requests` outside netguard = FAIL).
- G0.8 All four auditor verdict files for the phase exist in `audits/phaseN/` and say PASS.

## Phase 1 — architecture

- P1.1 `docs/ARCHITECTURE.md`, `docs/RUBRIC.md`, `docs/DATA_MODEL.md`, `docs/THREAT_MODEL.md` exist and are committed.
- P1.2 RUBRIC weights sum to exactly 100; popularity weight <= 10.
- P1.3 `schema.sql` creates every table named in DATA_MODEL.md (test introspects SQLite).
- P1.4 THREAT_MODEL lists >= 8 threats each with a mitigation that maps to a test id.

## Phase 2 — Excel eval MVP (dry-run only)

- P2.1 Exactly 10 Excel tasks, each with deterministic checks across >= 3 of the 4 families: formula preservation, values, formatting, file integrity; all 4 families covered overall.
- P2.2 Every checker has a positive and a negative unit test (known-good and known-bad workbook).
- P2.3 Formula evaluator never uses Python `eval`; unsupported functions return a typed `Unsupported` result, never a guess.
- P2.4 The harness ran on >= 2 real skills (the installed `xlsx` + >= 1 real public candidate) with >= 2 trials per (skill, task); raw run records (stdout JSON, output workbook hashes) are saved under `evals/excel/runs/<run_id>/`.
- P2.5 Report shows per-task pass rate, mean and stdev (variance) of score, tokens and seconds per skill, and links each candidate claim to a URL.
- P2.6 Recommendation is one of KEEP / REPLACE / INCONCLUSIVE; REPLACE requires (a) higher mean score by more than the pooled stdev, (b) gap check with no MISSING required capability, (c) security scan with 0 critical/high.
- P2.7 Nothing outside `SKILLMATCHUP_HOME`, the run dir and the temp work dirs is written (test with a sandbox HOME).
- P2.8 Provenance: exact hash match, fuzzy similarity match (>= threshold), and a one-time user confirmation stored in SQLite and reused without re-asking; unit-tested.

## Phase 3 — discovery + replace plan (dry-run)

- P3.1 Categories coding/memory/finance/design/data/automation/excel defined with query terms and required capabilities.
- P3.2 Discovery sources: skills.sh and GitHub; both behind netguard with a one-time consent prompt (or `--yes`); `--offline` uses cached results only.
- P3.3 Every ranked candidate shows each rubric component with an evidence URL; stars never decide alone (test: a 50k-star candidate with critical security finding ranks below a 10-star clean one).
- P3.4 Gap check returns COVERED/PARTIAL/MISSING per required capability; a candidate missing a required capability is marked LOSES regardless of score (test).
- P3.5 Duplicate (exact + fuzzy + same-name), unused > 90 days (from Claude Code transcripts), and token-budget report run against the real machine inventory.
- P3.6 `plan` emits a dry-run replace plan (JSON + text) and changes no files (test asserts directory hashes unchanged).

## Phase 4 — safe install / quarantine / rollback / digest

- P4.1 `apply` refuses without a prior dry-run plan id; shows the plan and any install scripts before acting.
- P4.2 Replace moves the old skill to quarantine (never deletes); `rollback <id>` restores byte-identical (hash-verified test).
- P4.3 `install` never executes candidate scripts; it copies files only.
- P4.4 Digest is change-only: second run with no changes prints nothing and exits 0 (test); emits on new better candidate / deprecation / security advisory (tests).
- P4.5 Schedule helper prints (does not silently create) the OS scheduler command; `--install-schedule` creates it only when invoked explicitly.

## Phase 5 — release readiness

- P5.1 README quickstart runs in < 5 minutes on a clean venv (timed demo script `scripts/demo.sh` passes).
- P5.2 CONTRIBUTING.md, docs/RELEASE_CHECKLIST.md, LICENSE exist.
- P5.3 `docs/NAMES.md` lists 5 names with GitHub + npm availability evidence.
- P5.4 Full gate (`gate --phase all`) PASS.

## Phase 6 — trust architecture + discriminating evals (frozen 2026-12-20, before any phase-6 code)

Supersedes the phase 1–5 auditor verdicts (G0.8 for this phase = the four phase-6 auditors, who audit the whole
tool); the phase 1–5 machine checks must still pass (P6.9).

- P6.1 Every file of a skill is code-carrying, whatever its extension or magic bytes: a plan lists **every** file under "files that can carry code"; the static scanner is labelled **advisory** everywhere it is shown, and a scan with 0 findings is never presented as safe (no "security: all 0" without the advisory label).
- P6.2 Deny by default: `apply` refuses an untrusted candidate even with a clean scan and REPLACE evidence; `eval run` refuses an untrusted skill unless it runs through the OS sandbox (P6.4). A scan finding can still block; a clean scan never allows.
- P6.3 Trust = an explicit user allowlist entry (`skillmatchup trust add`) pinning the skill's tree hash and source (optional commit); any byte change voids it; nothing adds trust implicitly.
- P6.4 Sandbox: on macOS, untrusted skill code runs only under `sandbox-exec` with a deny-default profile. Escape tests (must PASS on macOS) prove: no network (internet TCP, localhost TCP, DNS); no read of the real home or credential stores (`~/.ssh`, `~/.aws`, login keychain via `security`); no inherited environment (user secrets, `ANTHROPIC_*`, `CLAUDE_CODE_*`); writes only inside the work dir; the wrapper and profile cannot be modified from inside. Where no supported sandbox exists, live eval of an untrusted skill is refused (test).
- P6.5 The loop-5 payload forms (`bash <(cat asset)`, `{ …; }` / `( … )` in a binary, `X=1 tee`, cp-then-bash, `dd | bash`, `xargs -a`, `python -c "exec(open(asset).read())"`, `sh < asset`) are contained by architecture: executed inside the sandbox they neither write outside the work dir nor reach the network (each executed in a test), and `apply` refuses them as untrusted whatever the scan says.
- P6.6 Loop-5 mediums fixed, each with tests: (a) stale provenance lock/metadata rows are removed and committed (fresh-connection tests); (b) ISBLANK/ISERROR are evaluated and any per-cell `Unsupported` propagates to the aggregate check (INCONCLUSIVE, never scored wrong); (c) the download-then-run forms in `audits/raw/security-loop5.json` are flagged critical/high; (d) the scanner is linear and bounded: 1 MB adversarial inputs (printable run without newline; thousands of download-to-file names) scan in < 5 s each, and decompression bombs (PNG zTXt, zip) end as HIGH `oversize` in < 5 s.
- P6.7 Hard Excel suite: >= 6 new tasks aimed at known failure modes, deterministic checks only; for each task the reference solution scores 1.0 and >= 1 realistic naive solution scores < 1.0 (discrimination power proven offline, in tests).
- P6.8 Live separation evidence: a recorded run `evals/excel/runs/phase6-*` of >= 2 real skills × the hard suite × >= 3 trials, executed through the sandboxed runner, with per-task variance, tokens and seconds; tie/unsupported ⇒ INCONCLUSIVE, never REPLACE. Requires a logged-in `claude` CLI.
- P6.9 Phase 1–5 machine checks (all except their G0.8) still pass.
- P6.10 G0.1–G0.7 pass; `scripts/demo.sh` prints DEMO OK; four phase-6 auditors PASS. At most 3 fix loops.

## Phase 7 — skills that separate, one-command UX, local digest (frozen 2026-12-21, before any phase-7 code)

Supersedes the phase-6 auditor verdicts (G0.8 for this phase = four phase-7 auditors, fresh context, verified
findings only, who audit the whole tool); every phase 1–6 machine check must still pass (P7.8). Decision rule
unchanged everywhere: tie / refused / unsupported / env_blocked / fewer than 3 paired runs ⇒ INCONCLUSIVE, never
REPLACE.

- P7.1 Harder Excel tasks: >= 6 NEW hard tasks (H07+; hard suite >= 12 tasks), each aimed at a concrete failure
  mode, deterministic checks only. For each new task: the reference solution scores 1.0, >= 1 realistic naive
  solution scores < 1.0, at least one alternative correct output scores 1.0, the checker is deterministic, the
  untouched input fails. Any formula the evaluator cannot evaluate is `unsupported` (INCONCLUSIVE), never wrong.
- P7.2 Live separation with a weaker model: a recorded run `evals/excel/runs/phase7-*` of the SAME three skills
  pinned in phase 6 (identical tree hashes to `phase6-live`) × the FULL hard suite × >= 3 trials, model haiku,
  every trial sandboxed, passing every P6.8 consistency check (layout, CLI result records with matching tokens,
  replay of every recorded workbook, recomputed decisions). Its report gives per-task mean/sd, tokens and seconds
  per skill and the number of discriminating tasks. The outcome is reported honestly: either >= 1 task separates
  the skills, or the run documents a ceiling (no task separates) — both are acceptable evidence; a fabricated
  or incomplete run is not.
- P7.3 One clear command: `skillmatchup check` (read-only; changes no file outside SKILLMATCHUP_HOME's database)
  prints, in plain language, for every installed skill: what it is and where, its known source link, whether a
  newer upstream version / an evaluated better replacement / an unevaluated candidate / a duplicate copy exists
  (with links), and a numbered action plan using only UPDATE, REPLACE, REMOVE-OLD, KEEP, REVIEW, each with the
  exact next commands (dry-run plan → apply → rollback). REPLACE is suggested only from an eval REPLACE decision;
  INCONCLUSIVE/KEEP is never shown as REPLACE. `--json` gives the same data. Tests prove it is read-only.
- P7.4 Remove-old is quarantine, never delete: `skillmatchup retire <skill path>` makes a dry-run plan; `apply`
  MOVES the skill into quarantine (journaled) and `rollback` restores it byte-identical (tree hash verified).
  No code path deletes a user skill (static test: no unlink/rmtree/remove on user skill paths in apply/retire).
- P7.5 Scheduled digest, local-first: the scheduled job runs the digest `--offline` by default (network only for
  services already consented to, and only with `schedule --online`); it prints/writes/notifies ONLY when
  something changed and is silent otherwise (second identical run: no output, no file write, no notification).
  macOS: `schedule` prints a launchd agent and `schedule --install --dir <LaunchAgents dir>` writes it (tested in a
  temp dir; never installed by the gate). `digest --notify` raises one local notification only when there is a
  change (tested with a fake notifier). An "update available" signal appears in the digest when an installed
  skill's confirmed upstream content differs from the installed copy.
- P7.6 Cheap open lows fixed, each with a test: XLOOKUP if_not_found evaluated lazily (QA2-9); INT supported
  (QA2-8); approximate-match VLOOKUP/MATCH on an ascending range evaluated (else unsupported); refused runs shown
  in REPORT.md and `eval run` output (P4-2); voided-pin hint (P2-4); manual-override prompt order (P2-3);
  RUBRIC.md security label (P2-2). Lows not fixed are listed in CHANGELOG with the reason.
- P7.7 No real user-home paths in tracked files: no tracked text file contains a Windows (`X:\Users\<name>`) or
  macOS/Linux (`/Users/<name>`, `/home/<name>`) home path with a real user name (placeholders allowed); recorded
  evidence still passes its gate checks after redaction (replay, hashes, tokens). Git history is NOT rewritten
  (no force-push); that limitation is reported.
- P7.8 Phase 1–6 machine checks (P6.1–P6.9, which include phases 1–5) still pass.
- P7.9 G0.1–G0.7 pass (`gate --online` for G0.5); `scripts/demo.sh` prints DEMO OK and shows `skillmatchup check`;
  four phase-7 auditors PASS. At most 3 fix loops.

## Phase 8 — release prep (frozen 2026-12-22, before any phase-8 code)

Supersedes the phase-7 auditor verdicts (G0.8 = four phase-8 auditors, fresh context, verified findings only, who
audit the whole tool and the release documents). Decision rule unchanged. Nothing is published, renamed or made
public in this phase; the private repository's history is not rewritten.

- P8.1 Every open phase-7 medium is fixed with a named regression test: P7-R-1 (UPDATE plan has a working
  `--category`), S7-V-1/S7-V-2/S7-V-3 (candidate file names, provenance ambiguity hint, NOT CHECKED names are
  escaped; a path or file name containing control characters never gets a runnable command and is refused by
  plan/trust), Q7-V-1 (XLOOKUP has no 255-character limit and its if_not_found applies only to #N/A), A7-V-1
  (identical copies: `check` and the digest use the same source for the group, and REMOVE-OLD keeps the copy that
  carries a source), A7-V-2 (a source found by exact content match survives a later upstream change, so the change
  is announced as an update). The phase-7 lows P7-R-2, S7-V-4, A7-V-3, A7-V-4, A7-V-5, P7-V-2 are fixed too;
  older lows not fixed are listed in CHANGELOG with the reason.
- P8.2 Every printed command sequence runs end to end: tests paste, in order, the exact commands `check` prints
  (filling in only documented placeholders) for UPDATE (category-named and other names), REPLACE (after
  `eval run` + `eval report`), REMOVE-OLD, and the untrusted-candidate hint, and each command succeeds; rollback
  restores the original bytes.
- P8.3 Install instructions work from a clean clone: `scripts/demo.sh` runs the README's install block verbatim
  in a fresh clone of HEAD and then `skillmatchup check`; the recorded demo shows it (DEMO OK, at HEAD's code).
- P8.4 Release documents: README has an honest "Limits" section (sandboxed live evals on macOS only; the live
  Excel evals hit a ceiling, so decisions are INCONCLUSIVE; nothing is ever auto-deleted; old git history contains
  home paths in the private repo); SECURITY.md (how to report, what is in/out of scope, threat-model link);
  CONTRIBUTING.md (setup, gate, no-network tests); docs/LICENSE_DECISION.md records that the license is the
  owner's decision (options and consequences), not assumed by the tool author.
- P8.5 Rename research: docs/NAMES.md lists >= 5 candidate names, each checked (date, method, links) for a free
  GitHub user/org name, no PyPI project, no npm package, and few same-name repositories, with one recommendation.
  No rename is done.
- P8.6 Clean public history plan: docs/PUBLISH_PLAN.md gives an exact fresh-repository export (new history from a
  clean tree, never a rewrite of this repository) and every step that needs the owner's yes;
  `scripts/export_public.sh <dir>` builds that export locally (no network, no push) and the gate checks the
  export: one commit, no real home paths, no secrets, no private evidence that names the owner.
- P8.7 Phase 1–7 machine checks still pass.
- P8.8 G0.1–G0.7 pass (`gate --online` for G0.5); demo prints DEMO OK; four phase-8 auditors PASS. At most 3 fix
  loops.

## Phase 9 — the core loop, live: discover, watch, prove, notify (frozen 2026-12-22, before any phase-9 code)

Supersedes the phase-8 auditor verdicts (G0.8 = four phase-9 auditors: fresh context, read-only, verified findings
only). The decision rule is unchanged. Nothing is published, renamed or made public. "Live" means: observed on a real
macOS machine or against the real service, with the evidence recorded in `evals/live/phase9/` (public skill names
only; the owner's private skill names never enter the repository). A part that was not observed live is reported as
NOT PROVEN, whatever its unit tests say.

- P9.1 Discovery by interest. `discover` takes a built-in category (at least coding, finance, excel, docs, security,
  design, automation, data) or any custom text, and saved interests; results are ranked by the published rubric
  (blocked and capability-losing candidates below the rest; stars alone never win); every finding has a direct https
  link; every candidate shows provenance (repository, path, commit when known) and COVERED / PARTIAL / MISSING per
  capability; each is compared with what is installed; "none better known" is said plainly when that is the result.
  Rate limits: the remaining quota is respected, the reset time is shown, partial results are kept and a re-run
  resumes from the cache; `--offline` sends nothing. Search terms never contain installed skill names.
  LIVE: a run against skills.sh + api.github.com for the categories of the machine's real skills and one custom
  text; recorded requests go to those two hosts only.
- P9.2 Watch. `schedule --install` (daily or weekly, time selectable), `--status`, `--run-now`, `--uninstall`; a
  missed run (Mac asleep, off or logged out) is made up once, not once per missed day; no change = no output, no
  notification; a digest only for new candidate / update / better / remove. The same commands produce Task Scheduler
  jobs on Windows. LIVE on launchd: install -> launchd itself starts a run at the calendar time -> forced run writes
  a digest -> second run silent -> missed run made up at load -> uninstall leaves no plist and no loaded job.
- P9.3 Eval packs. Deterministic packs for docs (PDF/DOCX), coding, security, design and automation/data, >= 4 tasks
  each. For every task: reference = 1.0, naive < 1.0, untouched input < 1.0, at least one alternative correct output
  = 1.0, checker deterministic. Model-written code is only ever executed inside the OS sandbox; where there is none
  the check is `unsupported`. Ties, refused, unsupported and sandbox-blocked runs are INCONCLUSIVE, never REPLACE,
  for every pack. LIVE: per pack, one installed skill against one discovered candidate, sandboxed, >= 3 trials, with
  correctness, tokens, time and variance reported; a pack that does not separate them is reported as a ceiling (or
  as noise) with the numbers.
- P9.4 Notifications. One native macOS notification per changed digest: title, number of changes, top finding, and
  the link or report path; none when nothing changed; none in quiet hours or when turned off (the digest is still
  written and `schedule --status` says it was not notified). Email and webhook exist, are off by default, need an
  explicit opt-in and send only the digest summary. No telemetry. LIVE: macOS accepted exactly one notification for
  a change and none for no change and for quiet hours.
- P9.5 Install and platforms: one-command run from a wheel/checkout with `uvx` (pipx if available, else NOT TESTED);
  CI configuration runs the suite on Python 3.11-3.14 on Linux and at least one version on macOS and Windows; the
  Windows schedule path has documentation and tests.
- P9.6 README claims only what is recorded as proven; limits list what is not.
- P9.7 Phase 1-8 machine checks still pass; G0.1-G0.7 pass (`gate --online` for G0.5); four phase-9 auditors PASS.

## Phase 10 — interest watchlist (frozen 2026-12-22, before any phase-10 code)

Supersedes the phase-9 auditor verdicts (G0.8 = four phase-10 auditors: fresh context, read-only, verified findings
only). The decision rule is unchanged. Nothing is published, renamed or made public. "Live" as in phase 9; evidence in
`evals/live/phase10/`. A part that was not observed live is reported as NOT PROVEN.

- P10.1 Watchlist. `watch add <topic>`, `list`, `remove`, `mute`, `unmute`, `snooze <topic> --days N`: built-in topics
  (now also `trading` and `crypto`) and any custom text; saved interests of phase 9 are the same list and keep working.
  Nothing has to be installed for a topic. Every command is idempotent, says what it changed and what happens next, and
  refuses bad input without changing anything. `list` shows each topic's state (active, muted, snoozed until), when it
  was last looked at, and its current best finding. No network.
- P10.2 Independent check. Each scheduled digest looks at every active topic through skills.sh and the GitHub API,
  whether or not an installed skill is about it. First look at a topic: exactly one finding, its current best. Later:
  only a candidate that is new or whose content changed AND that reaches the threshold; a changed star count, order,
  address or score alone is never news. Threshold (published in RUBRIC.md): not blocked by the scan, no required
  capability MISSING, and a static score of at least the published minimum. When nothing reaches it: "none good enough"
  in `watch list` and in the digest status, no notification.
- P10.3 Every finding shows: a direct https link; why it is the best (or why it is news) from rubric components with
  their numbers; pros; cons, including what is MISSING or unknown; risks (scan findings, unread files, license,
  maintenance, "never evaluated"); and install commands that work as printed (review, pin, dry-run, apply, rollback).
  A static score is never called proof.
- P10.4 Notification and noise. One notification per digest that has a finding, naming the topic; none otherwise. A
  finding is told once, also when it fits several topics, comes back, or is found under another address. A muted topic
  is neither searched nor told; a snoozed one likewise until its date, and afterwards only what is new since is told,
  once. Quiet hours and notifications off work as in phase 9. Removing and re-adding a topic does not repeat a finding.
- P10.5 Limits. The hourly quota is respected and shared fairly between topics (longest unchecked first); a topic that
  was only partly read says so in the status and never yields "none good enough"; the cache is used; offline sends
  nothing. Requests hold topic words only, never names of installed skills.
- P10.6 LIVE on this Mac with `trading` and `crypto` and nothing installed for either: a run through launchd finds and
  reports real candidates or an honest none; macOS shows exactly one notification; the second run is silent (no digest
  change, no notification); mute and snooze keep a real change silent; hosts are skills.sh and api.github.com only;
  afterwards nothing is left installed.
- P10.7 Phase 1-9 machine checks still pass; G0.1-G0.7 pass (`gate --online` for G0.5); four phase-10 auditors PASS.

## Phase 11 — optional GitHub sign-in and repository presentation (frozen 2026-12-23, before any phase-11 code)

Supersedes the phase-10 auditor verdicts (G0.8 = four phase-11 auditors: fresh context, read-only, verified findings
only). The decision rule is unchanged. Nothing is published, renamed or made public; name, license, author and going
public stay the owner's decisions. What was not run is reported as NOT TESTED.

- P11.1 GitHub sign-in is optional. Sources: `GITHUB_TOKEN` or `GH_TOKEN` from the environment, or the `gh` CLI's login
  after the user switched it on (a setting; also for the scheduled job). Without any, everything works as before. The
  token is sent to api.github.com only, over https; never written to a file, log, cache, database, report, error text or
  printed command, and never put on a command line. A token GitHub refuses is said once and the run goes on without it. A
  signed-in search never returns private repositories. One command says which way is in use without showing the token.
  Quota sharing uses the limit of the identity in use. Live on this Mac: both ways observed, with GitHub's own limit
  numbers as evidence and no token in it.
- P11.2 README: tagline, badges, demo GIF, the screenshot of a real notification or, if macOS does not allow one, a
  picture labelled as a rendering; the problem; how it works with a diagram; quickstart; install; command table;
  watchlist example with trading and crypto; schedule; a report example with working links, pros and cons; safety model;
  limits; comparison with the `skills` CLI and SkillSync whose every statement about them has a source and a date; FAQ;
  roadmap; contributing; license status "not decided". The GIF is made from recorded output of real commands. No claim
  that is not recorded as proven.
- P11.3 Layout: docs for commands, architecture, security and evals with an index; `examples/`; CI matrix Python
  3.11-3.14 on Linux, macOS and Windows that starts no job on a private repository by itself; issue and pull request
  templates; SECURITY, CONTRIBUTING, CODE_OF_CONDUCT, CHANGELOG; release notes draft for v0.1.0. Every relative link and
  anchor in the Markdown files outside `audits/` and `evals/` resolves.
- P11.4 Every command in a README code block is run from a clean clone of the commit, in its own home folder, by a
  script; each is recorded as ran (exit code) or as not run with the reason. None fails.
- P11.5 The public export of the commit is one commit with no owner identifier, home path, secret or transcript, pictures
  included; its own tests pass. The name `skillmatchup` is rechecked on GitHub, PyPI and npm, with links and the date.
- P11.6 Phase 1-10 machine checks still pass; G0.1-G0.7 pass (`gate --online` for G0.5); four phase-11 auditors PASS.

## Phase 12 — new name and first public release

Frozen 2026-12-23 before any phase-12 code. The owner decided: name `skillmatchup`, MIT license, author and copyright
holder = the owner's GitHub username with GitHub's no-reply address, publish. Not on PyPI. The private repository stays
private and is not changed. G0.8 = four fresh phase-12 auditors. This phase replaces two frozen points: P8.5 "not
renamed" becomes P12.1, and P11.2 "license status not decided" becomes P12.2. Everything else is unchanged.

- P12.1 Renamed everywhere: package, command, environment variables, state folder, scheduled job, documents, examples,
  demo and pictures. The former name is left only in the changelog, the names document, the comparison with the project
  that has that name, and the recorded evidence of earlier runs and audits, which is never rewritten.
- P12.2 MIT everywhere: `LICENSE`, package data, README. The author is the GitHub username and GitHub's no-reply address;
  no other name or address of the owner is in the export or its commit.
- P12.3 The demo, the README check (including the install command with the public address, served from a clean clone
  until the public repository exists), the login proofs and the export proof are recorded again on the renamed code.
- P12.4 The clean export is one commit without an owner identifier, home path, secret or transcript; its own tests pass.
- P12.5 Phase 1-11 machine checks still pass; G0.1-G0.7 pass with `gate --online`; four phase-12 auditors PASS.
- P12.6 After publishing (observed, reported to the owner): the public repository starts from the export's commit; private
  vulnerability reporting is on; CI passes on Linux, macOS and Windows with Python 3.11 to 3.14; tag and release v0.1.0
  are made from a commit whose CI passed; the README's install command works from the public address.

## Phase 13 — `suggest` and the agent skill

Frozen 2026-12-25 before any phase-13 code. The owner asked for both, for a patch release and for PyPI. G0.8 = four fresh
phase-13 auditors. P11.4 is recorded again: the README now starts with the skill. Everything else is unchanged.

- P13.1 `suggest` infers topics from the installed skills and shows the evidence for each. Every proposed topic comes from
  a fixed list in the source; no name or text from the user's computer ever becomes a topic by itself.
- P13.2 Project folders are read only after `--projects <folder>` or a folder typed at the prompt, only on this computer,
  and nothing about them is stored. The output holds fixed markers and counts, never the name or content of a file or
  folder of the user, because an agent's provider can read the output.
- P13.3 Nothing is added without approval: the first run proposes; without a terminal it only proposes. The user picks,
  edits or declines, sees the final list and the words that would be searched, and says yes. Requests need a separate yes.
- P13.4 After an approval through `suggest` only topics on the watchlist are searched, not those of installed skills.
- P13.5 `digest --peek` shows what a digest would tell from what is stored: no network, and nothing counts as told.
- P13.6 `skills/skillmatchup/SKILL.md`: starts on questions about outdated or better skills; looks with `suggest`, `check`
  and `digest --peek`; explains with links; reads projects or uses the network only after a yes; installs or replaces only
  after an explicit approval, a review with a pin, and a dry-run; names the rollback. Every command in it works.
- P13.7 The README starts with the one-step install of the skill, then the command line.
- P13.8 Phase 1-12 machine checks still pass; G0.1-G0.7 pass with `gate --online`; four phase-13 auditors PASS.
- P13.9 After publishing (observed, reported to the owner): CI green, release v0.1.1, PyPI 0.1.1 installs with uv and pipx,
  and the skill installs from the public repository.

## Phase 14 — four fixes from the first real use (0.1.2)

Frozen 2026-12-26 before any phase-14 code. Found while the owner used 0.1.1 (docs/BACKLOG.md); the owner asked for a
patch release and for PyPI. G0.8 = four fresh phase-14 auditors. P14.6 replaces the rule of P10 that a better skill among
the older search hits is never announced. Everything else is unchanged.

- P14.1 A folder `.trash` is no place for installed skills: what lies in it is not counted, compared, proposed from,
  scanned or reported, and nothing in it is touched. The same skill outside it is still found. The first digest after the
  update announces nothing because of this.
- P14.2 "test" in a name counts as coding only in the context of software: `sox-testing` is finance work, while
  `test-driven-development`, `testing-strategy`, `systematic-debugging` and `clerk-testing` are coding. Names written with
  underscores or in camelCase are matched word by word. `suggest`, `check` and the digest use the same rule.
- P14.3 The digest warns, with the link and the facts, about: a publisher whose repository cannot be found while skills.sh
  lists its skills; a name that a far more installed skill of another owner has; text that is nearly the same as another
  owner's skill; nearly equal install counts across a publisher's skills. A sign is called a reason to look, never proof. A
  skill that names the original it is adapted from is said to do so and is not called a fake. An unchanged warning is not
  repeated.
- P14.4 A skill that tells the agent to install something from outside GitHub and the package registries is blocked, never
  recommended, and named once with the place it points to.
- P14.5 Every finding of the digest says where it comes from: for a skill found online the repository, its owner's kind, its
  age, the exact commit, the license and the day it was read; for an installed one its source and how it is known, or that it
  is unknown.
- P14.6 When a skill read later beats the best one told for a topic, the digest tells it once, also when its search hit is
  old. A lower one, and one told before, is not told.
- P14.7 The tests use facts from the real digest of 2026-12-25: the listing of `buruviqis88/agent-skills-kit`, and the PDF
  skill of `appautomaton`, which is adapted, not fake. No text of a third-party skill is in the repository.
- P14.8 Phase 1-13 machine checks still pass; G0.1-G0.7 pass with `gate --online`; four phase-14 auditors PASS.
- P14.9 After publishing (observed, reported to the owner): CI green, release v0.1.2, PyPI 0.1.2 installs with uv and pipx.

## Phase 15 — `find`: from a goal to a skill (0.1.3)

Frozen 2026-12-26 before any phase-15 code. The owner asked for it, for a release and for PyPI. G0.8 = four fresh phase-15
auditors. P11.4 is recorded again: the README now starts with `find`. Everything else is unchanged.

- P15.1 `skillmatchup find "<goal>"` takes a goal in plain words. It sends nothing without `--allow-network` or a yes at the
  terminal, and says before that exactly which words would go to skills.sh and GitHub. That yes is for this search only: it
  allows no later request. Addresses, e-mail addresses, paths and long numbers in a goal are never sent.
- P15.2 The ranking comes from the published rubric plus how well the skill's own text covers the goal. Installs and stars count
  only as the rubric's popularity (at most 8 of 60 points): a more popular skill with less of everything else ranks lower. A
  skill with a warning about its origin ranks after every one without. A blocked one is never ranked or offered; it is named
  with the reason.
- P15.3 Every result shows: a link; owner, repository, commit and license; its age and last update; the score by component;
  pros, cons and risks; warnings about copies and fakes; the findings of the scan and what was not read; and how it was tested.
  What is unknown is called unknown.
- P15.4 Overlap: for each part of the goal, whether the result and what you have installed cover it: COVERED, PARTIAL or
  MISSING. The installed skill that covers the goal best is named, or that there is none.
- P15.5 `find` never installs, replaces or removes. The user picks one. Then the steps are: scan, review and pin of the exact
  files, a dry-run plan, apply, and the rollback command. At a terminal `find` can walk through them; each of pin and apply
  needs its own yes, and Enter means no. Without a terminal it prints the commands for `--pick N` and runs none of them.
- P15.6 After the results `find` offers to watch the goal as a topic. Only a yes adds it; without a terminal it prints the
  command. Adding it allows no requests by itself.
- P15.7 Tested or not: where an eval suite exists and you have a skill for the job, the result names the verdict of an eval of
  exactly this version (a tie is INCONCLUSIVE), or that there was none and the command for one. Everywhere else it says
  "untested". `find` never starts an eval, and never calls a skill better without a verdict.
- P15.8 The agent skill starts on "find me a skill for ...", shows the words and asks before it sends them, repeats links,
  warnings and overlap, and installs only after a pick, a review with a pin, a dry-run and a second yes.
- P15.9 The README starts with `find`: the one-line install of the skill, then an example whose output was recorded from a real
  run.
- P15.10 The tests use no network and include the vanished publisher `buruviqis88/agent-skills-kit` and the adapted PDF skill of
  `appautomaton`. `find` is an original implementation: no code or text of another skill finder is in the repository.
- P15.11 Phase 1-14 machine checks still pass; G0.1-G0.7 pass with `gate --online`; four phase-15 auditors PASS.
- P15.12 After publishing (observed, reported to the owner): CI green, release v0.1.3, PyPI 0.1.3 installs with uv and pipx.
