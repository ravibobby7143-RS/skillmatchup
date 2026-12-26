# Commands

Every command, with what it changes. `skillmatchup <command> --help` lists all options, `--json` gives machine-readable
output where a command has it. In a source checkout put `uv run` in front.

| Command | What it does | Network | Changes |
|---|---|---|---|
| `check` | one report: what to update, replace or remove, and how | no | nothing |
| `inventory` | lists installed skills | no | nothing |
| `hygiene` | duplicates, skills unused for 90 days, token budget | no | nothing |
| `suggest` | proposes topics from your skills, and from a project folder you name (`--projects`) | no | your watchlist, only what you approve |
| `watch add / list / remove / mute / unmute / snooze` (or `interests`) | your topics, also those you have no skill for | no | your watchlist |
| `find "<goal>"` | searches for a skill that does what you describe; `--pick N` prints how to take one | after your yes, for this search only | downloads to `~/.skillmatchup` |
| `discover <topic>` | searches and ranks skills for a category or your own words | after consent | downloads to `~/.skillmatchup` |
| `digest` | prints what changed since the last time, or nothing | after consent | its own state |
| `digest --peek` | what a digest would tell from what is stored; nothing counts as told | no | nothing you see |
| `schedule` | runs the digest daily or weekly (`--install`, `--status`, `--run-now`, `--uninstall`) | with `--online` | one job of yours |
| `scan <folder>` | advisory static scan of a skill | no | nothing |
| `provenance` | where each skill came from | no | what you confirm |
| `trust add <folder>` | pins one exact content after you reviewed it | no | your list of pins |
| `eval run / replay / report` | your skill against a candidate, same tasks | the `claude` CLI | a run folder |
| `plan` | dry-run of an install or replacement | no | a stored plan |
| `apply <plan-id>` | carries a plan out; the old copy goes to quarantine | no | your skills folder |
| `rollback <plan-id>` | undoes it, byte for byte | no | your skills folder |
| `retire <folder>` | dry-run that moves a redundant copy to quarantine | no | a stored plan |
| `config list / set / unset` | settings: notifications, quiet hours, email, webhook, GitHub login | no | `config.json` |
| `auth` | which GitHub login is in use, never the token ([GitHub login](GITHUB_LOGIN.md)) | with `--check` | your yes, with `--yes` |
| `gate` | the project's own PASS/FAIL checks | with `--online` | nothing |

## One command: `skillmatchup check`

Read-only, no network. For every installed skill it says where it is, where it came from, and puts everything that
needs you into one numbered list. Each action has exactly one of five labels and comes with its exact commands:

| Label | Means | Comes from | What you run (every change starts as a dry-run) |
|---|---|---|---|
| UPDATE | the upstream SKILL.md differs from yours (usually newer) | your skill's source (what you confirmed for this exact copy, else the source you pinned for it, else its lock-file entry, else its `metadata.source`, else the one upstream `discover` fetched with identical content, else what this folder's skill had before you edited it; identical copies share one source) vs the upstream SKILL.md `discover` fetched | fetch it yourself, review, `trust add`, `plan --manual-decision REPLACE`, `apply`, `rollback` |
| REPLACE | an eval **proved** a better skill | an eval report whose decision is REPLACE about this exact copy (tree hash) | `trust add` (after reviewing it), `plan --report …`, `apply`, `rollback` |
| REMOVE-OLD | a redundant identical copy you manage | two identical copies in the same user skills folder | `retire <path>` (dry-run), `apply`, `rollback` — moved to quarantine, never deleted |
| REVIEW | look at it yourself | unevaluated candidates (static score only), an advisory scan finding, unused > 90 days (only when local transcripts prove it) | `eval run …` / read the flagged lines / `retire` |
| KEEP | no change | everything else (with the reason when one is known, e.g. "evaluated: no better skill proven") | nothing |

KEEP/INCONCLUSIVE is never shown as REPLACE. Plugin and desktop-app copies are never suggested for removal (they
belong to their app). A "NOT CHECKED" list says what could not be checked (no candidate data for a category, no
known source, usage not determinable), so silence is never mistaken for an all-clear. `check --json` gives the same
data. Commands are printed shell-quoted with an invocation that works for this install (`uv run skillmatchup` from
a checkout, `uv run --project <repo> skillmatchup` from elsewhere, the bare name for an installed shim); replace the
`<plan-id>` / `<new folder>` / `<40-hex sha>` / `<https URL>` placeholders with the plan id the previous command
printed / your folder / the upstream commit you reviewed / the skill's https source; in the eval commands of a
REVIEW action, `<dir>` is a new folder for the run, `<label>` a short name you choose and
`<downloaded candidate folder>` where you put the candidate. `trust add --source` is always the candidate's https upstream (recorded
by `eval run`; pass `eval run --source LABEL=https://...` for a skill `discover` did not fetch), or the
placeholder `<https URL of X>` when it is not known - never a local folder.
Copies owned by an app never get commands that move them: `retire`, `plan` and `apply` refuse any folder inside
`~/.claude/plugins`, the desktop app or app-synced skills. Every KEEP line says what the skill is, where it is, who
manages it and its source. Evaluation commands are suggested only for categories with an eval suite;
symlinked skill folders are listed under NOT CHECKED (SkillMatchup never follows or moves links). Names and paths are
shown with control characters escaped, so a crafted folder name cannot draw fake lines.

## The full loop

Find and look:

| Command | What it does |
|---|---|
| `skillmatchup find "extract tables from pdf" --allow-network` | skills for a goal, compared with what you have |
| `skillmatchup discover excel --yes` | skills.sh + GitHub search, ranked by the rubric (one-time consent) |
| `skillmatchup discover "kubernetes helm"` | the same for any topic in your own words |
| `skillmatchup watch add "terraform"` | puts a topic on your watchlist: for `--mine` and the scheduled digest |
| `skillmatchup discover --mine` | every category you have a skill in, plus your saved topics |
| `skillmatchup provenance` | where did each skill come from? (lock/metadata/exact/fuzzy → asks once) |
| `skillmatchup scan "$HOME/.skillmatchup/candidates/<candidate>"` | ADVISORY static scan (clean != safe) |

Review every file, then pin this exact content (add `--commit <sha>` if you know it). Untrusted skills are denied
`apply`, and a live eval unless the macOS sandbox is available:

```bash
skillmatchup trust add "$HOME/.skillmatchup/candidates/<candidate>" --source "<url>"
```

Prove it. `--yes` is your consent to sending both skills' full contents and the task fixtures to Anthropic via
`claude -p`. Use a new `--run-dir` for every run: its report is the evidence `check` relies on. It keeps the full
`SKILL.md` text of both skills, so keep it private:

```bash
skillmatchup eval run --run-dir "$HOME/.skillmatchup/runs/mine" --yes \
    --skill current_xlsx="$HOME/.claude/skills/xlsx" --skill cand="$HOME/.skillmatchup/candidates/<candidate>"
```

The decision: KEEP, REPLACE or INCONCLUSIVE (a tie is INCONCLUSIVE). `--current <label>` says which one you have now
(default: the one that is installed); `--facts facts.json` gives repo facts such as stars, last commit and license
(default: what `discover` stored, else n/a):

```bash
skillmatchup eval report --run-dir "$HOME/.skillmatchup/runs/mine"
```

Only after a REPLACE: a dry-run, pinned to that evidence:

```bash
skillmatchup plan --report "$HOME/.skillmatchup/runs/mine/report.json" --candidate-label cand --name xlsx \
    --candidate "$HOME/.skillmatchup/candidates/<candidate>" \
    --target-root "$HOME/.claude/skills" --current "$HOME/.claude/skills/xlsx"
```

| Command | What it does |
|---|---|
| `skillmatchup apply <plan_id>` | quarantines the old one (never deleted) and copies the new one (never executed) |
| `skillmatchup rollback <plan_id>` | byte-identical restore, hash-verified |
| `skillmatchup retire "$HOME/.claude/skills/old-copy"` | dry-run: moves a redundant skill to quarantine (then `apply` / `rollback`) |
| `skillmatchup digest` | prints ONLY when something changed, silent otherwise; re-checks upstream only for services you already consented to |
| `skillmatchup schedule` | prints the job; nothing is installed without `--install` |
| `skillmatchup schedule --install --daily --at 09:00 --online` | installs it (or `--weekly --day mon`); install the tool first, not only `uvx`; without `--online` it only re-checks what is on this computer |
| `skillmatchup schedule --status` | next run, last run and what happened (also: `--run-now`, `--uninstall`) |

## Find: `skillmatchup find "<goal>"`

Say what the skill should do. `find` shows the exact words it would send, and searches after `--allow-network` or your yes at
the terminal. That yes counts for this one search. Web and e-mail addresses, paths, file names and long numbers in your goal
are left out. After a path that does not end in a file such as `plan.pdf` the rest of the goal is left out too, because a path
can hold blanks. Up to 10 words of a goal are used, and the ones after that are named; small words such as
"with", and "skill" in "an excel skill", do not count. Names of people or firms cannot be recognised, so
look at the words.

- **Order:** 40 points for the goal and 60 for the [rubric](RUBRIC.md). Skills that cover every part of the goal come first;
  one with a WARNING about its origin comes last; a blocked one is only named. Stars and installs are at most 8 of 100 points.
- **Each result:** link, owner, commit, license, age and last update, score by part, pros, cons, risks, warnings about copies and
  fakes, scan findings, files that were not read, and whether an eval has tested exactly this version.
- **Overlap:** for each word of the goal COVERED, PARTIAL or MISSING, for the result and for the closest skill you have.
- **Take one:** at a terminal type its number. You see its files, pin them, see the dry-run plan and apply it; each step asks,
  Enter means no. Elsewhere `skillmatchup find --pick 1` prints the same steps and runs none. The last step undoes it.
- **Watch it:** at the end `find` offers the goal as a topic. Only a yes adds it.

`--limit` sets how many hits are read (10), `--top` how many are shown in full (3), `--offline` uses only what was read before,
`--json` is for programs. What `find` reads does not appear in `check` or in a digest.

## Search a topic: `skillmatchup discover`

Categories: coding, finance, trading, crypto, excel, docs (PDF/Word), security, design, automation, data, memory, or any
words of yours.
Every candidate gets a direct link, the exact commit, its rubric score with evidence, COVERED / PARTIAL / MISSING per
capability, and a comparison with what you have. The last line is the answer: NEW, WORTH TESTING, NONE BETTER or NONE.
"Higher static score" is never called better: only an eval can show that. Stars and installs are at most 8 of 60 points.
Your installed skill names are never part of a search. `skillmatchup config set github.content api` reads files only from
api.github.com (each checked against its git hash) instead of raw.githubusercontent.com.

## Topics: `skillmatchup suggest`

Proposes topics for your watchlist, each with its evidence, and adds nothing by itself:

```bash
skillmatchup suggest
```

- **Your skills** are always the first source: their names, and technologies their descriptions mention.
- **Your projects** only if you type a folder at the question or name one with `--projects <folder>` (repeat it for more).
  It reads file names and three kinds of package lists (`package.json`, `pyproject.toml`, `requirements.txt`), skips hidden
  and generated folders, follows no links, and refuses a whole home folder or disk. It is not stored. The output says
  `Dockerfile (3x)`, never the name of a project or file of yours, so it is safe to show to an agent.
- **You decide.** In a terminal pick numbers, `all`, or type your own words; you see the final list and the words that
  would be searched, and confirm. Requests to skills.sh and GitHub are a second question. Elsewhere it only proposes, and
  `suggest --add "docker, excel"` adds the topics you approved, with `--allow-network` also the requests. Without a yes to
  requests the new topics wait muted.
- `suggest --words "docker, excel"` tells which words would be sent if you approved these too, and does nothing else.
- Topics come from a fixed list in the program, so a private name can never become one by itself.

After an approval through `suggest`, only the topics on your watchlist are searched. Before, or after
`skillmatchup config set watch.from_skills on`, a digest that may use the network also looks for the built-in topics of the
skills you have. A plain `watch add` does not change this.

## The agent skill

[skills/skillmatchup/SKILL.md](../skills/skillmatchup/SKILL.md) lets your agent do all this when you ask about outdated or
better skills. It looks with `check`, `watch list`, `digest --peek` and `suggest`, which send nothing, and asks before it searches, reads
projects or changes a skill. What it reads goes to your agent's provider, like all output of commands your agent runs.

## Watchlist: `skillmatchup watch`

Hear about topics you have no skill for:

```bash
skillmatchup watch add trading --allow-network
```

```bash
skillmatchup watch list
```

Also `remove`, `mute`, `unmute` and `snooze <topic> --days 14`. These commands never use the network: the scheduled
digest (with `--online`) does the looking. The first look at a topic tells its one best skill; after that a skill
that is newly listed or changed, or that beats the best one told, is news, and only above a published threshold ([docs/RUBRIC.md](RUBRIC.md)); `watch
list` shows the best one as of the last digest. Every finding has a direct link, why it is news, pros, cons, risks and the commands
to review and install it. It is a static score, not proof that the skill works. Nothing good enough is said in
`watch list`, never notified. A finding is told once, whatever its address or topic.

## Watch: `skillmatchup schedule`

Daily or weekly, on macOS (launchd) and Windows (Task Scheduler). Add `--online` to look for new and updated skills;
without it the job sends nothing and only re-checks what is on this computer. Silent when nothing changed; one notification when
something did; a missed run is made up once. Email and webhook exist and are off by default.
Details, Windows notes and limits: [docs/WATCH.md](WATCH.md).

## Exit codes

| code | meaning |
|---|---|
| 0 | done (for read-only commands: the report was printed, whatever it says; except `scan`, which exits 2 on a critical or high finding) |
| 1 | you declined or nothing could be asked (no terminal and no `--yes`); nothing was changed |
| 2 | refused, invalid input, or a scheduled run that failed (bad arguments, a safety rail, a missing/invalid file); nothing was changed |
| 3 | a network request needs your one-time consent (`--yes`); nothing was sent |

`gate` exits 0 on PASS and 1 on FAIL.
