# How the public repository was made

The owner said yes on 2026-12-23 to the name, the license, the author and going public, and on 2026-12-24 to PyPI.

**Why a fresh repository.** SkillMatchup was developed in a private repository. Its files are clean (gate P7.7 and P8.6
find no home paths, owner name, host name or secrets), its history is not: old commits contain local home-folder paths,
and every commit carries the owner's name and machine. So the public repository starts from **one new commit** with the
checked files. The private one keeps the full history. **Never make the private development repository public.**

## Steps

| # | Step | Who | Owner's yes |
|---|---|---|---|
| 1 | Name: `skillmatchup` ([names](NAMES.md)). | owner | given |
| 2 | License MIT, copyright holder `ravibobby7143-RS` ([license](LICENSE_DECISION.md)). | owner | given |
| 3 | Rename, record the demo and the proofs again, four fresh auditors, `gate --phase 12 --online`. | Claude | covered by 1 and 2 |
| 4 | Build the export: `bash scripts/export_public.sh <new folder outside any repository>`. It fails on any owner identifier or secret: then it makes no commit and leaves `EXPORT_FAILED.txt`. | Claude | given |
| 5 | Check that it is the export itself: `git -C <folder> rev-list --count HEAD` prints 1, `git -C <folder> remote` prints nothing, there is no `EXPORT_FAILED.txt`. | Claude | |
| 6 | Create the public repository and push the single commit:<br>`gh repo create ravibobby7143-RS/skillmatchup --public --source <folder> --remote origin --push` | Claude | given |
| 7 | Turn on private vulnerability reporting (SECURITY.md relies on it):<br>`gh api -X PUT repos/ravibobby7143-RS/skillmatchup/private-vulnerability-reporting` | Claude | given |
| 8 | Wait for CI, fix what it finds, then tag and release v0.1.0. | Claude | given |
| 9 | PyPI with Trusted Publishing: `.github/workflows/release.yml` in the environment `pypi`, no token anywhere. The owner makes the PyPI account and adds the publisher; Claude never handles credentials. | owner, then Claude | given |
| 10 | The private development repository stays private, as the backup with the full history. | | |

## What never happens without an explicit yes

Making any repository public, renaming anything, pushing to a new remote, publishing to PyPI, force-pushing or
rewriting history, deleting any repository, and handling any password or token.

## Checks the export must pass (also run by `gate --phase 8`, P8.6)

- Exactly one commit; no remote; no `.git` history from this repository. Its message says which demo commit's
  code it is, so the export's own gate (P5.1) passes without the old history.
- No `audits/raw/` (the auditors' raw reports quote the owner's real environment), no per-user temp-folder id,
  and Claude session ids blanked in the recorded live-run records (export only).
- No name of a skill installed on this machine that appears only in recorded evidence.
- No owner identifier anywhere, including inside workbooks: this machine's home path, login name, host names,
  git email, and the author names and emails in this repository's history. These are read at run time and never
  written down.
- No home-folder path of any user outside docs and tests (which use placeholders such as `/Users/<name>`).
- No secrets (the gate's G0.4 rules).
