# Limits

Read this before you rely on SkillMatchup.

- **Sandboxed live evals are macOS only** (`sandbox-exec`). Elsewhere a live eval of a skill you have not pinned is
  refused, and pinned skills run unsandboxed (labelled `trusted-unsandboxed`). Coding, security, automation and data
  evals can never reach a decision there: they are graded by running the code Claude writes, which needs the sandbox.
  `eval run` warns before it asks, and `check` suggests none for new
  candidates. A report made there may still advise another run: it would not decide either.
- **What was observed live, and what was not:** [evals/live/phase9](../evals/live/phase9/README.md) lists it per feature.
- **The evals have not yet proven any skill better.** See `evals/live/phase9/packs`: a pack without a recorded run there is not proven live.
- **Older Excel runs:** Both recorded live runs (Sonnet on 6 hard tasks,
  Haiku on 12) hit a ceiling: every skill scored 1.0 on every task, so every decision is INCONCLUSIVE and nothing
  is replaced. Trading, crypto, memory, finance and your own topics have no eval suite: static scores and "compare it yourself".
- **Design evals measure what has a right answer** (accessibility, tokens, contrast, table structure), not visual taste.
- **A copy that links to a flagged script folder** is warned about, except when the link itself is named like a picture
  or a document (`assets.png`). Review the files before you pin a skill, as always.
- **Without a login GitHub allows 60 requests an hour** ([with one](GITHUB_LOGIN.md) 5,000). A search over many topics can need several hours; SkillMatchup
  stops at the limit, says when to continue, and resumes from its cache.
- **Desktop notifications were tested on macOS only**, where they appear under the name "Script Editor". Linux uses
  `notify-send` if it is installed (not tested); Windows has none. The report file, email and webhook work without them.
- **Nothing is ever deleted automatically.** Removing or replacing a skill is always dry-run plan -> `apply`
  (moves the old copy to quarantine) -> `rollback`; SkillMatchup never empties the quarantine.
- `apply` only moves folders with one atomic rename: SkillMatchup's home (`~/.skillmatchup` or `SKILLMATCHUP_HOME`) must
  be on the same volume as your skills folder, and that folder must be writable; otherwise `apply` refuses before
  changing anything. One apply/rollback/digest runs at a time (a lock file).
- `hygiene` compares every pair of skills: about 5 s at 300 skills, 2 minutes at 3000.
- **`find` compares words, not meanings.** A skill that says "spreadsheet" where your goal says "excel" scores lower, one that
  only repeats the right words scores higher than it should, and a word with two meanings counts for both. Use the words such a skill would use, in English.
- **`find` reads the first hits, not all.** It reads 10 unless you say more (`--limit`), those with the most words of your goal
  in their name first. "Best match" means of what was read.
- **`find` cannot recognise names** of people, firms or projects in your goal. It leaves out addresses (also
  `monday.com`), paths, file names and long numbers and shows the words before it sends them. It cannot see where a path with
  blanks ends, so it can drop more than the path: put a path last. Without quotes it can miss a part of a path that does not
  start like one (`Tax 2025/plan.md` leaves "tax"), of a folder with a dot in its name (`~/Q3.2025 and more`), of a file name
  with blanks, what follows a blank in a web address, and a phone number or IP address with a `_` or a letter right before it.
  It does not recognise a short password or key, and it takes `node.js/express` for a web address and leaves it out. After `--allow-network` it does not ask again.
- **`find` can misread how you ask.** It drops words that only ask ("find me a ... skill"), and in rare cases one you meant
  ("show notes skill" searches "notes"). It shows the words first; if one is missing, name the task alone: `find "code review"`.
- **`suggest` knows a fixed list of topics** and reads three kinds of package lists. A field of work it does not know is not
  proposed; add it in your own words. A skill counts for a technology when its name or description mentions it.
- **The agent skill relies on your agent** to follow its instructions. It was tried with Claude Code only
  ([evals/live/phase13](../evals/live/phase13/README.md)); other agents can behave differently.
- **Warnings about copies and fakes are hints, not proof** ([WATCH.md](WATCH.md)). The names and install counts come from
  skills.sh and can be made up; texts are compared only with skills that were read; what a skill says about its origin is its
  own claim. A careful fake with its own text, a living repository and uneven counts gives no warning.
- **Installs from elsewhere are found in commands on one line**: `skills add`, `plugin marketplace add`, `gemini extensions
  install`, `git clone`, `gh repo clone`, npm, pnpm, yarn, bun, pip, pipx, uv, gem, cargo and brew, and downloads into a skills
  folder (data files such as `.json` and `.csv` do not count). Not read: plain sentences ("get it from our site"), other
  installers (deno, conda, `go install`), variables, a script that builds the command, and a `cd` on another line than the
  download. A link right after a package name (`npm install x https://...`) can be taken for a place to install from.
- **A topic is guessed from a skill's name**, for "test" also from its description. An unusual name can still land in the
  wrong topic; `watch mute` silences one.
- **The static scan is advisory.** A clean scan is not proof of safety; nothing is installed unless you reviewed
  and pinned it (`trust add`).
- **Update detection needs a known source** (confirmed provenance, `metadata.source`, your pin, or an identical
  upstream copy) and data from `discover`; `check` lists what it could not check. A source learned from an
  identical copy is never switched to another repository: if a different repository (say a stale fork) is
  identical to your copy, the source becomes unknown, and stays unknown for that content (an exact match can no
  longer pick between them, even after one changes) until you confirm one with `provenance --confirm`;
  `skillmatchup provenance` lists every identical upstream with the exact command for each.
- A skill you pin or install must use plain ASCII file names: names with invisible, blank-padded or non-ASCII
  (lookalike) characters are refused, because they can make one file look like another in the review list.
- The formula evaluator is a safe subset: unsupported formulas make a result INCONCLUSIVE, never wrong
  (structured table references and OFFSET are not supported).
- The development history is not published: it contains local home-folder paths. The public repository starts from
  a fresh, scanned export of a verified commit ([docs/PUBLISH_PLAN.md](PUBLISH_PLAN.md)).
- **The pictures are drawn, not photographed.** The demo, the report and the notification were made from recorded text of
  real runs (`scripts/record_demo.py`, `scripts/render_demo.py`). No screenshot of a real notification exists, so its look
  is approximate. That macOS shows the notification was checked in the system's own log.
- **The same skill installed from two repositories with identical text** (one in your home folder's lock file, one in the
  global one): unless `discover` read both, SkillMatchup keeps the older source, so a change in the newer one is not
  reported. `skillmatchup provenance --confirm` settles it.
- **Homebrew in an unusual folder** (accents or `^` in its path): Python's own libraries stay blocked in the sandbox, so
  SQL tasks cannot be graded there. `/opt/homebrew` and `/usr/local` work.
- **On Windows** write full paths instead of `~`, and put a command that is shown on several lines on one line.
