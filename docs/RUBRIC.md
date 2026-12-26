# SkillMatchup 100-point rubric (v1)

Published, deterministic, implemented in `src/skillmatchup/rubric.py`. Every
component carries an evidence URL (or local path) in the output. Stars alone
never win: popularity is capped at 8/100, and security gates are applied
*before* scoring.

## Hard gates (applied first; a failing candidate is BLOCKED, score shown but not ranked above any unblocked candidate)

- Any **critical** or **high** security finding (see THREAT_MODEL.md: remote-exec patterns like `curl … | sh`, encoded payloads, credential reads, writes outside the work dir, install hooks).
- No license detected **and** `discover --require-license` set (candidate marked BLOCKED: `no-license`).
- Gap check: a **required** capability is MISSING ⇒ candidate LOSES the replace decision regardless of score.

## Static score — 60 points (discovery stage)

| Component | Pts | How measured | Evidence |
|---|---|---|---|
| Security hygiene (ADVISORY heuristic scan) | 15 | 15 − 5×medium − 1×low findings (floor 0). 0 findings does NOT mean safe: the score only ranks; trust needs `skillmatchup trust add` after you review every file (deny by default) | scan report path |
| Maintenance | 12 | last commit ≤30d: 12, ≤90d: 9, ≤180d: 6, ≤365d: 3, else 0 | repo commits URL |
| Token efficiency | 10 | 10 × clamp((median_tokens / skill_tokens), 0, 1) within category (the median of the last `discover`; the digest reuses it); description ≤ 1024 chars else −3 | raw SKILL.md URL |
| Spec quality | 10 | valid frontmatter name (2) + description present and specific (3) + examples/sections (2) + bundled scripts have tests or are absent (3) | raw SKILL.md URL |
| Popularity | 8 | min(8, 2×log10(1+stars)) + skills.sh installs bonus capped inside the 8 | repo URL / skills.sh URL |
| License | 5 | OSI permissive 5, other OSI 3, unknown/none 0 | LICENSE URL |

**Partly read candidates (phase 9).** When GitHub's hourly quota runs out, or `--skill-md-only` is used, a candidate
can be scored before all its text files were read. Its security points are then multiplied by files read / files
total and the row says `PARTIAL: only x of y files read`; unread files never count as clean and never clear an earlier block. Such a copy can
be ranked but not evaluated, pinned or installed.

**Order (phase 9).** Unblocked candidates that have every required capability first, then those that miss one, then
blocked ones; the rubric total decides inside each group.

**Your own words (phase 9).** For a custom interest every word is a required capability, judged from the SKILL.md text
(COVERED / PARTIAL / MISSING). That is a text check, not proof that the skill does it well.

**The interest watchlist (phase 10).** For a topic on your watchlist (`watch add`), candidates are ordered by static
score + topic fit. Topic fit is 0-10: the share of the topic's capabilities its SKILL.md covers (COVERED 1, PARTIAL
1/2, MISSING 0), because the static score says how well a skill is made, not whether it is about your topic. A skill is
only ever recommended when the scan does not block it, no required capability is MISSING and it has at least 40 of the
60 static points. If you have a skill for the topic, one that scores higher than yours goes first. The first
look at a topic tells its one best skill. After that a skill is news only when it was newly listed or its content
changed since it was last read, or when it beats the best one told so far although its search hit is older: each such
skill is told once, a lower one never. Of two good ones, one with a warning about its origin goes last ([WATCH.md](WATCH.md)).
Stars, order, address or score alone are never news. Both services answer
with the top of a longer list (GitHub 10 repositories, skills.sh 100 skills per search word); what enters a full list
later counts as new only if the repository was created, or the skill last committed to, after your first look. The same
holds for a repository whose folders are opened for the first time only after that look. Before a
skill is recommended all its text files are read and scanned (up to 40); without quota for that the finding waits. What
can never be read (programs, archives, links, very large files) is named as a risk.

## Goal fit — 40 points (`find` only)

`find` adds to the static score how well a skill fits the goal you typed. Each word of the goal has a weight: 1 if it says what
the goal is about, 1/3 if it only says what to do ("create", "manage"). Half of a word's points are for being covered: COVERED
(in the name or description, or twice in the text) counts 1, PARTIAL (once in the text) 0.5, MISSING 0. The other half is for
being in the name or description, where a skill says what it is for. A word counts in its forms ("copies",
"copying" and "copy") and only as a whole word: "notes" is not in "not". "to-do" is also "todo", not "to do". Forms that make another word, as "extraction" for
"extract", count for the common ones in the list of `wordforms.py`. Words are compared, not meanings.

## Eval score — 40 points (after head-to-head evals)

| Component | Pts | How measured |
|---|---|---|
| Correctness | 25 | 25 × mean(check pass ratio across tasks × trials) |
| Reliability | 5 | 5 × (1 − share of runs that crashed / produced no / corrupt output) |
| Token cost | 5 | 5 × clamp(baseline_tokens / candidate_tokens, 0, 1) where baseline = current skill |
| Time | 5 | 5 × clamp(baseline_seconds / candidate_seconds, 0, 1) |

Variance is always reported: per-run sd (`correctness_sd_across_runs`, which also contains
task-difficulty spread), per-trial sd, and the standard error (SE) of the **paired** per-(task, trial)
difference candidate − current. The noise threshold is `max(2·SE_paired, pooled per-run sd)`, so it is never
looser than the original pooled-sd rule. A non-zero difference within the threshold is **INCONCLUSIVE**, never
REPLACE.

## Decision rule

REPLACE only if all hold: not BLOCKED; no required capability MISSING; no unsupported (un-evaluable) checks;
total(candidate) > total(current); paired correctness difference > threshold.
Otherwise: identical correctness on **every** paired (task, trial) run (tie) ⇒ **INCONCLUSIVE** — the tasks did not
separate the skills, so there is no evidence either way (the installed skill stays; efficiency or static points alone
never trigger a replace, and a tie never becomes REPLACE); current better ⇒ KEEP; any `env_blocked` run, unpaired
runs, unsupported checks or a difference within threshold ⇒ INCONCLUSIVE. `env_blocked` runs (the sandbox, not the
skill, stopped the run) and runs in which `claude` itself failed or timed out (also after it already wrote a draft) make the decision INCONCLUSIVE and are excluded from correctness and reliability.

Every report has a **"Can these tasks separate the skills?"** section: the number of tasks on which any two contestants
scored differently in any trial. 0 discriminating tasks means the suite cannot justify a REPLACE yet.

Repo facts (stars, last commit, license) for `eval report` come from `--facts FILE` or, when omitted, from what
`discover` stored locally for the same canonical GitHub URL; anything still unknown is shown as `n/a` and excluded
from every contestant's comparable total (never scored as 0).

## Installed baseline in `discover`

The installed copy has no repository facts of its own. Its maintenance / popularity / license components are
taken from its confirmed upstream when that upstream was scored as a candidate (same URL or identical
normalised content). When the upstream is unknown they are shown as **n/a** and excluded — unknown is never
scored as 0 — and every candidate also shows a *like-for-like* total over the same known components.

## Tokens

"Tokens" in eval reports is the CLI's total **including cache reads** (typically most of it); it is a relative
efficiency signal between skills run the same way, not a billing figure.

A REPLACE is also withheld (INCONCLUSIVE) when the installed skill's weaker runs are ones in which the sandbox refused
a command: they may not show its real quality.
