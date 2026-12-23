# License: the owner's decision

**Status: decided, 2026-12-23: MIT. Copyright holder: `ravibobby7143-RS`.**

The repository contains an MIT `LICENSE` file and `license = "MIT"` in
`pyproject.toml`. Both were added in Phase 0 by the tool author and were
**provisional** until the owner chose MIT.

The final choice was between MIT and Apache-2.0; the other rows below are there for comparison.

## What had to be decided

1. **Which license**: MIT.
2. **The copyright holder line**: the owner's GitHub name.

## Options

| License | Others may | Others must | Patent grant | Fits when |
|---|---|---|---|---|
| **MIT (chosen)** | use, modify, sell, relicense | keep the copyright and license notice | no explicit grant | you want the widest adoption and the least friction |
| Apache-2.0 | same as MIT | keep notices, state their changes, keep the NOTICE file | **yes** (and it ends for anyone who sues) | you want MIT-like freedom plus explicit patent terms; common for developer tools |
| MPL-2.0 | use and combine with closed code | publish changes to *these files* | yes | you want fixes to SkillMatchup's own files to come back, without forcing that on whole products |
| GPL-3.0 / AGPL-3.0 | use and modify | release their whole derived work under the same license (AGPL: also when offered as a network service) | yes | you want every derivative to stay open |
| No license (all rights reserved) | read the code only | ask you for permission to use it | n/a | you want to publish for visibility but keep every right |

Dependencies do not restrict the choice. The only runtime dependency is openpyxl (MIT); the dev tools are
pytest (MIT), ruff (MIT), mypy (MIT) and pip-audit (Apache-2.0). Third-party skills are not included in the
repository: recorded runs contain only scores, hashes and workbooks the model produced, plus links to the skills'
sources.
