# Backlog

Found while using a release. Nothing is open.

## Fixed in 0.1.2

How each one works now: [docs/CHANGELOG.md](CHANGELOG.md), phase 14.

### 1. Skills in `.trash` count as installed

- **Seen (0.1.1):** `check`, `digest` and `suggest` read `~/.claude/skills/.trash`. Removed copies raise the installed
  count, support topic proposals and appear as REVIEW findings, twice when a live copy exists too.
- **Cause:** `SKIP_DIRS` in `src/skillmatchup/inventory.py` does not contain `.trash`.
- **Fix:** leave `.trash` out of every inventory scan. Nothing in it is moved or deleted.
- **Done when (met):** a test home with one live and one trashed skill gives one installed copy and no finding or topic from the
  trashed one; a live copy of the same skill is still reported; the first digest after the update does not announce the
  trashed copies as changes.

### 2. `sox-testing` counts as a coding skill

- **Seen (0.1.1):** `suggest` lists `sox-testing`, a finance audit skill, as evidence for the topic "coding".
- **Cause:** the name pattern of the category `coding` in `src/skillmatchup/gap.py` accepts any word that starts with
  "test". Word boundaries alone do not fix it, because "testing" is a whole word in that name: the context has to count.
- **Fix:** let "test" and "testing" count only with a sign of software next to them or in the description (code, unit, e2e,
  test-driven, debugging and the like), and not beside audit words (SOX, control, compliance).
- **Done when (met):** `sox-testing` is finance and not coding; `test-driven-development`, `testing-strategy`,
  `systematic-debugging` and `clerk-testing` still count as coding; `check` and `digest`, which use the same patterns, agree.

### 3. No warning about vanished or lookalike publishers

- **Seen (0.1.1):** a publisher whose repository answers 404 still has at least 20 skills listed on skills.sh, several with the
  names of well-known skills. The digest only says that a repository "could not be read".
- **Fix:** warn when a listed repository is gone, when a search hit carries the name of a much more installed skill from
  another publisher, and when the repository of a recommended skill is archived. Say it as a reason to look, not as proof.
- **Done when (met):** each of the three cases gives one plain warning with the link in the digest, and an unchanged warning is
  not repeated. `watch list` shows the signs of the best skill of a topic; a publisher that vanished is named in the digest,
  and in `check` when you have a skill of it.

### 4. A better find among the unread results is not announced

- **Seen (0.1.1, documented in WATCH.md):** the schedule reads older search results over time, but once a topic has a best
  skill, a better one found among them only appears in `watch list`. The user asked for alerts and gets none.
- **Fix:** an online digest announces once when the best skill of a topic is replaced by a higher-scoring one, whatever the age
  of the search result.
- **Done when (met):** a second look that reads a better, older result gives exactly one finding with its link, and a third look none.

## 0.1.3: low findings of the last audit round

All open. None gives a wrong result for a common goal; the full reports are `audits/raw/*-phase15-loop8.json`.

- **Private parts:** a phone number or IPv6 address between underscores (`_415-555-2671_`), and the first groups of an IPv6
  address right after a word and a colon, are not left out. `node.js/express` and `asp.net/c#` are left out as web addresses.
- **Words that only ask:** "hey, find me ...", "let's find ...", "have you got ..." and "who makes ..." leave a small word in the goal.
- **Words that belong to the goal:** "show notes skill", "top sellers report skill" and "help desk skill" lose their first word
  without saying so, and "migrate my skills" loses "skills".
- **Watching:** the topic offered for "a/b testing" is "testing".
