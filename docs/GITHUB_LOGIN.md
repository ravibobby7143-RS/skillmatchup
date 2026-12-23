# GitHub login (optional)

SkillMatchup works without any login. GitHub then allows 60 requests an hour, enough to read a few skills per topic and
run. With a login it allows 5,000, and the scheduled digest reads four times as many search hits per topic.

## With the `gh` command

If you use [GitHub's CLI](https://cli.github.com) and are signed in (`gh auth status`), switch it on once:

```bash
skillmatchup config set github.login gh
```

```bash
skillmatchup auth --check --yes
```

The second command asks GitHub for your limit and prints it. Its `--yes` is remembered and also allows searches on
GitHub. The scheduled digest uses the same login.

## With a token

Set `GITHUB_TOKEN` or `GH_TOKEN` in your shell. SkillMatchup only reads public data, so a
[fine-grained token](https://github.com/settings/personal-access-tokens/new) with "Public repositories" access and no
permission is enough. A job started by macOS or Windows does not see your shell's variables; use `gh` for that.

A token in the environment goes before `gh`.

## Off

```bash
skillmatchup config set github.login off
```

## What happens with the token

- It is sent to `https://api.github.com` only: not to skills.sh, not to raw.githubusercontent.com, not after a redirect
  to another host.
- It is kept in memory while a command runs. It is never written to a file, a log or a report, never printed, and never
  part of a command line. A short one-way hash tells GitHub's limits for two logins apart.
- `gh` is asked for it (`gh auth token`) only after you switched that on. `gh` may renew an expiring login by itself.
- If GitHub refuses it, SkillMatchup says so once and goes on without a login.
- Signed in, GitHub's search would also find your private repositories. SkillMatchup asks for public ones only and drops
  any private one, also one that skills.sh still lists from the time it was public.
- Private repositories are not read at all. The update check of a skill you installed from one says so; it can only tell
  whether that repository was archived.

Checked live: [both ways](../evals/live/phase11/login.json) and
[in a scheduled job](../evals/live/phase11/login_job.json).
