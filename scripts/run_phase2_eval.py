"""Phase 2 live head-to-head eval: installed xlsx vs two real public candidates (claude -p runner)."""
import datetime as dt
import glob
import json
import os
import sys
from pathlib import Path

from skillmatchup import db, frontmatter, security
from skillmatchup.evals.harness import Contestant, run_matrix, summarise
from skillmatchup.evals.runners import ClaudeCliRunner

home = db.home() / "candidates"
current = Path(glob.glob(os.path.expanduser("~/.claude/skills/synced/*/xlsx"))[0])
contestants = [
    Contestant("current_xlsx", current, "installed: ~/.claude/skills/synced/*/xlsx (anthropics/skills skills/xlsx)"),
    Contestant("paulrberg_spreadsheets", home / "paulrberg__agent-skills__skills__spreadsheets",
               "https://github.com/paulrberg/agent-skills/tree/main/skills/spreadsheets"),
    Contestant("office_xlsx_manipulation", home / "claude-office-skills__skills__xlsx-manipulation",
               "https://github.com/claude-office-skills/skills/tree/main/xlsx-manipulation"),
]
for c in contestants[1:]:  # T1/T7: never run a candidate that fails the security gate
    f = security.scan_dir(c.skill_dir)
    if security.blocked(f):
        sys.exit(f"BLOCKED {c.label}: {security.summary(f)}")
run_id = sys.argv[1] if len(sys.argv) > 1 else dt.datetime.now().strftime("%Y%m%d-%H%M%S")
run_dir = Path("evals/excel/runs") / run_id
trials = int(os.environ.get("TRIALS", "2"))
recs = run_matrix(contestants, ClaudeCliRunner(model=os.environ.get("MODEL", "sonnet")), run_dir,
                  trials=trials, workers=int(os.environ.get("WORKERS", "6")))
hashes = {c.label: frontmatter.tree_hash(c.skill_dir) for c in contestants}
(run_dir / "skill_hashes.json").write_text(json.dumps(hashes, indent=1))
print(json.dumps({k: {x: v[x] for x in ("correctness_mean", "correctness_sd_across_runs", "reliability",
                                       "tokens_mean", "seconds_mean")} for k, v in summarise(recs).items()}, indent=1))
