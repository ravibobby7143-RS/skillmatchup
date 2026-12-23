#!/bin/bash
# LIVE proof of the one-command install (ACCEPTANCE P9.5): uvx from the checkout, uvx from a built wheel, uv tool
# install. Offline (cached build tools only), everything in a temp folder. Usage: prove_install.sh <empty dir> <out.json>
set -u
R=$(cd "$(dirname "$0")/.." && pwd); D=$1; OUT=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); mkdir -p "$D"; export SKILLMATCHUP_HOME="$D/h" SKILLMATCHUP_USER_HOME="$D/u"
yes() { "$@" >/dev/null 2>&1 && echo true || echo false; }
uv build -q --wheel --offline -o "$D/dist" "$R" || exit 1
W=$(ls "$D"/dist/*.whl); cd "$D" || exit 1
A=$(yes uvx --offline --from "$R" skillmatchup check); B=$(yes uvx --offline --from "$W" skillmatchup check)
UV_TOOL_DIR="$D/t" UV_TOOL_BIN_DIR="$D/bin" uv tool install -q --offline "$W" 2>/dev/null
C=$(yes "$D/bin/skillmatchup" check)
command -v pipx >/dev/null && P=$(yes pipx run --spec "$W" skillmatchup --version) || P='"NOT TESTED: pipx is not installed on this machine"'
printf '{\n "uvx_checkout": %s,\n "uvx_wheel": %s,\n "tool_install": %s,\n "pipx": %s,\n "python": "%s",\n "commit": "%s"\n}\n' \
  "$A" "$B" "$C" "$P" "$("$D/t/skillmatchup/bin/python" -c 'import platform;print(platform.python_version())')" \
  "$(git -C "$R" rev-parse --short HEAD)" > "$OUT"; cat "$OUT"
