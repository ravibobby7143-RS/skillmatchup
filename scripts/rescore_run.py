"""Re-score a recorded eval run with the CURRENT deterministic checks (no LLM calls).

Keeps the originally recorded results as results.recorded.json (first time only), writes results.json from the
replay, and verifies that every stored out.xlsx still matches its recorded sha256.
Usage: python scripts/rescore_run.py evals/excel/runs/<run>
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from skillmatchup.evals import harness, runners, tasks


def main(run_dir: Path) -> int:
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    recorded = run_dir / "results.recorded.json"
    if not recorded.exists():
        shutil.copyfile(run_dir / "results.json", recorded)
    old = {(r["skill"], r["task"], r["trial"]): r for r in json.loads(recorded.read_text(encoding="utf-8"))}
    cs = [harness.Contestant(c["label"], None, c["source_url"]) for c in meta["contestants"]]
    with tempfile.TemporaryDirectory() as td:
        suite = [tasks.by_id(t) for t in meta["tasks"]] if meta.get("tasks") else None  # hard suite too
        new = harness.run_matrix(cs, runners.ReplayRunner(run_dir), Path(td), trials=meta["trials"], tasks=suite)
    hash_mismatch = [k for k in old if old[k].get("output_sha256") != next(
        (x.get("output_sha256") for x in new if (x["skill"], x["task"], x["trial"]) == k), None)]
    if hash_mismatch:
        print(f"refusing: stored outputs changed since recording: {hash_mismatch[:3]}", file=sys.stderr)
        return 1
    (run_dir / "results.json").write_text(json.dumps(new, indent=1), encoding="utf-8")
    changed = [k for k in old if abs(old[k]["ratio"] - next(x["ratio"] for x in new
                                                            if (x["skill"], x["task"], x["trial"]) == k)) > 1e-9]
    print(f"{run_dir.name}: re-scored {len(new)} records; ratio changes: {len(changed)}; output hashes verified")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
