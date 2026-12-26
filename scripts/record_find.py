"""Record the README example of `find`: one real search of an installed SkillMatchup, in a new home folder with one
sample skill.

  python scripts/record_find.py <folder with the skillmatchup command> <new folder> <out.json>

Uses the network (skills.sh, GitHub) without a login. The complete output is kept; the home folder is shown as ~."""
import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

GOAL = "extract tables from pdf"


def main() -> int:
    exe, home, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3])
    if home.exists() and any(home.iterdir()):
        sys.exit("refused: the folder must be new and empty")
    skill = home / ".claude" / "skills" / "pdf-merge"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: pdf-merge\ndescription: Merge PDF files into one\n---\n"
                                    "Merge the pages in the order they were given.\n", encoding="utf-8")
    env = {"HOME": str(home), "PATH": f"{exe}:/usr/bin:/bin", "LANG": "en_US.UTF-8", "VIRTUAL_ENV": str(exe.parent)}
    cmd, t = ["skillmatchup", "find", GOAL, "--allow-network"], time.time()
    cp = subprocess.run(cmd, env=env, cwd=home, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                        check=False)
    text = cp.stdout.replace(str(home), "~")
    version = subprocess.run(["skillmatchup", "--version"], env=env, capture_output=True, text=True, check=True).stdout
    out.write_text(json.dumps({"command": f'skillmatchup find "{GOAL}" --allow-network', "exit": cp.returncode,
                               "seconds": round(time.time() - t, 1), "version": version.strip(),
                               "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "output": text},
                              indent=1) + "\n", encoding="utf-8")
    print(text)
    left = [p.name for p in (home / ".claude" / "skills").iterdir()]
    return 0 if cp.returncode == 0 and "Best match" in text and left == ["pdf-merge"] else 1


if __name__ == "__main__":
    sys.exit(main())
