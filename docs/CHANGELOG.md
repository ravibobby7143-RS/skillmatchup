# Changelog

## Criteria changes
Phase 15 (2026-12-26): a new frozen section "Phase 15 — `find`: from a goal to a skill (0.1.3)" (P15.1–P15.12) was appended to ACCEPTANCE.md before any phase-15 code. It supersedes the phase-14 auditor verdicts (G0.8 = four phase-15 auditors); every phase 1–14 machine check must still pass (P15.11). Earlier sections are unchanged.

Phase 14 (2026-12-26): a new frozen section "Phase 14 — four fixes from the first real use (0.1.2)" (P14.1–P14.9) was appended to ACCEPTANCE.md before any phase-14 code. It supersedes the phase-13 auditor verdicts (G0.8 = four phase-14 auditors) and the phase-10 rule that a better skill among the older search hits is never announced (P14.6); every phase 1–13 machine check must still pass (P14.8). Earlier sections are unchanged.

Phase 13 (2026-12-25): a new frozen section "Phase 13 — `suggest` and the agent skill" (P13.1–P13.9) was appended to ACCEPTANCE.md before any phase-13 code. It supersedes the phase-12 auditor verdicts (G0.8 = four phase-13 auditors); every phase 1–12 machine check must still pass (P13.8). In P11.4 the commands that install the agent skill from the internet are recorded as not run there, with the reason; `scripts/prove_skill.py` runs the installer. Earlier sections are unchanged.

Phase 12 (2026-12-23): a new frozen section "Phase 12 — new name and first public release" (P12.1–P12.6) was appended to ACCEPTANCE.md before any phase-12 code. The owner chose the name `skillmatchup` and asked for the first public release. It supersedes the phase-11 auditor verdicts (G0.8 = four phase-12 auditors) and replaces "not renamed" in P8.5 and "license status not decided" in P11.2. The former name, SkillRadar, was then replaced in the text of the earlier sections too; nothing else in them changed.

License (2026-12-23): the owner chose MIT. The README now says so, which replaces the words "license status "not decided"" in P11.2; the frozen text itself is unchanged. The copyright holder was decided the same day: the owner's GitHub name.

Phase 11 (2026-12-23): a new frozen section "Phase 11 — optional GitHub sign-in and repository presentation" (P11.1–P11.6) was appended to ACCEPTANCE.md before any phase-11 code (commit 6c16c4f). It supersedes the phase-10 auditor verdicts (G0.8 = four phase-11 auditors); every phase 1–10 machine check must still pass (P11.6). Earlier sections are unchanged.

Phase 10 (2026-12-22): a new frozen section "Phase 10 — interest watchlist" (P10.1–P10.7) was appended to ACCEPTANCE.md before any phase-10 code (commit fb7e51b). It supersedes the phase-9 auditor verdicts (G0.8 = four phase-10 auditors); every phase 1–9 machine check must still pass (P10.7). Earlier sections are unchanged.

Phase 9 (2026-12-22): a new frozen section "Phase 9 — the core loop, live: discover, watch, prove, notify" (P9.1–P9.7) was appended to ACCEPTANCE.md before any phase-9 code (commit 317b946). It supersedes the phase-8 auditor verdicts (G0.8 = four phase-9 auditors); every phase 1–8 machine check must still pass (P9.7). Earlier sections are unchanged.

Phase 8 (2026-12-22): a new frozen section "Phase 8 — release prep" (P8.1–P8.7) was appended to ACCEPTANCE.md before any phase-8 code (commit b37476f). It supersedes the phase-7 auditor verdicts (G0.8 = four phase-8 auditors); every phase 1–7 machine check must still pass (P8.7). Earlier sections are unchanged.

Phase 7 (2026-12-21): a new frozen section "Phase 7 — skills that separate, one-command UX, local digest" (P7.1–P7.9) was appended to ACCEPTANCE.md before any phase-7 code. It supersedes the phase-6 auditor verdicts (G0.8 = four phase-7 auditors); every phase 1–6 machine check must still pass (P7.8). Earlier sections are unchanged.

Phase 6 (2026-12-20): a new frozen section "Phase 6 — trust architecture + discriminating evals" (P6.1–P6.10)
was appended to ACCEPTANCE.md before any phase-6 code (commit f045db8). It **supersedes the phase 1–5 auditor
verdicts** (G0.8 = the four phase-6 auditors, who audit the whole tool); the phase 1–5 machine checks must still
pass (P6.9). Phases 1–5 criteria text is unchanged. ACCEPTANCE.md is otherwise unchanged in loops 1–5. (Loop 1 added T05 `date_display_format` for P2.1; loop-2
QA showed it was not independent of `dates_are_dates`, so it was replaced by `amount_2dp_format`, which the T05
prompt now states — see loop 2.)

## Phase 15: `find` (2026-12-26)

- `find.py`, `gap.GOAL`, `netguard.once`, `check.free_place`, `watchlist.judged`, `guard.why_gone`, `gate --phase 15`, a new first
  section in the agent skill, the README example (`scripts/record_find.py`). Version 0.1.3.
- Seen in the first live run: for "extract tables from pdf invoices" a well-kept skill that only makes PDFs was first. Skills
  that miss a part of the goal now come after those that cover all of it.
- **Audit round 1** (four FAIL; no high, 18 medium with the same ones counted by more than one auditor). Goal words matched the
  start of other words ("go" in "good") and not their own forms ("PDFs", "extracting"): `gap.goal_pattern`. Words after the
  sixth were dropped without a word: now ten, and the rest are named. Parts of paths with blanks, hosts without a scheme and
  IPv6 addresses were sent: `find._PRIVATE`, `find._word`. `--pick` could offer another version than the one that was judged:
  it compares the files. Overlap, pros and cons used two rules and could contradict each other. Tests did not prove the order
  by score, the number of the pick, or the warnings at the pick. Low: old goals piled up in two files, a search changed the
  score in a watched topic, a skill's name could pose as a score, and a damaged `find.json` ended in a traceback.
- **Audit round 2** (four FAIL; no high). Cutting a word to its stem took "notes" for "not" and "letter" for "let", and still
  missed "apis" and "deployment". `wordforms.py` now lists the real forms of a word instead, and both lists of pairs are tests. A
  number typed at the terminal was looked up in a file that another search can replace: it now means what is on the screen, and
  the commit is compared too. More private parts were sent (typographic quotes, `file://`, "~/Notes on ...", `host:5432`): a path
  takes the rest of the goal unless it ends in a file. A skill of a watched topic showed old facts in a search: each search has
  its own score. "up" counted as a part of the goal and "a/b" vanished. Tests that could not fail were rewritten.
- **Audit round 3** (security and QA PASS; architect and product FAIL, 5 medium). Word forms of a verb made "running" in a watched topic
  match every skill that says "run": a topic counts singular and plural only. "machine learning" was offered as the topic
  "machine": a form such as "learning" is an action only at the start of a goal. "listing" missed "listings", "to-do" matched "to
  do", and "against" counted as a part of the goal. Rare forms of paths and a list such as HTML/CSS/JavaScript are read right.
- **Audit round 4** (security PASS, the others FAIL, 3 medium). "skill", "agent" and "Claude" were dropped also where they are what
  the goal is about: now only in "find me a skill for ...". The topic of "change management" was "management". A watched topic
  such as "job listings" accepted every skill that says "list".
- **Audit round 5** (security and QA PASS; architect and product FAIL, 1 high, 2 medium). "create a new skill" ended in a traceback,
  because no word was left to watch: then no topic is offered, and tests run such goals to the end. "an excel skill" searched for
  "skill" too: the word now counts only after "create", "evaluate" and the like.
- **Audit round 6** (QA PASS, the others FAIL, 2 medium). Dropping the word "tools" before the private parts were taken out split
  `acme-tools.com` and sent it: now everything private goes first and the wording is read after that. "a code review skill" took
  "review" for what to do with a skill.
- **Audit round 7** (security and product PASS; architect and QA FAIL, 2 medium). An address in brackets at the end of a sentence,
  "(acme.com).", was sent: now every part of a word is looked at, whatever stands around it. "looking for an excel skill" and
  "excel skill for my agent" searched for "looking" and "agent" too: a table of 40 ways of asking and 24 topics is now a test.
- **Audit round 8** (all four PASS). The low findings that are left are in [BACKLOG.md](BACKLOG.md), section 0.1.3. All reports:
  `audits/raw/*-phase15-loop*.json`.

## Phase 14: four fixes from the first real use (2026-12-26)

- `guard.py` (signs of copies and fakes, vanished publishers, provenance), the scan rule `foreign-install`, the bar in
  `watchlist.news`, `gap.Weak` and `gap.words`, `.trash` in `SKIP_DIRS`, `gate --phase 14`. Version 0.1.2.
- The limits for "nearly equal install counts" come from the listing of the first real digest: of 713 publishers only the one
  whose repository does not exist has 75% of its skills within 1%.
- **Audit round 1** (four FAIL; 4 high). The install rule was one large pattern: it missed `git clone -b main <other host>` and
  `skills@latest add`, took `https://github.com:x@other.example/` for GitHub, blocked harmless lines and was slow on hostile
  text. It is now `places.py`, one pass over the words of a line, with the host read as git and curl read it. A line was too
  long for the linter. Medium: the record of the best told skill also held "higher than yours", so a topic could fall silent or a
  lower skill be called better; a judged skill could hide a better one; topics of installed skills got no copycat signs; an
  author could be taken for the copy; "not adapted from" counted as "adapted from"; a new copy was told like a recommendation;
  one common name made a "possible fake"; warnings repeated between folders; refused requests were repeated at every digest; a
  private repository was called vanished; notifications named an empty topic; two kinds of findings had a wrong provenance;
  eight rules had no test. All fixed, with tests.
- **Audit round 2** (four FAIL; 1 high). All findings of round 1 were fixed; the new code had others. High: one pattern left in
  `places.py` was slow on hostile text; it is gone. Medium: an address given to a script (`uv run fetch.py https://...`) counted
  as a place to install from; `1. curl ...`, `git@other.example:a/b` for plugins and `<code>git clone ...` were missed; a copy
  read before its original was called different and never corrected; a told skill that gained points let a lower one count as
  better; `a/bc` was named when `a/b` was archived. Low: slow comparison with many candidates, a tool named like an owner taken
  for an origin, a notification that cut its caveat, no signs in `discover`. All fixed, with tests.
- **Audit round 3** (security PASS; the others FAIL, no high). Medium: the late warning about a copy did not reach you when you had
  installed the skill, nor for topics that come from your skills. It is now a step of its own (`watchlist.late`), and `check`
  lists such a skill under REVIEW. Low: the result line of `discover` named a copy as the best, a warning was repeated when a
  topic was added to the watchlist, `check` compared the same candidates for every skill, some rare command forms.
- **Audit round 4** (product and security PASS, low findings only): `check` missed a copy that names the original as its own
  source, looked that source up for every candidate, and showed the copy's address without the original's; two rare command
  forms. The architect: `check` was ten times slower with many candidates (medium), and late warnings had no limit per digest
  and named skills that were only counted before. All fixed, with tests.
- **Audit round 5** (architect PASS, one low finding): with the very same text at two addresses the late warning could call the
  original you have a copy. Fixed.
- **QA on the same code** (FAIL: two medium, both missing tests, the code was right): a better skill that waits to be read in full is
  told when it was read, and a blocked skill stays named once when its topic was muted for a while. Both have a test now, and
  a few more command forms (`<div>git clone ...`, `run:git clone ...`, `npm install git@...`) are read.
- **Last round:** four PASS on the same commit. The low findings that were cheap are fixed (`tar -z -x`, a sentence in the
  backlog); a few rules without a test of their own stay named in `audits/phase14/qa.json`.
- `scripts/check_readme.py --schedule` runs beside a schedule of your own: its real job gets another name.
- `scripts/export_public.sh` took the name some networks give every Mac ("Mac") for an identifier; it is left out now.

## Phase 13: `suggest` and the agent skill (2026-12-25)

- `suggest`, `digest --peek`, the setting `watch.from_skills`, `skills/skillmatchup/SKILL.md`, `scripts/prove_skill.py`,
  `gate --phase 13`. Version 0.1.1.
- **Audit round 1** (four FAIL, no high). The network question named only the new words, while a search covers the whole
  watchlist; an older yes to requests also covered new topics; a muted topic stayed muted after an approval, and the output
  looked like success; damaged settings brought back the topics of installed skills; the README promised more than the code
  does without `suggest`; the skill had no working way to replace, did not say how to get the search words and took "nothing
  new" for "nothing better known". Low: another spelling of the home folder, folder names in errors, links that appear
  during the look, no limit on folders, everyday words as topics, an empty folder name, slips that ended the questions, and
  gaps in the tests. All fixed, with tests.
- **Audit round 2** (architecture PASS; security, QA and product FAIL, one medium each). With only one service allowed earlier,
  declined words were still sent to it. After a finding was told, nothing named the folder and commit that adding or
  replacing needs; `watch list` does now. Low: snoozed topics missing from the word list, a crafted description that took
  long, the second name of the disk on macOS, and unclear messages. All fixed, with tests.
- **Audit round 3**: four PASS, with low findings only. Fixed, with tests: without a yes to requests new topics always wait
  muted, whether or not a service was allowed before; a copy whose `SKILL.md` was changed is no longer named; clearer
  messages. Security and QA confirmed the changes and left one low point each, on a declined topic that was on the watchlist
  already and on very long lists; both are fixed.
- `scripts/export_public.sh`: the public author's own address in git's settings is no private identifier any more; every
  other address still stops the export.

## Phase 12: the name skillmatchup and the first public release (2026-12-23)

- Renamed from SkillRadar: package, command, environment variables, state folder and its database, scheduled job,
  documents, examples, demo and pictures. No fallback to the old names: nobody had used an earlier version.
- MIT; author and copyright holder are the owner's GitHub name with GitHub's no-reply address.
- The README installs from the public address. The demo and the README check run that very command, answered by a clone.
- `gate --phase 12`: the former name, the license, the install command, all earlier phases.
- **Audit round 1** (four FAIL). High: the sandbox rule that hides other installed copies (with the eval's reference
  solutions) spelled the former name letter by letter, so the rename missed it; it is now made from the package name and
  tested with a second copy. Medium: the secret scan skipped the recorded Excel runs, which are published; three fuzz
  scripts were not renamed, and `ruff` failed because of them; three tests expected macOS wording on Linux; the check for
  the former name found itself; CONTRIBUTING asked contributors for a gate that only passes on the maintainer's Mac. Low:
  the export did not look into Word files and file names, its author filter was too wide, tool-call ids and local times
  were kept, no `.gitattributes`, five passages in the documents.
- **Audit round 2** (four PASS). Low, fixed afterwards: tests for the export's new checks, times in UTC in all exported
  live records, two passages in the documents.
- **First public CI run**: Linux and Windows passed with Python 3.11 to 3.14. On macOS with Homebrew's Python the sandbox
  kept Python from loading Homebrew's sqlite, so a right SQL answer scored 0. The library files (`.dylib`) of Homebrew are
  readable now when Python itself comes from there, nothing else.
- **PyPI** (2026-12-24): `.github/workflows/release.yml` builds, checks and publishes with Trusted Publishing, without a
  token. The packages hold the code only; before, the source package would have carried tests, recorded runs and audits.
  `hatch_build.py` gives the README full links there, `scripts/check_dist.py` looks into the packages. `src/` is unchanged
  since the tag `v0.1.0`. The README installs from PyPI first; the demo and the README check run both ways.

## Phase 11 — GitHub login and presentation

- **`auth` and `github.login`**: `GITHUB_TOKEN` or `GH_TOKEN` as before, and the login of `gh` once switched on (also for
  the scheduled job). Public repositories only; a refused token is said once and the run goes on without it.
- **Fixed**: with a token, the sharing of requests between topics looked at the limit of requests without one.
- **Fixed**: run from the home folder, every skill was read twice and reported as a duplicate of itself.
- README rewritten; its reference moved to docs/COMMANDS.md, SAFETY.md, EVALS.md and LIMITS.md. Demo recording, examples,
  community files, templates, CI on three systems with four Python versions.
- `scripts/check_readme.py` runs every README command from a clean clone.

**Audit loop 1** (four auditors, all FAIL; reports in the private audits): a repository that turned private but is still
listed by skills.sh was read with the login (now treated as not there); a refused login spent the hour's 60 requests on
the first topics (now checked first); searches fetched with a login were not found offline without one; `npx skills add`
in the home folder lost its source; the README left out what an eval sends, that the demo used a login, and that trading
and crypto have no eval tasks. All fixed with tests, and the small findings too. Found besides: the public export gave
every recorded run the same id, so its own gate failed; its own tests are now run and recorded (`prove_export.py`).

**Audit loop 2** (all FAIL): the refusal of private repositories also hit the update check of a skill you installed from
one, as an invented 404 (now "a private repository is not read", and the docs say so); two lock files in the home folder
that name different sources could suggest another author's skill (now only evidence decides); the README did not say how
to switch on the check for new versions. Fixed, with the small findings: limits of a request repeated without the login
are kept apart, long tokens are accepted, `auth` gives advice that fits the reason, CI also runs on a branch `main`.

**Audit loop 3** (architect PASS): `eval run` asked only the first time before it sent skills to Anthropic (now every
time, unless `--yes`); the README did not say that evals run without a sandbox on Linux and Windows; the export took a
repository called `home` for a home folder; a fork reinstalled from another source still counted as an edit of the
first one. Fixed, with the small findings.

**Audit loop 4** (architect and security PASS): on Linux and Windows an eval of a coding, security, automation or data
skill used the plan although it can never reach a decision there (`eval run` now warns first, `check` no longer suggests
it, README and LIMITS say so); `gate --phase all` still meant phase 10, and phase 11 passed with a skipped pip-audit.
Fixed, with the small findings.

**Audit loop 5** (on `a2c4663`): all four auditors PASS, low findings only. After it only documents, the export script and
tests were changed; the program in `src/` is the audited one. What stays open is in [LIMITS](LIMITS.md).

## Phase 10 — interest watchlist

- **`watch add | list | remove | mute | unmute | snooze`**: topics to hear about even when you have no skill for them.
  Saved interests of phase 9 are the same list. New built-in topics `trading` and `crypto` (coins, not cryptography).
- **First its best skill, then only news**: newly listed or changed, and above
  the published threshold. For a topic on the watchlist this replaces the list of up to five new candidates
  of phase 9. What was told is remembered by content.
- **Every finding**: link, why, pros, cons, risks, install commands. Its files are read and scanned in full first.
- **Topic fit** (0-10) next to the static score: without it a security skill was the "best" one for trading (seen live).
- **Audit loop 1** (four auditors, all FAIL): 8 high and 10 medium findings, fixed with regression tests. The main ones:
  files that were never read were not named as a risk; only the first of several findings was read in full; old skills
  were called newly listed after a failed search, and really new ones could be lost (a failed search, a small quota, a
  repository opened late, junk among the new hits); "none good enough" was said before everything was read; `check` and
  the digest named different best skills. Each hit is now judged new or old once, when it is first listed. Open, low: a
  skill whose folder moved while the new folder could not be read may stay listed at both addresses.
- **Audit loop 2** (four fresh auditors, all FAIL) and a failed live proof: 3 high, 9 medium and 9 low findings, fixed
  with regression tests. The main ones: the second live run announced a better skill of the backlog, so now only new and
  changed skills are news and `watch list` shows the best so far; two folders whose names differ in one special
  character shared one download folder, so a clean skill could speak for a dangerous one; nothing is told before it was
  read as far as possible; a risen star count made an old repository "new"; new skills were lost after days with errors
  or without quota; with a skill of your own, one that beats it goes first; `watch list` promises only what is set up.
- **Audit loop 3** (four fresh auditors, all FAIL): 1 high, 5 medium and 11 low findings, fixed with regression tests.
  The main ones: files whose names differ only in upper/lower case overwrite each other on most Macs, so a clean one
  could hide a dangerous one from the scan (blocked now); days without a connection settled a half-read skill; an old
  folder counted as new when skills.sh began to list it; the digest, `watch list` and `check` now share one rule for the
  best skill, and say when yours is better. Open, low: skills downloaded by an older version under a name with capitals
  or special characters show topic fit 0 until they are read again.
- **Audit loop 4** (four fresh auditors): the best skill was never read again once the searches stopped listing it, so a
  deleted or now dangerous one stayed recommended; the printed install commands were refused when you had a skill in a
  folder of the same name; with cron, or a job that is not active, the next step named was wrong; a refused `watch snooze`
  still added the topic; a new skill in an old repository that was opened later was never told; when two topics share a skill, its new version was compared with yours by the old score;
  links with blanks could not be clicked in `watch list` and `check`.
- **Audit loop 5** (four fresh auditors): with two overlapping topics an old skill was announced as changed because the
  other topic had seen it change long ago; a new skill first read by a manual `discover` was lost when the next digest had
  no connection; a repository that moved up into a list that is no longer cut off counted as new; of two folders of one
  name only one was read again; a new skill listed at two addresses was lost when it had to wait for the next digest; `schedule --status` promised runs that a missing job cannot make.
- **Audit loop 6** (four fresh auditors): the number of search hits read was wrong, even negative, when GitHub's quota ran
  out; a run without a connection counted as a look; news that had waited could be told without being read again; the
  notification left out a topic; commands of an older digest pinned newer files under the old commit (refused now); with
  `github.content=api` a later change of a skill with several files was not told unless it was the best one; with
  20 topics on the list no other one could be muted (muted ones do not count now).
- **Audit loop 7** (four fresh auditors): all four PASS, no high or medium finding. Open, low:
  - a new skill that the scan blocked for a script and whose script alone was fixed later is shown in `watch list`, but not
    announced; with `github.content=api` it stays blocked until a manual `discover`;
  - if GitHub's quota ends in the middle of a look, a skill that turned dangerous and was also hit by a second custom topic
    can be told with its older, clean scan; `trust add` lists the dangerous files before it pins anything;
  - `trust add` with the command of an older digest pins newer files under the old commit when the new commit could not be
    looked up; when it refuses, the current command is not always in `check` or the newest digest (the commit is named);
  - after a run with little quota `schedule --status` can give two different numbers of unread search hits;
  - a change is missed when skills.sh and GitHub write a repository name in different case and the one that lists it
    switches on that very day, or when the digest could not be written on the day a skill was first read;
  - two rules of the watchlist have no test of their own (the code is right).
- After loop 7: the gate cut a test's name at its first space and so missed five passing tests of P10.2; it reads the
  whole name now. The list of tests and the criteria are unchanged.

## Phase 9 — the core loop: discover, watch, prove, notify

- **Discover** by category or by your own words, `--mine`, saved interests; exact commit and link on every candidate;
  COVERED / PARTIAL / MISSING; resumes after GitHub's hourly limit; optional api.github.com-only mode.
- **Watch**: `schedule --install --daily|--weekly`, `--status`, `--run-now`, `--uninstall` on macOS and Windows.
- **Notify**: one macOS notification per changed digest, quiet hours, optional email/webhook (off by default).
- **Eval packs**: docs, coding, security, design, automation (21 tasks) next to the Excel suites.
- **Audit loop 1** (four auditors, all FAIL): 2 high and 21 medium findings, fixed with regression tests. The main ones:
  incomplete downloads could be pinned and installed; email/webhook text carried local paths and skill lines; a failed
  `claude` call counted as a wrong answer and could produce a REPLACE; status hid checks that could not run; a skill
  that fits two topics kept only one topic's result; five pack tasks were too lenient or unclear.
- **Audit loop 2** (four fresh auditors): the main fixes: files, file list and commit always describe one version; a daily
  job really looks every day; the digest never contradicts `discover` about "scores higher"; a security block ends when
  the flagged file is clean; links, submodules and cut-off lists make a copy incomplete; saved topics reach `check`,
  with the commands for a first install (`plan --manual-decision INSTALL`); heavy output files are graded in a process
  with limits; topics can be typed as a sentence; a draft left behind by a failed `claude` call is never scored; nine
  stated task rules that no check covered are checked now.
- **Audit loop 3** (four fresh auditors): the main fixes: the process that grades files never imports from the current
  folder (before, a skill's own `json.py` could run outside the sandbox if you stood in its folder; found and fixed
  before any release); the sources of installed skills are re-read wherever they rank; files that are not UTF-8 stay
  byte for byte; a security block holds until every file was read; `check` compares again after an install; the next
  step after WORTH TESTING always exists; `eval report` finds the installed skill's label.
- **Audit loop 4** (four fresh auditors): no high in architecture, security or product. Main fixes: an eval decision is
  about two skill versions, not about the labels or the folder you typed; sources `discover` never listed are read too,
  and followed when their repository moves them; the digest says when a topic could not be read, and compares again
  after an install; the consent notice names folder paths too (it is asked again).
- **Audit loop 5** (security PASS). Main fixes: a skill's source survives a folder move, also there and back; every
  search hit gets its turn in the daily job; lock entries that name only the repository; a new upstream version with
  serious scan findings is a REVIEW, never an UPDATE; `--allow-upstream-check` works without any other consent.
  A verdict counts only while its report still says so (a run folder used twice kept an old REPLACE); `eval run` refuses
  a folder that already holds a run.
- **Audit loop 6**. Main fixes: another skill with the same folder name is never taken for a move, nor does it pass on a
  security block; two copies in one repository are one source; a SKILL.md at the top of a repository works; an answer is
  qualified while search hits are unread; only what a skill says about itself counts as "deprecated"; printing an old
  eval report never overrules a newer eval; a failed change of the schedule keeps the old one.
- **Audit loop 7**. Main fixes: when one of two copies in a repository moves ahead, that is the update; a clean skill never
  gets the block of a deleted neighbour; the `--limit` hint always leads further, and "NONE" says what was not read; a
  "Deprecated" list entry or section is no statement about the skill; data and automation evals count for each other.
- **Found live**: one candidate with 671 files used up GitHub's whole hour. With `github.content=api` every SKILL.md is
  now read first and the other files after that, smallest skill first.
- **Audit loop 8**. Main fixes: one explicit rule says which copy of a skill in a repository is newer, so an older one is
  never offered as an update; a skill that was already known never gets a neighbour's block; what earlier runs read
  counts in the answer of `discover`; news about a project skill is said once; data and automation skills, which
  share their eval tasks, need the same capabilities (before, a candidate that failed the SQL task could get REPLACE
  when the run was filed under automation); a REPLACE that a newer run ended, or that `check` will not use, is said.
- **Audit loop 9** (QA PASS): 1 high fixed before any release: installed with `uv tool install`, SkillRadar's own files,
  with the reference solutions of the eval tasks, lay next to the Python of the sandbox, so a skill under test could read
  them and win a REPLACE. They are not readable there any more. The recorded evals ran from a checkout, where they never
  were. Also: usual ways to write a deprecation notice are recognised again; one record of which version each folder
  of a repository held, and since when, decides which folders are copies of a skill and which copy is newer (three rounds
  of special cases are gone; checked in 400 random histories).
- **Audit loop 10** (security PASS): a variant of your skill for another app in the same repository is neither a new
  candidate nor an update; a run cannot be filed under a category its tasks do not measure; the command printed for "N
  more" lists them all, also after online digests; of a Python installation the sandbox reads only Python's own parts.
  The record of folders now follows one that moves, vanishes or comes back, and the versions are put in order from all
  folders together, dates last (checked in 1,200 random histories with moves, deletions, renamed branches and missed
  runs); a newer copy is read right after its source, also with little quota left.
- **Audit loop 11**: the skill you replaced, and a candidate you evaluated, are never news again (also under a topic in
  your own words); another skill in a new folder of the same name is not taken for a move; for your own words, hits
  without them in their name are read too, and `discover` says how many it left out; a scan warning follows a copy of the
  flagged skill, also when the original goes (900 random histories: no warning lost).
- **Audit loop 12**: what you confirmed or pinned for a copy comes before a lock file (after a replacement, SkillRadar no
  longer asks you to go back to the old skill); a lock entry counts only for the folder it describes, not for every skill
  of that name. The newest comparison of two versions counts, whichever of them was the current one. A folder that turned
  into a link no longer hides the updates of its whole repository, and an upgrade does not announce old candidates again.
  A run Claude refused is not scored. A candidate that was only edited is called changed, not new.
  A copy of a skill with serious scan findings carries the warning also while the original is still there.
- **Audit loop 13**: each folder's source is remembered, so updating one of two copies or editing a skill you replaced
  does not lose or mix up its source. `provenance --confirm` outlives a fork and counts for identical copies. State from
  earlier versions (announced candidates, swapped comparisons) is carried over. Changed line ends (git on Windows) or
  blank lines are no news. A scan warning follows to every copy that got new files SkillRadar could not read, also when
  that copy was clean before, and not to one that only stood beside it.
- **Audit loop 14**: every installed folder's source is remembered in the database, also one you confirmed, pinned or that
  was known by identical content: after an edit of yours the skill's own original is no "new candidate", and an eval of
  it still counts. A fork next to the skill a lock file lists keeps its own source. Two versions of a skill are told
  apart in the digest. A file at the very path that was flagged is never cleared unread. `plan` and `apply` refuse a
  report that a newer eval of the same two versions has overruled.
- **Audit loop 15**: a proven REPLACE is still named after you edited or updated the skill (run the eval again), an
  update counts as not evaluated, and what is remembered about a folder follows a rename and a rollback and never
  passes to another skill or out of an ambiguous match. A development version of loop 13 kept this in `sources.json`,
  which is not read any more: repeat `provenance --confirm` for a skill you edited if you ran that one.
- **Audit loop 16**: once you ran the eval again for the version you have now, its result is what counts and the note
  about the older version is gone. `check` also shows evals without a winner from before your edit. What is remembered
  follows skills inside a retired folder, too.
- **Audit loop 17**: a copy that holds the flagged scripts by a symbolic link or submodule is warned about too; the
  newest eval is the one that RAN last, also after an old report was printed again; SkillRadar's folder is readable by
  you only; two folders that swap names keep their sources. `check` shows every eval that `discover` counts.
- **Audit loop 18**: a remembered project folder that a background job may not list no longer stops the digest; a
  backup put back keeps the source you confirmed. What is measured on the files of the evaluated skills is kept with
  the run (`static.json`), so a report made after a skill changed is still about the versions that ran, for any
  `--current`. Every command in the README can be pasted into zsh, the default shell of macOS.
- **Audit loop 19**: an eval copies each skill once at its start and runs every trial from that copy, so a skill that
  changes meanwhile cannot mix two versions in one result. A proven better skill is also announced when the
  background job may not read the folder of the run. Runs made before `static.json` existed keep the
  report they have once a skill changed.
- **Audit loop 20**: only the eval of the newest version of a candidate counts, and `check` says when its folder no
  longer holds the version that won. Skills that a background job may not read are named in the status, and
  `schedule --install` warns about them.
- **Audit loop 21**: skills that a run may not read count as they were when last seen, not as uninstalled or changed.
  Two skills whose source names only their common repository are two candidates.
- **Audit loop 22**: a skill with one unreadable file is still scanned in what can be read. One unreadable folder no
  longer stops the news about new candidates, unless it is one of your own skills folders that was never read; then the
  status says so. An eval in which claude failed never overrules one that worked. Copies managed by an app are not told
  to take a version that was never evaluated. Skills of one repository are told apart by name.
- **Audit loop 23**: a first eval in which claude failed leaves the candidate "not yet evaluated". A folder that may be
  listed but not entered no longer stops `check` and the digest. A danger told while a file could not be read is not
  told twice. What was measured on a removed skill is deleted with it.
- **Audit loop 24**: all four audits passed. Small issues they found, not fixed yet:
  - `check` shows a failed eval as a plain INCONCLUSIVE once you edited the skill, and that can hide an older real
    result. Its note "gave no result: run it again" stays after a newer version of the candidate was evaluated.
  - `plan`, `apply` and `discover` still accept a REPLACE of a candidate version that a newer, losing version overtook.
    `check` and the digest do not.
  - A newer version evaluated from another folder without `--source` is not linked to the older win.
  - `eval report` can say that an earlier eval "still counts" although its report is gone, or was made later.
  - While a file of a skill may not be read: identical copies are counted one by one, and in rare orders of events a
    danger that came back, a replaced binary, or a finding whose digest could not be written is told only later, or
    only by `check`. An `<org>` folder of the desktop app that may be listed but not entered is not mentioned.
- **Windows** (found by CI): workbooks were read in text mode, links were followed, consoles without UTF-8 crashed, and
  apply/digest had no lock. All fixed.

## Phase 7 — skills that separate, one-command UX, local digest

- **Harder suite:** H07–H12 added (approximate-match commission tiers, messy number text, flattening merged cells
  without subtotals, growing an Excel table, error-free formulas, sorting rows that hold formulas): each with a
  reference (1.0), a realistic naive solution (< 1.0, definite failure), alternative correct outputs (1.0) and wrong
  outputs (< 1.0). Evaluator: approximate VLOOKUP/MATCH/LOOKUP on ascending numeric ranges (else unsupported),
  XLOOKUP next-smaller/larger, lazy XLOOKUP `if_not_found` (QA2-9), omitted lookup arguments, INT (QA2-8), N, IFNA.
- **Live run with a weaker model:** `evals/excel/runs/phase7-haiku` — the same three pinned skills (tree hashes of
  `phase6-live`) × all 12 tasks × 3 sandboxed trials, haiku, 108/108 runs ok. **Ceiling:** every skill 1.0 on
  every task in every trial; 0/12 tasks separate them (any-trial and beyond-noise measures); decisions
  INCONCLUSIVE. Two checker false negatives were found by inspecting this run and fixed before scoring (H03 now
  compares region labels as displayed, so a live `='Q1 Sales'!A2` counts; `N()` evaluated) — recorded scoring kept
  in `results.recorded.json`, every output hash verified. The phase-6 run re-scores identically.
- **Separation reporting:** reports now give, next to "any difference in some trial", the stricter "separates
  beyond trial noise" count (≥ 3 paired trials, |mean diff| ≥ 0.05 and > 2 SE) and a Refused column (P4-2);
  `eval run` prints how many runs were not scored.
- **`skillradar check`** (start here): one read-only, network-free report with UPDATE / REPLACE / REMOVE-OLD /
  REVIEW / KEEP actions, links and exact commands, plus a NOT CHECKED list. **`skillradar retire`**: REMOVE-OLD as a
  dry-run plan → quarantine → byte-identical rollback; app-managed copies refused.
- **Digest:** `update_available` events; `--notify` (one local notification, only on change); "could not check"
  notes printed once per change; macOS `schedule` writes a launchd agent running `digest --offline --notify`
  (`--online` to use consented services; `--install` never overwrites a different agent file).
- **Lows fixed:** QA2-8, QA2-9, P4-2, P2-2 (RUBRIC.md labels the security score advisory), P2-3 (a manual-override
  plan says `--accept-manual-override` and `apply` refuses before asking), P2-4 (a pin voided by an edit says the
  files changed since pinning). **Not fixed (reason):** OFFSET (array semantics), date-text coercion QA2-10/QA3-6 and
  SUM(B:B) circularity QA2-7 stay `unsupported` (INCONCLUSIVE, never wrong); S3-1 sandbox descendants and S3-2
  metadata oracle (need a process-group/launchd job design and an SBPL change with its own escape tests); P2-7
  quoting guidance (docs only).
- **Personal paths:** every tracked text file (recorded runs, agent transcripts, demo output) had real user-home
  paths and an org folder name; replaced by `~` / `%USERPROFILE%` / `<org>` / `<user>`. The gate (P7.7) now fails on
  any real home path in a tracked text file, and the demo redacts its own output. Recorded evidence still passes
  replay (P2.4b, P6.8, P7.2). **Git history is not rewritten** (no force-push): earlier commits still contain these
  paths; rewriting a private repo's history is the user's call.

### Phase 7 audit loop 1 (Security PASS, Product PASS, QA FAIL, Architect FAIL) - all findings fixed

- Q7-1/A7-4: the recorded demo was from phase-6 code -> re-recorded at final code; new gate check P7.9a requires
  the recorded demo to show `skillradar check`.
- A7-1 (high)/A7-2: the digest fingerprint hashed display text (fetch time, aging static score), so an unchanged
  update or candidate re-appended and re-notified -> fingerprint = kind + key + content payload. One-time effect:
  events already recorded under the old fingerprint are shown once more after upgrading.
- A7-3/S7-2: `check` printed in-place REPLACE/UPDATE commands for app-managed copies, and the retire guard could be
  bypassed by another spelling of the path -> one containment guard (`inventory.app_managed_root`, case-folded on
  macOS/Windows) in `retire`, `plan` and `apply`; `check` gives "install into your own skills folder" guidance.
- S7-1: printed commands are `shlex`-quoted (folder names and frontmatter names are author-controlled).
- S7-3: control characters are stripped from notifications, a failing notifier is not fatal, and changes are
  recorded before notifying.
- A7-5/P7-3: `check` and the digest share one source rule (provenance, else `metadata.source`) and one upstream
  lookup; an installed skill's own upstream is no longer a "new candidate".
- A7-6: rolling back a replace whose installed copy was later retired names the plan to roll back first.
- Q7-2/Q7-3: H07 now changes every rate in the probe; H08 accepts any percent format (re-scored, no change).
- P7-1/P7-2/P7-4..7: `check --json`; commands printed with the invocation you used and without inline prose
  (`how:` line); UPDATE says "differs (usually newer)"; reasons cut at a word; synced copies name the app;
  known URL/category filled in.

### Phase 7 audit loop 2 (Security PASS, QA PASS, Architect PASS, Product FAIL) - all findings fixed

- P7-L2-1 (high): printed commands said bare `skillradar`, which is not on PATH under `uv run` -> `invoke.prog()`
  detects the working invocation (installed shim / activated venv / `uv run [--project <repo>]` / `python -m`) and
  `cli.main` rewrites every printed `skillradar <cmd>` (check, plan/apply/retire text, errors, digest file).
- P7-L2-2 (high): suggested eval commands crashed at `eval report` (label `current` vs default `current_xlsx`) and
  would score non-Excel skills on the Excel suite -> `eval report ... --current current --category <cat>`; eval
  commands only for categories with an eval suite; recorded decisions only count for the skill's own category.
- S7-L2-1: control characters in names/paths are escaped in `check` and the digest file; no command is printed
  for a name that contains them.
- S7-L2-2/A7-L2-1: `plan --name` must be a plain folder name; the final install target is guarded in `plan` and again
  in `apply`. S7-L2-3: all of `~/.claude/plugins` is app-managed. S7-L2-4: the guard compares NFC + case-folded paths.
- A7-L2-2: after following an UPDATE, the installed tree's trust pin (or an exact upstream match) is its source, so
  the upstream is "up to date", not a "new candidate". A7-L2-3: plans store absolute paths.
- P7-L2-3: symlinked skill folders are listed under NOT CHECKED. P7-L2-4: every KEEP line has what / where / who /
  source; the header gives names and distinct versions. P7-L2-5: `/tree/` URLs get a correct `git clone` hint.
- Q7-L2-1: approximate VLOOKUP/MATCH/LOOKUP ignore trailing blank cells and handle plain ASCII ascending text
  (case-insensitive); other text stays unsupported (Excel's collation). Two classic wrong lookups (missing exact
  flag on ids, unanchored rates range) now score as wrong. Q7-L2-2: H08 accepts any digit-placeholder percent
  format. phase7-haiku re-scored: no change.

## Phase 8 — release prep

- **What changes for users:** rollback refuses an order that would put things back wrong and names the plan to
  roll back first (`roll back <plan> first`); folders a rollback must move out of the way (empty folders, the
  parents an install created) are set aside under `quarantine/<plan>.work/`, never deleted; apply moves each
  folder with one atomic rename, so SkillRadar's home must be on the same volume as the skills folder (it
  refuses before changing anything otherwise); apply, rollback and digest share one lock; a plan applies once.
- Fixed every open phase-7 medium, each with a named regression test (tests/test_phase8.py, gate P8.1):
  P7-R-1 (UPDATE `plan` gets `--category` from the fetched upstream when the name matches no category),
  S7-V-1 (candidate file names escaped; `trust add` / `plan` refuse names with control/invisible characters),
  S7-V-2 (provenance ambiguity hint: no command for such a path), S7-V-3 (NOT CHECKED symlink names escaped),
  Q7-V-1 (XLOOKUP: no 255-character limit; if_not_found replaces only #N/A), A7-V-1 (identical copies share one
  source in `check` and the digest; REMOVE-OLD keeps the copy with the source), A7-V-2 (exact-content source is
  saved, so an upstream change is an UPDATE, not a new candidate).
- Fixed the phase-7 lows: P7-R-2 (no local folder as a REPLACE link), S7-V-4 (hygiene / scan / retire output
  escaped), A7-V-3 (`eval report` Next line uses the working invocation and points at `check` / `trust add`),
  A7-V-4 (`check` REVIEW skips candidates identical to an installed copy), A7-V-5 (README source order),
  P7-V-2 (digest better_candidate only for a still-installed copy, with a pointer to `check`).
- Every printed sequence is pasted and run in tests (P8.2): UPDATE (category name and other name), REPLACE
  (after `eval run` + `eval report`), REMOVE-OLD, and the untrusted `trust add` hint.
- Release documents: README Install (run verbatim by `scripts/demo.sh` in a clean clone, via `uv tool install .`)
  and Limits; SECURITY.md; CONTRIBUTING setup; docs/LICENSE_DECISION.md (the MIT file is a placeholder: owner's
  decision); docs/NAMES.md (re-checked 2026-12-22 incl. PyPI; recommendation `skillmatchup`); docs/PUBLISH_PLAN.md
  and `scripts/export_public.sh` (fresh one-commit export, scanned; nothing published).
- Older lows still open, unchanged: OFFSET and structured table references unsupported (INCONCLUSIVE, never
  wrong); QA2-7/QA2-10/QA3-6, S3-1/S3-2, P2-7 (see their phase entries).

### Final product re-audit - PASS (one medium, three lows); fixed

- **Medium:** P8-D-1 the recorded demo predated the latest code (P5.1 / P8.3 / P8.6 / P8.7): re-recorded at
  the final code.
- **Lows:** P8-D-2 `apply` on an already applied (or rolled back) plan refuses in one line before showing the
  plan or asking; P8-D-3 a restore that sets an empty folder aside says so; P8-D-4 this changelog gains the
  Phase 8 criteria entry and the user-facing summary above.

### Final security re-audit (on loops 7-13) - PASS (one medium, one low); fixed

- **Medium:** S8-D-1 the record of folders an install created was never retired, and matched folders by path
  only, so a much later rollback of an unrelated plan could set aside an empty folder tree YOU had since made at
  that path (moved into quarantine, never deleted). The record now holds each created folder's identity; only
  that very folder is ever set aside, and the record is retired once every folder in it is dealt with.
- **Low:** S8-D-2 an install refused by the same-volume / permission check had already created the target's
  parent folders while saying "nothing was changed": the check now runs before any folder is created.

### Final audit loop 13 (architect re-check of loops 11-12) - PASS (one medium, one low); fixed

- **Medium:** A8-J-1 a folder an install created, left in place because another open plan needed it, was never
  tidied once that plan was rolled back (an empty `pack/` that was not there at the start blocked a later
  install named `pack`). After every successful rollback, the created folders of plans already fully rolled back
  are tidied too. `evals/fuzz/rollback_any_order.py` now also fails on such leftovers: seeds 1-3, 1,800 chains
  (381 runnable), 0 leftovers (the previous code: 27 on seed 2), 2 correct refusals.
- **Low:** A8-J-2 every set-aside folder gets a fresh name, so an interrupted restore whose place reappears with
  a .DS_Store cannot collide with its earlier set-aside.
- The auditor's own fuzz (any order, interrupts at os.rename/os.mkdir/commit, full byte+name tree comparison):
  2,602 runnable chains, 0 data loss, 0 wrong content, 0 refusals that changed files, 0 stuck; only A8-J-1.

### QA loop 8 - PASS (six mediums, two lows); all fixed

- **Mediums:** Q8-E-1 reversed ranges (`SUM(B13:B2)`) read as Excel reads them (they were empty, so a correct H01
  or T01 output failed); Q8-E-2 a number criterion is compared as a number (COUNTIF against `=1/3` found nothing);
  Q8-E-3 a one-cell range as criteria is that cell's value, a larger one is Unsupported; Q8-E-4 a RELATIVE
  defined name (no `$`) is Unsupported and T10 requires `Inputs!$B$1` (a relative TaxRate scored 1.0 although
  Excel computes 0 tax); Q8-E-5 single-cell array formulas (`t="array"`) are formulas and evaluate, multi-cell
  ones are Unsupported; Q8-E-6 gate G0.2 runs plain `ruff check` on the whole repository, as the frozen criterion
  says (the fuzz reproducers had 47 lint errors that `ruff check src tests` did not see; now clean).
- **Lows:** Q8-E-7 criterion "<>" is the complement of "="; Q8-E-8 a negative INDEX gives #VALUE!, and new tests
  kill the sheet-scoped-name, quoted/dotted sheet-name, SUBTOTAL 100/112 and K_SE=2.1 mutants. Still open (low):
  the pooled-sd `/sqrt(2)` vs `/2` and `(n == 0 and diff == 0)` mutants.

### Final audit loop 12 (narrow re-check of the A8-H-1 fix) - architect FAIL (A8-I-1 high, introduced by that fix); fixed

- **High:** A8-I-1 the new "set aside the folders an install created" step could move a folder that another
  still-open plan needed as the parent of its restore place (install pack/a creating pack/, then a retire of
  your pack/x, rolled back in the allowed order install-first): the retire then failed for ever. It now skips any
  folder that contains an open plan's place, and a restore recreates a missing parent folder before its move.
- **Low:** A8-I-2 an interrupted set-aside resumes on the next `rollback` of that plan.
- New reproducer `evals/fuzz/rollback_any_order.py` (written by the auditor: random rollback orders, refused plans
  retried, user skills added mid-chain): seeds 1-3, 1,800 chains (381 runnable), 2 "stuck" - both the correct
  refusal (a new skill of yours now sits where a retired one would be restored); the previous code: 4 on seed 2.

### Final audit loop 11 - architect PASS (one medium, fixed)

- **Medium:** A8-H-1 a newest-first rollback of a retire was refused when a later install had created nested
  parent folders inside the retired place (pack/x/) or Finder had written pack/.DS_Store. An install now records
  the parent folders it creates (before creating them) and its rollback sets them aside again, deepest first,
  while they hold nothing but empty folders and .DS_Store; and a place holding only that is set aside (never
  deleted) before a restore. The nested fuzz gained a pack/x/deep target and random .DS_Store writes: seeds 1, 5,
  9 - 4,500 chains (1,615 runnable), 0 bad. The auditor's own extended fuzz (3-4 plan chains, 8 spellings incl.
  NFD, firmlink, a symlinked folder above the root, random orders, interrupts + resume): 3,089 runnable chains,
  0 data loss, 0 wrong end states, 0 refusals that changed files; its only failures were this case.

### Final audit loop 10 - architect FAIL (A8-G-1 high); fixed where plans are made

- **High:** A8-G-1 a nested skill reached through a symlinked skill folder (skills/pack -> ~/code/pack, a linked
  checkout) escaped the overlap guard; once the real folder was quarantined the link dangled and the old spelling
  could not be traced. Plans now record paths inside their REAL parent folder (symlinks followed when the plan is
  made; a symlinked skill folder itself is still refused), so the journal names the place itself; the overlap
  rule keys containing folders by the folder they really are.
- **Medium:** A8-G-2 an empty folder left where an original belongs (created by a later install's parents) no
  longer blocks restoring it: it is set aside in the plan's work folder (never deleted).
- **Low:** A8-G-3 `--current skills/PACK` for the folder `pack` keeps the on-disk name through apply+rollback.
- New reproducer `evals/fuzz/rollback_nested_chains.py` (random 2-3 plan chains of retire/REPLACE/install on
  pack, pack/sub, pack/a; real, symlinked-checkout and other-case spellings; checks out-of-order refusal with
  nothing changed and an exact byte-and-name restore newest first): seeds 1-3, 4,500 chains (1,776 runnable),
  0 bad; the previous code: 242 bad of 576 runnable on seed 1.

### Final audit loop 9 - architect FAIL (A8-F-1 high), QA PASS (loop 7, five mediums); all fixed

- **High:** A8-F-1 the newer-plan rollback guard only compared the SAME folder, so plans on nested skills
  (`pack/` and `pack/sub/`, both inventory entries) could be rolled back out of order, reporting success while the
  original `sub/` was left in quarantine (or a foreign `sub/` left behind). The guard now refuses when either folder
  contains the other. (The auditor's 3- and 4-plan same-folder chain fuzz, 14,121 chains, and its interruption
  fuzz found nothing else.)
- **QA mediums:** Q8-D-1 formula-pattern checks normalise spelling (own-sheet qualifier, spaces, quoted sheet
  names) so `=SUM(Sales!B2:B11)` / `=SUBTOTAL(9, B2:B11)` / `=B5*'Inputs'!$B$1` pass like their plain forms;
  Q8-D-2 SUBTOTAL over rows a Table's filter hid is Unsupported; Q8-D-3 SUMIF/SUMIFS/SUMPRODUCT compare range
  shapes (rows x columns): Excel's #VALUE! or Unsupported, never a sum over mismatched shapes; Q8-D-4 criteria text
  Excel reads as a number/date ("50%", "1/1/2020", "1,000", "$5") is Unsupported; Q8-D-5 a sheet-scoped defined
  name wins on its own sheet (and is Unsupported elsewhere).
- **QA lows:** Q8-D-6 criterion "=" matches only empty cells; Q8-D-7 invalid SUBTOTAL numbers give #VALUE!;
  Q8-D-8 IF("") gives #VALUE!; Q8-D-9 tests now kill the `>`/`>=`, `<=`/`<`, K_SE=1.5, unpaired-records,
  current-side unsupported/env-blocked mutants and cover time/duration cells and nested SUBTOTAL. Still open
  (low): the pooled-sd `/sqrt(2)` vs `/2` and `(n == 0 and diff == 0)` mutants survive (equivalent on every
  reachable input the auditor found, not proven equivalent).

### Final audit loop 8 - architect FAIL (A8-E-1 high); fixed at the root

- **High:** A8-E-1 an NFC and an NFD spelling of one non-ASCII skill folder (e.g. `résumé` typed vs pasted) got
  two keys, the same bug class as A8-C-1/A8-D-1. Instead of normalising spelling after spelling, an EXISTING
  folder is now keyed by its own identity (device, inode), which no spelling changes; a missing one by its
  nearest existing ancestor's identity plus NFD-normalised, case-folded names. A fuzz of every 2-plan chain
  (REPLACE / install / retire) x 7 spellings (NFC, NFD, symlinked root, parent case, firmlink, `..`, /var vs
  /private/var) x both orders: 245 chains, 0 out-of-order rollbacks accepted (the previous code: 48).
- **Low:** A8-E-2 case sensitivity is judged on an entry inside the folder's own volume (a case-sensitive volume
  mounted under a case-insensitive one was judged by the outer one); unknown counts as case-insensitive, which can
  only cause a refusal.

### Final audit loop 7 - architect FAIL (A8-D-1 high); fixed

- **High:** A8-D-1 the loop-6 folder key still compared the PARENT path as spelled, so `~/.claude/Skills` vs
  `~/.claude/skills` (default case-insensitive APFS) or a `/System/Volumes/Data/...` firmlink spelling let an
  out-of-order rollback succeed and close the journal with the candidate installed. Folders are now keyed by the
  identity (device, inode) of their nearest existing ancestor plus the remaining names, case-folded on a
  case-insensitive volume. (Those two tests skip on a volume without such aliases.)
- **Low:** A8-D-2 the rollback backstop only considers plans that touched the same folder (it wrongly refused
  after a hand edit when an identical copy elsewhere had been retired).

### Final audit loop 6 - architect FAIL (A8-C-1 high); fixed

- **High:** A8-C-1 chained-plan detection compared folder paths as spelled, so behind a symlinked skills root
  (or /tmp vs /private/tmp) an out-of-order rollback was accepted and left the wrong skill installed (no byte
  deleted). Every rollback comparison now uses one key per folder: the real path of its parent plus its name,
  case-folded on a case-insensitive volume; as a backstop, rollback never files away a folder holding what another
  open plan moved (security S8-C-1, medium, the same defect; security verdict PASS).
- **Medium:** A8-C-2 an out-of-order rollback is refused even when the folder is empty now (retire -> install ->
  retire chain).
- **QA (PASS) mediums, fixed:** Q8-C-1 real date/time cells are Unsupported (they were read as non-numbers:
  MAX gave 0, VLOOKUP #N/A); Q8-C-2 unary `+` leaves its value unchanged as in Excel (`=+IFERROR(...,"Not
  found")` was #VALUE!); Q8-C-3 SUBTOTAL of any form over rows an AutoFilter hid is Unsupported. Low: Q8-C-4
  tests now kill the 2*SE-threshold and one-sided-unsupported decision-rule mutants.
- **Product (PASS):** P8-C-1 (medium) on a machine with no installed skills the gate's P3.5 now says what to do
  and CONTRIBUTING states the need (the frozen criterion, a report on a real inventory, is unchanged); P8-C-2
  (low) the README says the quickstart's `gate --phase 2` is expected to FAIL (phase 2's superseded verdicts).
  Note: during this audit the product auditor ran `digest --allow-upstream-check` against a fake home, which sent
  two GET requests to api.github.com for fictitious repositories (404); no user data or skill names were sent.
- **Low:** A8-C-3 rollback of a candidate byte-identical to the installed skill works; A8-C-4 `inventory` and
  the eval baseline facts use the same source rule as `check` and the digest.

### Final audit loop 5 (on the battery code) - architect FAIL, security PASS, product FAIL; all fixed

- **High:** A8-B-1 / S8-B-1 rolling back two chained REPLACE plans oldest-first reported success but left a
  rolled-back candidate installed (the original moved into quarantine); a pre-existing gap - rollback never
  checked that the folder it moves aside is what its plan installed. Now it refuses with "roll back <newer plan>
  first" and nothing changed. P8-B-1 one test read this machine's own Claude Desktop skill, so the suite (and the
  public export's gate) failed everywhere else; it now uses fixture skills, and G0.1 runs pytest with an EMPTY
  home so any such test fails in the gate.
- **Medium:** A8-B-2 rollback after you removed the installed copy restores your original; A8-B-3 an interrupt
  right after the final install rename leaves a journaled, rollback-able install; A8-B-4 a double fault during
  undo is finished by rollback (the original is recognised by its hash); A8-B-5 `check` and the digest read
  lock-file sources live (a removed lock entry stops counting); S8-B-2 SkillRadar's staging and set-aside folders
  live in `quarantine/<plan>.work`, apart from any skill name (a skill named `staging` failed).
- **Low:** A8-B-6 the archived-upstream check uses the same source rule as updates; P8-B-2 `apply` with no
  terminal says to re-run with --yes; P8-B-3 `trust add` / `eval run --skill` on a missing folder say so first;
  P8-B-4 nested gate failures show the innermost hint whole.
- QA (PASS) mediums, fixed: Q8-B-1 a blank criteria cell, Q8-B-2 SUBTOTAL over nested SUBTOTAL cells or (10x)
  over hidden rows, Q8-B-3 date text such as "1 Jan 2020" are Unsupported (INCONCLUSIVE), never a definite wrong
  value. Lows: Q8-B-4 tests now kill the n<3 and "total must be higher" decision-rule mutants; Q8-B-5 ordinary
  function arguments are tested to resume after an error.

### Release battery (2026-12-21) - every verified high/medium fixed, with a regression test each

Five parallel parts (static/coverage/mutation, red team, fuzz, chaos/performance, E2E/compat/docs) on 969e20a.
Every listed test fails (or hangs) on the old code and passes now; all are in gate P8.1.
- **High:** B4-1 a permission-denied or cross-volume move made `shutil.move` copy-then-delete the user's skill in
  place (copy kept in quarantine, rollback stuck). Moves are now one atomic `os.rename`, checked first (same
  volume, writable): refused before anything changes. B1-1 / B5-1 the owner's home path in an audit record
  (redacted; the recorder redacts).
- **Medium (apply/rollback):** B4-3 the install is copied into a staging folder in quarantine, journaled, then
  renamed into place, so a kill at any point leaves a journal rollback understands; B4-2 / B4-4 rollback decides
  every step before moving anything (a modified or missing quarantine copy is refused with nothing changed) and
  can finish an interrupted rollback; B4-7 one lock per SkillRadar home for apply, rollback and digest.
- **Medium (network/state):** B2-2 / B4-5 an invalid upstream URL, a read timeout, a reset or a truncated body is
  "could not check", never a crash; B4-6 / B3-7 a non-JSON response is never cached, an unreadable cache entry
  is a miss, decisions.json and the cache are written atomically and a damaged one is a one-line error.
- **Medium (input robustness):** B3-2 the frontmatter split is linear (identical results on 800k random inputs;
  a 100 KB SKILL.md used to hang `check`); B3-3 scanner line numbers are linear (a 6 KB PNG took 6 minutes);
  B3-6 one unreadable file no longer stops inventory/check/digest; B3-4 a malformed output zip is one run's
  status, never a lost eval matrix; B3-5 the inflated-output cap is 5 MB (was 200 MB, about 19 GB of memory).
- **Medium (evaluator):** B3-1 an error inside an IFERROR/IFNA/IF/function argument resumes at that argument's
  end (`IFERROR(1/0-1/0,0)` was #DIV/0!). Lows B3-8..B3-11: overflow is #NUM!, 0^0 #NUM!, COUNT/COUNTA with
  error arguments as documented; uncertain criteria, collation and date-text coercion are Unsupported; a very
  long dependency chain is Unsupported, never a scored failure. Recorded runs replay identically.
- **Medium (red team / UX):** B2-1 a candidate's own `metadata.source` is never its upstream; B5-2 the export
  redacts Claude Desktop org/user ids (and P8.6 checks); B5-3 ordinary mistakes are one-line errors; B1-2..B1-4
  tests now kill the surviving mutants (pin by every byte, rollback hash check, retire apply-time app check).
- **Low, fixed:** B2-3 / B2-6 escaped notes and messages; B2-5 trust pins exactly the content listed; B2-7
  macOS persistence and keychain/token reads flagged; B1-5 more secret formats; B1-7 evaluate_cell tested; B3-12
  / B3-13 bad lock files and transcript lines skipped; B3-15 BOM; B3-16 canonical lower-cases first; B3-17 bad
  report.json; B4-8 / B4-9 interrupted eval runs, damaged DB, Ctrl-C: one line; B4-10 latest confirmation wins;
  B4-13 relative `--claude`; B5-5..B5-10 clone hint, URL check, schedule removal, exit codes, option help,
  actionable messages, honest demo verdict.
- **Low, open:** B1-6 CLI commands leave SQLite connections to process exit (ResourceWarnings only); B4-11
  `hygiene` duplicate detection is pairwise (4.5 s at 300 skills, 121 s at 3000); B4-12 the scan is not cached
  (a 46 MB skill makes `check` ~60 s); B3-16 a repo sub-folder literally named `tree`/`blob` can canonicalise
  differently twice (URL text is ambiguous); Windows has no apply/digest lock.

### Phase 8 final audit (loop 4, all four PASS) - mediums fixed under the owner's release-battery approval

- Medium: S8-F-1 / A8-F-2 the ambiguity marker is per normalised CONTENT (`ambiguous:<norm hash>`), so a copy,
  a moved folder, a whitespace-only edit or a revert can no longer let a fork become the exact source; A8-F-1
  `stored()` reads the user's own confirmation first, and for the same content an automatic or unconfirmed row
  never overwrites a confirmed one (a plain `provenance` run no longer erases `provenance --confirm`); P8-F-1
  ambiguous content is never decided by a y/N about one of the identical upstreams.
- Low: P8-F-2 / A8-F-3 `provenance` lists every identical upstream with its `--confirm` command; Q8-F-1 /
  Q8-F-2 tests now guard the single-upstream decline and provenance/check agreement; P8-F-3 README clone line.

### Phase 8 audit loop 3 (all four PASS) - every finding fixed in fix loop 3 (the last of 3)

- Medium: A8-L3-1 / S8-L3-1 ambiguity is remembered per content: once a copy is identical to more than one
  non-declined upstream (seen by `check`, the digest or `provenance`), no exact match is auto-accepted for that
  content again; a stale fork can no longer become the source after the real upstream moves on, and `provenance`
  no longer saves the first of two identical upstreams. Only `provenance --confirm` (saved as 'user') gives it a
  source. The marker is an unconfirmed provenance row with a reserved URL (no schema change). Phase 7's
  test_exact_match_source_respects_declines_and_ambiguity now expects "unknown until confirmed" after the fork's
  row disappears (stricter; same intent). Q8-L3-1 XLOOKUP with a 2-D lookup_array, or a return array running the
  other way, is #VALUE! (a 2-D return array is Unsupported), never a value.
- Low: Q8-L3-2 main() flushes stdout inside the BrokenPipe handler (deterministic test); Q8-L3-3 an empty-cell
  XLOOKUP if_not_found is blank ("" in text); S8-L3-2 a URL with control/bidi characters is never echoed into a
  trust hint (placeholder instead); S8-L3-3 non-ASCII file names in a skill to pin are refused (lookalikes);
  P8-L3-1 G0.5 says phases 5-8/all need it, CONTRIBUTING says green needs `--online`; P8-L3-2 the export refuses
  a folder inside a git work tree, and PUBLISH_PLAN steps 4-5 describe a failed export and check the export is
  the folder itself.

### Phase 8 audit loop 2 (all four PASS) - every finding fixed in fix loop 2

- Medium: A8-L2-1 / S8-L2-1 a saved exact-match source is never re-pointed to a different upstream: while any
  OTHER upstream is identical to the copy, the source is unknown (nothing deleted or re-saved), so neither a stale
  fork nor an attacker's copy can take over, and the real upstream's update counts again once the fork changes;
  S8-L2-2 `export_public.sh` resolves a relative destination against the caller, fails if redaction finds no
  records, and on any scan hit makes NO commit (no `.git`, an `EXPORT_FAILED.txt` marker); A8-L2-2 an export of
  an export still vouches for the demo (same rule as gate P5.1).
- Low: S8-L2-3 the export also removes session ids quoted inside records and Claude scratch-folder ids, and scans
  for them; S8-L2-4 names with non-ASCII spaces, U+2800, or leading/trailing blanks are refused for review/pinning;
  Q8-L2-1 VLOOKUP col_index_num < 1 is #VALUE! (#REF! only past the table); P8-L2-1 `eval report` without a run
  explains instead of a traceback; P8-L2-2 apply's trust hint uses the plan's https source; P8-L2-3 `check | head`
  exits quietly; A8-L2-3 README says Python 3.11+.
- Gate P8.6 now runs the export with a relative destination and checks that a failed export does not look finished.

### Phase 8 audit loop 1 (all four PASS) - every finding fixed in fix loop 1

- Medium: S8-1 a saved exact-match source is re-checked against today's identical upstreams (a fork or a changed
  first-seen copy can no longer pose as the upstream); Q8-1 TRUE/FALSE lookup keys match logical cells (approximate
  match on them is Unsupported); Q8-2 XLOOKUP if_not_found that refers to an empty cell is 0 (omitted stays #N/A);
  A8-1 the export's commit vouches for the demo commit's code, so the export's own gate P5.1 passes; A8-2 the
  publish plan's rename step is a new phase (P8.5 requires the old name); P8-1 CONTRIBUTING adds the one-time
  `hygiene --out evals/machine/hygiene.json` step and nested gate checks show the deepest failing check.
- Low: S8-2 export blanks Claude session ids and the per-user temp-folder id (export only); S8-3 `audits/raw/` is
  not exported, and the export fails on any name of a locally installed skill that appears only in evidence;
  S8-4 escaping covers Unicode Cc/Cf/Zl/Zp/Co/Cn, tag characters, fillers and variation selectors; Q8-3 the paste
  tests assert the change after `apply`; A8-3 digest better_candidate uses check's category rule; A8-4
  update_available is keyed by content; A8-5 check REVIEW skips every installed skill's upstream; P8-2 the demo
  shows the whole check report; P8-3 the plan's trust hint uses its https source and the README lists every
  placeholder; P8-4 the publish plan says "the private development repository".
- `scripts/record_audit.py` names raw files by phase and refuses to overwrite: phase 7's loop 1-5 records had
  overwritten phases 1-5's raw files of the same name (the originals are in git history).

### Phase 7 final verification (audit loop 4, no fix loops left): Security PASS, QA PASS, Architect PASS, Product FAIL

- FIXED after the final verification (bounded fix approved by the user): P7-V-1. `eval run` records each
  contestant's https upstream (`--source LABEL=https://...`, else the user's https trust pin, else exactly one
  discovered candidate with the same normalised SKILL.md, else its https `metadata.source`); `check` prints
  `trust add --source` only with an https URL, else the placeholder `<https URL of X>`, never a local path.
  Regression: `test_printed_replace_sequence_runs_end_to_end` pastes the printed trust add -> plan -> apply ->
  rollback after a real `eval run` + `eval report`. Product re-verified in a fresh context (audit loop 5).
- Product re-verification (audit loop 5, fresh context): PASS. P7-V-1 confirmed fixed (eval run path and old
  recorded runs; pasted trust add -> plan -> apply -> rollback, original bytes restored). New, OPEN (not in the
  approved fix scope): P7-R-1 (medium) - an UPDATE `plan` line has no `--category` (and is refused) when the
  installed skill's name matches no category; P7-R-2 (low) - a REPLACE from an old recorded run with no known
  https upstream still shows the local candidate folder as its `link:`.
- (as found) high - P7-V-1: the REPLACE sequence `check` prints starts with `trust add ... --source <local folder>`;
  `eval run` records each contestant's local path as its source (cli.py `Contestant(label, p, str(p))`, copied
  into the decision's url by report.py), and `trust add` accepts only https/installed:/local: sources, so the
  printed line is refused. Workaround: run `trust add <folder> --source <the candidate's https URL>` yourself;
  plan/apply/rollback then work. Fix: let `eval run` record the candidate's https source, or print
  `--source <https URL of the candidate>` as a placeholder when the decision url is not https.
- OPEN, medium: S7-V-1..3 (candidate file names, provenance ambiguity hint and NOT CHECKED symlink names are shown
  with raw control characters), Q7-V-1 (a lookup key over 255 characters makes XLOOKUP return its if_not_found
  value), A7-V-1 (identical copies: check and digest may read the source from different copies; REMOVE-OLD may
  retire the copy holding the confirmed source), A7-V-2 (a source known only by exact content match is lost once
  upstream changes; the update shows as a new candidate).
- OPEN, low: S7-V-4, A7-V-3, A7-V-4, A7-V-5, P7-V-2.

### Phase 7 audit loop 3 (all four PASS) - remaining findings fixed in fix loop 3 (the last one allowed)

- A7-L3-1/P7-L3-1/S7-L3-2/A7-L3-4: the stdout rewriting layer doubled the invocation in the digest and touched user
  data/JSON -> removed; every command is built with `invoke.prog()` where it is written. A7-L3-3: a deleted
  working directory no longer crashes `prog()`.
- S7-L3-1: `provenance --confirm` / `trust add` hints are `shlex`-quoted. S7-L3-3/S7-L3-4: `safe()` also escapes
  bidi/zero-width characters and is used by `inventory` and `provenance` text output.
- A7-L3-2: the exact-match source fallback ignores declined matches and is "unknown" when several repos match; a
  candidate byte-identical to an installed copy is never a "new candidate".
- P7-L3-2: KEEP shows the copy REMOVE-OLD keeps. P7-L3-3: REPLACE commands start with `trust add` (folder taken
  from the run's meta.json). P7-L3-4: digest candidate lines name a runnable next step. P7-L3-5: the apply
  confirmation shows trust as it is now.
- Q7-L3-1: approximate text lookup with a trailing `""` text cell is unsupported (never a guessed value);
  Q7-L3-2: a lookup value over 255 characters gives `#VALUE!`. Recorded runs re-score identically.

## Phase 6 — architecture redesign (not loop-6 regex patching)

- **Deny by default.** `apply` refuses any candidate not pinned with `skillradar trust add` (tree hash + source +
  optional commit); `eval run` runs untrusted skills only in the macOS sandbox, otherwise refuses.
- **OS sandbox** (`sandbox.py`): `sandbox-exec` deny-default profile; the agent's only tool is the sandbox
  wrapper. Escape tests run the loop-5 payloads for real inside it (they execute but achieve nothing outside).
- **Scanner is advisory** everywhere it is shown; every file is listed as code-carrying in the plan.
- **Loop-5 mediums:** stale provenance rows committed away; ISBLANK/ISERROR/IS* evaluated and per-cell
  Unsupported propagates (INCONCLUSIVE, never wrong); download-then-run gaps closed; linear, bounded scanning
  and decompression budget.
- **Hard Excel suite** (`--suite hard`, H01–H06): each task has a reference (1.0) and a naive solution (< 1.0)
  proving it separates; tie/unsupported remain INCONCLUSIVE.
- `gate --phase 6` (also `all`) checks P6.1–P6.9 plus G0.1–G0.7 and the phase-6 auditors.
- **Not done / limits:** the live hard-suite run (P6.8, `evals/excel/runs/phase6-live`) hit a **ceiling** — all three
  skills scored 1.0 on all 6 tasks × 3 trials with sonnet, so the suite does not yet separate these skills (decisions
  INCONCLUSIVE); the claude CLI process itself is unsandboxed; the sandbox is macOS-only (elsewhere untrusted live eval is refused
  and pinned skills run unsandboxed).

### Phase-6 live run + bounded audit loop 4
- P6.8 recorded: `evals/excel/runs/phase6-live` — current_xlsx (installed desktop xlsx) vs paulrberg_spreadsheets @ cdc459c7 vs office_xlsx_manipulation @ 9c4c7d5c, all reviewed and pinned, 54 sandboxed sonnet runs, all `ok`. Every skill 1.0 on every task (ceiling): 0/6 discriminating tasks, both decisions INCONCLUSIVE. Efficiency only: tokens mean 47k / 67k / 42k, seconds mean 13.0 / 15.4 / 10.4.
- Runner bug found by the live run (54/54 `no_credential` twice): `child_env` forwarded every `CLAUDE_CODE_*`/`ANTHROPIC_*` variable, including a host Claude app session's id, messaging socket/token and proxy URL, so the CLI under test refused the user's login; and it dropped `USER`, which the CLI needs for the macOS keychain login. Now an explicit auth-variable list plus `USER`/`LOGNAME`.
- QA4-1 (high, regression from QA3-2): quoted date separators (`yyyy"-"mm"-"dd`) rejected → unwrapped. Product P4-1 (medium): refused runs now give INCONCLUSIVE before any KEEP branch.

### Phase-6 audit loop 3 → fixes (verified findings only)
- Product P3-1 (high): a skill refused at staging (link/special file) was scored 0 and could yield REPLACE → `eval run` refuses it up front (rc 2, `REFUSED <label>`), and refused runs (`unsafe_skill`, `untrusted`, `env_blocked`) are never scored and force INCONCLUSIVE.
- QA QA3-1 (high): H04 expression rule with an absolute row anchor (`$C$2>100000`) scored 1.0 → only a row-relative anchor counts. QA3-2 (high): number formats written as quoted/escaped literal text passed → only a quoted/escaped currency symbol or date separator is normalised. QA3-3 (high): arithmetic on `""` returned a number → `#VALUE!` (blank cells still 0).
- Mediums: fewer than 3 paired runs is never REPLACE (QA3-4); a hidden in-cell dropdown fails H04 (QA3-5).
- **P6.8 limitation (architect A3-1):** the gate checks a live run's internal consistency (layout, sandbox mode, CLI result records, replay of every recorded workbook, recomputed decisions) — it cannot prove offline that a claude CLI produced it. A committed `phase6-*` run must be reviewed in its commit like any other evidence.

### Phase-6 audit loop 2 → fixes (verified findings only)
- Security S2-1 (high): sandbox could read the user's terminals (`/dev/ttys*`, keystroke capture) → `/dev` narrowed to an allowlist, tty/pty/console denied; escape test `test_no_access_to_user_terminals`.
- Architect A2-1 (high): P6.8 accepted a hand-fabricated run → the gate now replays every recorded `out.xlsx` (ratio, per-check, hash), requires the claude CLI result record (`type: result`, `usage` matching tokens) and `out.xlsx` for each ok run, and recomputes every decision from results.json (one per candidate).
- QA QA2-1..6 (high): INDEX row/col 0 and 2-D row-only, PRODUCT direct text / empty range, formula-to-blank cells (now 0, not blank), H04 extra/conflicting rules now fail (`no_other_rules_added`), H06 equivalent `$` currency formats accepted.
- Mediums fixed: guard wiring tested end-to-end (A2-2), staging refuses links (S2-2/A2-4), CLI project settings unwritable (A2-3), single paired run never REPLACE (QA2-11), phase-2 evidence says it ran unsandboxed before the sandbox existed (P2-1), zip-bomb outputs refused (S2-4), `''=cmd` refused (S2-3), DAYS/DATEDIF negative serials #NUM!, `[$-en-US]` locale tags.
- Not fixed (medium/low, recorded): XLOOKUP eager if_not_found error (QA2-9), date-text coercion #VALUE! (QA2-10), INT/OFFSET unsupported (QA2-8), SUM(B:B) circularity INCONCLUSIVE (QA2-7), RUBRIC.md label, manual-override prompt order, voided-pin hint, live-unobserved hook wording in README, sandbox tool limits (no pandas/uv/network) not stated to users.

### Phase-6 audit loop 1 → fixes (verified findings only)
- Security S1 (high): sandboxed code could read every same-user process's environment via `KERN_PROCARGS2`
  (505 processes, incl. `ANTHROPIC_*`): sysctl-read allowlist + `deny process-info*`; escape test added.
- Security S2 (high): a sandboxed `ln -s ~/secret out.xlsx` made the harness copy the secret into the run dir:
  O_NOFOLLOW snapshot, regular single-link files only; test for symlink and hard link.
- Security S3/Architect A6: apply re-hashes the installed copy against the pinned plan hash, undoes on mismatch.
- Security S4: trusted-unsandboxed trials re-verify the staged copy against a pin.
- Architect A1 (high): the P6.8 gate looked for `trialN/` instead of the harness's `tN/`; A2: it now also needs
  claude-cli runner + model, tree hashes, an ok run per skill, tokens/seconds, report.json, no REPLACE on a
  tie/unsupported (tests with harness-written runs). A3: `eval replay` uses the run's recorded task list.
- Architect A4: PreToolUse guard hook (offline-tested) as a second command filter; residual documented in T7.
- QA Q1–Q8 (5 high): correct variants (Excel's `yyyy-mm-dd;@`, split validation/CF ranges, expression CF rule,
  lowercase sheet names) scored wrong and wrong outputs (hardcoded B3, deleted labels, lost header styling,
  changed highlight colour) scored 1.0: checks fixed; fxeval gains VLOOKUP/MATCH/INDEX/XLOOKUP (exact),
  PRODUCT, DAYS, DATEDIF "d" and case-insensitive refs; regression tests for every reported variant.
  Q9: per-task tokens/seconds. Product P4: H02 prompt states the header names; H04 prompt states the fixed range.
- Product P1 (high): README pitch no longer says insecure candidates are blocked (the scan is advisory);
  committed phase-2 REPORT.md/report.json security lines relabelled ADVISORY (label only; scores unchanged);
  untrusted plans say "next: trust add", apply/eval denials print the exact `trust add` command first.

## Audit loop 4 → fixes (loop 5, FINAL: loop-4 findings only)

**Security strategy change: the scanner is fail-closed** instead of more regex patching. Every file's bytes are
scanned (binary assets through strings, PNG text chunks and zip entries; hidden shell lines in binaries are HIGH);
a bundled binary referenced from a shell/interpreter/install context is HIGH; download-then-run is detected
line-by-line in any split/pipe/env/here-string form (linear time — the loop-4 backtracking regexes were removed);
raw and continuation-joined findings are merged keeping the highest severity. The plan never says a file is
"verified-inert" and marks a blocked candidate BLOCKED. On the owner's real machine the blocked set is unchanged
(3 installed skills: oversize zip, tar.gz, persistence); 0 of 6 fetched candidates are blocked.

- Architect: a removed lock/metadata source is superseded even when content is unchanged; the digest prunes only
  conditions that no longer hold (a candidate leaving the top-5 display is not re-announced); discrimination is
  per (task, trial) and env_blocked sides are "not measurable"; README/docstring say INCONCLUSIVE for a tie.
- QA: ROUND never crashes (bounded decimal context; ArithmeticError typed); inf/nan → #NUM!; locale/percent/
  currency text → Unsupported; typed error cells propagate; T01/T04/T05/T06-Summary have no-extra-cells boxes and
  every task has `no_extra_sheets`; T03/T07 behavioural probes run on every row with several perturbations.
  Recorded runs re-scored: 0 ratio changes.
- Product: report headline and ranking use comparable totals (unknown facts excluded for every contestant, shown
  as "/N"); facts auto-fill also matches local-path runs (by current upstream or identical SKILL.md content) and
  carries evidence links; static parts link the local SKILL.md; a report-backed plan must name `--current`;
  provenance lists the path for duplicate names; demo prints the decision lines.
- Low: the digest status file lives in SKILLRADAR_HOME (with a marker) and never touches files next to `--out`.

## Audit loop 3 → fixes (loop 4, bounded: loop-3 findings only)

**Record correction - SkillSync.** Phase 0 and the loop-1–3 final reports said the SkillSync desktop app was
"UNVERIFIED / not found". That was wrong: it exists (github.com/tomaszboloz/SkillSync, Tauri v2/Rust, upstream
tracking + pre-update snapshots + rollback). PHASE0.md and ARCHITECTURE.md now cite it. SkillRadar still does not
duplicate it (no upstream sync, no GUI).

**Evals cannot separate the skills - said explicitly.** Both recorded runs score every contestant 1.0 on every task
and trial: 0 of 10 tasks discriminate. A tie is now **INCONCLUSIVE** (was KEEP) and can never become REPLACE; each
report has a "Can these tasks separate the skills?" section. No new tasks were added in loop 4 (no scope expansion);
until a discriminating suite exists, no eval can justify REPLACE. The recorded outputs were re-scored under the
stricter loop-4 checks: 0 ratio changes, output hashes verified. ~~`skill_hashes.json` was captured when each run was
recorded (T05 at its live re-record in loop 2), not re-derived later.~~ **CORRECTED in loop 5 — that sentence was
false**: `skill_hashes.json` was rewritten at the loop-2 T05 re-record; the other 9 tasks were recorded when the
candidate trees hashed differently (see the loop-2 note below and each run's `RECORDING_NOTE.md`, now shown in
REPORT.md).

- Security: magic-byte "inert" files must also be non-text and carry no embedded zip; OOXML must contain no code
  entries (polyglots are now scanned/listed/blocked); new download-then-run / process-substitution / scriptblock /
  sudo -E / multi-pipe rules, joined line continuations; G0.7 catches attribute access to network modules.
- Architect: env_blocked runs excluded from scoring (and force INCONCLUSIVE); digest upstream checks and discover
  baseline facts use only the *current* confirmed provenance (canonical URL); declined/superseded URLs never
  checked; `digest_state` pruned so a resolved-then-recurring event is reported again; demo runs the README gate
  step and README.md is part of the demo-code identity check.
- QA: every task with an input fixture checks the whole original workbook (headers, labels, inputs) is unchanged
  except the cells it must edit, and that nothing was written outside the allowed region; T06 requires a header;
  T03/T07 formulas are checked behaviourally (perturbed inputs); formula-evaluator Excel semantics: error
  propagation through `&`/comparisons, blank/number/text comparison order, 15-digit `&` text, `^` edge errors,
  half-up ROUND, SUMPRODUCT text as 0, strict numeric text, typed errors instead of Python exceptions.
- Product: discover no longer crashes on mixed known/unknown baselines; baseline scan evidence file; token
  efficiency is n/a with no candidates; `provenance --confirm` takes a path and refuses ambiguous names (never
  downgrades an exact match); any report-backed plan must target the evaluated current skill; manual override is
  labelled at apply time; digest says what it could not check (stderr + a status file; moved into SKILLRADAR_HOME in loop 5); hygiene body total is per
  unique skill; `eval report --facts` documented (auto-filled from discover, else n/a).

## Methodology notes
- `evals/excel/runs/phase2-live` was ABORTED: the python-only shell allow-list blocked `uv run`, which a
  candidate legitimately requires. Runner now allows `uv run` and reports `env_blocked` separately from
  quality failures. Canonical run: `phase2-canonical`.

## Audit loop 2 → fixes (2026-12-20)
Criteria were **not** changed or weakened; two gate checks became stricter (P5.1, SKIP handling).

- **Scanner / install / eval (Security H1–H3, M1, M3)**: `scan_dir` no longer skips `.venv`, `node_modules`,
  `__pycache__` or `.git` inside a candidate (self-scan exclusions only); inert binaries are verified by magic
  bytes; BOM-aware decoding (UTF-16/32) and NUL detection; symlinks are HIGH; new rules for `sh -c "$(curl …)"`,
  `| env bash`, `exec(urlopen(...).read())`. The plan lists every file that can carry code; `apply` copies only
  files in the plan. Regression tests for every PoC, incl. `eval run` returning 2 on a `.venv` payload.
- **Privacy (Security M2, Product M7, Security L1, Product M9)**: the digest's upstream check of installed skills
  needs its own consent (`digest --allow-upstream-check`); redirects are restricted to https allow-listed hosts
  and drop `Authorization` across hosts; G0.7 is AST-based; pip-audit runs only with `gate --online`.
- **Provenance (Architect M1, M2)**: a non-interactive run is "not asked", never a stored decline; lock/metadata
  sources are re-derived each run and win over stored matches.
- **Apply (Architect M4, Product M5, Architect L1)**: evidence-backed REPLACE must pass `--current` whose tree
  hash equals the report's hash of the evaluated current skill; the journal row is written before the move;
  a KEEP plan says "nothing to apply".
- **Discovery / digest (Product H1, H2, M2, M4, M6, M8, L1)**: SkillRadar's `scan.json`/skip list moved next to
  (not inside) the candidate dir, and the dir is re-materialised each fetch, so scores and tree hashes are
  stable across runs; candidate events are fingerprinted on content hash; REPLACE events are per candidate;
  the digest file is appended (dated), and events are marked emitted only after writing; local scan hits are
  labelled "local heuristic scan finding (not a published advisory)" with rule/file:line/excerpt, identical
  copies once. Discovery reports per-source errors and unfetched candidates. The installed baseline takes repo
  facts from its confirmed upstream or shows n/a (+ like-for-like totals). Token budget is per root, de-duplicated.
- **Eval tasks / evaluator (QA M1–M3, L2, L3)**: checks tightened so all 8 QA wrong workbooks fail (T01 header +
  no extra rows; T03/T07 formulas must reference their row's inputs; T04 names/header unchanged; T05 header, ids,
  customers; T08 DV/CF must cover new rows; T09 chart must be on the Sales sheet; T10 A5 item). Accepted valid
  variants: `0.0%;-0.0%`, a trailing Total row in T06, explicit `B2+…+B11` in T01. `fxeval`: wildcard/text
  comparison criteria and logical-vs-number comparisons are `Unsupported`; `^` is left-associative; errors
  inside ranges propagate; `IF("text")` is `#VALUE!`. A tie needs every paired run identical.
- **Evidence (Architect L2, L3, QA L4, L5, Product L2)**: P2.4 requires ≥2 trials in every (skill, task) and an
  installed + GitHub pair; `report` refuses to recommend from skills whose files changed since the eval, writes
  scans to `<run>/scans/<label>.json` and links them; the token column is labelled "incl. cache reads".
- **T05 re-recorded live** (`scripts/rerecord_task.py`, see `<run>/rerecorded.json`): its prompt now states the
  2-dp amount format, so the old recordings no longer answered the current prompt. `skill_hashes.json` now
  holds content-only hashes (the loop-1 hashes included SkillRadar's own `scan.json`; verified to be the only
  difference before re-hashing).
- **Demo / release gate (Architect M5, M6, QA M4)**: `scripts/demo.sh` clones HEAD into a temp dir with a fresh
  venv and records the commit; P5.1 requires that the recorded commit's code equals HEAD. In phase 5/all a SKIP
  is a FAIL.

## Audit loop 1 → fixes (2026-12-20)
Criteria in ACCEPTANCE.md were **not** changed or weakened. Code, tests, docs and recorded evidence changed:

- **Gate**: G0.1 always reported "0 passed" (`-q` + addopts `-q` = `-qq`, no summary). Pytest now runs with
  `-o addopts= -q -rA`; every phase check runs named test ids (no hard-coded passes); P1.4 resolves every
  THREAT_MODEL test id; P2.1 measures ≥3 families per task on reference results; P2.4b compares per-check
  results and output hashes, not only ratios; P5.1 reads a recorded timed demo.
- **Scanner (T1)**: oversize and unscannable files are HIGH findings (never skipped); rules widened for every
  auditor bypass PoC (pipe to `/bin/bash`/`python3 -`, download-then-exec, process substitution,
  `iex (iwr …)`, `exec(…b64decode(…))`, quoted `.ssh`/`.aws` segments, `id_*` keys, `.env`, `AWS_*`,
  install hooks, "ignore every previous instruction"). Quoted injection phrases (defensive docs) are MEDIUM.
- **Runner (T7)**: shell allow-list narrowed from any `uv run …` to `uv run [--with pkg] python …`; child
  environment is allow-listed (no `GITHUB_TOKEN`/`AWS_*`). Live smoke run after the change: Haiku, T09,
  status ok, 9/9 checks. Note: the recorded `phase2-*` runs used the earlier, broader allow-list.
- **Apply (T2)**: journal committed per step; a failed install moves the partial copy aside and restores the
  original (hash-verified); REPLACE plans must cite an eval report (`plan --report … --candidate-label …`),
  and the candidate must be hash-identical to what was evaluated; manual decisions need an explicit flag.
- **Decision rule**: a tie is now KEEP, as RUBRIC.md always said (code had returned INCONCLUSIVE). Noise
  threshold = max(2·SE of paired per-(task, trial) differences, pooled per-run sd) — never looser than before.
  Unsupported (un-evaluable) checks are excluded from the ratio, counted, and force INCONCLUSIVE.
- **Checks (P2.2)**: every checker of every task now has a negative fixture that makes exactly it fail
  (`src/skillradar/evals/negatives.py`, 87 cases). Stricter T08 (validation list + CF rule content), T09
  (categories must be Region), T06 (no unexpected/duplicate rows). Equivalent correct formulas accepted
  (T10 `=TaxRate*B5`, T01 `SUBTOTAL(9,…)`, T06 `SUMIFS`, both added to the safe evaluator).
- **Recorded evidence re-scored**: `phase2-canonical` and `phase2-haiku` were re-scored offline with the
  current checks (`scripts/rescore_run.py`; originals kept as `results.recorded.json`, all 120 output hashes
  verified). 0 ratio changes. The original T05 records predated the `date_display_format` check (10 vs 11
  checks); results.json now matches the replay exactly. Reports regenerated: decisions changed from
  INCONCLUSIVE to **KEEP** (tie rule above).
- **Discovery (P3.2/P3.3)**: GitHub repository search added as a second source; pool interleaves sources in
  each source's own order (not by installs), default 20; `--require-license` implemented; text output
  shows every rubric component with its evidence and a baseline row for the installed skill.
- **Inventory/hygiene**: Claude Desktop roots (`Claude-Data/<profile>/rpm`, `…/skills-plugin`) and Desktop
  session transcripts are scanned (41 → 276 skills on this machine); scanned/not-found roots are printed;
  "unused > 90 days" says "cannot determine" when transcripts are shorter than the window and is HIGH
  confidence only with ≥ 20 observed invocations.
- **Digest**: `eval report` upserts decisions into `SKILLRADAR_HOME/decisions.json`; `digest` refreshes
  discovery and upstream `archived` flags using only already-consented services (or cache), and emits
  unevaluated-candidate signals; schedule command uses the absolute interpreter path and `--home`.
- **Consent**: `eval run` states that full skill contents go to Anthropic and requires `--yes` (remembered).
- **Provenance**: declines are stored and never re-asked for the same content; exact/fuzzy/user matches are
  reused only while the content hash is unchanged.
- **Data model**: `eval_runs` is written by `eval report` (index; JSON stays the source of truth);
  candidate `content_hash`/`norm_hash` stored.
