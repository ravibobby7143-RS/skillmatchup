# The daily / weekly watch

`skillmatchup schedule` runs the change-only digest for you. No change means no output, no file write and no
notification. It never installs, replaces or removes a skill.

| Command | What it does |
|---|---|
| `skillmatchup schedule` | prints the job it would create; changes nothing |
| `skillmatchup schedule --install --daily --at 09:00` | every day (local time) |
| `skillmatchup schedule --install --weekly --day mon --at 09:00` | once a week (the default) |
| `... --online` | also look for new and updated skills, only at services you already consented to; new versions of the skills you have (a changed SKILL.md; other files are not compared) need one more yes: run `skillmatchup digest --allow-upstream-check` once |
| `skillmatchup schedule --status` | installed? next run, last run, what happened, was it notified, any problem |
| `skillmatchup schedule --run-now` | start the installed job now and wait for the result |
| `skillmatchup schedule --uninstall` | remove the job; your digests stay |

Without `--online` the job sends nothing and **finds no new skills**: it only compares your skills with data `discover`
fetched before. To look for new and better skills, run `skillmatchup discover --mine --yes` once (your consent), then
install with `--online`. Each run reads up to 6 search hits per topic (24 with a
[GitHub login](GITHUB_LOGIN.md)), the ones never read first and then
the longest-unread ones, so a new skill can take a few runs to be reported (`schedule --status` says how many are still
waiting; `skillmatchup discover <topic> --limit 60` reads more at once). The job watches the skills of your user account;
for skills inside a project folder run `skillmatchup digest` there. A candidate that scores no higher than what you have is not
reported. Status also says when a check could not run, so "no change" never hides "could not look".

## Topics you have no skill for: the watchlist

`skillmatchup watch add trading --allow-network` puts a topic on the list and allows the requests (topic words go to
skills.sh and GitHub's search; never names of your skills). `watch list`, `remove`, `mute`, `unmute` and
`snooze <topic> --days 14` manage it; none of them uses the network.

- The first look tells the ONE best skill found so far, also when you already have a skill for the topic (it then says
  how yours compares). After that news is a skill that is newly listed or changed, and one that beats the best one told so
  far.
- "Read so far" is meant literally: a look reads about 6 search hits per topic. An older hit that is read later is
  told once if it ranks higher than the best one you were told ("better ... skill found"), otherwise never. The best one is read
  again at every online look, also when the searches no longer name it; if that was not possible for some days, its age is
  said. If you have a skill in a folder of the same name, the printed commands install the new one next to it.
  "None good enough" is said only after every hit was read.
- Before a skill is told all its text files are read and scanned (up to 40). With `github.content api` this counts
  against GitHub's 60 requests an hour, so with many topics a finding can come a few days later. A
  [GitHub login](GITHUB_LOGIN.md) raises that to 5,000.
- Warnings about the origin of a skill come with the finding, and for the best one also in `watch list`; see below.
- `mute` also silences a topic that is only watched because you have a skill for it.
- `skillmatchup suggest` proposes topics. After you approved some there, only the topics on your watchlist are searched, no
  longer those of the skills you have: the setting `watch.from_skills` is then off. `skillmatchup config set
  watch.from_skills on` turns it on again.

**Install the tool first** (`uv tool install skillmatchup`). The job runs the Python that `skillmatchup` itself runs on, so a
temporary `uvx` copy is refused, and on macOS so is a checkout in Desktop, Documents or Downloads (macOS does not let
background jobs read those folders).

## Copies, fakes and where a finding comes from

Every finding has a line `provenance:`. For a skill found online: the repository, whether its owner is a person or an
organization, since when it exists, the exact commit, the license and the day it was read. For an installed one: its source
and how that is known (you confirmed it, a lock file, the same content, its own claim), or that it is unknown.

For the topics on your watchlist a digest also tells, once each:

- **Publishers that cannot be found.** skills.sh keeps listing skills whose repository is gone. If they also have the names
  of far more installed skills (10 times as often, at least 1,000 installs), three or more, or one together with nearly
  equal install counts, the line says
  "possible fake publisher"; one such name alone is only "vanished". If you have a skill from it, the line says so, and
  `check` shows it under REVIEW.
- **Skills that install from elsewhere.** An instruction such as `npx skills add https://gitee.com/...` leads outside GitHub
  and the package registries, where nothing here can check who offers it. Such a skill is blocked and never recommended.

A recommended skill can carry a `WARNING:` (its text is nearly the same as a far more installed one and it does not say so;
its repository is gone) or a `note:` (another owner has a far more installed skill of that name; equal install counts; an
archived repository). One with a warning is recommended only when the next ones have one too; a newly listed one is told as
"possible copy or fake, look first", without the steps to install it. Topics of your installed skills get the same signs. A
skill you were told about before its original was read is named once more when the two turn out to be alike: for every
topic that is looked for, and for any skill you installed, which `check` then lists under REVIEW too. A
skill that names the original it is adapted from is quoted as saying so, its own claim, and is not called a fake.

These are reasons to look, not proof. The install counts come from skills.sh and are not checked. To settle a doubt, a digest
with network asks GitHub about at most 3 such publishers, each at most once in 30 days; their names come from skills.sh, not
from your computer.

## Missed runs

| The computer was | What happens |
|---|---|
| asleep at the scheduled time | the job starts when it wakes up (launchd / Task Scheduler do this) |
| off, or you were logged out | the job starts when you log in (macOS) or as soon as Task Scheduler can (Windows) |
| away for many days | ONE run, not one per missed day |

## macOS

A launchd agent, `~/Library/LaunchAgents/com.skillmatchup.digest.plist`. `--install` waits until launchd has really
started it once; if it cannot start, nothing stays installed. A file with that name that SkillMatchup did not write is
never touched.

## Windows

A Task Scheduler task named `SkillMatchupDigest`: it runs only while you are logged on (no password is stored), with
your normal rights, catches up when missed, also on battery. Same commands as above. To look at it or remove it by hand:

```powershell
schtasks /Query /TN SkillMatchupDigest /V /FO LIST
schtasks /Delete /TN SkillMatchupDigest /F
```

Limits on Windows: no desktop notification (read `digest.txt` in your SkillMatchup folder, or switch on the webhook or
email), and no sandbox, so live evals need skills you pinned.

## Linux and others

`skillmatchup schedule --daily --online` prints a crontab line to add yourself. Cron does not make up missed runs, and
SkillMatchup cannot see cron jobs: `watch list` counts one as set up once it ran online in the last 8 days.

## Notifications

macOS shows one notification per changed digest: the number of changes, the most important one, and its link or the
report path. It appears under the name "Script Editor" (SkillMatchup has no signed app of its own). Focus modes apply.

```bash
skillmatchup config set notify.quiet_hours 22:00-08:00
```

During quiet hours the digest is still written, and the status says "quiet hours".

`skillmatchup config set notify.enabled off` turns them off.

## Email and webhook (off by default)

Nothing is sent unless you give an address AND switch it on. Per change only this is sent: its kind, one sentence
built from names and counts, and an https link. No local paths, no skill contents. It does contain names of your skills.

| Setting | |
|---|---|
| `webhook.url`, `webhook.enabled on` | JSON POST; https only; redirects are not followed |
| `email.to`, `email.host`, `email.port`, `email.enabled on` | your own mail server; encrypted, or nothing is sent |
| `email.user`, `email.password_file` | login; the file must be readable by you alone (`chmod 600`) |

## Removing it by hand

Run `skillmatchup schedule --uninstall` BEFORE you uninstall SkillMatchup itself. If SkillMatchup is already gone, macOS keeps
a job that can no longer start; remove it with:

```bash
launchctl bootout gui/$(id -u)/com.skillmatchup.digest; rm ~/Library/LaunchAgents/com.skillmatchup.digest.plist
```
