"""Record an auditor's JSON verdict verbatim: audits/raw/<auditor>-loop<N>.json and audits/phaseK/<auditor>.json."""
import json
import sys
from pathlib import Path

raw_path, loop = Path(sys.argv[1]), sys.argv[2]
# auditors may quote local paths: the owner's home folder is never written into the repository (battery B2-4)
data = json.loads(raw_path.read_text(encoding="utf-8").replace(str(Path.home()), "~"))
name = data["auditor"]
root = Path(__file__).resolve().parents[1] / "audits"
(root / "raw").mkdir(parents=True, exist_ok=True)
# the phase is part of the raw file name: loops restart at 1 every phase, so `<name>-loop1.json` would overwrite
# an earlier phase's evidence (phase 7 did that to phases 1-5; git history keeps those)
phases = "-".join(sorted(data["verdicts"]))
raw = root / "raw" / f"{name}-{phases}-loop{loop}.json"
if raw.exists():
    sys.exit(f"refused: {raw} exists (evidence is never overwritten)")
raw.write_text(json.dumps(data, indent=1), encoding="utf-8")
for ph, verdict in data["verdicts"].items():
    d = root / ph
    d.mkdir(exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps({"auditor": name, "loop": int(loop), "verdict": verdict,
                                                 "findings": [f for f in data["findings"]
                                                              if f"phase{f.get('phase')}" == ph]},
                                                indent=1), encoding="utf-8")
print(name, data["verdicts"])
