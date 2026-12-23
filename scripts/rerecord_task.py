"""Re-record ONE task of an existing eval run with live `claude -p` runs (used when a task's prompt changed, so
the old recordings no longer answer the current prompt). Other tasks' recordings are untouched.

Usage: python scripts/rerecord_task.py evals/excel/runs/<run> <TASK_ID>
Writes the new outputs under <run>/<skill>/<task>/t<k>/, replaces that task's records in results.json AND
results.recorded.json (they are new recordings), refreshes skill_hashes.json (content-only tree hashes), and
appends an entry to <run>/rerecorded.json. Sends skill contents + task prompts to Anthropic via the local CLI.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sys
import tempfile
from pathlib import Path

from skillmatchup import frontmatter
from skillmatchup.evals import harness, runners
from skillmatchup.evals.tasks import by_id


def main(run_dir: Path, task_id: str) -> int:
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    cs = [harness.Contestant(c["label"], Path(c["skill_dir"]), c["source_url"]) for c in meta["contestants"]]
    hashes = {c.label: frontmatter.tree_hash(c.skill_dir) for c in cs if c.skill_dir}
    runner = runners.ClaudeCliRunner(model=meta.get("model") or "sonnet")
    # persistent staging (outside the repo) so a copy failure never loses paid-for live runs
    tmp = Path(tempfile.gettempdir()) / f"skillmatchup-rerecord-{run_dir.name}-{task_id}"
    new = harness.run_matrix(cs, runner, tmp, trials=meta["trials"], workers=3, tasks=[by_id(task_id)])
    for c in cs:  # remove old FILES (synced folders can refuse directory removal), then copy the new ones
        for f in (run_dir / c.label / task_id).rglob("*"):
            if f.is_file():
                f.unlink()
        shutil.copytree(tmp / c.label / task_id, run_dir / c.label / task_id, dirs_exist_ok=True)
    for name in ("results.json", "results.recorded.json"):
        p = run_dir / name
        recs = [r for r in json.loads(p.read_text(encoding="utf-8")) if r["task"] != task_id] + new
        p.write_text(json.dumps(recs, indent=1), encoding="utf-8")
    (run_dir / "skill_hashes.json").write_text(json.dumps(hashes, indent=1), encoding="utf-8")
    log = run_dir / "rerecorded.json"
    entries = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
    entries.append({"task": task_id, "at": dt.datetime.now(dt.UTC).isoformat(), "model": runner.model,
                    "records": len(new), "statuses": sorted({r["status"] for r in new}),
                    "ratios": {f"{r['skill']}#t{r['trial']}": r["ratio"] for r in new}})
    log.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    print(f"{run_dir.name}: re-recorded {task_id}: {len(new)} runs; "
          + ", ".join(f"{r['skill']}#t{r['trial']}={r['ratio']} ({r['status']})" for r in new))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2]))
