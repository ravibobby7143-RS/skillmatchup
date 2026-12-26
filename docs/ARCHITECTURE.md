# SkillMatchup architecture

## What it is

A local-first CLI that answers one question: *is there a better skill for a job
I already have a skill for, and can you prove it before replacing anything?*

## What it deliberately does NOT build (Phase 0)

| Need | Existing owner | SkillMatchup's role |
|---|---|---|
| Install / update / version-pin skills | `vercel-labs/skills` CLI (`npx skills add/check/update`, `skills-lock.json`) | Read `skills-lock.json` and `metadata.source`/`version` as provenance input. Never writes the lock file. |
| Scan, upstream tracking, snapshot/rollback (desktop) | SkillSync ([tomaszboloz/SkillSync](https://github.com/tomaszboloz/SkillSync), verified in loop 4) | No GUI, no upstream sync. Our quarantine exists only to make *our* replace reversible. |
| "Your skill is stale" warning | skills-check, skill-drift ([other tools](PHASE0.md)) | We do not warn on staleness alone; staleness is one rubric input. |

SkillMatchup builds only the gap:

1. **Category discovery** of *better replacements* (not updates of the same skill) across skills.sh + GitHub, ranked by a published 100-point rubric (`RUBRIC.md`).
2. **Head-to-head evals**: same tasks, current vs candidate, deterministic checks first, scored on correctness / failures / tokens / time with variance.
3. **Gap check** COVERED / PARTIAL / MISSING per required capability before any replace.
4. **Hygiene report**: duplicates, unused > 90 days, token budget.
5. **Change-only digest**: better candidate / deprecation / security advisory / update available, silence otherwise.
6. **One report** (`check.py`, phase 7): the same local data turned into one plain-language list of UPDATE /
   REPLACE / REMOVE-OLD / REVIEW / KEEP actions with exact commands; read-only, no network. REMOVE-OLD uses a
   `retire` dry-run plan (apply = move to quarantine, rollback = byte-identical restore); copies owned by a
   plugin or the desktop app are never suggested for removal. The scheduled digest (`watch.py`) is a
   launchd agent on macOS and a Task Scheduler task on Windows. It looks on the internet only when it was installed
   with `--online`, and shows one local notification, only when something changed.
7. **Printing** (`invoke.py`): every printed command is built where the message is written with `prog()` (a
   working invocation for this install: installed shim / activated venv -> `skillmatchup`; a source checkout ->
   `uv run [--project <repo>] skillmatchup`; else `python -m skillmatchup.cli`); output is never rewritten, so user
   data and `--json` stay verbatim. Author-controlled names and paths are shown through `safe()` (control, bidi
   and zero-width characters escaped); a path that contains them gets no runnable command.
8. **Where a skill comes from** (`digest.installed_source`, shared by `check` and the digest): what you
   confirmed for this content, else the source of the trust pin for this exact tree (what `apply` installed), else its
   lock-file entry, else its `metadata.source` (not while either still names what you replaced), else exactly one non-declined upstream with byte-identical content,
   else what table `folder_sources` remembers for this folder (its source before you edited the skill in it, or that
   of an identical copy that was updated since; dropped when the folder holds another skill); ambiguous forks
   stay "unknown". An exact-content match is saved as `exact` provenance for that content, so the source survives
   a later upstream change (which is then an UPDATE); it is never re-pointed to a different upstream. Content
   that is, or ONCE was, identical to more than one upstream gets an `ambiguous:<normalised hash>` marker row
   (per CONTENT, so copies, moved folders, whitespace-only edits and reverts share it): no exact match is
   auto-accepted for it again (by `check`, the digest or `provenance`), and `provenance` lists every identical
   upstream with its `--confirm` command instead of asking about one. The user's choice (`provenance --confirm`,
   saved as 'user') is read first and is never overwritten by an automatic row for the same content. Identical copies share ONE source (`digest.group_source`:
   the first copy, by shortest path, that has one) in both `check` and the digest, and REMOVE-OLD keeps the copy
   that carries a source. Eval candidates get an https source the same way (`provenance.https_source`), used for
   `trust add --source`; a local folder is never printed as a source.
   Two of your own lock files (home folder and global) that name different sources: the one whose upstream holds this
   exact content, else the one it was seen with before, else unknown.
9. **Watchlist** (`watchlist.py`, phase 10): topics you follow without having a skill for them; the first look tells the
   best one read so far, later new or changed ones and one that beats the best told ([WATCH.md](WATCH.md)).
10. **GitHub login** (`login.py`, phase 11, optional): read from `GITHUB_TOKEN`, `GH_TOKEN` or, once switched on, from
   `gh`; held in memory, added by `netguard` to requests to `api.github.com` only. Each login has its own limit in
   `github_quota.json`, under a short one-way mark. With a login a digest reads four times as many hits per topic; it
   asks first whether GitHub accepts the login ([GITHUB_LOGIN.md](GITHUB_LOGIN.md)).
11. **Topics and the agent skill** (`suggest.py`, `skills/skillmatchup/SKILL.md`, phase 13): `suggest` infers topics from
   the installed skills and, only for a folder the user names, from file names and package lists; topics and markers
   come from fixed lists, so no private name gets out. It has no way to write or to use the network; `cli.py` asks and
   `config.approve` adds. After that `digest.watched` holds watchlist topics only (`watch.from_skills` off), while
   `digest.compared` still covers what is installed, on this computer. `digest --peek` stops before anything counts as
   told. The skill is a text file that tells an agent which of these commands to run and when to ask.
12. **Copies, fakes and provenance** (`guard.py`, phase 14): what skills.sh listed per topic and which repositories were not
   found is kept in `publishers.json`. From that, the stored texts and what GitHub says about a repository come the warnings
   of the digest and `watch list`, and the provenance line of every finding. `places.py` reads install
   commands word by word, and `security.py` blocks those that lead elsewhere.
13. **Find** (`find.py`, phase 15): a goal in plain words becomes up to five searches without private parts. It uses the same
   reading, scan, rubric and signs as everything else, stored under its own `goal:` topic, so that `check` and the digest never
   take a one-time search for something you watch. `netguard.once` holds the yes for that one search in memory.
   `wordforms.py` lists the forms in which a word counts; `find` and topics in your own words use it.
14. **Release** (phase 8): `scripts/export_public.sh` builds a one-commit public export, scanned for this
   machine's and owner's identifiers (read at run time) and secrets; see docs/PUBLISH_PLAN.md.

## Language: Python 3.11 and newer

1. `openpyxl` is the reference reader/writer for the first wedge (Excel); deterministic checks need its object model, and the Excel skills we compare use it themselves.
2. Stdlib covers the rest local-first: `sqlite3`, `hashlib`, `difflib`, `zipfile`, `urllib` — tiny dependency surface for a security tool.
3. Users of agent skills already have Python (skills ship Python scripts); no build step, `uv`/`pipx` install. No hard requirement for Rust.

## Components

```
cli.py ── inventory ─┬─ frontmatter (parse SKILL.md)
                     ├─ provenance  (lock/metadata → exact hash → fuzzy → user confirm)  [SQLite]
                     └─ inventory.usage_from_transcripts (Claude Code + Desktop transcripts → last use)
         discovery ──┬─ netguard    (single choke point for all HTTP, consent, cache)
                     ├─ discovery.search_skills_sh + discovery.search_github (via netguard)
                     ├─ security    (static scan of candidate: shell, network, obfuscation, secrets)
                     └─ rubric      (100-pt score with evidence URL per component)
         gap ──────── capability spec per category → COVERED/PARTIAL/MISSING
         evals ──────┬─ tasks (10 Excel tasks, fixture builders)
                     ├─ runners (claude-cli runner in temp dir; replay runner)
                     ├─ checks  (formula preservation, values via safe evaluator, formatting, integrity)
                     └─ harness (trials, variance, report)
         report ──── head-to-head report (rubric + eval + gap + decision) → decisions.json
         hygiene ─── duplicates / unused / token budget
         apply.make_plan ── dry-run replace plan from eval report evidence (JSON + text)
         apply ───── quarantine + copy-only install + rollback   [SQLite journal]
         digest ──── change-only diff of state → message or silence
         watch ───── schedule (launchd, Task Scheduler, crontab line), one run at a time
         watchlist ─ topics without a skill, best so far, what counts as new
         guard ───── signs of copies and fakes, vanished publishers, where a finding comes from
         compare ─── a candidate against the skill you have, from recorded evals
         login ───── optional GitHub login, used by netguard only
         config ──── settings in config.json
         gate ────── tests + lint + types + security + audits → PASS/FAIL JSON
```

## Data flow for a replace decision

`inventory` → `provenance` (what is this skill, where did it come from) →
`discovery` (candidates in same category) → `security` (hard block on
critical/high) → `rubric` (static 60 pts) → `evals` (40 pts, head-to-head) →
`gap` (required capability MISSING ⇒ LOSES) → `report` (decision) → `plan --report` (dry-run, evidence-pinned) → user runs
`apply <plan_id>` → quarantine old, copy new → `rollback <id>` any time.

## Storage

All state in `SKILLMATCHUP_HOME` (default `~/.skillmatchup/`): `skillmatchup.db` (SQLite; readable by you
only, as it also keeps the SKILL.md text of each installed skill as last looked at, to tell an edit from another skill),
`cache/` (HTTP responses, TTL), `quarantine/`, `runs/`. No account, no cloud.

## Trust boundary (phase 6: deny by default + OS sandbox)

Every file of a candidate skill is treated as code-carrying, whatever its extension. The static scanner
(`security.py`) is **advisory**: a finding can block, a clean scan never allows and is always shown with
"0 findings does NOT mean safe".

- `apply` installs a candidate only if the user pinned its exact content (`skillmatchup trust add <dir> --source
  <url> [--commit <sha>]`, stored in the `trusted` table keyed on the tree hash). Any byte change voids the pin.
- `eval run` executes untrusted skills only through the OS sandbox (`sandbox.py`, macOS `sandbox-exec`, deny
  default: no network, no home/keychain, empty environment, writes only in the work dir). The claude CLI runs
  outside it (it needs the network and login) but its only tool is `Bash(<sbx> *)`, so every command the agent
  runs is sandboxed. Without a sandbox (non-macOS) an untrusted live eval is refused; pinned skills may run
  `trusted-unsandboxed` (recorded in each run's `agent.json`).
- The gate never runs the live runner — CI replays recorded outputs.

**P6.8 evidence is trust-on-commit.** `gate.live_separation` verifies a live hard-suite run's consistency (layout `<skill>/<task>/t<k>/`, ≥3 trials, sandbox mode, claude CLI result records whose usage matches the tokens, replay of every recorded `out.xlsx`, decisions recomputed from `results.json`). It cannot prove provenance offline: someone with the repo's own solvers could produce a consistent run. Review a `phase6-*` run in its commit.
