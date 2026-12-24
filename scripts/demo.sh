#!/usr/bin/env bash
# Timed end-to-end demo (P5.1): must finish in < 5 minutes, offline, read-only.
set -euo pipefail
cd "$(dirname "$0")/.."
# The recorded output is committed: the user's home folder is shown as ~ (ACCEPTANCE P7.7).
if [ -z "${SKILLMATCHUP_DEMO_INNER:-}" ]; then
  t="${TMPDIR:-/tmp}"; t="${t%/}"
  SKILLMATCHUP_DEMO_INNER=1 bash "$0" "$@" 2>&1 | sed -e "s|${t}/tmp\.[A-Za-z0-9]*|<tmp>|g" -e "s|${HOME}|~|g"
  exit "${PIPESTATUS[0]}"
fi
start=$(date +%s)
# Runs from a FRESH clone of the committed HEAD into a NEW, empty virtualenv (P5.1 "clean venv"), so the timing
# includes dependency install and nothing from the developer's working tree or .venv is reused.
work=$(mktemp -d)
git clone -q "$(pwd)" "$work/skillmatchup"
cd "$work/skillmatchup"
export UV_PROJECT_ENVIRONMENT="$work/venv"
export SKILLMATCHUP_HOME="${SKILLMATCHUP_HOME:-$work/home}"
# A small sample skills folder, so the recorded output is reproducible and shows nobody's real skills
# (set SKILLMATCHUP_DEMO_REAL=1 to look at your own instead).
if [ -z "${SKILLMATCHUP_DEMO_REAL:-}" ]; then
  export SKILLMATCHUP_USER_HOME="$work/sample-home"
  s="$SKILLMATCHUP_USER_HOME/.claude/skills"
  mkdir -p "$s/xlsx" "$s/notes"
  printf -- '---\nname: xlsx\ndescription: Edit Excel workbooks and keep formulas\n---\nUse openpyxl.\n' > "$s/xlsx/SKILL.md"
  printf -- '---\nname: notes\ndescription: Take meeting notes\n---\nWrite short notes.\n' > "$s/notes/SKILL.md"
  cp -R "$s/notes" "$s/notes-old"   # an identical copy: check suggests REMOVE-OLD
fi
export UV_LINK_MODE="${UV_LINK_MODE:-copy}"   # hardlinks fail on some synced folders (e.g. OneDrive)
# The README installs from PyPI and, as the other way, from GitHub. Here both are answered by this fresh clone (a package
# index in a local folder; git's own insteadOf), so the commit under test is installed.
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="url.file://$PWD.insteadOf" GIT_CONFIG_VALUE_0="https://github.com/ravibobby7143-RS/skillmatchup"
echo "== commit $(git rev-parse HEAD)"
echo "== clean clone + fresh venv ($(uv --version))"
[ ! -e "$UV_PROJECT_ENVIRONMENT" ] && echo "fresh-venv: yes"
echo "== install (the README install block, run verbatim, then the one from GitHub; PyPI and GitHub are answered by this clone; uv's tool dirs are inside the temp dir)"
export UV_TOOL_DIR="$work/tools" UV_TOOL_BIN_DIR="$work/bin" PATH="$work/bin:$PATH"
blk=$(sed -n '/<!-- install:begin/,/<!-- install:end/p' README.md | sed -n '/^```bash$/,/^```$/p' | sed '1d;$d')
[ -n "$blk" ] || { echo "README install block not found"; exit 1; }
printf '%s\n' "$blk" | sed 's/^/$ /'
uv build -q --wheel --out-dir "$work/index/skillmatchup" .
(cd "$work/index/skillmatchup" && for w in *.whl; do echo "<a href=\"$w\">$w</a>"; done > index.html)
inst=$(UV_INDEX="file://$work/index" bash -euo pipefail -c "$blk" 2>&1)
printf '%s\n' "$inst" | grep -E '^Installed|^ - skillmatchup' || true
echo "installed command: $(command -v skillmatchup | sed "s|$work|<temp>|")"
github="uv tool install git+https://github.com/ravibobby7143-RS/skillmatchup"
grep -qF "\`$github\`" README.md || { echo "README install from GitHub not found"; exit 1; }
echo "$ $github"
bash -euo pipefail -c "$github" 2>&1 | grep -E '^Installed'
echo "== check (start here: one plain report, read-only - the output of the install block's last line)"
printf '%s\n' "$inst" | sed -n '/^SkillMatchup check - /,$p'   # the WHOLE report, NOT CHECKED included
echo "== sync (development environment for the rest of the demo)";        uv sync -q
echo "== inventory";   uv run --no-sync skillmatchup inventory | tail -3
echo "== hygiene";     hy=$(uv run --no-sync skillmatchup hygiene); printf '%s\n' "$hy" | sed -n 1,4p  # no SIGPIPE under pipefail
echo "== scan (self)"; uv run --no-sync skillmatchup scan --self | tail -1
echo "== replay recorded head-to-head (deterministic re-score, no LLM)"
uv run --no-sync skillmatchup eval replay --run-dir evals/excel/runs/phase2-canonical
echo "== decisions";   sed -n '/^## Decisions/,/^## Can these/p' evals/excel/runs/phase2-canonical/REPORT.md | grep -E '^- |^Discriminating'
grep -E '^Discriminating tasks' evals/excel/runs/phase2-canonical/REPORT.md
echo "== tests";       uv run --no-sync python scripts/test_parts.py | tail -1
echo "== gate --phase 2 (README quickstart step; the verdict is printed whatever it is)"
uv run --no-sync skillmatchup gate --phase 2 --out "$work/gate.json" > /dev/null || true
uv run --no-sync python -c "import json,sys; d=json.load(open(sys.argv[1])); print('gate phase 2:', d['verdict'], \
'| failing:', [c['id'] for c in d['checks'] if c['ok'] is not True])" "$work/gate.json"
end=$(date +%s)
if [ $((end - start)) -lt 300 ]; then echo "DEMO OK in $((end - start))s"
else echo "DEMO TOO SLOW: $((end - start))s > 300s budget"; exit 1; fi
