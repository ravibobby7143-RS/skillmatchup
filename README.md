<div align="center">

# SkillMatchup

**Find an agent skill for what you want to do, and know when a better one exists. See the reasons before you change anything.**

[![CI](https://github.com/ravibobby7143-RS/skillmatchup/actions/workflows/ci.yml/badge.svg)](https://github.com/ravibobby7143-RS/skillmatchup/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab)](pyproject.toml)
[![macOS, Linux, Windows](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-555)](docs/LIMITS.md)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange)](docs/LIMITS.md)
[![Telemetry: none](https://img.shields.io/badge/telemetry-none-brightgreen)](docs/SAFETY.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Find a skill](#find-a-skill) · [Quickstart](#60-second-quickstart) · [Commands](#commands) · [Watchlist](#watchlist-trading-and-crypto) ·
[Safety](#safety-model) · [Limits](#limits) · [Docs](docs/README.md)

![SkillMatchup adds trading and crypto to a watchlist and reports the best skill it found for each](docs/assets/demo.gif)

</div>

<sub>Recorded from real commands on 2026-12-23. Typing and colours are added and waiting times shortened; the text is
[as recorded](evals/demo/recording.json). The run used the optional [GitHub login](docs/GITHUB_LOGIN.md): 24 search hits
read per topic instead of 6.</sub>

## Find a skill

Give your agent the skill, one line ([needs Node](https://nodejs.org/); [without it](#install)):

```bash
npx skills add ravibobby7143-RS/skillmatchup -g
```

Then ask: *"Find me a skill for extracting tables from PDFs."* Or in a terminal, with [uv](https://docs.astral.sh/uv/):

```bash
uvx skillmatchup@latest find "extract tables from pdf" --allow-network
```

<!-- find:begin (lines of evals/demo/find.json, a real run on 2026-12-26) -->
```text
SkillMatchup find: extract tables from pdf
Best match of 5 read (86.3/100): ...
what you have: pdf-merge is the closest, PARTIAL (extract MISSING, tables MISSING, pdf COVERED)

1. 86.3/100  alterlab-ieu/alterlab-academic-skills/skills/research-tools/alterlab-pdf-extract
   https://github.com/alterlab-ieu/alterlab-academic-skills/tree/main/skills/research-tools/alterlab-pdf-extract
   from: https://github.com/alterlab-ieu/alterlab-academic-skills (a person, repository since 2026-03-16, ...
   last update: 2026-11-04 (52 days ago); repository since 2026-03-16 (9 months ago)
   score: goal fit 40/40 + rubric 46.27/60 (scan 12/15, maintenance 9/12, short text 6.36/10, well-formed ...
   overlap: extract: COVERED (yours MISSING); tables: COVERED (yours MISSING); pdf: COVERED (yours COVERED)
   pros: covers extract, tables, pdf; maintenance 9/12 (last commit 2026-11-04); well-formed SKILL.md 8/10; ...
   cons: short text 6.36/10 (~2807 tokens vs median 1784); popularity 5.91/8 (stars=108 installs=68)
   scan: low: package-install in scripts/extract_to_table.py:154; low: package-install in ...
   tested: untested: no eval has compared it with your pdf-merge
...
blocked, not offered: henkisdabro/wookstar-claude-plugins/plugins/documents/skills/pdf-extract: security: 0 ...
WARNING: vanished publisher buruviqis88/agent-skills-kit, not offered: its repository cannot be found on ...
```
<!-- find:end -->

<sub>Shortened from [a real run](evals/demo/find.json) without a login. It found this in under a minute; your results will
differ.</sub>

It ranks by how well a skill covers your goal and by a [published rubric](docs/RUBRIC.md), not by stars. It installs nothing: you
pick one, look at its files, see a dry-run, and can undo it. Without `--allow-network` it shows the words it would send and asks.

## The problem

You installed an Excel skill months ago. A better one has appeared since, or yours was abandoned, and you find out by accident.
SkillMatchup looks for you, once a day or once a week, and stays silent when nothing changed:

- **Watch** any topic, also one you have no skill for. You get one notification when something is worth a look.
- **Compare** by a [published rubric](docs/RUBRIC.md): a link, why, pros, cons and risks on every finding.
- **Test** your skill against the candidate on the same tasks before you replace it (Excel, documents, coding, security,
  design, automation and data). Some of these [need macOS](#limits).
- **Undo** every change with one command. Nothing is ever deleted.

It runs on your computer: no account, no server, no telemetry.

## How it works

```mermaid
flowchart LR
    T["Your topics<br/>and installed skills"] --> S["Search<br/>skills.sh + GitHub"]
    S --> R["Read and scan<br/>every text file"]
    R --> K["Score 0-60<br/>pros, cons, risks"]
    K -->|"new or changed"| N["One notification<br/>+ report"]
    K -->|"nothing new"| Q["Silence"]
    N --> P["You review and pin"]
    P --> E["Eval: yours against<br/>the candidate"]
    P --> A["Dry-run, apply"]
    E --> A
    A --> B["Rollback any time"]
```

## 60-second quickstart

**In your agent:** install the skill as [above](#find-a-skill), then also ask *"Are any of my skills outdated?"* or *"Is there a
better skill for Excel?"* It changes a skill only after you approved it, saw the files and saw a dry-run, and it asks before it
downloads the command line below.

**In a terminal,** to keep it installed:

<!-- install:begin (scripts/demo.sh runs this block verbatim in a fresh clone) -->
```bash
uv tool install skillmatchup
skillmatchup check
```
<!-- install:end -->

`check` reads only: it lists what you have and what to do about it. `skillmatchup suggest` proposes topics to watch from your
skills and adds none without your yes. Or name one yourself with `skillmatchup watch add trading --allow-network` and run `skillmatchup digest`.
The first digest reads a few skills per topic and tells you the best one so far. That takes from one to a few minutes.

## Install

The [agent skill](skills/skillmatchup/SKILL.md) first, for Claude Code and
[other agents](https://github.com/vercel-labs/skills#supported-agents):

```bash
npx skills add ravibobby7143-RS/skillmatchup -g
```

The installer is Vercel's `skills` command; it sends anonymous usage data unless `DISABLE_TELEMETRY=1` is set. Without
Node, for Claude Code:

```bash
mkdir -p ~/.claude/skills/skillmatchup && curl -fsSL -o ~/.claude/skills/skillmatchup/SKILL.md https://raw.githubusercontent.com/ravibobby7143-RS/skillmatchup/main/skills/skillmatchup/SKILL.md
```

The command line, which the skill uses, is on [PyPI](https://pypi.org/project/skillmatchup/). Installing from GitHub
also needs git. uv downloads a suitable Python by itself; pipx must run on Python 3.11 or newer.

| Way | Command |
|---|---|
| uv (recommended) | `uv tool install skillmatchup` |
| Try it once, install nothing | `uvx skillmatchup check` |
| pipx | `pipx install skillmatchup` |
| From GitHub, the newest code | `uv tool install git+https://github.com/ravibobby7143-RS/skillmatchup` |
| From a clone, for development | `uv sync`, then `uv run skillmatchup check` |

If `skillmatchup` is not found afterwards, run `uv tool update-shell` and open a new terminal.

To remove it, take the schedule away first (`skillmatchup schedule --uninstall`), then the tool
(`uv tool uninstall skillmatchup`). Your skills and `~/.skillmatchup` stay.

## Commands

| Command | What it does |
|---|---|
| `skillmatchup find "<goal>"` | finds a skill for what you want to do and compares it with what you have; `--pick N` prints how to take one |
| `skillmatchup check` | one report: what to update, replace or remove, and how |
| `skillmatchup suggest` | proposes topics from your skills; `--projects <folder>` also looks at your projects, on this computer only |
| `skillmatchup watch add "<topic>"` | watches a topic; also `list`, `remove`, `mute`, `snooze` |
| `skillmatchup discover <topic>` | searches now and shows the ranking |
| `skillmatchup digest` | what changed since the last time, or nothing; `--peek` only shows, without network |
| `skillmatchup schedule` | runs the digest daily or weekly |
| `skillmatchup trust add <folder>` | pins the exact files you reviewed |
| `skillmatchup eval run` | your skill against a candidate, same tasks; sends both to Anthropic through your `claude` CLI, asks every time |
| `skillmatchup plan`, `apply`, `rollback` | dry-run, carry out, undo |
| `skillmatchup auth` | optional GitHub login: 5,000 requests an hour instead of 60 |

Every command: [docs/COMMANDS.md](docs/COMMANDS.md). All options: `skillmatchup <command> --help`.

## Watchlist: trading and crypto

Built-in topics are coding, finance, trading, crypto, excel, docs, security, design, automation, data and memory. Your
own words work too.

```bash
skillmatchup watch add trading --allow-network
```

The next ones are `skillmatchup watch add crypto` or `skillmatchup watch add "kubernetes helm"`. `skillmatchup watch list`
shows them all.

The first look tells the best skill found so far. After that you only hear about skills that were newly listed or
changed, or that beat the best one you were told, and only above a [fixed threshold](docs/RUBRIC.md). Too much of one topic? Pause it:

```bash
skillmatchup watch snooze trading --days 14
```

More: [examples/watchlist.md](examples/watchlist.md).

## Every day or every week

```bash
skillmatchup schedule --install --daily --online --at 09:00
```

`skillmatchup schedule --status` shows the next run and the last one. To stop it:

```bash
skillmatchup schedule --uninstall
```

For once a week use `--weekly --day mon`. The job runs through launchd on macOS and Task Scheduler on Windows; on Linux
the command prints a crontab line to add yourself. On macOS and Windows a run your computer slept
through is made up once; cron does not do that.

To also hear about new versions of the skills you already have, or that their repository was archived, say yes once.
`skillmatchup digest --allow-upstream-check`. This sends the repository names and folders of your installed skills to GitHub.

![macOS notification: SkillMatchup, 2 changes, best trading skill found](docs/assets/notification.png)

<sub>A drawing, not a screenshot. The text is that of the recorded run; no picture of a real notification was taken. macOS shows these notifications under the name
"Script Editor".</sub>

## What a digest finding looks like

From the recorded run (with a GitHub login), shortened ([full report](examples/digest-report.txt)):

| | Trading | Crypto |
|---|---|---|
| Best so far | [manifoldbt-backtester](https://github.com/tradermonty/claude-trading-skills/tree/main/plugins/backtesting/skills/manifoldbt-backtester) | [okx-defi](https://github.com/okx/onchainos-skills/tree/main/skills/okx-defi) |
| Score | 57 of 60, topic fit 10 of 10 | 60 of 60, topic fit 7.5 of 10 |
| Why | best of the 20 usable skills read so far | best of the 17 usable skills read so far |
| Pros | covers backtests, risk and market data; last commit 2026-12-19; 11,213 stars; MIT | covers coins, market data and wallets; last commit 2026-12-18; MIT |
| Cons | none found in its text | says nothing about risk |
| Risks | 3 low findings in the scan; never evaluated | the scan found nothing, which does not mean it is safe; never evaluated |
| Install | commands to scan, review, pin, dry-run, apply and undo | the same |

![The report as SkillMatchup prints it](docs/assets/report.png)

> [!NOTE]
> This is a score of the files, not a test of the skill and not a recommendation to trade. Neither skill was run.

## Safety model

- **Nothing changes by itself.** Installing or replacing is always dry-run, then `apply`, then `rollback` if you want.
- **Nothing is deleted.** A replaced skill moves to quarantine and comes back byte for byte.
- **Deny by default.** `apply` refuses a skill until you reviewed its files and pinned exactly that content.
- **Searching, scanning and installing never run a candidate.** A static scan flags dangerous patterns; a clean scan is
  not proof.
- **An eval does run it.** Claude works with both skills and may start their scripts: on macOS inside a sandbox; on Linux
  and Windows without one, so only skills you pinned are accepted there.
- **Projects are looked at only if you ask.** `suggest --projects` reads file names and package lists on this computer. It
  stores nothing about them, prints topics and counts, no names, and searches for none of them until you approve it.
- **You say yes to the network.** Searching asks only skills.sh and GitHub, never with the names of your skills. After an
  approval in `suggest` it is about the topics on your watchlist only; otherwise also about the kinds of skills you have. An eval
  sends skills to Anthropic, and asks you every time.
- **A GitHub login is optional** and [never stored](docs/GITHUB_LOGIN.md).

Details: [safety model](docs/SAFETY.md) · [threat model](docs/THREAT_MODEL.md) · [report a problem](SECURITY.md)

## Limits

- **No eval has proven a skill better yet.** In the recorded Excel runs every skill passed every task, so every decision
  is INCONCLUSIVE and nothing is replaced.
- **Trading and crypto have no eval tasks**, nor do finance, memory and your own topics. There you have a score and the
  files to read, not a test.
- **"Best" means best of what was read so far.** Without a GitHub login that is a few skills per topic and run. A better
  older one is told when it is read, which can take weeks.
- **Warnings about copies and fakes are hints.** They compare names, texts and install counts, and can miss a careful fake
  or suspect an honest one.
- **Sandboxed evals need macOS.** On Linux and Windows an eval runs the skills you pinned with your own
  rights and no sandbox. Only Excel, document and design evals can reach a
  decision there; coding, security, automation and data evals always end INCONCLUSIVE.
- **Desktop notifications were tested on macOS only.** Linux uses `notify-send` if it is there; on Windows read the
  report file, or switch on email or a webhook.
- **Linux and Windows are tested by [CI](https://github.com/ravibobby7143-RS/skillmatchup/actions) only**, with Python 3.11 to
  3.14. The live runs were made on one Mac with Python 3.13.
- **Nothing is ever deleted automatically**, so quarantine grows until you empty it.
- **The development history is not published**; this repository starts from one clean commit.

All of them: [docs/LIMITS.md](docs/LIMITS.md).

## Compared with other tools

They do different jobs and work well together. From their own READMEs, read on 2026-12-23:

| | SkillMatchup | [`skills` CLI](https://github.com/vercel-labs/skills) | [SkillSync](https://github.com/tomaszboloz/SkillSync) | [SkillRadar](https://github.com/changchangidea-oss/SkillRadar) |
|---|---|---|---|---|
| Main job | tells you when a better or new skill appears | installs and updates skills for many agents | desktop app that updates skills and plugins | picks up to three skills for the task you describe |
| Find skills | `find "<goal>"` searches skills.sh and GitHub, ranks with reasons, compares with yours | `npx skills find` searches skills.sh | not described | bundled registry, filled from GitHub; ranks with reasons |
| Watch topics and notify | yes | not described | periodic update checks | not described |
| Update installed skills | says that there is a newer version, after a one-time yes | `npx skills update` | one click, or all at once | not described |
| Compare two skills on tasks | yes | not described | not described | not described; it benchmarks its own choices |
| Scan for risky patterns | yes | not described | not described | yes, with grades |
| Undo | `rollback`, byte for byte | not described | snapshots with rollback | not described |
| Interface | command line | command line | macOS and Windows app | Codex plugin, agent skill, web page |
| Telemetry | none | anonymous, can be switched off | says it uses the network only for the skills' sources | not described |

"Not described" means that the README does not mention it, not that it is missing. Use the `skills` CLI to install and
update; SkillMatchup reads its lock file.

## FAQ

**Does it install anything by itself?** No. It tells you and prints the commands.

**What does my agent's provider see?** What the skill reads for you: the names, descriptions, folders and
sources of your skills, the findings, and the files of a skill it reviews with you, as with any command your agent runs. Of your projects only topics and counts, and only if you asked for that.

**Which agents does it work with?** It reads the skill folders of Claude Code and the Claude desktop app, and
`~/.agents/skills`. It searches for skills in the common `SKILL.md` format.

**What does it send, and where?** Topic words to skills.sh and GitHub's search, and requests for public files to
GitHub; these are listed in `~/.skillmatchup/network.log`. Three things send more, and only after you switch them on:
the check for new versions sends the repository names of your installed skills to GitHub; `eval run` sends both skills
in full and the test files to Anthropic through your `claude` CLI and uses your plan or credits (by default 40 Claude
runs: 2 skills, 10 tasks, 2 trials); email and webhook notifications send the finding, which can name your skills.

**Why did I not get a notification?** Nothing new is the usual reason. `skillmatchup schedule --status` says what was
checked, what could not be checked and whether a notification was sent.

**GitHub's limit is used up. Now what?** SkillMatchup goes on at the next run. With a
[GitHub login](docs/GITHUB_LOGIN.md) this rarely happens.

**Is a high score a good skill?** It is a well-made, maintained skill about your topic. Whether it does the job, you
find out by testing it.

## Roadmap

- Eval tasks that separate good skills from very good ones
- An alert when a blocked skill was repaired without a change to its `SKILL.md`
- A sandbox for evals on Linux
- Notifications under SkillMatchup's own name

No dates are promised. Ideas and bug reports are welcome as issues.

## Contributing

Start with [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). What changed:
[CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE). You may use, change and share it, as long as you keep the copyright and license notice.
