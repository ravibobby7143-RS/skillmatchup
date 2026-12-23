"""Record the README demo: real commands of an installed SkillMatchup in a new home folder with one sample skill.

  python scripts/record_demo.py <folder with the skillmatchup command> <new folder> <out.json>

Writes every command with its exit code, duration and complete output; the only change is the home folder, shown as
~. Uses the network (skills.sh, GitHub). With GITHUB_TOKEN set it reads more per topic; the token is never written.
The notification is caught by a stand-in for `osascript` in the demo's own PATH: its text is recorded, nothing
pops up."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

COMMANDS = ["skillmatchup --version", "skillmatchup check", "skillmatchup watch add trading --allow-network",
            "skillmatchup watch add crypto", "skillmatchup digest --notify", "skillmatchup digest --notify",
            "skillmatchup watch list"]


def main() -> int:
    exe, home, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3])
    if home.exists() and any(home.iterdir()):
        sys.exit("refused: the folder must be new and empty")
    skill = home / ".claude" / "skills" / "haiku-poems"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: haiku-poems\ndescription: Write a haiku about anything\n---\n"
                                    "Three lines: 5, 7, 5 syllables.\n", encoding="utf-8")
    token = os.environ.get("GITHUB_TOKEN", "")
    stand_in = home / ".demo-bin" / "osascript"
    stand_in.parent.mkdir()
    stand_in.write_text('#!/bin/sh\nprintf "%s\\n" "$2" >> "$HOME/.demo-bin/said"\n')
    stand_in.chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{stand_in.parent}:{exe}:/usr/bin:/bin",
           "LANG": "en_US.UTF-8", "GITHUB_TOKEN": token}
    rec = []
    for cmd in COMMANDS:
        t = time.time()
        cp = subprocess.run(cmd.split(), env=env, cwd=home, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            check=False)
        text = cp.stdout.replace(str(home), "~")
        if token and token in text:
            sys.exit("the token was printed; nothing was written")
        rec.append({"cmd": cmd, "exit": cp.returncode, "seconds": round(time.time() - t, 1), "output": text})
        print(f"$ {cmd}  [{cp.returncode}, {rec[-1]['seconds']}s, {len(text)} characters]", flush=True)
    said = (stand_in.parent / "said").read_text(encoding="utf-8").replace(str(home), "~").splitlines()
    out.write_text(json.dumps({"what": "README demo, recorded from real commands",
                               "signed_in": bool(os.environ.get("GITHUB_TOKEN")),
                               "commands": rec,
                               "notifications": said}, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
