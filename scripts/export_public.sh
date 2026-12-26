#!/usr/bin/env bash
# Build a CLEAN public export of this repository in <dir> (docs/PUBLISH_PLAN.md step 4): the files of the committed
# HEAD as ONE new commit by the public author (GitHub name, no-reply address), and none of this repository's history (its old commits contain
# local home-folder paths, the owner's name and host name). Local only: no remote is added and nothing is pushed.
# The export is then scanned for the owner's identifiers and secrets; any hit fails the script.
#   usage: scripts/export_public.sh <empty or new dir> ["Author Name <email>"]
set -euo pipefail
dest=${1:?usage: scripts/export_public.sh <dir> ["Author Name <email>"]}
author=${2:-"ravibobby7143-RS <276118698+ravibobby7143-RS@users.noreply.github.com>"}
src=$(cd "$(dirname "$0")/.." && pwd)
if [ -e "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null)" ]; then
  echo "refused: $dest exists and is not empty (nothing is overwritten)" >&2; exit 2
fi
if ! git -C "$src" diff --quiet HEAD --; then
  echo "note: uncommitted changes are NOT exported (only the committed HEAD)" >&2
fi
# never inside a git work tree: a failed export there would make `git -C <dir> ...` (and `gh repo create --source`)
# act on the ENCLOSING repository (audit P8-L3-2)
probe=$dest; while [ ! -e "$probe" ]; do probe=$(dirname "$probe"); done
if git -C "$probe" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "refused: $dest is inside a git work tree ($(git -C "$probe" rev-parse --show-toplevel)); export to a folder outside any repository" >&2
  exit 2
fi
mkdir -p "$dest"
dest=$(cd "$dest" && pwd)   # absolute: later steps run from the repository folder (audit S8-L2-2)
head=$(git -C "$src" rev-parse HEAD)
# Evidence that stays private (audit S8-3): the auditors' raw reports quote the owner's real environment. The
# verdict records in audits/phase*/ (what gate G0.8 reads) are exported.
git -C "$src" archive --format=tar HEAD -- . ':(exclude)audits/raw' | tar -x -C "$dest"
# Machine/account fingerprints in the recorded live-run records (audit S8-2): the per-user temp folder id and the
# Claude session ids. Only the EXPORT is rewritten; the gate reads only mode/type/usage, which stay unchanged.
(cd "$src" && uv run --no-sync python - "$dest" <<'PY'
import datetime, hashlib, json, re, sys
from pathlib import Path
root = Path(sys.argv[1])
if not root.is_dir():
    sys.exit(f"redaction: {root} is not a folder")
tmp = re.compile(r"(/private)?/var/folders/[^/\"\s]+/[^/\"\s]+")
# this machine's Claude scratch folders (macOS and Windows forms), as quoted in recorded evidence (S8-L2-3)
scratch = [re.compile(r"(/private)?/tmp/claude-\d+/(s/\d+|[^/\"\s]+)"),
           re.compile(r"Temp(\\+|/)claude(\\+|/)[0-9A-Za-z_-]+(\\+|/)[0-9a-f-]{36}")]
# Claude Desktop account folders quoted in recorded evidence: <org uuid>/<user uuid> (battery B5-2)
U = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
desktop = [(re.compile(r"(skills-plugin(?:\\\\+|/))" + U + r"((?:\\\\+|/))" + U), r"\1<org>\2<user>"),
           (re.compile(r"(synced(?:\\\\+|/))" + U + "_" + U), r"\1<org>_<user>")]
n_agent = 0
for f in root.rglob("*"):
    if not f.is_file() or f.suffix not in (".json", ".md", ".txt"):
        continue
    t = f.read_text(encoding="utf-8", errors="strict")
    new = t
    if f.name == "agent.json":
        n_agent += 1
        d = json.loads(t)
        ids = [str(d[k]) for k in ("session_id", "uuid")
               if d.get(k) and not str(d[k]).startswith("redacted")]  # marked before: nothing to hide
        def mark(i):  # one-way, and still different for every run: the gate counts them
            return "redacted-" + hashlib.sha256(i.encode()).hexdigest()[:12]
        for k in ("session_id", "uuid"):
            if str(d.get(k) or "") in ids:
                d[k] = mark(str(d[k]))
        d.pop("credential_expires_at", None)
        new = json.dumps(d, indent=1)
        for i in ids:  # the same ids quoted anywhere else in the record
            if len(i) >= 8:
                new = new.replace(i, mark(i))
    new = re.sub(r"toolu_\w+", lambda m: "toolu_" + hashlib.sha256(m[0].encode()).hexdigest()[:12], new)
    if f.suffix == ".json" and f.relative_to(root).parts[:2] == ("evals", "live"):  # local times name a region (S12-6)
        new = re.sub(r'"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?[+-]\d\d:\d\d)"', lambda m: '"' + datetime.datetime
                     .fromisoformat(m[1]).astimezone(datetime.timezone.utc).isoformat() + '"', new)
    new = tmp.sub("<tmp>", new)
    for r in scratch:
        new = r.sub("<scratch>", new)
    for r, rep in desktop:
        new = r.sub(rep, new)
    if new != t:
        f.write_text(new, encoding="utf-8")
if n_agent == 0:
    sys.exit("redaction: no agent.json records found - wrong folder?")
PY
)
# The recorded demo vouches for the code of its commit; say in the export's commit that the exported code is
# that code, so the export's own gate (P5.1) can check it without this repository's history (audit A8-1).
# Same rule as gate P5.1: if the demo commit is not in this history (an export of an export), the commit whose
# message vouches for it stands in for it (audit A8-L2-2).
demo_sha=$(sed -n 's/^== commit \([0-9a-f]\{40\}\)$/\1/p' "$src/evals/demo/demo-output.txt" | head -1)
base=$demo_sha
if [ -n "$demo_sha" ] && ! git -C "$src" cat-file -e "${demo_sha}^{commit}" 2>/dev/null; then
  base=$(git -C "$src" log --format=%H --grep="^Demo code identical to $demo_sha" | tail -1)
fi
vouch=""
if [ -n "$base" ] && git -C "$src" diff --quiet "$base" HEAD -- src tests scripts pyproject.toml uv.lock \
     evals/excel/runs README.md 2>/dev/null; then
  vouch="Demo code identical to $demo_sha"
fi

# ---- identifiers of THIS machine/owner, read at run time (never written into the repository)
pats=()
add() { [ -n "${1:-}" ] && [ "${#1}" -ge 3 ] && pats+=("$1"); return 0; }
add "$HOME"
add "$(id -un)"
# "Mac" is what some networks call every Mac: it names no machine, and it is in "macOS" all over the documents
host=$(hostname -s 2>/dev/null || true)
[[ "$host" =~ ^([Mm]ac|[Ll]ocalhost)$ ]] || add "$host"
add "$(scutil --get LocalHostName 2>/dev/null || true)"
mail=$(git -C "$src" config user.email || true)
# the author this export is made under is public by choice: that very address is no hit, any other one is
[ "$mail" = "$(sed 's/.*<//; s/>$//' <<<"$author")" ] || add "$mail"
add "${SKILLMATCHUP_EXPORT_EXTRA:-}"   # one more identifier to forbid (also how the gate proves a hit fails)
add "$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null | sed 's|/T/$||; s|^/private||' || true)"   # per-user temp folder
# names of THIS machine's installed skills that appear in the export only as evidence (audits/, evals/), never in
# the code or docs: they describe the owner's real environment (audit S8-3)
while IFS= read -r who; do add "$who"; done < <(cd "$src" && uv run --no-sync python - "$dest" <<'PY'
import re, sys
from pathlib import Path
from skillmatchup import inventory
root = Path(sys.argv[1])
# everything that is not recorded evidence (code, docs, LICENSE, config) counts as public text
public = "".join(p.read_text(encoding="utf-8", errors="ignore").lower() for p in root.rglob("*")
                 if p.is_file() and p.suffix != ".xlsx" and p.relative_to(root).parts[0] not in ("audits", "evals"))
# and so do the addresses of public skills in the live evidence (read without a login, so they are public)
live = root / "evals" / "live" / "phase9"
for p in [live / "discovery.json", *live.glob("packs/*/report.json"), root / "evals/demo/recording.json"]:
    if p.is_file():
        public += " ".join(re.findall(r"https://github\.com/[^\s\"\\]+", p.read_text(encoding="utf-8").lower()))
for n in sorted({s.name.lower() for s in inventory.scan() if len(s.name) >= 5}):
    if n not in public:
        print(n)
PY
)
builder="Skill""Radar builder"
while IFS= read -r who; do add "$who"; done < <(git -C "$src" log --format='%an%n%ae' | sort -u \
  | grep -v -x -F -e "${author%% <*}" -e "$(sed 's/.*<//; s/>$//' <<<"$author")" -e 'noreply@anthropic.com' \
    -e "$builder" || true)   # exact lines only: the public author and the tool that wrote the first commits (S12-4)
hits=0
wb=$(mktemp -d); trap 'rm -rf "$wb"' EXIT   # the text and properties inside workbooks and documents, unzipped once
while IFS= read -r -d '' x; do
  rel=${x#"$dest"/}; mkdir -p "$wb/$(dirname "$rel")"; unzip -p "$x" > "$wb/$rel" 2>/dev/null || true
done < <(find "$dest" \( -name '*.xlsx' -o -name '*.docx' -o -name '*.pptx' -o -name '*.zip' \) -print0)
(cd "$dest" && find . -print) > "$wb/file-names.txt"   # names of files and folders count too (S12-5)
for p in "${pats[@]}"; do
  if grep -r -I -l -i -F -- "$p" "$dest" >/dev/null 2>&1; then
    echo "HIT (an owner/machine identifier): $(grep -r -I -l -i -F -- "$p" "$dest" | head -3 | sed "s|$dest/||")" >&2
    hits=$((hits + 1))
  fi
  # pictures and other binary files (their pixels show recorded text only, which is scanned as text above)
  while IFS= read -r x; do
    echo "HIT in binary file: ${x#"$dest"/}" >&2; hits=$((hits + 1))
  done < <(find "$dest" \( -name '*.png' -o -name '*.gif' \) -exec grep -a -l -i -F -- "$p" {} + || true)
  while IFS= read -r x; do
    echo "HIT in a document or a file name: ${x#"$wb"/}" >&2; hits=$((hits + 1))
  done < <(grep -r -a -l -i -F -- "$p" "$wb" || true)
done
# real home folders of any user (macOS / Linux / Windows), placeholders like ~ or <user> are fine
if grep -r -I -l -E -e '/Users/[A-Za-z][A-Za-z0-9._-]+/' -e '(^|[^A-Za-z0-9._-]|\\[nrt]|\[[0-9;]*m)/home/[a-z][a-z0-9._-]+/' -e '[A-Za-z]:\\+Users\\+[A-Za-z]' \
     "$dest" 2>/dev/null | grep -v -e '\.md$' -e '^.*tests/' >/dev/null; then
  echo "HIT: a home-folder path outside docs/tests:" >&2
  grep -r -I -l -E -e '/Users/[A-Za-z][A-Za-z0-9._-]+/' -e '(^|[^A-Za-z0-9._-]|\\[nrt]|\[[0-9;]*m)/home/[a-z][a-z0-9._-]+/' -e '[A-Za-z]:\\+Users\\+[A-Za-z]' \
    "$dest" | grep -v -e '\.md$' -e 'tests/' | head -3 | sed "s|$dest/||" >&2
  hits=$((hits + 1))
fi
# Claude scratch folder ids of any machine (the redaction above must have removed them)
if grep -r -I -l -E -e '/tmp/claude-[0-9]+/s/[0-9]+' -e 'Temp\\+claude\\+[0-9A-Za-z_-]+\\+[0-9a-f]{8}-' "$dest" \
     >/dev/null 2>&1; then
  echo "HIT: a Claude scratch-folder id: $(grep -r -I -l -E -e '/tmp/claude-[0-9]+/s/[0-9]+' \
       -e 'Temp\\+claude\\+[0-9A-Za-z_-]+\\+[0-9a-f]{8}-' "$dest" | head -3 | sed "s|$dest/||")" >&2
  hits=$((hits + 1))
fi
# Claude Desktop org/user ids (the redaction above must have removed them)
uu='[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
if grep -r -I -l -E -e "skills-plugin[/\\]+$uu" -e "synced[/\\]+${uu}_" "$dest" >/dev/null 2>&1; then
  echo "HIT: a Claude Desktop account id: $(grep -r -I -l -E -e "skills-plugin[/\\]+$uu" -e "synced[/\\]+${uu}_" \
       "$dest" | head -3 | sed "s|$dest/||")" >&2
  hits=$((hits + 1))
fi
# secrets: the same rules as gate G0.4
(cd "$src" && uv run --no-sync python -c "
import sys
from pathlib import Path
from skillmatchup import security
f = security.scan_dir(Path(sys.argv[1]), security.SECRET_RULES, skip=security.SELF_SKIP)
[print('SECRET', x.rule, x.file, file=sys.stderr) for x in f]
sys.exit(1 if f else 0)" "$dest") || hits=$((hits + 1))

# ---- a failed scan never produces a finished-looking export: no git repository, and a marker (S8-L2-2)
if [ "$hits" -ne 0 ]; then
  echo "export FAILED: $hits identifier/secret hit(s); NOT committed" > "$dest/EXPORT_FAILED.txt"
  echo "export: $dest  FAILED (hits=$hits), no commit made; fix the hits and export into a new folder" >&2
  exit 1
fi
# ---- one new commit by the public author, no remote
name=${author%% <*}; mail=${author##*<}; mail=${mail%>}
git -C "$dest" init -q -b main
git -C "$dest" add -A
TZ=UTC GIT_AUTHOR_NAME="$name" GIT_AUTHOR_EMAIL="$mail" GIT_COMMITTER_NAME="$name" GIT_COMMITTER_EMAIL="$mail" \
  git -C "$dest" -c commit.gpgsign=false commit -q -m "Initial public release

Exported from a private repository (files of ${head:0:12}); its history is not included.
${vouch}"
echo "export: $dest  files=$(git -C "$dest" ls-files | wc -l | tr -d ' ')  commits=$(git -C "$dest" rev-list --count HEAD)" \
  "remotes=$(git -C "$dest" remote | wc -l | tr -d ' ')  identifier/secret hits=$hits"
[ "$hits" -eq 0 ]
