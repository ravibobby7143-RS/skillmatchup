# Live evidence, phase 9

Recorded on one Mac. Identifiers (home folder, temp folders, session ids) are removed; installed skills that are not
public are never named.

| File | Shows | Made by |
|---|---|---|
| `watch.json` | launchd install, forced run, silent second run, calendar start, missed run, quiet hours, uninstall; banner counts come from macOS's own log | `scripts/prove_watch.py` |
| `install.json` | `uvx` from the checkout and from a wheel, `uv tool install` | `scripts/prove_install.sh` |
| `discovery.json` | real candidates per topic, unauthenticated, two hosts only | `discover --json`, `scripts/record_live.py` |
| `packs/<name>/` | one sandboxed head-to-head per eval pack, every output kept for re-scoring | `eval run`, `scripts/record_live.py` |

A file that is not here has not been proven live.
