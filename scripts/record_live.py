"""Copy live evidence into evals/live/phase9/ with this machine's identifiers removed.

  python scripts/record_live.py discovery <folder with one discover --json file per interest> <network.log>
  python scripts/record_live.py pack <name> <run dir (after `eval report`)>

Discovery: only public facts of public candidates are kept. Your own installed skills appear as counts, except the ones
that are byte-identical to a public candidate. Paths, session ids and temp-folder ids are replaced."""

import collections
import json
import re
import shutil
import sys
import urllib.parse
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "evals" / "live" / "phase9"


def clean(t: str) -> str:
    t = re.sub(r"/(?:private/)?tmp/claude-\d+/s/\d+/scratchpad", "<scratch>", t)
    t = re.sub(r"(?:/private)?/var/folders/[\w+-]{2}/[\w+-]{20,}", "<temp>", t)
    t = re.sub(r'("session_id": )"[^"]*"', r'\1"redacted"', t)
    return t.replace(str(Path.home()), "~").replace(Path.home().name, "user")


def discovery(folder: Path, log: Path) -> None:
    res = []
    for f in sorted(folder.glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        st = r["stats"]
        base = r["installed_baseline"]
        res.append({
            "interest": r["interest"], "conclusion": r["conclusion"], "installed_skills_compared": len(base),
            "installed_best_like_for_like": max((b["score"]["like_for_like"] for b in base), default=None),
            "found": st["found"], "stale": st["dropped_stale"], "not_fetched": len(st["not_fetched"]),
            "complete": st["resume_at"] is None,
            "candidates": [{
                "id": c["id"], "url": c["url"], "commit": c["commit"], "files_read": c["files"], "stars": c["stars"],
                "installs": c["installs"], "score": c["score"]["static_total"],
                "like_for_like": c["score"]["like_for_like"], "blocked": c["score"]["blocked"], "gap": c["gap"],
                "loses_required": c["loses_required"], "higher_than_installed": c["higher_than_installed"],
                "is_what_you_have": bool(c["relation"])} for c in r["candidates"]]})
    hosts = collections.Counter(urllib.parse.urlsplit(json.loads(x)["url"]).hostname
                                for x in log.read_text(encoding="utf-8").splitlines())
    (OUT / "discovery.json").write_text(clean(json.dumps({
        "what": "live discovery, unauthenticated, github.content=api", "hosts": hosts, "results": res},
        indent=1)) + "\n", encoding="utf-8")


def pack(name: str, run: Path) -> None:
    dst = OUT / "packs" / name
    if dst.exists():
        sys.exit(f"refused: {dst} exists")
    shutil.copytree(run, dst)
    for f in dst.rglob("*"):
        if f.is_file() and f.suffix in (".json", ".md") and not f.name.startswith("out."):  # outputs stay byte-exact
            f.write_text(clean(f.read_text(encoding="utf-8")), encoding="utf-8")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "discovery":
        discovery(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        pack(sys.argv[2], Path(sys.argv[3]))
